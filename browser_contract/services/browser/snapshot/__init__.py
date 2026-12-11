"""Browser snapshot builders and formatters.

The DOM scripts in ``dom`` are the source of truth for what a snapshot means:
they run inside the page, read layout, and emit nodes in CSS client-viewport
coordinates. ``formatter`` turns those nodes into the compact text form and the
ref table that a caller resolves against.
"""

from .dom import (
    build_browser_dom_extract_script,
    build_browser_viewport_metrics_script,
    build_dispatch_browser_target_script,
    build_electron_dom_readiness_script,
    build_electron_dom_snapshot_script,
    build_resolve_browser_target_script,
    build_resolve_ref_target_script,
    build_scroll_browser_target_script,
    build_html5_drag_and_drop_script,
)
from .formatter import build_ai_snapshot_from_dom_nodes, snapshot_ref_formatter_kwargs, subtree_snapshot_formatter_kwargs

__all__ = [
    "build_ai_snapshot_from_dom_nodes",
    "snapshot_ref_formatter_kwargs",
    "subtree_snapshot_formatter_kwargs",
    "build_browser_dom_extract_script",
    "build_browser_viewport_metrics_script",
    "build_dispatch_browser_target_script",
    "build_electron_dom_readiness_script",
    "build_electron_dom_snapshot_script",
    "build_resolve_browser_target_script",
    "build_resolve_ref_target_script",
    "build_scroll_browser_target_script",
    "build_html5_drag_and_drop_script",
]
