from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from browser_contract.contracts.browser import (
    BrowserRefsMode,
    BrowserSnapshotContract,
    BrowserSnapshotFormat,
    BrowserSnapshotOptions,
    BrowserSnapshotRef,
    BrowserSnapshotStats,
    BrowserTargetIdentity,
)
from browser_contract.utils.text_coercion import coerce_optional_text
from browser_contract.utils.text_truncation import format_omitted_chars_marker

_INTERACTIVE_ROLES = {
    "button",
    "checkbox",
    "combobox",
    "link",
    "listbox",
    "menuitem",
    "menuitemcheckbox",
    "menuitemradio",
    "option",
    "radio",
    "searchbox",
    "slider",
    "spinbutton",
    "switch",
    "tab",
    "textbox",
    "treeitem",
}

_CONTENT_ROLES = {
    "article",
    "cell",
    "columnheader",
    "gridcell",
    "heading",
    "listitem",
    "main",
    "navigation",
    "region",
    "rowheader",
}
_COMPACT_STRUCTURAL_ROLES = {
    "application",
    "article",
    "document",
    "generic",
    "group",
    "list",
    "main",
    "navigation",
    "none",
    "presentation",
    "region",
    "row",
    "rowgroup",
    "table",
    "tablist",
    "toolbar",
}
@dataclass(frozen=True, slots=True)
class _PreparedDomNode:
    raw: dict[str, Any]
    depth: int
    role: str
    name: str | None
    value: str | None
    description: str | None
    signature: tuple[str | None, str | None, str | None]
    has_signature: bool
    x: int | None
    y: int | None
    left: int | None
    top: int | None
    right: int | None
    bottom: int | None
    width: int | None
    height: int | None
    selector: str | None
    element_token: str | None
    frame_path: tuple[str, ...] | None = None
    frame_owner: bool = False
    frame_status: str | None = None
    frame_reason: str | None = None


def _normalize_frame_path(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, (list, tuple)):
        return None
    tokens = tuple(token for token in (coerce_optional_text(item) for item in value) if token)
    return tokens or None


def _normalize_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _escape(value: str) -> str:
    return value.replace('\\', '\\\\').replace('"', '\\"')


def _slug_ref_part(value: Any, *, max_len: int = 36) -> str | None:
    text = coerce_optional_text(value)
    if text is None:
        return None
    chars: list[str] = []
    previous_dash = False
    for char in text.lower():
        if char.isalnum():
            chars.append(char)
            previous_dash = False
        elif not previous_dash:
            chars.append("_")
            previous_dash = True
    slug = "".join(chars).strip("_")
    if not slug:
        return None
    return slug[:max_len].strip("_") or None


def _semantic_ref_base(role: str, name: str | None, value: str | None, description: str | None, index: int) -> str:
    name_part = _slug_ref_part(name) or _slug_ref_part(value) or _slug_ref_part(description)
    role_part = _slug_ref_part(role, max_len=24) or "element"
    if name_part:
        return f"{role_part}_{name_part}"
    return f"{role_part}_{index}"


def _visual_anchor(node: _PreparedDomNode) -> str | None:
    anchor_x = node.left if node.left is not None else node.x
    anchor_y = node.top if node.top is not None else node.y
    if anchor_x is None or anchor_y is None:
        return None
    if node.width is None or node.height is None:
        return f"point:{anchor_x},{anchor_y}"
    return f"box:{anchor_x},{anchor_y},{node.width},{node.height}"


def _dedupe_ref(base_ref: str, refs: dict[str, BrowserSnapshotRef], reserved: Collection[str] = ()) -> str:
    ref = base_ref
    suffix = 2
    while ref in refs or ref in reserved:
        ref = f"{base_ref}_{suffix}"
        suffix += 1
    return ref


_ROLE_REF_ID = re.compile(r"e(\d+)")


def _next_role_ref_number(issued: Collection[str]) -> int:
    numbers = [int(match.group(1)) for ref in issued if (match := _ROLE_REF_ID.fullmatch(ref))]
    return max(numbers, default=0) + 1


def _ref_matches_mode(ref: str, refs_mode: BrowserRefsMode) -> bool:
    return (_ROLE_REF_ID.fullmatch(ref) is not None) is (refs_mode is BrowserRefsMode.ROLE)


def _format_select_options(raw: Any) -> str:
    """Show a native select's options as `"label"="value"`: select takes exact values."""
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        return ""
    parts: list[str] = []
    for item in raw["items"]:
        if not isinstance(item, dict):
            continue
        label = coerce_optional_text(item.get("label")) or ""
        value = "" if item.get("value") is None else str(item.get("value"))
        flags = "".join(f" {flag}" for flag in ("selected", "disabled") if item.get(flag) is True)
        parts.append(f'"{_escape(label)}"="{_escape(value)}"{flags}')
    total = _normalize_int(raw.get("total")) or len(parts)
    if total > len(parts):
        parts.append(f"+{total - len(parts)} more")
    if not parts:
        return ""
    return f" options=[{', '.join(parts)}]" + (" multiple" if raw.get("multiple") is True else "")


def _frame_owner_suffix(node: _PreparedDomNode) -> str:
    """Frame content follows the owner line; say so, or say why it does not."""
    if node.frame_status == "ok":
        return " [frame]"
    if node.frame_status in {"unavailable", "skipped"}:
        return f" [frame {node.frame_status}: {node.frame_reason or 'unknown'}]"
    return " [frame not read]"


def _should_create_ref(role: str, name: str | None) -> bool:
    return role in _INTERACTIVE_ROLES or (role in _CONTENT_ROLES and bool(name))


def _prepare_dom_nodes(nodes: list[dict[str, Any]]) -> list[_PreparedDomNode]:
    prepared_nodes: list[_PreparedDomNode] = []
    for node in nodes:
        name = coerce_optional_text(node.get("name"))
        value = coerce_optional_text(node.get("value"))
        description = coerce_optional_text(node.get("description"))
        signature = (name, value, description)
        prepared_nodes.append(
            _PreparedDomNode(
                raw=node,
                depth=int(node.get("depth") or 0),
                role=coerce_optional_text(node.get("role")) or "generic",
                name=name,
                value=value,
                description=description,
                signature=signature,
                has_signature=any(signature),
                x=_normalize_int(node.get("x")),
                y=_normalize_int(node.get("y")),
                left=_normalize_int(node.get("left")),
                top=_normalize_int(node.get("top")),
                right=_normalize_int(node.get("right")),
                bottom=_normalize_int(node.get("bottom")),
                width=_normalize_int(node.get("width")),
                height=_normalize_int(node.get("height")),
                selector=coerce_optional_text(node.get("selector") or node.get("cssSelector")),
                element_token=coerce_optional_text(node.get("element_token") or node.get("elementToken")),
                frame_path=_normalize_frame_path(node.get("frame_path")),
                frame_owner=node.get("frame_owner") is True,
                frame_status=coerce_optional_text(node.get("frame_status")),
                frame_reason=coerce_optional_text(node.get("frame_reason")),
            )
        )
    return prepared_nodes


def _build_first_descendant_signatures(
    nodes: list[_PreparedDomNode],
) -> list[tuple[str, tuple[str | None, str | None, str | None]] | None]:
    descendants: list[tuple[str, tuple[str | None, str | None, str | None]] | None] = [None] * len(nodes)
    unresolved_ancestor_indexes: list[int] = []

    for index, node in enumerate(nodes):
        while unresolved_ancestor_indexes and nodes[unresolved_ancestor_indexes[-1]].depth >= node.depth:
            unresolved_ancestor_indexes.pop()

        if node.has_signature and unresolved_ancestor_indexes:
            descendant = (node.role, node.signature)
            for ancestor_index in unresolved_ancestor_indexes:
                descendants[ancestor_index] = descendant
            unresolved_ancestor_indexes.clear()

        unresolved_ancestor_indexes.append(index)

    return descendants


def _has_interactive_descendant(nodes: list[_PreparedDomNode], index: int) -> bool:
    current_depth = nodes[index].depth
    for candidate in nodes[index + 1 :]:
        if candidate.depth <= current_depth:
            break
        if candidate.role in _INTERACTIVE_ROLES:
            return True
    return False


def _compact_dom_nodes(nodes: list[_PreparedDomNode]) -> list[_PreparedDomNode]:
    compacted: list[_PreparedDomNode] = []
    compacted_ancestors: list[tuple[int, str, tuple[str | None, str | None, str | None]]] = []
    first_descendants = _build_first_descendant_signatures(nodes)

    for index, node in enumerate(nodes):
        while compacted_ancestors and compacted_ancestors[-1][0] >= node.depth:
            compacted_ancestors.pop()

        if node.role in _COMPACT_STRUCTURAL_ROLES and node.has_signature:
            if compacted_ancestors:
                _, ancestor_role, ancestor_signature = compacted_ancestors[-1]
                if ancestor_role in _COMPACT_STRUCTURAL_ROLES and ancestor_signature == node.signature:
                    continue

            descendant = first_descendants[index]
            if descendant is not None:
                descendant_role, descendant_signature = descendant
                if descendant_role != node.role and descendant_signature == node.signature:
                    continue

            if node.name and _has_interactive_descendant(nodes, index):
                compacted.append(node)
                compacted_ancestors.append((node.depth, node.role, node.signature))
                continue

        compacted.append(node)
        compacted_ancestors.append((node.depth, node.role, node.signature))

    return compacted


def _truncate_snapshot_entries(
    line_entries: list[tuple[str, str | None, bool]],
    refs: dict[str, BrowserSnapshotRef],
    *,
    max_chars: int,
) -> tuple[str, dict[str, BrowserSnapshotRef], int, list[tuple[str, str | None, bool]], bool]:
    snapshot = "\n".join(text for text, _, _ in line_entries)
    if max_chars <= 0 or len(snapshot) <= max_chars:
        interactive_refs = sum(1 for _, _, is_interactive in line_entries if is_interactive)
        return snapshot, refs, interactive_refs, line_entries, False

    suffix = f"\n\n{format_omitted_chars_marker(len(snapshot))}"
    available_chars = max_chars - len(suffix)
    truncated_entries: list[tuple[str, str | None, bool]] = []
    current_chars = 0
    for entry in line_entries:
        line_text = entry[0]
        addition_chars = len(line_text) if not truncated_entries else len(line_text) + 1
        if current_chars + addition_chars > available_chars:
            break
        truncated_entries.append(entry)
        current_chars += addition_chars

    visible_refs = {
        ref: refs[ref]
        for _, ref, _ in truncated_entries
        if ref is not None
    }
    visible_interactive_refs = sum(1 for _, _, is_interactive in truncated_entries if is_interactive)
    truncated_body = "\n".join(text for text, _, _ in truncated_entries)
    marker = format_omitted_chars_marker(max(0, len(snapshot) - len(truncated_body)))
    if truncated_body:
        truncated_snapshot = f"{truncated_body}\n\n{marker}"
    else:
        truncated_snapshot = marker[:max_chars]

    return truncated_snapshot, visible_refs, visible_interactive_refs, truncated_entries, True


def subtree_snapshot_formatter_kwargs(options: BrowserSnapshotOptions) -> dict[str, Any]:
    """Formatter kwargs shared by runtime adapters for a read-only subtree capture."""
    if options.root_element_token is None:
        return {}
    return {"known_ref_ids_by_token": dict(options.known_ref_ids)}


def snapshot_ref_formatter_kwargs(options: BrowserSnapshotOptions) -> dict[str, Any]:
    """Ref kwargs for a capture: the subtree's known refs, or the session ref ledger."""
    if options.root_element_token is not None:
        return subtree_snapshot_formatter_kwargs(options)
    return {
        "stable_ref_ids_by_token": dict(options.stable_ref_ids),
        "issued_ref_ids": options.issued_ref_ids,
    }


def build_ai_snapshot_from_dom_nodes(
    *,
    browser_session_id: str,
    nodes: list[dict[str, Any]],
    compact: bool = False,
    current_url: str | None = None,
    current_title: str | None = None,
    target_id: str | None = None,
    target_epoch: int = 0,
    max_chars: int | None = None,
    refs_mode: BrowserRefsMode = BrowserRefsMode.ROLE,
    root_ref: str | None = None,
    known_ref_ids_by_token: Mapping[str, str] | None = None,
    stable_ref_ids_by_token: Mapping[str, str] | None = None,
    issued_ref_ids: Collection[str] = (),
) -> BrowserSnapshotContract:
    """Format DOM nodes; a ``root_ref`` subtree view mints no new refs.

    In subtree mode only elements whose exact element token already has a ref in
    the latest full snapshot are labelled, with that same ref id, so a later
    ref-based action can never resolve a subtree-local id to a different element.

    A full snapshot with a session ref ledger (``stable_ref_ids_by_token`` /
    ``issued_ref_ids``) keeps each known element's ref id and gives new elements
    ids never shown before, so one id names one element for the whole session
    (Playwright's aria-ref rule). Without a ledger ids are positional (``e{index}``).
    """
    partial = root_ref is not None or known_ref_ids_by_token is not None
    known_refs = dict(known_ref_ids_by_token or {})
    stable_refs = {} if partial else dict(stable_ref_ids_by_token or {})
    issued = frozenset() if partial else frozenset(issued_ref_ids or ())
    ledger_active = bool(stable_refs or issued)
    next_role_number = _next_role_ref_number(issued)
    prepared_nodes = _prepare_dom_nodes(nodes)
    visible_nodes = _compact_dom_nodes(prepared_nodes) if compact else prepared_nodes
    refs: dict[str, BrowserSnapshotRef] = {}
    line_entries: list[tuple[str, str | None, bool]] = []
    duplicate_counts: dict[tuple[str, str | None], int] = {}
    interactive_refs = 0

    for index, node in enumerate(visible_nodes, start=1):
        role = node.role
        name = node.name
        value = node.value
        description = node.description
        depth = node.depth

        line = f"{'  ' * max(depth, 0)}- {role}"
        line_ref: str | None = None
        line_is_interactive = False
        if name:
            line += f' "{_escape(name)}"'
        known_ref = known_refs.get(node.element_token) if partial and node.element_token else None
        if _should_create_ref(role, name) and (node.y is None or node.y >= 0) and (not partial or known_ref is not None):
            duplicate_key = (role, name)
            nth = duplicate_counts.get(duplicate_key, 0)
            duplicate_counts[duplicate_key] = nth + 1
            semantic_ref = _semantic_ref_base(role, name, value, description, index)
            stable_ref = stable_refs.get(node.element_token) if node.element_token else None
            if partial:
                ref = known_ref
                nth = 0
            elif stable_ref is not None and stable_ref not in refs and _ref_matches_mode(stable_ref, refs_mode):
                ref = stable_ref
            elif refs_mode is BrowserRefsMode.SEMANTIC:
                ref = _dedupe_ref(semantic_ref, refs, issued)
            elif ledger_active:
                ref = f"e{next_role_number}"
                next_role_number += 1
            else:
                ref = f"e{index}"
            visual_anchor = _visual_anchor(node)
            refs[ref] = BrowserSnapshotRef(
                role=role,
                name=name,
                nth=nth if nth > 0 else None,
                x=node.x,
                y=node.y,
                left=node.left,
                top=node.top,
                right=node.right,
                bottom=node.bottom,
                width=node.width,
                height=node.height,
                semantic_ref=semantic_ref,
                visual_anchor=visual_anchor,
                selector_hint=node.selector,
                element_token=node.element_token,
                frame_path=node.frame_path,
            )
            line += f" [ref={ref}]"
            if visual_anchor and refs_mode is BrowserRefsMode.SEMANTIC:
                line += f" [anchor={visual_anchor}]"
            if node.raw.get("offscreen") is True:
                # Its x/y are clamped to the viewport edge, where another element is.
                line += " [offscreen]"
            elif node.x is not None and node.y is not None and node.width is not None and node.height is not None:
                line += f" [x={node.x}, y={node.y}, width={node.width}, height={node.height}]"
            if role in _INTERACTIVE_ROLES:
                interactive_refs += 1
                line_is_interactive = True
            line_ref = ref
        if value:
            line += f' value="{_escape(value)}"'
        line += _format_select_options(node.raw.get("options"))
        if description:
            line += f' description="{_escape(description)}"'
        if node.frame_owner:
            line += _frame_owner_suffix(node)
        line_entries.append((line, line_ref, line_is_interactive))

    visible_entries = line_entries
    visible_refs = refs
    visible_interactive_refs = interactive_refs
    snapshot = "\n".join(text for text, _, _ in line_entries)
    truncated = False
    if max_chars is not None:
        snapshot, visible_refs, visible_interactive_refs, visible_entries, truncated = _truncate_snapshot_entries(
            line_entries,
            refs,
            max_chars=max_chars,
        )

    stats = BrowserSnapshotStats(
        lines=len(visible_entries),
        chars=len(snapshot),
        refs=len(visible_refs),
        interactive=visible_interactive_refs,
    )
    return BrowserSnapshotContract(
        browser_session_id=browser_session_id,
        format=BrowserSnapshotFormat.AI,
        snapshot=snapshot,
        refs_mode=refs_mode,
        refs=visible_refs,
        truncated=truncated,
        stats=stats,
        current_url=current_url,
        current_title=current_title,
        target_identity=BrowserTargetIdentity(
            target_id=target_id,
            url=current_url,
            title=current_title,
            epoch=target_epoch,
        ),
        root_ref=root_ref,
    )
