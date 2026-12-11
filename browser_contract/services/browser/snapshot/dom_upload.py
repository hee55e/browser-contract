"""Upload-target helpers spliced into the shared browser DOM helper source.

Kept out of ``dom.py`` because that module already exceeds the repository size
budget; the JavaScript below is one fragment of the same helper scope, so every
function here may call ``isVisible``/``selectorOf``/``elementTokenOf`` and is in
turn callable from the resolver and the snapshot walker.

Three rules this fragment owns:

* ``uploadFileInputOf`` follows a label to its control the way Playwright's
  ``setInputFiles`` does, so ``<label for=f>Upload</label>`` fills ``#f``.
* A file input is the only element whose *own* visibility is waived, and only
  for ``upload`` - hidden buttons and hidden text inputs stay rejected.
* Elements that submit a form or navigate are refused before any click, because
  a click on them is a side effect the caller did not ask for.
"""
from __future__ import annotations

from functools import lru_cache

#: Placeholder replaced inside ``_browser_dom_helper_source``.
UPLOAD_HELPERS_PLACEHOLDER = "__UPLOAD_HELPERS__"


@lru_cache(maxsize=1)
def upload_helper_source() -> str:
    """Return the JavaScript fragment for upload target resolution and exposure."""
    return r"""
  function uploadFileInputOf(el) {
    if (!(el instanceof Element)) return null;
    if (el instanceof HTMLInputElement && el.type === 'file') return el;
    const label = el instanceof HTMLLabelElement ? el : (el.closest ? el.closest('label') : null);
    const control = label && label.control;
    return control instanceof HTMLInputElement && control.type === 'file' ? control : null;
  }

  function uploadSoleDescendantFileInput(el) {
    if (!(el instanceof Element) || typeof el.querySelectorAll !== 'function') return null;
    const inputs = Array.from(el.querySelectorAll('input[type="file"]'))
      .filter((input) => !(input.webkitdirectory || input.hasAttribute('webkitdirectory')));
    return inputs.length === 1 ? inputs[0] : null;
  }

  // (a) the input or its label, then (b) the one non-directory file input inside it.
  // Anything else is left to the file-chooser click path in Python.
  function uploadControlFor(el) {
    return uploadFileInputOf(el) || uploadSoleDescendantFileInput(el);
  }

  function uploadClickRefusalFor(el) {
    if (!(el instanceof Element)) return null;
    const tag = el.tagName.toLowerCase();
    if (tag === 'a' && el.hasAttribute('href')) return 'link';
    const type = String(el.getAttribute('type') || '').toLowerCase();
    if (tag === 'input' && (type === 'submit' || type === 'image')) return 'submit';
    if (tag === 'button' && (type === 'submit' || (!type && el.form))) return 'submit';
    return null;
  }

  function uploadControlPayload(input) {
    if (!(input instanceof HTMLInputElement)) return undefined;
    const accept = String(input.getAttribute('accept') || '').trim();
    return {
      element_token: elementTokenOf(input),
      selector: selectorOf(input),
      multiple: Boolean(input.multiple),
      directory: Boolean(input.webkitdirectory || input.hasAttribute('webkitdirectory')),
      disabled: Boolean(input.disabled) || Boolean(input.closest('[inert], [aria-disabled="true"]')),
      accept: accept || undefined,
      hidden: !isVisible(input),
    };
  }

  // upload payloads carry the control alongside the element the caller named, so
  // Python can tell "fill this input directly" from "click this and catch the chooser".
  function withUploadControl(payload, el, target) {
    if (!target || target.upload_target !== true) return payload;
    const control = uploadControlFor(el);
    return {
      ...payload,
      upload_control: control ? uploadControlPayload(control) : undefined,
      upload_click_refusal: uploadClickRefusalFor(el) || undefined,
    };
  }

  function uploadNearestVisibleAncestor(el) {
    let ancestor = el instanceof Element ? el.parentElement : null;
    while (ancestor && !isVisible(ancestor)) ancestor = ancestor.parentElement;
    return ancestor;
  }

  // Built once per snapshot: a hidden file input is listed under the visible
  // element the owner actually sees (a label, a drop zone), never on its own.
  function uploadHiddenFileInputIndex(rootElement) {
    const index = new Map();
    const root = rootElement || document.body || document.documentElement;
    if (!root || typeof root.querySelectorAll !== 'function') return index;
    for (const input of Array.from(root.querySelectorAll('input[type="file"]'))) {
      if (isVisible(input)) continue;
      const ancestor = uploadNearestVisibleAncestor(input);
      if (!ancestor) continue;
      const bucket = index.get(ancestor);
      if (bucket) bucket.push(input); else index.set(ancestor, [input]);
    }
    return index;
  }

  function uploadHiddenFileInputNode(input, depth) {
    const parts = ['file input hidden'];
    if (input.multiple) parts.push('multiple');
    if (input.webkitdirectory || input.hasAttribute('webkitdirectory')) parts.push('directory');
    const accept = String(input.getAttribute('accept') || '').trim();
    if (accept) parts.push('accept=' + accept);
    return {
      depth,
      role: 'button',
      name: '[' + parts.join(', ') + ']',
      selector: selectorOf(input),
      element_token: elementTokenOf(input),
      offscreen: true,
      x: 0,
      y: 0,
      left: 0,
      top: 0,
      right: 0,
      bottom: 0,
      width: 0,
      height: 0,
    };
  }
"""
