"""Browser ``evaluate`` wrapper, result envelope and honest failure mapping.

Single owner for what every runtime (isolated/user_chrome over CDP, visible over
the Desktop bridge, exact-owner remote) runs for the public ``evaluate`` action:

* ``plan_browser_evaluate`` compiles the caller source (``evaluate_source``) and
  embeds it in a wrapper that isolates wrapper names from user code (the user
  runner is created at script top level and passed in as an argument), never
  rejects (every failure becomes a marker envelope) and serializes the value
  with a weighted budget, reporting every cut as truncation metadata;
* ``execute_browser_evaluate_plan`` runs a plan over a transport, retries the
  untransformed source exactly once when the transport proves the transformed
  script did not compile, and maps the outcome to structured payloads
  (``browser_evaluate_syntax_error`` = nothing ran,
  ``browser_evaluate_script_error`` = user code ran and threw, unknown effect
  otherwise).
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field

from browser_contract.contracts.browser import BrowserActionRequest
from browser_contract.contracts.browser.limits import (
    BROWSER_EVALUATE_DEFAULT_MAX_CHARS,
    BROWSER_EVALUATE_MAX_CHARS_LIMIT,
)
from browser_contract.services.browser.evaluate_wrapper_template import (
    EVALUATE_WRAPPER_PREFIX,
    EVALUATE_WRAPPER_PREFIX_LINE_BREAKS,
    EVALUATE_WRAPPER_SUFFIX,
)
from browser_contract.services.browser.evaluate_source import (
    COMPLETION_STATEMENT,
    COMPLETION_UNKNOWN,
    CompiledEvaluateSource,
    EvaluateRunner,
    compile_browser_evaluate_source,
)

BROWSER_EVALUATE_RESULT_MARKER = "__browser_contract_evaluate_result__"
BROWSER_EVALUATE_SYNTAX_ERROR = "browser_evaluate_syntax_error"
BROWSER_EVALUATE_SCRIPT_ERROR = "browser_evaluate_script_error"
BROWSER_EVALUATE_OUTCOME_UNKNOWN = "browser_evaluate_outcome_unknown"
_ENVELOPE_VERSION = 2
_ELECTRON_SCRIPT_FAILED_TEXT = "Script failed to execute, this normally means an error was thrown"
_STATEMENT_NOTE = (
    "The last statement is not an expression, so no value was captured; "
    "end the script with an expression or use return."
)
_UNKNOWN_NOTE = (
    "The script could not be analysed, so it ran unchanged and only an explicit "
    "return value is captured; use return <value>."
)
_LINE_BREAK_RE = re.compile(r"\r\n|[\n\r\u2028\u2029]")


@dataclass(frozen=True)
class _SourcePositionMap:
    """Maps a 0-based script line/column back to the caller's 1-based source position."""

    line_offset: int
    slice_line: int
    slice_column: int

    def to_source(self, line: object, column: object) -> dict[str, int] | None:
        if isinstance(line, bool) or not isinstance(line, int) or isinstance(column, bool) or not isinstance(column, int):
            return None
        source_line = line - self.line_offset
        if source_line < self.slice_line:
            return None
        source_column = column + (self.slice_column if source_line == self.slice_line else 0)
        return {"line": source_line + 1, "column": source_column + 1}


@dataclass(frozen=True)
class BrowserEvaluatePlan:
    script: str
    completion: str
    budget: int
    fallback_script: str | None = None
    fallback_completion: str | None = None
    scan_detail: str = ""
    script_positions: _SourcePositionMap | None = None
    fallback_positions: _SourcePositionMap | None = None


@dataclass(frozen=True)
class BrowserEvaluateOutcome:
    value: object
    metadata: dict[str, object] = field(default_factory=dict)


class BrowserEvaluateScriptError(RuntimeError):
    """The wrapper reported a failure after user code may have run."""

    def __init__(self, message: str, *, name: str = "Error", stage: str = "run", user_code_started: bool | None = True) -> None:
        super().__init__(message)
        self.name = name
        self.stage = stage
        self.user_code_started = user_code_started


class BrowserRuntimeEvaluateError(RuntimeError):
    """CDP ``Runtime.evaluate`` returned ``exceptionDetails`` for the whole script."""

    def __init__(self, message: str, *, exception_details: Mapping[str, object] | None = None) -> None:
        super().__init__(message)
        self.exception_details: Mapping[str, object] = dict(exception_details or {})


@dataclass(frozen=True)
class BrowserEvaluateTransportReply:
    """One transport attempt; ``payload`` carries structured failure fields."""

    success: bool
    result: object = None
    error: str | None = None
    payload: Mapping[str, object] = field(default_factory=dict)
    exception_details: Mapping[str, object] | None = None


@dataclass(frozen=True)
class BrowserEvaluateExecution:
    success: bool
    payload: dict[str, object]
    error: str | None = None


def resolve_browser_evaluate_budget(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return BROWSER_EVALUATE_DEFAULT_MAX_CHARS
    return max(1, min(int(value), BROWSER_EVALUATE_MAX_CHARS_LIMIT))


def _position_map(source: str, runner: EvaluateRunner) -> _SourcePositionMap | None:
    if runner.source_start is None or runner.prefix_line_breaks is None:
        return None
    before = source[: runner.source_start]
    breaks = list(_LINE_BREAK_RE.finditer(before))
    slice_line = len(breaks)
    slice_column = runner.source_start - (breaks[-1].end() if breaks else 0)
    return _SourcePositionMap(
        line_offset=EVALUATE_WRAPPER_PREFIX_LINE_BREAKS + runner.prefix_line_breaks - slice_line,
        slice_line=slice_line,
        slice_column=slice_column,
    )


def _wrap(runner: EvaluateRunner, *, completion: str, budget: int, invoke_function: bool) -> str:
    prefix = (
        EVALUATE_WRAPPER_PREFIX.replace("__MARKER__", json.dumps(BROWSER_EVALUATE_RESULT_MARKER))
        .replace("__BUDGET__", str(int(budget)))
        .replace("__COMPLETION__", json.dumps(completion))
        .replace("__INVOKE_FUNCTION__", "true" if invoke_function else "false")
    )
    # User text is appended after placeholder substitution, so it is never rewritten.
    return f"{prefix}{runner.text}{EVALUATE_WRAPPER_SUFFIX}"


def plan_browser_evaluate(
    source: str | None,
    *,
    force_function: bool = False,
    max_chars: object = None,
) -> BrowserEvaluatePlan:
    """Compile public evaluate source into the wrapped script(s) every runtime runs."""

    text = str(source or "")
    budget = resolve_browser_evaluate_budget(max_chars)
    compiled: CompiledEvaluateSource = compile_browser_evaluate_source(text, force_function=force_function)
    script = _wrap(compiled.runner, completion=compiled.completion, budget=budget, invoke_function=compiled.invoke_function)
    fallback_script = None
    fallback_positions = None
    if compiled.untransformed_runner is not None:
        fallback_script = _wrap(compiled.untransformed_runner, completion=COMPLETION_UNKNOWN, budget=budget, invoke_function=False)
        fallback_positions = _position_map(text, compiled.untransformed_runner)
    return BrowserEvaluatePlan(
        script=script,
        completion=compiled.completion,
        budget=budget,
        fallback_script=fallback_script,
        fallback_completion=COMPLETION_UNKNOWN if fallback_script is not None else None,
        scan_detail=compiled.detail,
        script_positions=_position_map(text, compiled.runner),
        fallback_positions=fallback_positions,
    )


def plan_browser_evaluate_request(request: BrowserActionRequest) -> BrowserEvaluatePlan:
    """The plan for a public evaluate request (``fn`` wins over ``script``; ``params.max_chars``)."""

    source = request.fn if request.fn is not None else (request.script or "")
    return plan_browser_evaluate(source, force_function=request.fn is not None, max_chars=request.params.get("max_chars"))


def build_browser_evaluate_script(source: str | None, *, force_function: bool = False) -> str:
    """Compatibility entry point: the primary wrapped script for ``source``."""

    return plan_browser_evaluate(source, force_function=force_function).script


def _v1_value(encoded: object) -> object:
    if not isinstance(encoded, Mapping):
        return encoded
    kind = encoded.get("kind")
    if kind == "undefined":
        return None
    if kind == "json":
        return encoded.get("value")
    if kind == "preview":
        preview: dict[str, object] = {
            "type": encoded.get("type") or "object",
            "description": encoded.get("description") or "unserializable value",
            "unserializable": True,
        }
        for key in ("node_name", "depth_limited", "circular"):
            if key in encoded:
                preview[key] = encoded[key]
        return preview
    return encoded


def unwrap_browser_evaluate_outcome(value: object) -> BrowserEvaluateOutcome:
    """Unwrap a marker envelope (v2, or v1 from older owners) into value + metadata."""

    if not isinstance(value, Mapping) or not value.get(BROWSER_EVALUATE_RESULT_MARKER):
        return BrowserEvaluateOutcome(value=value)
    if not value.get("ok"):
        started = value.get("user_code_started")
        raise BrowserEvaluateScriptError(
            str(value.get("error") or "Browser evaluate failed"),
            name=str(value.get("name") or "Error"),
            stage=str(value.get("stage") or "run"),
            user_code_started=started if isinstance(started, bool) else True,
        )
    version = value.get(BROWSER_EVALUATE_RESULT_MARKER)
    if isinstance(version, bool) or version != _ENVELOPE_VERSION:
        return BrowserEvaluateOutcome(value=_v1_value(value.get("result")))
    metadata: dict[str, object] = {}
    if value.get("value_type") == "undefined":
        metadata["result_type"] = "undefined"
        completion = value.get("completion")
        if completion == COMPLETION_STATEMENT:
            metadata["result_note"] = _STATEMENT_NOTE
        elif completion == COMPLETION_UNKNOWN:
            metadata["result_note"] = _UNKNOWN_NOTE
    if value.get("truncated"):
        metadata["result_truncated"] = True
        metadata["result_truncation"] = {
            "budget_chars": value.get("budget"),
            "count": value.get("truncation_count"),
            "items": value.get("truncations") if isinstance(value.get("truncations"), list) else [],
        }
    return BrowserEvaluateOutcome(value=value.get("value"), metadata=metadata)


def unwrap_browser_evaluate_result(value: object) -> object:
    """Compatibility entry point: the unwrapped value only (raises on failure)."""

    return unwrap_browser_evaluate_outcome(value).value


def is_cdp_evaluate_compile_failure(exception_details: object) -> bool:
    """A whole-script compile error: ``text == 'Uncaught'`` with a SyntaxError object.

    A rejected promise reports ``Uncaught (in promise) ...``; the wrapper never
    rejects, so only a script that did not compile reaches this shape.
    """

    if not isinstance(exception_details, Mapping):
        return False
    exception = exception_details.get("exception")
    class_name = exception.get("className") if isinstance(exception, Mapping) else None
    return str(exception_details.get("text") or "").strip() == "Uncaught" and class_name == "SyntaxError"


def is_electron_evaluate_compile_failure(message: object) -> bool:
    """Electron's fixed ``executeJavaScript`` text; the wrapper cannot throw synchronously."""

    return _ELECTRON_SCRIPT_FAILED_TEXT in str(message or "")


def is_remote_evaluate_compile_failure(message: object) -> bool:
    """The exact owner reports Runtime.evaluate exceptions as their description text."""

    text = str(message or "").strip()
    return text.startswith("SyntaxError") or text.startswith("Uncaught SyntaxError")


def is_browser_evaluate_compile_failure(message: object) -> bool:
    return is_remote_evaluate_compile_failure(message) or is_electron_evaluate_compile_failure(message)


def browser_evaluate_success_payload(outcome: BrowserEvaluateOutcome) -> dict[str, object]:
    return {"result": outcome.value, **outcome.metadata}


def _syntax_error_execution(
    plan: BrowserEvaluatePlan,
    reply: BrowserEvaluateTransportReply,
    *,
    used_fallback: bool,
    position_label: str | None,
) -> BrowserEvaluateExecution:
    detail = str(reply.error or "").strip()
    payload: dict[str, object] = {
        "error_code": BROWSER_EVALUATE_SYNTAX_ERROR,
        "side_effect_started": False,
        "side_effect_possible": False,
        "effect_status": "not_applied",
        "recovery": {"safe_retry": True, "hint": "Fix the JavaScript syntax and retry; nothing ran."},
    }
    positions = plan.fallback_positions if used_fallback else plan.script_positions
    details = reply.exception_details or {}
    position = positions.to_source(details.get("lineNumber"), details.get("columnNumber")) if positions else None
    if position is not None:
        payload["position"] = position
    if position_label:
        message = f"JavaScript syntax error in evaluate script ({position_label})"
    else:
        message = f"JavaScript syntax error in evaluate script: {detail or 'SyntaxError'}"
    return BrowserEvaluateExecution(success=False, payload=payload, error=message)


def _script_error_execution(error: BrowserEvaluateScriptError) -> BrowserEvaluateExecution:
    started = error.user_code_started
    message = str(error)
    if error.stage == "serialize":
        message = f"Result serialization failed after the script ran: {message}"
    payload: dict[str, object] = {
        "error_code": BROWSER_EVALUATE_SCRIPT_ERROR,
        "error_name": error.name,
        "error_stage": error.stage,
        "side_effect_started": started,
        "side_effect_possible": started is not False,
        "effect_status": "unknown" if started is not False else "not_applied",
        "recovery": {
            "safe_retry": started is False,
            "reason": "evaluate_script_threw" if error.stage == "run" else f"evaluate_{error.stage}_failed",
        },
    }
    return BrowserEvaluateExecution(success=False, payload=payload, error=message)


def browser_evaluate_unknown_effect_payload(payload: Mapping[str, object] | None) -> dict[str, object]:
    enriched = dict(payload or {})
    enriched.setdefault("error_code", BROWSER_EVALUATE_OUTCOME_UNKNOWN)
    enriched.setdefault("side_effect_possible", True)
    enriched.setdefault("effect_status", "unknown")
    recovery = enriched.get("recovery")
    recovery_payload = dict(recovery) if isinstance(recovery, Mapping) else {}
    recovery_payload["safe_retry"] = False
    recovery_payload.setdefault("reason", "evaluate_effect_status_unknown")
    enriched["recovery"] = recovery_payload
    return enriched


async def execute_browser_evaluate_plan(
    plan: BrowserEvaluatePlan,
    execute: Callable[[str], Awaitable[BrowserEvaluateTransportReply]],
    *,
    is_compile_failure: Callable[[BrowserEvaluateTransportReply], bool],
    position_label: str | None = None,
) -> BrowserEvaluateExecution:
    """Run ``plan`` over one transport with the single untransformed retry."""

    reply = await execute(plan.script)
    used_fallback = False
    if not reply.success and plan.fallback_script is not None and is_compile_failure(reply):
        # The transformed script never started; the untransformed source is V8's call.
        reply = await execute(plan.fallback_script)
        used_fallback = True
    if not reply.success:
        if is_compile_failure(reply):
            return _syntax_error_execution(plan, reply, used_fallback=used_fallback, position_label=position_label)
        if reply.payload.get("side_effect_started") is False:
            # The transport refused before the script ran, so its effect is known: none.
            return BrowserEvaluateExecution(success=False, payload=dict(reply.payload), error=reply.error)
        return BrowserEvaluateExecution(
            success=False,
            payload=browser_evaluate_unknown_effect_payload(reply.payload),
            error=reply.error or "Browser evaluate failed",
        )
    try:
        outcome = unwrap_browser_evaluate_outcome(reply.result)
    except BrowserEvaluateScriptError as exc:
        return _script_error_execution(exc)
    # Transport-owned success fields (for example exact-owner diagnostics) stay beside the value.
    payload = {key: value for key, value in reply.payload.items() if key not in {"result", "success", "error"}}
    payload.update(browser_evaluate_success_payload(outcome))
    return BrowserEvaluateExecution(success=True, payload=payload)


def cdp_evaluate_reply_is_compile_failure(reply: BrowserEvaluateTransportReply) -> bool:
    return is_cdp_evaluate_compile_failure(reply.exception_details)


def electron_evaluate_reply_is_compile_failure(reply: BrowserEvaluateTransportReply) -> bool:
    return is_electron_evaluate_compile_failure(reply.error)


def remote_evaluate_reply_is_compile_failure(reply: BrowserEvaluateTransportReply) -> bool:
    return is_remote_evaluate_compile_failure(reply.error)


async def cdp_evaluate_reply(execute_expression: Callable[[str], Awaitable[object]], script: str) -> BrowserEvaluateTransportReply:
    """Adapt a CDP ``Runtime.evaluate`` call that raises on ``exceptionDetails``."""

    try:
        value = await execute_expression(script)
    except BrowserRuntimeEvaluateError as exc:
        return BrowserEvaluateTransportReply(success=False, error=str(exc), exception_details=exc.exception_details)
    except RuntimeError as exc:
        return BrowserEvaluateTransportReply(success=False, error=str(exc))
    return BrowserEvaluateTransportReply(success=True, result=value)


def bridge_evaluate_reply(result: Mapping[str, object]) -> BrowserEvaluateTransportReply:
    """Adapt a Desktop bridge ``execute`` result dict."""

    error = result.get("error")
    return BrowserEvaluateTransportReply(
        success=bool(result.get("success")),
        result=result.get("result"),
        error=str(error) if error is not None else None,
        payload={key: value for key, value in result.items() if key not in {"success", "error", "result"}},
    )


def browser_evaluate_script_signature() -> str:
    """Deterministic text of the wrapper template (runtime fingerprint input)."""

    return EVALUATE_WRAPPER_PREFIX + EVALUATE_WRAPPER_SUFFIX


__all__ = [
    "BROWSER_EVALUATE_OUTCOME_UNKNOWN",
    "BROWSER_EVALUATE_RESULT_MARKER",
    "BROWSER_EVALUATE_SCRIPT_ERROR",
    "BROWSER_EVALUATE_SYNTAX_ERROR",
    "BrowserEvaluateExecution",
    "BrowserEvaluateOutcome",
    "BrowserEvaluatePlan",
    "BrowserEvaluateScriptError",
    "BrowserEvaluateTransportReply",
    "BrowserRuntimeEvaluateError",
    "bridge_evaluate_reply",
    "browser_evaluate_script_signature",
    "browser_evaluate_success_payload",
    "browser_evaluate_unknown_effect_payload",
    "build_browser_evaluate_script",
    "cdp_evaluate_reply",
    "cdp_evaluate_reply_is_compile_failure",
    "electron_evaluate_reply_is_compile_failure",
    "execute_browser_evaluate_plan",
    "is_browser_evaluate_compile_failure",
    "is_cdp_evaluate_compile_failure",
    "is_electron_evaluate_compile_failure",
    "is_remote_evaluate_compile_failure",
    "plan_browser_evaluate",
    "plan_browser_evaluate_request",
    "remote_evaluate_reply_is_compile_failure",
    "resolve_browser_evaluate_budget",
    "unwrap_browser_evaluate_outcome",
    "unwrap_browser_evaluate_result",
]
