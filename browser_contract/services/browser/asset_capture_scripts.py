"""Browser-side asset-capture probe scripts.

Owner boundary: the deterministic read-only JavaScript that runs inside the page
for point probing and text selection. Python-side capture orchestration stays in
``asset_capture.py``, which re-exports both builders for the runtime adapters
that already import them from there.
"""
from __future__ import annotations

import json

from browser_contract.contracts.browser import resolve_browser_text_max_chars_from_params
from browser_contract.services.browser.asset_capture_values import (
    BrowserAssetInternalParams,
    BrowserAssetPayload,
    _normalize_point,
    _normalize_region,
)


def build_asset_point_probe_script(x: float, y: float) -> str:
    # Deterministic read-only DOM probe. No user-provided script is interpolated besides numeric coordinates.
    point_x = float(x)
    point_y = float(y)
    return rf"""
(() => {{
  const point = {{x: {point_x!r}, y: {point_y!r}}};
  const MAX_ANCESTORS = 5;
  const seen = new Set();
  const candidates = [];
  const clean = (value, max = 160) => String(value == null ? '' : value).replace(/\s+/g, ' ').trim().slice(0, max);
  const rectOf = (el) => {{
    if (!el || !el.getBoundingClientRect) return null;
    const r = el.getBoundingClientRect();
    if (!Number.isFinite(r.width) || !Number.isFinite(r.height) || r.width <= 0 || r.height <= 0) return null;
    return {{x: r.left, y: r.top, width: r.width, height: r.height, top: r.top, left: r.left, right: r.right, bottom: r.bottom}};
  }};
  const push = (candidate) => {{
    if (!candidate) return;
    const key = [candidate.kind || '', candidate.url || candidate.href || candidate.data_url || '', JSON.stringify(candidate.rect || null)].join('|');
    if (seen.has(key)) return;
    seen.add(key);
    candidates.push(candidate);
  }};
  const absolutize = (url) => {{
    try {{ return new URL(url, document.baseURI).href; }} catch (_err) {{ return null; }}
  }};
  const cssUrl = (value) => {{
    if (!value || value === 'none') return null;
    const match = String(value).match(/url\((['\"]?)(.*?)\1\)/i);
    return match ? absolutize(match[2]) : null;
  }};
  const directElements = (() => {{
    try {{
      if (document.elementsFromPoint) return Array.from(document.elementsFromPoint(point.x, point.y) || []);
    }} catch (_err) {{}}
    try {{
      const el = document.elementFromPoint(point.x, point.y);
      return el ? [el] : [];
    }} catch (_err) {{
      return [];
    }}
  }})();
  const geometryElements = (() => {{
    // Chromium-attached guest pages can temporarily report innerWidth/clientWidth=0
    // while element getBoundingClientRect() values are still valid. In that
    // boundary, elementFromPoint returns null even for visible image/canvas/link
    // targets. Fall back to a deterministic read-only bbox hit-test so point
    // capture can still produce a crop/original candidate without requiring a
    // separate public region parameter.
    const selector = [
      'img', 'canvas', 'video', 'a[href]', 'button', 'input', 'textarea', 'select',
      '[role]', '[aria-label]', '[download]', '[style]'
    ].join(',');
    const nodes = [];
    try {{ nodes.push(...Array.from(document.querySelectorAll(selector))); }} catch (_err) {{}}
    return nodes
      .map((el, index) => ({{el, rect: rectOf(el), index}}))
      .filter((item) => item.rect && point.x >= item.rect.left && point.x <= item.rect.right && point.y >= item.rect.top && point.y <= item.rect.bottom)
      .sort((a, b) => {{
        const areaA = a.rect.width * a.rect.height;
        const areaB = b.rect.width * b.rect.height;
        return areaA === areaB ? a.index - b.index : areaA - areaB;
      }})
      .map((item) => item.el);
  }})();
  const element = directElements[0] || geometryElements[0] || null;
  const roots = Array.from(new Set([...directElements, ...geometryElements].filter(Boolean)));
  for (const root of roots) {{
    let current = root;
    let depth = 0;
    while (current && depth < MAX_ANCESTORS) {{
    const tag = String(current.tagName || '').toLowerCase();
    const rect = rectOf(current);
    const common = {{
      tag, rect,
      role: current.getAttribute ? current.getAttribute('role') : null,
      aria_label: current.getAttribute ? current.getAttribute('aria-label') : null,
      text: clean(current.innerText || current.textContent || '', 180),
    }};
    if (tag === 'img') {{
      const url = current.currentSrc || current.src || current.getAttribute('src');
      const absolute = url ? absolutize(url) : null;
      if (absolute) push({{...common, kind: 'image_url', url: absolute, mime_type: current.currentSrc && current.currentSrc.startsWith('data:image/') ? current.currentSrc.slice(5, current.currentSrc.indexOf(';')) : null}});
    }}
    if (tag === 'a') {{
      const href = current.href || current.getAttribute('href');
      const absolute = href ? absolutize(href) : null;
      if (absolute) push({{...common, kind: current.hasAttribute('download') ? 'download_link' : 'link_url', url: absolute, href: absolute, download: current.getAttribute('download') || null}});
    }}
    if (tag === 'canvas') {{
      try {{
        const dataUrl = current.toDataURL('image/png');
        if (dataUrl && dataUrl.startsWith('data:image/')) push({{...common, kind: 'canvas_data_url', data_url: dataUrl, mime_type: 'image/png'}});
      }} catch (_err) {{
        push({{...common, kind: 'canvas_unexportable'}});
      }}
    }}
    if (tag === 'video' && current.poster) {{
      const poster = absolutize(current.poster);
      if (poster) push({{...common, kind: 'video_poster', url: poster}});
    }}
    try {{
      const bg = cssUrl(getComputedStyle(current).backgroundImage);
      if (bg) push({{...common, kind: 'background_image_url', url: bg}});
    }} catch (_err) {{}}
      current = current.parentElement;
      depth += 1;
    }}
  }}
  const elementRect = rectOf(element);
  return {{
    ok: true,
    point,
    url: location.href,
    title: document.title,
    rect: elementRect,
    element: element ? {{tag: String(element.tagName || '').toLowerCase(), rect: elementRect, text: clean(element.innerText || element.textContent || '', 180)}} : null,
    candidates,
  }};
}})()
"""


def build_select_copy_to_asset_script(params: BrowserAssetPayload | BrowserAssetInternalParams | None = None) -> str:
    payload = dict(params or {})
    point = _normalize_point(payload.get("point"))
    region = _normalize_region(payload.get("region"))
    max_chars = resolve_browser_text_max_chars_from_params(payload)
    return r"""
(() => {
  const requestedPoint = __POINT__;
  const requestedRegion = __REGION__;
  const maxChars = __MAX_CHARS__;
  const clean = (value) => String(value == null ? '' : value).replace(/\r\n/g, '\n').replace(/[ \t]+/g, ' ').trim();
  const minMarker = '... omitted ...';
  const markerFor = (omitted) => `\n... ${omitted} chars omitted ...\n`;
  const truncateMiddle = (value) => {
    const text = clean(value);
    if (!Number.isInteger(maxChars) || maxChars <= 0 || text.length <= maxChars) return text;
    if (maxChars <= minMarker.length) return minMarker.slice(0, maxChars);
    let marker = minMarker;
    let available = maxChars - marker.length;
    while (true) {
      let headChars = Math.ceil(available / 2);
      let tailChars = available - headChars;
      const omitted = Math.max(0, text.length - headChars - tailChars);
      marker = markerFor(omitted);
      const nextAvailable = maxChars - marker.length;
      if (nextAvailable < 0) {
        marker = minMarker;
        available = maxChars - marker.length;
        headChars = Math.ceil(available / 2);
        tailChars = available - headChars;
        const tail = tailChars > 0 ? text.slice(-tailChars) : '';
        return `${text.slice(0, headChars)}${marker}${tail}`;
      }
      if (nextAvailable === available) {
        const tail = tailChars > 0 ? text.slice(-tailChars) : '';
        return `${text.slice(0, headChars)}${marker}${tail}`;
      }
      available = nextAvailable;
    }
  };
  const clamp = (value) => truncateMiddle(value);
  const rectOf = (el) => {
    if (!el || !el.getBoundingClientRect) return null;
    const r = el.getBoundingClientRect();
    if (!Number.isFinite(r.width) || !Number.isFinite(r.height) || r.width <= 0 || r.height <= 0) return null;
    return { x: r.left, y: r.top, width: r.width, height: r.height, left: r.left, top: r.top, right: r.right, bottom: r.bottom };
  };
  const textOfElement = (el) => {
    if (!el) return '';
    const tag = String(el.tagName || '').toLowerCase();
    if ((tag === 'textarea' || tag === 'input') && 'value' in el) return clean(el.value);
    return clean(el.innerText || el.textContent || '');
  };
  const selection = window.getSelection ? String(window.getSelection() || '') : '';
  const selected = clean(selection);
  if (selected) {
    return { ok: true, text: clamp(selected), source: 'window_selection', url: location.href, title: document.title };
  }
  if (requestedRegion) {
    const region = requestedRegion;
    const regionRight = region.x + region.width;
    const regionBottom = region.y + region.height;
    const intersects = (rect) => rect && rect.right >= region.x && rect.left <= regionRight && rect.bottom >= region.y && rect.top <= regionBottom;
    const blocks = [];
    const selectors = 'article,main,section,p,li,pre,code,blockquote,textarea,input,[role="article"],[role="main"],[role="document"],[contenteditable="true"]';
    for (const el of Array.from(document.querySelectorAll(selectors))) {
      const rect = rectOf(el);
      if (!intersects(rect)) continue;
      const text = textOfElement(el);
      if (text) blocks.push({ text, rect });
    }
    const unique = [];
    const seen = new Set();
    for (const item of blocks.sort((a, b) => (a.rect.top - b.rect.top) || (a.rect.left - b.rect.left))) {
      if (seen.has(item.text)) continue;
      seen.add(item.text);
      unique.push(item.text);
    }
    const regionText = clean(unique.join('\n\n'));
    if (regionText) return { ok: true, text: clamp(regionText), source: 'region_text', region, url: location.href, title: document.title };
  }
  if (requestedPoint) {
    let el = document.elementFromPoint(requestedPoint.x, requestedPoint.y);
    let depth = 0;
    while (el && depth < 6) {
      const text = textOfElement(el);
      if (text) return { ok: true, text: clamp(text), source: 'point_element_text', point: requestedPoint, rect: rectOf(el), tag: String(el.tagName || '').toLowerCase(), url: location.href, title: document.title };
      el = el.parentElement;
      depth += 1;
    }
  }
  const active = document.activeElement;
  const activeText = textOfElement(active);
  if (activeText && !['body', 'html'].includes(String(active?.tagName || '').toLowerCase())) {
    return { ok: true, text: clamp(activeText), source: 'active_element_text', rect: rectOf(active), tag: String(active.tagName || '').toLowerCase(), url: location.href, title: document.title };
  }
  const bodyText = clean(document.body && (document.body.innerText || document.body.textContent || ''));
  if (bodyText) return { ok: true, text: clamp(bodyText), source: 'document_text', url: location.href, title: document.title };
  return { ok: false, error: 'No selected or copyable browser text was found', url: location.href, title: document.title };
})()
""".replace("__POINT__", json.dumps(point)).replace("__REGION__", json.dumps(region)).replace("__MAX_CHARS__", json.dumps(max_chars))


__all__ = [
    "build_asset_point_probe_script",
    "build_select_copy_to_asset_script",
]
