from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .enums import BrowserActionKind
from .keys import BROWSER_MODIFIER_ALIASES, parse_browser_key
from .snapshot import BrowserSnapshotRef


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_optional_text_sequence(value: Any, *, field_name: str) -> tuple[str, ...]:
    if value is None or value == "":
        return ()
    if isinstance(value, str):
        text = value.strip()
        return (text,) if text else ()
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"BrowserActionRequest {field_name} must be a string or list of strings")
    normalized: list[str] = []
    for index, item in enumerate(value):
        if item is None or item == "":
            continue
        if not isinstance(item, str):
            raise ValueError(
                f"BrowserActionRequest {field_name}[{index}] must be a file path string"
            )
        text = item.strip()
        if text:
            normalized.append(text)
    return tuple(normalized)


_BROWSER_MODIFIER_ALIASES = BROWSER_MODIFIER_ALIASES


def _normalize_browser_modifiers(value: Any) -> tuple[str, ...]:
    if value is None or value == "":
        return ()
    raw_modifiers = (value,) if isinstance(value, str) else value
    if not isinstance(raw_modifiers, (list, tuple)):
        raise ValueError("BrowserActionRequest modifiers must be a string or list of strings")
    normalized: list[str] = []
    for index, item in enumerate(raw_modifiers):
        if item is None or item == "":
            continue
        if not isinstance(item, str):
            raise ValueError(f"BrowserActionRequest modifiers[{index}] must be a string")
        raw_text = item.strip()
        canonical = _BROWSER_MODIFIER_ALIASES.get(raw_text.lower())
        if canonical is None:
            raise ValueError(
                "BrowserActionRequest modifiers must use Alt, Control, Meta, or Shift "
                f"(received {raw_text!r})"
            )
        if canonical not in normalized:
            normalized.append(canonical)
    return tuple(normalized)


def _merge_preserving_order(*sequences: tuple[str, ...]) -> tuple[str, ...]:
    merged: list[str] = []
    seen: set[str] = set()
    for sequence in sequences:
        for item in sequence:
            if item in seen:
                continue
            seen.add(item)
            merged.append(item)
    return tuple(merged)


def _normalize_optional_nonnegative_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return max(0, int(value))


def _normalize_optional_positive_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return max(1, int(value))


_SCREENSHOT_EVIDENCE_VALUES = {"auto", "off", "after"}
_WAIT_MODE_VALUES = {"auto", "none"}
_AFTER_PROJECTION_KEYS = {"snapshot", "extract", "state"}


def _normalize_after_projection_options(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    after: dict[str, Any] = {}
    for key in _AFTER_PROJECTION_KEYS:
        raw_projection = value.get(key)
        if raw_projection is None or raw_projection is False:
            continue
        if raw_projection is True:
            after[key] = True
        elif isinstance(raw_projection, dict):
            after[key] = dict(raw_projection)
        else:
            raise ValueError(
                f"BrowserActionRequest options.after.{key} must be true or an object"
            )
    return after


def _normalize_browser_action_options(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    options: dict[str, Any] = {}
    raw_evidence = value.get("evidence")
    if isinstance(raw_evidence, dict):
        evidence: dict[str, Any] = {}
        screenshot = _normalize_optional_text(raw_evidence.get("screenshot"))
        if screenshot is not None:
            screenshot = screenshot.lower()
            if screenshot not in _SCREENSHOT_EVIDENCE_VALUES:
                raise ValueError(
                    "BrowserActionRequest options.evidence.screenshot must be one of auto, off, or after"
                )
            evidence["screenshot"] = screenshot
        if evidence:
            options["evidence"] = evidence
    raw_wait = value.get("wait")
    if isinstance(raw_wait, dict):
        wait: dict[str, Any] = {}
        mode = _normalize_optional_text(raw_wait.get("mode"))
        if mode is not None:
            mode = mode.lower()
            if mode not in _WAIT_MODE_VALUES:
                raise ValueError(
                    "BrowserActionRequest options.wait.mode must be one of auto or none"
                )
            wait["mode"] = mode
        if raw_wait.get("timeout_ms") is not None:
            wait["timeout_ms"] = _normalize_optional_positive_int(raw_wait.get("timeout_ms"))
        if wait:
            options["wait"] = wait
    after = _normalize_after_projection_options(value.get("after"))
    if after:
        options["after"] = after
    return options


def _action_options_request_screenshot(options: dict[str, Any], *, legacy_include: bool) -> bool:
    del options
    # `include_screenshot` is the legacy service-level bridge. Canonical public
    # evidence is owned by browser tool `options.evidence.screenshot` and is
    # attached at the dispatcher layer so every supported browser action gets the
    # same top-level evidence/error shape without duplicating nested screenshots.
    return bool(legacy_include)


@dataclass(frozen=True, slots=True)
class BrowserActionTarget:
    """Semantic browser target descriptor preferred over unstable snapshot refs."""

    ref: str | None = None
    selector: str | None = None
    role: str | None = None
    name: str | None = None
    text: str | None = None
    near_text: str | None = None
    nth: int | None = None
    exact: bool | None = None
    element_token: str | None = None
    # One CSS selector per nesting level, each matching exactly one frame owner.
    frame_selector: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.frame_selector is not None:
            chain = (self.frame_selector,) if isinstance(self.frame_selector, str) else tuple(self.frame_selector)
            if not chain or not all(isinstance(item, str) and item.strip() for item in chain):
                raise ValueError("Browser target frame_selector must be a CSS selector or a chain of nonempty selectors")
            object.__setattr__(self, "frame_selector", tuple(item.strip() for item in chain))
        normalized_ref = _normalize_optional_text(self.ref)
        normalized_selector = _normalize_optional_text(self.selector)
        normalized_role = _normalize_optional_text(self.role)
        normalized_name = _normalize_optional_text(self.name)
        normalized_text = _normalize_optional_text(self.text)
        normalized_near_text = _normalize_optional_text(self.near_text)
        normalized_element_token = _normalize_optional_text(self.element_token)
        if self.exact is not None and not isinstance(self.exact, bool):
            raise ValueError("Browser target exact must be a boolean")
        object.__setattr__(self, "element_token", normalized_element_token)
        normalized_nth = None if self.nth is None else max(int(self.nth), 0)
        object.__setattr__(self, "ref", normalized_ref)
        object.__setattr__(self, "selector", normalized_selector)
        object.__setattr__(self, "role", normalized_role.lower() if normalized_role else None)
        object.__setattr__(self, "name", normalized_name)
        object.__setattr__(self, "text", normalized_text)
        object.__setattr__(self, "near_text", normalized_near_text)
        object.__setattr__(self, "nth", normalized_nth)
        if not any(
            value is not None and value != ""
            for value in (
                normalized_ref,
                normalized_selector,
                normalized_role,
                normalized_name,
                normalized_text,
                normalized_near_text,
                normalized_element_token,
            )
        ):
            raise ValueError(
                "BrowserActionTarget requires one of ref, selector, role, name, text, or near_text"
            )

    @classmethod
    def from_payload(cls, payload: Any) -> "BrowserActionTarget | None":
        if not isinstance(payload, dict):
            return None
        frame_selector = payload.get("frame_selector")
        return cls(
            frame_selector=None if frame_selector in (None, [], "") else frame_selector,
            ref=payload.get("ref"),
            selector=payload.get("selector"),
            role=payload.get("role"),
            name=payload.get("name"),
            text=payload.get("text"),
            near_text=payload.get("near_text", payload.get("nearText")),
            nth=payload.get("nth"),
            exact=payload.get("exact"),
            element_token=payload.get("element_token"),
        )

    def describe(self) -> str:
        parts: list[str] = []
        if self.ref:
            parts.append(f"ref={self.ref!r}")
        if self.selector:
            parts.append(f"selector={self.selector!r}")
        if self.role:
            parts.append(f"role={self.role!r}")
        if self.name:
            parts.append(f"name={self.name!r}")
        if self.text:
            parts.append(f"text={self.text!r}")
        if self.near_text:
            parts.append(f"near_text={self.near_text!r}")
        if self.nth:
            parts.append(f"nth={self.nth}")
        return "target(" + ", ".join(parts) + ")"

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "ref": self.ref,
            "selector": self.selector,
            "role": self.role,
            "name": self.name,
            "text": self.text,
            "near_text": self.near_text,
            "nth": self.nth,
            "exact": self.exact,
            "element_token": self.element_token,
            "frame_selector": list(self.frame_selector) if self.frame_selector else None,
        }
        return {key: value for key, value in payload.items() if value is not None}


@dataclass(frozen=True, slots=True)
class BrowserFormField:
    """OpenClaw-inspired form field descriptor for fill actions."""

    ref: str | None = None
    type: str = "text"
    value: str | int | bool | list[str] | None = None
    target: BrowserActionTarget | None = None
    ref_hint: BrowserSnapshotRef | None = None

    def __post_init__(self) -> None:
        normalized_ref = _normalize_optional_text(self.ref)
        if not isinstance(self.type, str):
            raise ValueError("Browser form field type must be a string")
        normalized_type = self.type.strip().lower() or "text"
        select_types = {"select", "combobox", "listbox", "option"}
        boolean_types = {"checkbox", "radio", "switch"}
        text_types = {"text", "textbox", "textarea", "contenteditable", "email", "password", "search", "tel", "url", "number", "date", "datetime-local", "month", "time", "week"}
        if normalized_type not in select_types | boolean_types | text_types:
            raise ValueError(f"Unsupported browser form field type: {normalized_type}")
        value = self.value
        if isinstance(value, list):
            if normalized_type not in select_types or not value or any(not isinstance(item, str) for item in value):
                raise ValueError("Browser form field arrays require select type and a nonempty string array")
            # Preserve empty/whitespace option values and isolate caller mutation.
            object.__setattr__(self, "value", list(value))
        elif value is not None and type(value) not in {str, int, bool}:
            raise ValueError("Browser form field value must be a string, integer, boolean, null, or select string array")
        if normalized_type in boolean_types:
            if value is None or value is False or value == 0:
                desired = False
            elif value is True or value == 1:
                desired = True
            elif isinstance(value, str) and value.strip().lower() in {"", "0", "false", "unchecked", "off", "no", "1", "true", "checked", "on", "yes"}:
                desired = value.strip().lower() in {"1", "true", "checked", "on", "yes"}
            else:
                raise ValueError("Boolean form fields require true/false, 1/0, or an explicit checked/unchecked string")
            object.__setattr__(self, "value", desired)
        object.__setattr__(self, "ref", normalized_ref)
        object.__setattr__(self, "type", normalized_type)
        if self.target is None and normalized_ref is not None:
            object.__setattr__(self, "target", BrowserActionTarget(ref=normalized_ref))
        if self.target is None:
            raise ValueError(
                "BrowserFormField requires target/ref. Example: {'target': {'role': 'textbox', 'name': 'Email'}, 'value': 'ada@example.com'}"
            )

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "type": self.type,
            "value": self.value,
            "target": self.target.to_dict() if self.target is not None else None,
        }
        if self.ref is not None:
            payload["ref"] = self.ref
        return {key: value for key, value in payload.items() if value is not None}


    def to_runtime_payload(self) -> dict[str, Any]:
        payload = self.to_dict()
        if self.ref_hint is not None:
            payload["ref_hint"] = self.ref_hint.to_dict()
        return payload

    @classmethod
    def from_runtime_payload(cls, payload: Any) -> "BrowserFormField":
        if not isinstance(payload, dict):
            raise ValueError("Browser form field runtime payload must be an object")
        return cls(
            ref=payload.get("ref"),
            type=str(payload.get("type") or "text"),
            value=payload.get("value"),
            target=BrowserActionTarget.from_payload(payload.get("target")),
            ref_hint=BrowserSnapshotRef.from_payload(payload.get("ref_hint")),
        )


@dataclass(frozen=True, slots=True)
class BrowserActionRequest:
    """Baseline typed browser manipulation request for the first runtime adapter seam."""

    kind: BrowserActionKind
    url: str | None = None
    ref: str | None = None
    target: BrowserActionTarget | None = None
    ref_hint: BrowserSnapshotRef | None = None
    target_generation: int | None = None
    x: int | None = None
    y: int | None = None
    basis_frame_id: str | None = None
    button: str | None = None
    text: str | None = None
    key: str | None = None
    values: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    fields: tuple[BrowserFormField, ...] = ()
    modifiers: tuple[str, ...] = ()
    delta_x: int | None = None
    delta_y: int | None = None
    time_ms: int | None = None
    selector: str | None = None
    text_gone: str | None = None
    timeout_ms: int | None = None
    fn: str | None = None
    script: str | None = None
    repeat: int | None = None
    hold_ms: int | None = None
    params: dict[str, Any] = field(default_factory=dict)
    include_screenshot: bool = False
    options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        normalized_ref = _normalize_optional_text(self.ref)
        normalized_selector = _normalize_optional_text(self.selector)
        normalized_text_gone = _normalize_optional_text(self.text_gone)
        # Typed text is user data, including indentation, whitespace and the
        # empty value used by exact-fill replacement. Only missing text is invalid.
        normalized_text = (
            None if self.text is None else str(self.text)
        ) if self.kind is BrowserActionKind.TYPE else _normalize_optional_text(self.text)
        normalized_key = _normalize_optional_text(self.key)
        normalized_basis_frame_id = _normalize_optional_text(self.basis_frame_id)
        normalized_target_generation = None
        if self.target_generation not in (None, ""):
            if isinstance(self.target_generation, bool):
                raise ValueError("BrowserActionRequest target_generation must be a positive integer")
            normalized_target_generation = int(self.target_generation)
            if normalized_target_generation <= 0:
                raise ValueError("BrowserActionRequest target_generation must be a positive integer")
        if self.kind is BrowserActionKind.SELECT:
            if not isinstance(self.values, (tuple, list)) or any(not isinstance(value, str) for value in self.values):
                raise ValueError("Browser select values must be a sequence of exact option strings")
            # Empty/whitespace option values are data, not missing selectors.
            normalized_values = tuple(self.values)
        else:
            normalized_values = _normalize_optional_text_sequence(self.values, field_name="values")
        normalized_sources = _normalize_optional_text_sequence(self.sources, field_name="sources")

        normalized_modifiers = _normalize_browser_modifiers(self.modifiers)
        if normalized_sources and self.kind is not BrowserActionKind.UPLOAD:
            raise ValueError("BrowserActionRequest sources is only supported for kind=upload; use values for select")
        if self.kind is BrowserActionKind.UPLOAD:
            normalized_sources = _merge_preserving_order(
                normalized_sources,
                (normalized_text,) if normalized_text is not None else (),
                normalized_values,
            )
        normalized_repeat = _normalize_optional_positive_int(self.repeat)
        normalized_hold_ms = _normalize_optional_nonnegative_int(self.hold_ms)
        if self.kind in {BrowserActionKind.KEY, BrowserActionKind.PRESS, BrowserActionKind.KEY_DOWN, BrowserActionKind.KEY_UP}:
            # One canonical key (plus chord modifiers) for every runtime; an unknown
            # string fails here instead of being typed as text by a runtime.
            raw_key = next((value for value in (self.key, self.text) if isinstance(value, str) and value != ""), None)
            if raw_key is not None:
                normalized_key, chord_modifiers = parse_browser_key(raw_key)
                normalized_modifiers = _merge_preserving_order(normalized_modifiers, chord_modifiers)
        object.__setattr__(self, "ref", normalized_ref)
        object.__setattr__(self, "selector", normalized_selector)
        object.__setattr__(self, "text_gone", normalized_text_gone)
        object.__setattr__(self, "text", normalized_text)
        object.__setattr__(self, "key", normalized_key)
        object.__setattr__(self, "basis_frame_id", normalized_basis_frame_id)
        object.__setattr__(self, "target_generation", normalized_target_generation)
        object.__setattr__(self, "values", normalized_values)
        object.__setattr__(self, "sources", normalized_sources)

        object.__setattr__(self, "modifiers", normalized_modifiers)
        object.__setattr__(self, "repeat", normalized_repeat)
        normalized_params = dict(self.params) if isinstance(self.params, dict) else {}
        if self.kind is BrowserActionKind.SCREENSHOT and "scale" in normalized_params:
            scale = normalized_params["scale"]
            if type(scale) not in (int, float) or not .25 <= scale <= 4:
                raise ValueError("Browser screenshot scale must be a number between 0.25 and 4")
        if self.kind in {BrowserActionKind.CLICK, BrowserActionKind.DOUBLE_CLICK} and "click_count" in normalized_params:
            click_count = normalized_params["click_count"]
            if type(click_count) is not int or not 1 <= click_count <= 3:
                raise ValueError("Browser click_count must be an integer between 1 and 3")
            if self.kind is BrowserActionKind.DOUBLE_CLICK and click_count != 2:
                raise ValueError("Browser double_click requires click_count=2 when supplied")
        if self.kind is BrowserActionKind.FIND and self.target is None and not (normalized_text or normalized_selector or normalized_ref):
            raise ValueError("Browser find requires target, text, selector, or ref")
        params_basis_frame_id = _normalize_optional_text(
            normalized_params.get("basis_frame_id", normalized_params.get("basisFrameId"))
        )
        effective_basis_frame_id = normalized_basis_frame_id or params_basis_frame_id
        normalized_params.pop("basisFrameId", None)
        if effective_basis_frame_id is not None:
            normalized_params["basis_frame_id"] = effective_basis_frame_id
        object.__setattr__(self, "basis_frame_id", effective_basis_frame_id)
        params_options = normalized_params.pop("options", None)
        normalized_options = _normalize_browser_action_options(self.options or params_options)
        include_screenshot = _action_options_request_screenshot(
            normalized_options,
            legacy_include=bool(self.include_screenshot),
        )
        object.__setattr__(self, "hold_ms", normalized_hold_ms)
        object.__setattr__(self, "params", normalized_params)
        object.__setattr__(self, "options", normalized_options)
        object.__setattr__(self, "include_screenshot", include_screenshot)
        if self.target is None and normalized_ref is not None:
            object.__setattr__(self, "target", BrowserActionTarget(ref=normalized_ref))
        if self.kind is BrowserActionKind.NAVIGATE and not self.url:
            raise ValueError(
                "BrowserActionRequest(kind=navigate) requires url. Example: {'kind': 'navigate', 'url': 'https://example.com'}"
            )
        if self.kind in {BrowserActionKind.CLICK, BrowserActionKind.DOUBLE_CLICK, BrowserActionKind.MOUSE_MOVE, BrowserActionKind.HOVER}:
            if self.target is None and (self.x is None or self.y is None):
                raise ValueError(
                    f"BrowserActionRequest(kind={self.kind.value}) requires target/ref or x+y coordinates. "
                    f"Example: {{'kind': '{self.kind.value}', 'target': {{'role': 'button', 'name': 'Generate'}}}}"
                )
        if self.kind in {BrowserActionKind.CHECK, BrowserActionKind.UNCHECK} and self.target is None:
            raise ValueError(
                f"BrowserActionRequest(kind={self.kind.value}) requires target/ref. "
                f"Example: {{'kind': '{self.kind.value}', 'target': {{'selector': '#submit'}}}}"
            )
        if self.kind is BrowserActionKind.UPLOAD and self.target is None:
            # x,y drops the files at that point; a half-coordinate is a typo, not a drop.
            if self.x is None and self.y is None:
                raise ValueError(
                    "BrowserActionRequest(kind=upload) requires target/ref, or x and y to drop the files at. "
                    "Example: {'kind': 'upload', 'target': {'selector': '#file'}} "
                    "or {'kind': 'upload', 'x': 420, 'y': 300}"
                )
            if self.x is None or self.y is None:
                raise ValueError("BrowserActionRequest(kind=upload) requires both x and y when coordinates are provided.")
        if self.kind in {BrowserActionKind.MOUSE_DOWN, BrowserActionKind.MOUSE_UP}:
            if self.target is None and (self.x is None) != (self.y is None):
                raise ValueError(
                    f"BrowserActionRequest(kind={self.kind.value}) requires both x and y when coordinates are provided."
                )
        if self.kind is BrowserActionKind.MOUSE_WHEEL and self.delta_x is None and self.delta_y is None:
            raise ValueError(
                "BrowserActionRequest(kind=mousewheel) requires delta_x or delta_y. "
                "Example: {'kind': 'mousewheel', 'delta_y': 640}"
            )
        if self.kind is BrowserActionKind.TYPE and normalized_text is None:
            raise ValueError(
                "BrowserActionRequest(kind=type) requires text. Example: {'kind': 'type', 'text': 'hello'}"
            )
        if self.kind in {BrowserActionKind.KEY, BrowserActionKind.PRESS, BrowserActionKind.KEY_DOWN, BrowserActionKind.KEY_UP} and not normalized_key:
            raise ValueError(
                f"BrowserActionRequest(kind={self.kind.value}) requires key or text. Example: {{'kind': '{self.kind.value}', 'key': 'Enter'}}"
            )
        if self.kind is BrowserActionKind.DRAG_AND_DROP:
            source = self.params.get("source") if isinstance(self.params, dict) else None
            target = self.params.get("target") if isinstance(self.params, dict) else None
            source_ref = self.params.get("source_ref") if isinstance(self.params, dict) else None
            target_ref = self.params.get("target_ref") if isinstance(self.params, dict) else None
            if not ((source or source_ref) and (target or target_ref)):
                raise ValueError(
                    "BrowserActionRequest(kind=drag_and_drop) requires params.source/source_ref and params.target/target_ref. "
                    "Example: {'kind': 'drag_and_drop', 'params': {'source_ref': 'e2', 'target_ref': 'e5'}}"
                )
        if self.kind is BrowserActionKind.SELECT and (self.target is None or not self.values):
            raise ValueError(
                "BrowserActionRequest(kind=select) requires values plus target/ref. "
                "Example: {'kind': 'select', 'values': ['approved'], 'target': {'role': 'combobox', 'name': 'Status'}}"
            )
        if self.kind is BrowserActionKind.FILL and not self.fields:
            raise ValueError(
                "BrowserActionRequest(kind=fill) requires fields. "
                "Example: {'kind': 'fill', 'fields': [{'target': {'role': 'textbox', 'name': 'Email'}, 'value': 'ada@example.com'}]}"
            )
        if self.kind is BrowserActionKind.WAIT and not any(
            value is not None and value != ""
            for value in (self.time_ms, self.selector, self.url, self.text, self.text_gone, self.target)
        ):
            raise ValueError(
                "BrowserActionRequest(kind=wait) requires one of time_ms, selector, url, text, text_gone, or target. "
                "Example: {'kind': 'wait', 'target': {'role': 'button', 'name': 'Generate'}}"
            )
        if self.kind in {BrowserActionKind.EXECUTE, BrowserActionKind.EVALUATE} and not (self.script or self.fn):
            raise ValueError(
                f"BrowserActionRequest(kind={self.kind.value}) requires script or fn. "
                f"Example: {{'kind': '{self.kind.value}', 'script': 'document.title'}}"
            )
        if self.kind in {BrowserActionKind.RESIZE, BrowserActionKind.TAB_SELECT, BrowserActionKind.TAB_CLOSE, BrowserActionKind.TAB_NEW}:
            if self.kind is BrowserActionKind.RESIZE:
                params = self.params if isinstance(self.params, dict) else {}
                mode = str(params.get("mode") or "fixed").strip().lower()
                width = params.get("width")
                height = params.get("height")
                if mode not in {"fixed", "responsive"}:
                    raise ValueError("BrowserActionRequest(kind=resize) params.mode must be 'fixed' or 'responsive'")
                if mode != "responsive" and (width is None or height is None):
                    raise ValueError("BrowserActionRequest(kind=resize) requires params.width and params.height unless params.mode='responsive'")

    def describe_target(self) -> str | None:
        if self.target is not None:
            return self.target.describe()
        if self.ref_hint is not None:
            return BrowserActionTarget(
                role=self.ref_hint.role,
                name=self.ref_hint.name,
                nth=self.ref_hint.nth,
            ).describe()
        return None

    def describe_wait_condition(self) -> str:
        if self.time_ms is not None:
            return f"time_ms={self.time_ms}"
        if self.target is not None:
            return self.target.describe()
        if self.selector is not None:
            return f"selector={self.selector!r}"
        if self.url is not None:
            return f"url={self.url!r}"
        if self.text is not None:
            return f"text={self.text!r}"
        if self.text_gone is not None:
            return f"text_gone={self.text_gone!r}"
        return "unknown"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": self.kind.value,
            "params": dict(self.params),
        }
        optional_fields = {
            "url": self.url,
            "ref": self.ref,
            "target": self.target.to_dict() if self.target is not None else None,
            "target_generation": self.target_generation,
            "x": self.x,
            "y": self.y,
            "basis_frame_id": self.basis_frame_id,
            "button": self.button,
            "text": None if self.kind is BrowserActionKind.UPLOAD and self.sources else self.text,
            "key": self.key,
            "values": None if self.kind is BrowserActionKind.UPLOAD and self.sources else (list(self.values) if self.values else None),
            "sources": list(self.sources) if self.kind is BrowserActionKind.UPLOAD and self.sources else None,
            "fields": [field.to_dict() for field in self.fields] if self.fields else None,
            "modifiers": list(self.modifiers) if self.modifiers else None,
            "delta_x": self.delta_x,
            "delta_y": self.delta_y,
            "time_ms": self.time_ms,
            "selector": self.selector,
            "text_gone": self.text_gone,
            "timeout_ms": self.timeout_ms,
            "fn": self.fn,
            "script": self.script,
            "repeat": self.repeat,
            "hold_ms": self.hold_ms,
            "options": self.options if self.options else None,
            "include_screenshot": True if self.include_screenshot else None,
        }
        for key, value in optional_fields.items():
            if value is not None:
                payload[key] = value
        return payload


    @staticmethod
    def _runtime_params_payload(params: dict[str, Any]) -> dict[str, Any]:
        payload = dict(params)
        for key in ("source_hint", "sourceHint", "target_hint", "targetHint"):
            hint = payload.get(key)
            if isinstance(hint, BrowserSnapshotRef):
                payload[key] = hint.to_dict()
        return payload

    def to_runtime_payload(self) -> dict[str, Any]:
        payload = self.to_dict()
        payload["params"] = self._runtime_params_payload(self.params)
        if self.ref_hint is not None:
            payload["ref_hint"] = self.ref_hint.to_dict()
        if self.fields:
            payload["fields"] = [field.to_runtime_payload() for field in self.fields]
        return payload

    @classmethod
    def from_runtime_payload(cls, payload: Any) -> "BrowserActionRequest":
        if not isinstance(payload, dict):
            raise ValueError("Browser action runtime payload must be an object")
        raw_params = dict(payload.get("params")) if isinstance(payload.get("params"), dict) else {}
        for key in ("source_hint", "sourceHint", "target_hint", "targetHint"):
            if key in raw_params:
                raw_params[key] = BrowserSnapshotRef.from_payload(raw_params.get(key))
        raw_fields = payload.get("fields") if isinstance(payload.get("fields"), list) else []
        return cls(
            kind=BrowserActionKind(str(payload.get("kind") or "").strip()),
            url=payload.get("url"),
            ref=payload.get("ref"),
            target=BrowserActionTarget.from_payload(payload.get("target")),
            ref_hint=BrowserSnapshotRef.from_payload(payload.get("ref_hint")),
            target_generation=payload.get("target_generation", payload.get("targetGeneration")),
            x=payload.get("x"),
            y=payload.get("y"),
            basis_frame_id=payload.get("basis_frame_id", payload.get("basisFrameId")),
            button=payload.get("button"),
            text=payload.get("text"),
            key=payload.get("key"),
            values=tuple(payload.get("values") or ()),
            sources=tuple(payload.get("sources") or ()),
            fields=tuple(BrowserFormField.from_runtime_payload(item) for item in raw_fields),
            modifiers=tuple(payload.get("modifiers") or ()),
            delta_x=payload.get("delta_x"),
            delta_y=payload.get("delta_y"),
            time_ms=payload.get("time_ms"),
            selector=payload.get("selector"),
            text_gone=payload.get("text_gone"),
            timeout_ms=payload.get("timeout_ms"),
            fn=payload.get("fn"),
            script=payload.get("script"),
            repeat=payload.get("repeat"),
            hold_ms=payload.get("hold_ms"),
            params=raw_params,
            include_screenshot=bool(payload.get("include_screenshot", False)),
            options=dict(payload.get("options")) if isinstance(payload.get("options"), dict) else {},
        )


@dataclass(frozen=True, slots=True)
class BrowserActionResult:
    """Normalized browser action result returned by BrowserAuthorityService."""

    kind: BrowserActionKind
    success: bool
    payload: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "success": self.success,
            "payload": dict(self.payload),
            "error": self.error,
        }
