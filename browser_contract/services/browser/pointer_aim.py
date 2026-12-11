"""A click presses only where its target still is (2026-09-22).

Moving the pointer to the click point can change the layout by itself: leaving a hover menu
collapses it and the button below slides away, so a press at the point resolved a moment
earlier lands on another element while the click reports success (seen live in both the
isolated and the visible runtime). Like Playwright's hit-target check, each runtime adapter
brings the pointer to the point, confirms the element there is the target
(``snapshot.dom.build_browser_point_hit_script``), aims once more at a re-resolved target,
and otherwise fails before any press. The adapters supply the runtime primitives; the aim
policy and its failure shape live here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

POINTER_TARGET_MOVED = "pointer_target_moved"

TargetT = TypeVar("TargetT")


def pointer_target_moved_failure(hit: Any) -> dict[str, Any]:
    return {
        "error": "The click target moved away from the pointer before the press (the layout changed as the pointer arrived); nothing was pressed",
        "error_code": "browser_target_not_actionable",
        "reason": POINTER_TARGET_MOVED,
        "side_effect_started": False,
        "hit": hit.get("hit") if isinstance(hit, dict) else None,
    }


async def aim_pointer_at_target(
    target: TargetT,
    *,
    aim_of: Callable[[TargetT], tuple[str, int, int] | None],
    move: Callable[[int, int], Awaitable[bool]],
    hit: Callable[[str, int, int], Awaitable[Any]],
    resolve: Callable[[], Awaitable[TargetT]],
) -> tuple[TargetT, dict[str, Any] | None, dict[str, Any] | None]:
    """Return (target to press, note, failure).

    ``aim_of`` gives the target's element token and click point, or None when the check
    does not apply (no token, frame targets keep their resolve-time hit test). ``move``
    returns False when the runtime could not deliver the move; the press then proceeds as
    before, since the check has nothing to observe.
    """
    observed: Any = None
    for attempt in range(2):
        aim = aim_of(target)
        if aim is None:
            return target, None, None
        token, x, y = aim
        if not await move(x, y):
            return target, None, None
        observed = await hit(token, x, y)
        if isinstance(observed, dict) and observed.get("ok") is True:
            return target, ({"retargeted": True} if attempt else None), None
        if attempt == 0:
            target = await resolve()
    return target, None, pointer_target_moved_failure(observed)
