"""Frame routing for Browser-Use sessions over their flattened CDP client.

Behaviourally identical to the desktop frame-context route: the owner is looked up
in the parent document's world, ``DOM.describeNode`` names the child frame, the frame is reached
through the parent's session (in-process) or its own attached session (out-of-process), and the
script runs in the backend-named isolated world. Responses use the Desktop shape so
``services/browser/frames.py`` interprets both runtimes the same way.
"""
from __future__ import annotations

import asyncio
import json
import re
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from browser_contract.services.browser.frames import BROWSER_FRAME_MAX_DEPTH

FRAME_COMMAND_TIMEOUT_SECONDS = 5.0
_CONTEXT_LOST = re.compile(r"context with specified id|session with given id|target closed|detached", re.IGNORECASE)
_WORLD_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

CdpSend = Callable[[str, str, dict[str, Any], str | None], Awaitable[Any]]
FrameSessionFor = Callable[[str], Awaitable[str | None]]


def _failure(error_code: str, error: str, **extra: Any) -> dict[str, Any]:
    return {"success": False, "error_code": error_code, "error": error, "side_effect_started": False, **extra}


@dataclass(frozen=True, slots=True)
class _FrameContext:
    session_id: str | None
    context_id: int | None = None
    frame_id: str | None = None


def _validated_frame(frame: Mapping[str, Any]) -> dict[str, Any] | None:
    path = frame.get("path")
    if not isinstance(path, list) or not 1 <= len(path) <= BROWSER_FRAME_MAX_DEPTH:
        return None
    for hop in path:
        if not isinstance(hop, Mapping) or len(hop) != 1 or not any(isinstance(hop.get(key), str) and hop.get(key) for key in ("token", "selector")):
            return None
    if not isinstance(frame.get("world_name"), str) or not _WORLD_NAME.match(frame["world_name"]):
        return None
    if not isinstance(frame.get("lookup"), str) or not frame["lookup"].lstrip().startswith("function"):
        return None
    return dict(frame)


class BrowserUseFrameRouter:
    def __init__(self, *, send: CdpSend, page_session_id: str | None, frame_session_for: FrameSessionFor) -> None:
        self._send_raw = send
        self._page_session_id = page_session_id
        self._frame_session_for = frame_session_for

    async def _send(self, domain: str, method: str, params: dict[str, Any], session_id: str | None) -> Any:
        return await asyncio.wait_for(self._send_raw(domain, method, params, session_id), timeout=FRAME_COMMAND_TIMEOUT_SECONDS)

    async def _evaluate(
        self,
        ctx: _FrameContext,
        expression: str,
        *,
        by_value: bool = True,
        await_promise: bool = True,
        user_gesture: bool = False,
        object_group: str | None = None,
    ) -> tuple[bool, Any, str | None, bool]:
        params: dict[str, Any] = {"expression": expression, "returnByValue": by_value, "awaitPromise": await_promise, "userGesture": user_gesture}
        if object_group:
            params["objectGroup"] = object_group
        if ctx.context_id is not None:
            params["contextId"] = ctx.context_id
        try:
            response = await self._send("Runtime", "evaluate", params, ctx.session_id)
        except Exception as exc:  # A lost frame or detached session is a typed failure, not a crash.
            message = str(exc)
            return False, None, message, bool(_CONTEXT_LOST.search(message))
        if not isinstance(response, Mapping):
            return False, None, "Runtime.evaluate returned an invalid payload", False
        details = response.get("exceptionDetails")
        if details:
            exception = details.get("exception") if isinstance(details, Mapping) else None
            return False, None, str((exception or {}).get("description") or details.get("text") or "Frame script threw"), False
        result = response.get("result") if isinstance(response.get("result"), Mapping) else {}
        return True, (result.get("value") if by_value else result), None, False

    async def _world(self, frame_id: str, session_id: str | None, world_name: str) -> int:
        created = await self._send("Page", "createIsolatedWorld", {"frameId": frame_id, "worldName": world_name, "grantUniveralAccess": False}, session_id)
        context_id = created.get("executionContextId") if isinstance(created, Mapping) else None
        if not isinstance(context_id, int):
            raise RuntimeError("Page.createIsolatedWorld returned no context")
        return context_id

    async def _diagnose(self, frame: Mapping[str, Any], ctx: _FrameContext, index: int) -> dict[str, Any]:
        hop = frame["path"][index]
        geometry = frame.get("geometry")
        if isinstance(geometry, str):
            ok, value, _error, _lost = await self._evaluate(ctx, f"({geometry})({json.dumps(hop)}, null)")
            if ok and isinstance(value, Mapping) and value.get("ok") is False:
                extra = {"frame_match_count": value["frame_match_count"]} if isinstance(value.get("frame_match_count"), int) else {}
                return _failure(str(value.get("error_code") or "browser_frame_unavailable"), f"Frame owner {index} is not usable: {value.get('reason') or 'unknown'}",
                                reason=value.get("reason"), hop_index=index, **extra)
        if hop.get("token"):
            return _failure("browser_snapshot_ref_stale", "Frame owner element is stale or was replaced; take a new snapshot", reason="frame_owner_stale", hop_index=index)
        return _failure("browser_frame_unavailable", "Frame owner selector did not match exactly one frame", reason="frame_not_found", hop_index=index)

    async def resolve(self, frame: Mapping[str, Any]) -> list[_FrameContext] | dict[str, Any]:
        """contexts[0] is the top document's main world; contexts[i + 1] is hop i's frame world."""
        validated = _validated_frame(frame)
        if validated is None:
            return _failure("browser_frame_invalid", "frame request is invalid")
        object_group = f"bc-frame-{secrets.token_hex(8)}"
        touched: set[str | None] = {self._page_session_id}
        contexts = [_FrameContext(session_id=self._page_session_id)]
        try:
            for index, hop in enumerate(validated["path"]):
                ctx = contexts[index]
                ok, owner, _error, lost = await self._evaluate(
                    ctx, f"({validated['lookup']})({json.dumps(hop)})", by_value=False, await_promise=False, object_group=object_group,
                )
                if not ok or not isinstance(owner, Mapping) or owner.get("subtype") != "node" or not owner.get("objectId"):
                    if lost:
                        return _failure("browser_frame_unavailable", "Frame document changed during the frame walk", reason="frame_context_lost", hop_index=index)
                    return await self._diagnose(validated, ctx, index)
                described = await self._send("DOM", "describeNode", {"objectId": owner["objectId"]}, ctx.session_id)
                node = described.get("node") if isinstance(described, Mapping) else None
                frame_id = node.get("frameId") if isinstance(node, Mapping) else None
                if not isinstance(frame_id, str) or not frame_id:
                    return _failure("browser_frame_unavailable", "Frame owner has no loaded frame document", reason="frame_not_loaded", hop_index=index)
                session_id = ctx.session_id
                try:
                    context_id = await self._world(frame_id, session_id, validated["world_name"])
                except Exception:
                    # Not in the parent's process: the frame has its own attached target session.
                    try:
                        session_id = await self._frame_session_for(frame_id)
                        if session_id is None:
                            raise RuntimeError("no attached frame session")
                        context_id = await self._world(frame_id, session_id, validated["world_name"])
                    except Exception as exc:
                        return _failure("browser_frame_unavailable", f"Frame document is not reachable: {exc}", reason="frame_context_unavailable", hop_index=index)
                touched.add(session_id)
                contexts.append(_FrameContext(session_id=session_id, context_id=context_id, frame_id=frame_id))
            return contexts
        except Exception as exc:
            return _failure("browser_frame_unavailable", f"Frame walk failed: {exc}", reason="frame_walk_failed")
        finally:
            for session_id in touched:
                try:
                    await self._send("Runtime", "releaseObjectGroup", {"objectGroup": object_group}, session_id)
                except Exception:
                    pass  # Handles die with their document; cleanup must not fail the operation.

    async def measure(self, frame: Mapping[str, Any], contexts: list[_FrameContext], point: Mapping[str, Any] | None) -> list[dict[str, Any]] | dict[str, Any]:
        geometry = frame.get("geometry")
        if not isinstance(geometry, str) or not geometry.lstrip().startswith("function"):
            return _failure("browser_frame_invalid", "frame.geometry is required to measure frames")
        path = frame["path"]
        frames: list[dict[str, Any]] = [{} for _ in path]
        current = point
        for index in range(len(path) - 1, -1, -1):
            parent, child = contexts[index], contexts[index + 1]
            ok, value, error, _lost = await self._evaluate(parent, f"({geometry})({json.dumps(path[index])}, {json.dumps(current)})")
            if not ok or not isinstance(value, Mapping):
                return _failure("browser_frame_unavailable", f"Frame owner {index} could not be measured: {error or 'invalid geometry'}",
                                reason="frame_geometry_unavailable", hop_index=index)
            frames[index] = {**value, "frame_id": child.frame_id, "out_of_process": child.session_id != parent.session_id}
            parent_point = value.get("parent_point")
            current = parent_point if isinstance(parent_point, Mapping) else None
        return frames

    async def execute(self, frame: Mapping[str, Any], script: str, *, hit_test_point: bool = False) -> dict[str, Any]:
        resolved = await self.resolve(frame)
        if isinstance(resolved, dict):
            return resolved
        ok, value, error, lost = await self._evaluate(resolved[-1], script, user_gesture=True)
        if not ok:
            if lost:
                return _failure("browser_frame_unavailable", "Frame document changed while the script ran", reason="frame_context_lost")
            return {"success": False, "error": error, "error_code": "browser_frame_script_failed"}
        point = None
        if hit_test_point and isinstance(value, Mapping):
            x, y = value.get("x"), value.get("y")
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool) and not isinstance(y, bool):
                point = {"x": x, "y": y}
        frames = await self.measure(frame, resolved, point)
        if isinstance(frames, dict):
            # The script ran; its effect may exist even though an owner could not be measured.
            return {**frames, "side_effect_started": None, "script_completed": True, "result": value}
        return {"success": True, "result": value, "frames": frames}

    async def evaluate_in_frame(self, frame: Mapping[str, Any], script: str) -> dict[str, Any]:
        resolved = await self.resolve(frame)
        if isinstance(resolved, dict):
            return resolved
        ok, value, error, _lost = await self._evaluate(resolved[-1], script, user_gesture=True)
        return {"success": True, "result": value} if ok else {"success": False, "error": error, "error_code": "browser_frame_script_failed"}

    async def frame_object(self, frame: Mapping[str, Any], expression: str, object_group: str) -> tuple[_FrameContext, Any] | dict[str, Any]:
        """A remote object (not a value) from the frame world, pinned to that frame's session."""
        resolved = await self.resolve(frame)
        if isinstance(resolved, dict):
            return resolved
        ok, value, error, _lost = await self._evaluate(resolved[-1], expression, by_value=False, await_promise=False, object_group=object_group)
        if not ok:
            return {"success": False, "error": error, "error_code": "browser_frame_script_failed"}
        return resolved[-1], value
