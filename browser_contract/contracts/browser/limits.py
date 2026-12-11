from __future__ import annotations

from .errors import BrowserLimitValidationError

from collections.abc import Mapping
from typing import Any

BROWSER_DEFAULT_DISCOVER_LIMIT = 20
BROWSER_DEFAULT_GRID_LIMIT = 8
BROWSER_DEFAULT_EXTRACT_LIMIT = 8
# ``limit`` counts items. The reading kinds return one document, so their size is
# owned by ``max_chars``; accepting a limit there would look like it shortens text.
BROWSER_EXTRACT_LIMIT_KINDS = frozenset(
    {"cards", "visible_media", "latest_text_result", "latest_result", "latest_generated_assets"}
)
BROWSER_MAX_RESULT_LIMIT = 200

BROWSER_DEFAULT_TEXT_MAX_CHARS = 12_000
BROWSER_MAX_TEXT_CHARS = 2_000_000
# evaluate result budget in weighted units (ASCII char = 1, JSON-escaped ASCII = 2,
# non-ASCII UTF-16 unit = 3), i.e. roughly a token-proportional size.  The default
# fits the model-visible compact card window (40k chars) and MCP output limits.
BROWSER_EVALUATE_DEFAULT_MAX_CHARS = 30_000
BROWSER_EVALUATE_MAX_CHARS_LIMIT = 100_000

BROWSER_DEFAULT_DOWNLOAD_TIMEOUT_MS = 30_000
BROWSER_MAX_DOWNLOAD_TIMEOUT_MS = 300_000
# Exact-owner browser operations wrap inner runtime deadlines and still need
# enough time to serialize/materialize the terminal response. Ordinary short
# operations keep the historical 30s floor; longer action, download, and overview
# deadlines add a response margin so the owner's structured timeout can arrive.
BROWSER_REMOTE_OPERATION_DEFAULT_TIMEOUT_SECONDS = 30.0
BROWSER_DOWNLOAD_TRANSPORT_RESPONSE_MARGIN_MS = 7_000
BROWSER_ACTION_TRANSPORT_RESPONSE_MARGIN_MS = BROWSER_DOWNLOAD_TRANSPORT_RESPONSE_MARGIN_MS
BROWSER_OVERVIEW_TRANSPORT_RESPONSE_MARGIN_MS = BROWSER_DOWNLOAD_TRANSPORT_RESPONSE_MARGIN_MS

# --- Whole-command (exact-owner /browser-command) transport budget -------------
# One public browser command is the atomic causal range: an `open` may discover,
# create, wait for connection, navigate, observe state and attach evidence. The
# whole-command hop must therefore outlast the inner budget plus response
# serialization, or a raw httpx timeout would win over the owner's structured
# terminal result and the caller would lose the evidence it needs to recover.
BROWSER_COMMAND_TRANSPORT_TIMEOUT_CONTRACT_VERSION = 1
BROWSER_COMMAND_TRANSPORT_RESPONSE_MARGIN_MS = 7_000
BROWSER_COMMAND_TRANSPORT_MIN_SECONDS = 30.0
# browser.json declares tool_timeout_seconds=360. The transport must stay strictly
# under that upper context so the tool executor's own deadline, not the socket, is
# the last word.
BROWSER_COMMAND_TOOL_TIMEOUT_SECONDS = 360.0
BROWSER_COMMAND_TRANSPORT_MAX_SECONDS = 345.0
# Composite `open`/`start` work outside any single adapter deadline: viewport
# creation single-flight, connection wait, first navigation, state observation and
# screenshot evidence.
BROWSER_COMMAND_OPEN_BUDGET_MS = 90_000
# Whole-command overhead around the inner adapter deadline: scope/policy
# resolution, target resolution, after-projections and evidence attachment.
BROWSER_COMMAND_OVERHEAD_MS = 20_000
# How long a command may wait on the exact owner's FIFO lane before it is refused
# with a structured queued failure. It is part of the transport budget rather than
# an independent knob, so the owner always answers before the caller's socket
# deadline. Deliberately not environment-tunable: caller and owner must agree.
BROWSER_COMMAND_QUEUE_WAIT_BUDGET_MS = 60_000


def resolve_browser_int(
    value: Any,
    *,
    field: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    """Resolve an explicit browser numeric contract without implicit coercion."""

    if value is None:
        return default
    if type(value) is not int:
        raise BrowserLimitValidationError(
            field=field,
            received=value,
            minimum=minimum,
            maximum=maximum,
        )
    if value < minimum or value > maximum:
        raise BrowserLimitValidationError(
            field=field,
            received=value,
            minimum=minimum,
            maximum=maximum,
        )
    return value


def resolve_browser_int_from_sources(
    sources: Mapping[str, Any],
    *,
    field: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    explicit_values = [(name, value) for name, value in sources.items() if value is not None]
    if not explicit_values:
        return default

    resolved_by_name: list[tuple[str, int]] = []
    for name, value in explicit_values:
        resolved_by_name.append(
            (
                name,
                resolve_browser_int(
                    value,
                    field=name,
                    default=default,
                    minimum=minimum,
                    maximum=maximum,
                ),
            )
        )
    unique_values = {resolved for _name, resolved in resolved_by_name}
    if len(unique_values) > 1:
        raise BrowserLimitValidationError(
            field=field,
            received={name: value for name, value in explicit_values},
            minimum=minimum,
            maximum=maximum,
            expected=f"one non-conflicting integer in range {minimum}..{maximum}",
        )
    return resolved_by_name[0][1]


def resolve_browser_result_limit(
    value: Any,
    *,
    default: int,
    field: str = "limit",
) -> int:
    return resolve_browser_int(
        value,
        field=field,
        default=default,
        minimum=1,
        maximum=BROWSER_MAX_RESULT_LIMIT,
    )


def resolve_browser_result_limit_from_sources(
    primary_value: Any,
    params: Mapping[str, Any] | None,
    *,
    default: int,
    field: str = "limit",
) -> int:
    sources: dict[str, Any] = {field: primary_value}
    if isinstance(params, Mapping):
        sources[f"params.{field}"] = params.get(field)
    return resolve_browser_int_from_sources(
        sources,
        field=field,
        default=default,
        minimum=1,
        maximum=BROWSER_MAX_RESULT_LIMIT,
    )


def resolve_browser_text_max_chars(
    value: Any,
    *,
    default: int = BROWSER_DEFAULT_TEXT_MAX_CHARS,
    field: str = "max_chars",
) -> int:
    return resolve_browser_int(
        value,
        field=field,
        default=default,
        minimum=1,
        maximum=BROWSER_MAX_TEXT_CHARS,
    )


def resolve_browser_text_max_chars_from_params(
    params: Mapping[str, Any] | None,
    *,
    default: int = BROWSER_DEFAULT_TEXT_MAX_CHARS,
) -> int:
    mapping = params if isinstance(params, Mapping) else {}
    return resolve_browser_int_from_sources(
        {
            "max_chars": mapping.get("max_chars"),
            "max_text_chars": mapping.get("max_text_chars"),
        },
        field="max_chars",
        default=default,
        minimum=1,
        maximum=BROWSER_MAX_TEXT_CHARS,
    )


def resolve_browser_text_max_chars_from_sources(
    primary_value: Any,
    params: Mapping[str, Any] | None,
    *,
    default: int = BROWSER_DEFAULT_TEXT_MAX_CHARS,
) -> int:
    mapping = params if isinstance(params, Mapping) else {}
    return resolve_browser_int_from_sources(
        {
            "max_chars": primary_value,
            "params.max_chars": mapping.get("max_chars"),
            "params.max_text_chars": mapping.get("max_text_chars"),
        },
        field="max_chars",
        default=default,
        minimum=1,
        maximum=BROWSER_MAX_TEXT_CHARS,
    )


def resolve_browser_download_timeout_ms(params: Mapping[str, Any] | None) -> int:
    mapping = params if isinstance(params, Mapping) else {}
    return resolve_browser_int_from_sources(
        {
            "download_timeout_ms": mapping.get("download_timeout_ms"),
            "timeout_ms": mapping.get("timeout_ms"),
            "timeoutMs": mapping.get("timeoutMs"),
        },
        field="download_timeout_ms",
        default=BROWSER_DEFAULT_DOWNLOAD_TIMEOUT_MS,
        minimum=1,
        maximum=BROWSER_MAX_DOWNLOAD_TIMEOUT_MS,
    )


def resolve_browser_overview_params(params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validate canonical page-overview layout options before runtime dispatch.

    Public manager calls and direct Authority callers share this exact validator.
    Internal stabilization knobs remain adapter-owned and are preserved unchanged;
    public layout fields and the selected visual output are normalized here.
    """

    mapping = dict(params) if isinstance(params, Mapping) else {}
    if "view" in mapping and mapping["view"] not in ("full_page", "contact_sheet"):
        raise ValueError("view must be full_page or contact_sheet")
    aliases = {
        "columns": ("columns",),
        "tile_height": ("tile_height", "tileHeight"),
        "max_tiles": ("max_tiles", "maxTiles"),
        "max_height": ("max_height", "maxHeight"),
    }
    bounds = {
        "columns": (1, 4),
        "tile_height": (256, 4_000),
        "max_tiles": (1, 50),
        "max_height": (256, 100_000),
    }
    for canonical, names in aliases.items():
        sources = {name: mapping.get(name) for name in names}
        if not any(value is not None for value in sources.values()):
            continue
        minimum, maximum = bounds[canonical]
        resolved = resolve_browser_int_from_sources(
            sources,
            field=canonical,
            default=minimum,
            minimum=minimum,
            maximum=maximum,
        )
        for name in names:
            mapping.pop(name, None)
        mapping[canonical] = resolved
    return mapping


def _resolve_browser_overview_transport_timeout_ms(
    mapping: Mapping[str, Any],
    request: Mapping[str, Any],
) -> int:
    from .timeouts import BROWSER_OVERVIEW_TIMEOUT_MS

    timeout_value = request.get("timeout_ms", request.get("timeoutMs"))
    if timeout_value is None:
        timeout_value = mapping.get("timeout_ms", mapping.get("timeoutMs"))
    if timeout_value is None:
        return BROWSER_OVERVIEW_TIMEOUT_MS
    return resolve_browser_int(
        timeout_value,
        field="timeout_ms",
        default=BROWSER_OVERVIEW_TIMEOUT_MS,
        minimum=0,
        maximum=timeout_value if type(timeout_value) is int and timeout_value >= 0 else BROWSER_OVERVIEW_TIMEOUT_MS,
    )


def resolve_browser_operation_transport_timeout_seconds(
    operation: Any,
    payload: Mapping[str, Any] | None,
) -> float:
    """Resolve exact-owner HTTP timeout without truncating long browser work."""

    normalized_operation = str(operation or "").strip().lower()
    mapping = payload if isinstance(payload, Mapping) else {}
    request = mapping.get("request") if isinstance(mapping.get("request"), Mapping) else {}
    kind = str(mapping.get("kind") or request.get("kind") or "").strip().lower()
    if normalized_operation == "overview" or kind == "overview":
        overview_timeout_ms = _resolve_browser_overview_transport_timeout_ms(mapping, request)
        return (overview_timeout_ms + BROWSER_OVERVIEW_TRANSPORT_RESPONSE_MARGIN_MS) / 1000.0
    if normalized_operation == "action":
        from .timeouts import resolve_browser_action_timeout_ms

        action_timeout_ms = resolve_browser_action_timeout_ms(
            kind, request.get("timeout_ms"), wait_ms=_command_wait_ms(request, request)
        )
        if action_timeout_ms > 0:
            return max(
                BROWSER_REMOTE_OPERATION_DEFAULT_TIMEOUT_SECONDS,
                (action_timeout_ms + BROWSER_ACTION_TRANSPORT_RESPONSE_MARGIN_MS) / 1000.0,
            )
        return BROWSER_REMOTE_OPERATION_DEFAULT_TIMEOUT_SECONDS
    if normalized_operation != "asset_capture" or kind != "click_and_collect_download":
        return BROWSER_REMOTE_OPERATION_DEFAULT_TIMEOUT_SECONDS
    params = mapping.get("params") if isinstance(mapping.get("params"), Mapping) else {}
    download_timeout_ms = resolve_browser_download_timeout_ms(params)
    return (download_timeout_ms + BROWSER_DOWNLOAD_TRANSPORT_RESPONSE_MARGIN_MS) / 1000.0


_BROWSER_COMMAND_DIRECT_ACT_ACTIONS = frozenset(
    {
        "check",
        "click",
        "double_click",
        "evaluate",
        "fill",
        "hover",
        "key",
        "keydown",
        "keyup",
        "mousedown",
        "mousemove",
        "mouseup",
        "mousewheel",
        "press",
        "scroll",
        "scrollintoview",
        "type",
        "uncheck",
        "wait",
    }
)


def _command_int_or_none(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _command_wait_ms(*sources: Mapping[str, object] | None) -> int | None:
    """The wait action's declared sleep, wherever the caller put it.

    The whole-command transport budget must contain the sleep the caller asked for;
    resolving it from ``timeout_ms`` alone left ``wait time_ms=25000`` on the 5 s
    generic action budget, so the transport expired before the sleep could end.
    """
    for source in sources:
        if not isinstance(source, Mapping):
            continue
        for key in ("time_ms", "timeMs"):
            value = _command_int_or_none(source.get(key))
            if value is not None:
                return value
    return None


def _resolve_browser_command_inner_budget_ms(command: Mapping[str, object] | None) -> int:
    """Resolve the inner deadline one whole public browser command can consume."""

    mapping = command if isinstance(command, Mapping) else {}
    request = mapping.get("request") if isinstance(mapping.get("request"), Mapping) else {}
    params = mapping.get("params") if isinstance(mapping.get("params"), Mapping) else {}
    normalized_action = str(mapping.get("action") or "").strip().lower()
    kind = str(mapping.get("kind") or request.get("kind") or "").strip().lower()
    if normalized_action in _BROWSER_COMMAND_DIRECT_ACT_ACTIONS:
        # The public flat facade maps these onto act(kind=<action>).
        kind = kind or normalized_action
        normalized_action = "act"

    explicit_timeout_ms = (
        _command_int_or_none(mapping.get("timeout_ms"))
        or _command_int_or_none(request.get("timeout_ms"))
        or _command_int_or_none(params.get("timeout_ms"))
    )

    if normalized_action in {"open", "start"}:
        return max(BROWSER_COMMAND_OPEN_BUDGET_MS, explicit_timeout_ms or 0)
    if normalized_action == "download" or kind == "click_and_collect_download":
        download_params = dict(params)
        if explicit_timeout_ms is not None:
            download_params.setdefault("timeout_ms", explicit_timeout_ms)
        return resolve_browser_download_timeout_ms(download_params)
    if normalized_action == "overview" or kind == "overview":
        return _resolve_browser_overview_transport_timeout_ms(mapping, request)

    from .timeouts import resolve_browser_action_timeout_ms

    action_timeout_ms = resolve_browser_action_timeout_ms(
        kind or normalized_action, explicit_timeout_ms, wait_ms=_command_wait_ms(mapping, request, params)
    )
    return max(0, int(action_timeout_ms))


def resolve_browser_command_service_reserve_seconds(
    command: Mapping[str, object] | None,
) -> float:
    """Budget one admitted command needs after it leaves the owner's queue.

    Inner adapter deadline + whole-command overhead + response serialization margin.
    Deliberately unclamped: clamping would only shrink the *estimate* while the
    command still carries its real inner deadline, so the owner could start work the
    transport cannot outlast. Commands whose reserve does not fit are rejected up
    front by :func:`resolve_browser_command_budget_violation` instead.
    """

    return (
        _resolve_browser_command_inner_budget_ms(command)
        + BROWSER_COMMAND_OVERHEAD_MS
        + BROWSER_COMMAND_TRANSPORT_RESPONSE_MARGIN_MS
    ) / 1000.0


def resolve_browser_command_budget_violation(
    command: Mapping[str, object] | None,
) -> dict[str, object] | None:
    """Reject a command whose own deadline cannot fit the whole-command budget.

    A caller-supplied inner deadline larger than the transport cap can never produce
    a structured terminal result: the socket would expire first and the caller would
    lose the evidence it needs to recover. Detecting that before any side effect
    keeps the failure a normal, actionable public validation result instead of a raw
    transport error, and never silently rewrites the caller's timeout.

    Returns ``None`` when the command fits, otherwise a JSON-safe detail payload.
    """

    service_reserve_seconds = resolve_browser_command_service_reserve_seconds(command)
    if service_reserve_seconds < BROWSER_COMMAND_TRANSPORT_MAX_SECONDS:
        return None
    inner_budget_ms = _resolve_browser_command_inner_budget_ms(command)
    allowed_inner_ms = int(
        BROWSER_COMMAND_TRANSPORT_MAX_SECONDS * 1000
        - BROWSER_COMMAND_OVERHEAD_MS
        - BROWSER_COMMAND_TRANSPORT_RESPONSE_MARGIN_MS
    )
    return {
        "field": "timeout_ms",
        "reason": "command_budget_exceeded",
        "requested_inner_timeout_ms": inner_budget_ms,
        "allowed_inner_timeout_ms": max(0, allowed_inner_ms),
        "requested_command_seconds": round(service_reserve_seconds, 3),
        "allowed_command_seconds": BROWSER_COMMAND_TRANSPORT_MAX_SECONDS,
        "command_overhead_ms": BROWSER_COMMAND_OVERHEAD_MS,
        "response_margin_ms": BROWSER_COMMAND_TRANSPORT_RESPONSE_MARGIN_MS,
    }


def resolve_browser_command_transport_timeout_seconds(
    command: Mapping[str, object] | None,
) -> float:
    """Resolve the one bounded transport deadline for an exact-owner browser command.

    The result covers a bounded queue wait plus the admitted command's service
    reserve (inner budget + overhead + response margin), is floored so short
    commands still tolerate ordinary owner latency, and is capped strictly below the
    declared browser tool timeout so a raw socket deadline can never pre-empt the
    owner's structured terminal result.
    """

    seconds = (
        BROWSER_COMMAND_QUEUE_WAIT_BUDGET_MS / 1000.0
        + resolve_browser_command_service_reserve_seconds(command)
    )
    return min(
        max(seconds, BROWSER_COMMAND_TRANSPORT_MIN_SECONDS),
        BROWSER_COMMAND_TRANSPORT_MAX_SECONDS,
    )


def resolve_browser_command_queue_deadline_seconds(
    command: Mapping[str, object] | None,
) -> float:
    """Resolve how long a command may wait on the owner lane before failing closed.

    Derived from the same transport budget the caller uses, minus the admitted
    command's service reserve. The queue deadline therefore always expires strictly
    before the caller's socket deadline, so a queued command produces a structured
    public browser failure instead of a raw transport timeout. When the inner budget
    alone already exceeds the transport cap the deadline collapses to zero: refusing
    immediately with a structured result is still better than a raw socket timeout.
    """

    transport_seconds = resolve_browser_command_transport_timeout_seconds(command)
    return max(0.0, transport_seconds - resolve_browser_command_service_reserve_seconds(command))
