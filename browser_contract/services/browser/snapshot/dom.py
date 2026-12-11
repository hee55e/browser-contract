from __future__ import annotations

import json
from functools import lru_cache

from browser_contract.services.browser.snapshot.dom_upload import (
    UPLOAD_HELPERS_PLACEHOLDER,
    upload_helper_source,
)
from browser_contract.contracts.browser import (
    BROWSER_DEFAULT_EXTRACT_LIMIT,
    BROWSER_DEFAULT_TEXT_MAX_CHARS,
    resolve_browser_result_limit,
    resolve_browser_text_max_chars,
)

_INTERACTIVE_ROLES = (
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
)

_CONTENT_ROLES = (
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
)

_STRUCTURAL_ROLES = (
    "application",
    "directory",
    "document",
    "generic",
    "grid",
    "group",
    "ignored",
    "list",
    "menu",
    "menubar",
    "none",
    "presentation",
    "row",
    "rowgroup",
    "table",
    "tablist",
    "toolbar",
    "tree",
    "treegrid",
)


@lru_cache(maxsize=64)
def _browser_dom_helper_source(payload_json: str) -> str:
    return (
        r"""
  const config = __CONFIG_JSON__;
  const interactiveRoles = new Set(config.interactiveRoles);
  const contentRoles = new Set(config.contentRoles);
  const structuralRoles = new Set(config.structuralRoles);
__UPLOAD_HELPERS__

  function isVisible(el) {
    if (!(el instanceof Element)) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 || rect.height > 0 || el.getClientRects().length > 0;
  }

  function textOf(node, maxChars = 140) {
    const raw = (node ?? '').toString().replace(/\s+/g, ' ').trim();
    if (!raw) return undefined;
    return raw.length > maxChars ? `${raw.slice(0, maxChars)}…` : raw;
  }

  function urlOf(node) {
    const raw = (node ?? '').toString().trim();
    return raw || undefined;
  }

  function normalizeVisibleText(raw) {
    const source = (raw ?? '').toString();
    if (!source) return undefined;
    const lines = source
      .replace(/\n\n?/g, '\n')
      .split('\n')
      .map((line) => line.replace(/\s+/g, ' ').trim())
      .filter(Boolean);
    if (!lines.length) return undefined;
    return lines.join('\n');
  }

  function directTextOf(el, maxChars = 140) {
    if (!(el instanceof Element)) return undefined;
    const chunks = [];
    for (const child of Array.from(el.childNodes || [])) {
      if (child.nodeType === Node.TEXT_NODE) {
        chunks.push(child.textContent || '');
      }
    }
    return textOf(chunks.join(' '), maxChars);
  }

  function fullTextOf(el) {
    if (!(el instanceof Element)) return undefined;
    return textOf(el.innerText || el.textContent || '');
  }

  function normalized(value) {
    return textOf(value)?.toLowerCase() || '';
  }

  function textMatches(candidate, query, exact = false) {
    const normalizedCandidate = exact ? (textOf(candidate, Infinity)?.toLowerCase() || '') : normalized(candidate);
    const normalizedQuery = exact ? (textOf(query, Infinity)?.toLowerCase() || '') : normalized(query);
    if (!normalizedCandidate || !normalizedQuery) return false;
    return normalizedCandidate === normalizedQuery || (!exact && normalizedCandidate.includes(normalizedQuery));
  }

  function contextTextOf(el) {
    if (!(el instanceof Element)) return undefined;
    const chunks = [fullTextOf(el)];
    let parent = el.parentElement;
    for (let depth = 0; depth < 3 && parent; depth += 1) {
      chunks.push(directTextOf(parent));
      parent = parent.parentElement;
    }
    if (el.previousElementSibling) chunks.push(fullTextOf(el.previousElementSibling));
    if (el.nextElementSibling) chunks.push(fullTextOf(el.nextElementSibling));
    return textOf(chunks.filter(Boolean).join(' '));
  }

  function deriveRole(el) {
    const explicit = textOf(el.getAttribute('role'));
    if (explicit) return explicit.toLowerCase();
    const tag = el.tagName.toLowerCase();
    if (tag === 'a' && el.hasAttribute('href')) return 'link';
    if (tag === 'button') return 'button';
    if (tag === 'textarea' || (el.isContentEditable && !el.parentElement?.isContentEditable)) return 'textbox';
    if (tag === 'select') return 'combobox';
    if (tag === 'option') return 'option';
    if (tag === 'img') return 'img';
    if (tag === 'label') return uploadFileInputOf(el) ? 'button' : 'label';
    if (tag === 'nav') return 'navigation';
    if (tag === 'main') return 'main';
    if (tag === 'article') return 'article';
    if (tag === 'section') return 'region';
    if (tag === 'form') return 'form';
    if (tag === 'li') return 'listitem';
    if (tag === 'p') return 'paragraph';
    if (tag === 'ul' || tag === 'ol') return 'list';
    if (/^h[1-6]$/.test(tag)) return 'heading';
    if (tag === 'input') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'range') return 'slider';
      if (type === 'number') return 'spinbutton';
      if (type === 'search') return 'searchbox';
      if (type === 'button' || type === 'submit' || type === 'reset' || type === 'file') return 'button';
      return 'textbox';
    }
    return 'generic';
  }

  function deriveName(el, maxChars = 140) {
    const nameTextOf = (value) => textOf(value, maxChars);
    const ariaLabel = nameTextOf(el.getAttribute('aria-label'));
    if (ariaLabel) return ariaLabel;
    const labelledBy = nameTextOf(el.getAttribute('aria-labelledby'));
    if (labelledBy) {
      const parts = labelledBy
        .split(/\s+/)
        .map((id) => document.getElementById(id))
        .filter(Boolean)
        .map((node) => nameTextOf(node.innerText || node.textContent || ''))
        .filter(Boolean);
      if (parts.length) return nameTextOf(parts.join(' '));
    }
    if (el.labels && el.labels.length) {
      for (const label of Array.from(el.labels)) {
        const labelText = nameTextOf(label.innerText || label.textContent || '');
        if (labelText) return labelText;
      }
    }
    const alt = nameTextOf(el.getAttribute('alt'));
    if (alt) return alt;
    const placeholder = nameTextOf(el.getAttribute('placeholder'));
    if (placeholder) return placeholder;
    const directText = directTextOf(el, maxChars);
    if (directText) return directText;
    const tag = el.tagName.toLowerCase();
    const fullText = nameTextOf(el.innerText || el.textContent || '');
    if (fullText && (el.children.length === 0 || /^(a|button|label|option|p|span|h[1-6])$/.test(tag))) {
      return fullText;
    }
    return undefined;
  }

  function deriveValue(el, role) {
    if (el.isContentEditable) return textOf(el.textContent ?? '');
    if (role === 'textbox' || role === 'searchbox' || role === 'combobox' || role === 'spinbutton') {
      return textOf(el.value ?? '');
    }
    if (role === 'checkbox' || role === 'radio' || role === 'switch') {
      return el.checked === true ? 'checked' : 'unchecked';
    }
    return undefined;
  }

  function rawValueOf(el, role) {
    if (!(el instanceof Element)) return undefined;
    // A textbox role does not imply a .value property (contenteditable).
    if (el.isContentEditable) return String(el.textContent ?? '');
    if (role === 'textbox' || role === 'searchbox' || role === 'combobox' || role === 'spinbutton') {
      return String(el.value ?? '');
    }
    if (el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement) {
      return String(el.value ?? '');
    }
    if (el.isContentEditable) {
      return String(el.textContent ?? '');
    }
    return undefined;
  }

  function escapeCss(value) {
    const source = (value ?? '').toString();
    if (!source) return '';
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') return CSS.escape(source);
    return source.replace(/([ !"#$%&'()*+,./:;<=>?@[\\]^`{|}~])/g, '\\$1');
  }

  function inputTypeOf(el) {
    if (!(el instanceof HTMLInputElement)) return undefined;
    return (el.getAttribute('type') || 'text').toLowerCase();
  }

  function isFocusable(el) {
    if (!(el instanceof Element)) return false;
    if (typeof el.tabIndex === 'number' && el.tabIndex >= 0) return true;
    const tag = el.tagName.toLowerCase();
    if (['input', 'select', 'textarea', 'button'].includes(tag)) return !el.hasAttribute('disabled');
    if (tag === 'a' && el.hasAttribute('href')) return true;
    return el.isContentEditable === true;
  }

  function isTextEditable(el, role) {
    if (!(el instanceof Element)) return false;
    if (el instanceof HTMLTextAreaElement || el.isContentEditable) return true;
    if (el instanceof HTMLInputElement) {
      const type = inputTypeOf(el) || 'text';
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'file', 'image', 'range', 'color', 'hidden'].includes(type);
    }
    return role === 'textbox' || role === 'searchbox' || role === 'spinbutton';
  }

  // Snapshot refs need exact page-local node identity. A WeakMap binds a
  // token to the original Element without mutating page DOM or exposing a
  // public selector that a replacement node can inherit.
  function elementTokenRegistry() {
    const root = window.__BROWSER_CONTRACT_ELEMENT_TOKENS__ || (window.__BROWSER_CONTRACT_ELEMENT_TOKENS__ = {
      document_token: `bc-doc-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`,
      next: 1,
      byElement: new WeakMap(),
      byToken: new Map(),
    });
    if (!textOf(root.document_token)) {
      root.document_token = `bc-doc-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    }
    if (!(root.byElement instanceof WeakMap)) root.byElement = new WeakMap();
    if (!(root.byToken instanceof Map)) root.byToken = new Map();
    if (!Number.isInteger(root.next) || root.next < 1) root.next = 1;
    return root;
  }

  function elementTokenOf(el) {
    if (!(el instanceof Element)) return undefined;
    const registry = elementTokenRegistry();
    let token = registry.byElement.get(el);
    if (!token) {
      token = `${registry.document_token}-el-${registry.next++}`;
      registry.byElement.set(el, token);
      registry.byToken.set(token, el);
    }
    return token;
  }

  function elementForToken(token) {
    const normalizedToken = textOf(token);
    if (!normalizedToken) return null;
    const registry = elementTokenRegistry();
    const el = registry.byToken.get(normalizedToken);
    if (!(el instanceof Element) || el.isConnected === false) {
      registry.byToken.delete(normalizedToken);
      return null;
    }
    return el;
  }

  function isUniqueSelectorFor(selector, el) {
    // Attribute shortcuts (e.g. input[name=...]) are only element identities
    // when they match exactly one node; radio/checkbox groups share name.
    try {
      const matches = document.querySelectorAll(selector);
      return matches.length === 1 && matches[0] === el;
    } catch (error) {
      return false;
    }
  }

  function selectorOf(el) {
    if (!(el instanceof Element)) return undefined;
    const tag = el.tagName.toLowerCase();
    if (el.id) {
      const idSelector = `#${escapeCss(el.id)}`;
      if (isUniqueSelectorFor(idSelector, el)) return idSelector;
    }
    for (const [attr, raw] of [
      ['data-testid', el.getAttribute('data-testid')],
      ['data-test', el.getAttribute('data-test')],
      ['aria-label', el.getAttribute('aria-label')],
      ['name', el.getAttribute('name')],
    ]) {
      const value = textOf(raw);
      if (!value) continue;
      const candidate = `${tag}[${attr}=${JSON.stringify(value)}]`;
      if (isUniqueSelectorFor(candidate, el)) return candidate;
    }
    const segments = [];
    let current = el;
    while (current instanceof Element && segments.length < 5) {
      const currentTag = current.tagName.toLowerCase();
      if (current.id) {
        segments.unshift(`#${escapeCss(current.id)}`);
        break;
      }
      let segment = currentTag;
      const parent = current.parentElement;
      if (parent) {
        const sameTagSiblings = Array.from(parent.children || []).filter((child) => child.tagName === current.tagName);
        if (sameTagSiblings.length > 1) {
          segment += `:nth-of-type(${sameTagSiblings.indexOf(current) + 1})`;
        }
      }
      segments.unshift(segment);
      current = parent;
    }
    const positional = segments.join(' > ');
    // A non-unique selector hint is worse than none: downstream ref
    // resolution trusts selector hints and drops the nth disambiguator.
    if (positional && isUniqueSelectorFor(positional, el)) return positional;
    return undefined;
  }

  function checkedOf(el, role) {
    if (!(role === 'checkbox' || role === 'radio' || role === 'switch')) return undefined;
    if ('checked' in el) return Boolean(el.checked);
    const ariaChecked = (el.getAttribute('aria-checked') || '').toLowerCase();
    if (ariaChecked === 'true') return true;
    if (ariaChecked === 'false') return false;
    return undefined;
  }

  function shouldCreateRef(role, name) {
    return interactiveRoles.has(role) || (contentRoles.has(role) && Boolean(name));
  }

  function firstMeaningfulChildText(el, selector) {
    if (!(el instanceof Element)) return undefined;
    const node = el.querySelector(selector);
    return node ? fullTextOf(node) : undefined;
  }

  function activeElementPayload() {
    const el = document.activeElement;
    if (!(el instanceof Element)) {
      return {
        activeElement: undefined,
        activeElementRole: undefined,
        activeElementValue: undefined,
        selectionStart: undefined,
        selectionEnd: undefined,
      };
    }
    let activeElementValue;
    let selectionStart;
    let selectionEnd;
    if ('value' in el) {
      try {
        activeElementValue = String(el.value ?? '');
      } catch (_error) {
        activeElementValue = undefined;
      }
    } else if (el.isContentEditable) {
      activeElementValue = String(el.innerText || el.textContent || '');
    }
    if ('selectionStart' in el && 'selectionEnd' in el) {
      try {
        selectionStart = typeof el.selectionStart === 'number' ? el.selectionStart : undefined;
        selectionEnd = typeof el.selectionEnd === 'number' ? el.selectionEnd : undefined;
      } catch (_error) {
        selectionStart = undefined;
        selectionEnd = undefined;
      }
    }
    return {
      activeElement: textOf(el.getAttribute?.('aria-label')) || textOf(el.id) || textOf(el.tagName?.toLowerCase()) || undefined,
      activeElementRole: deriveRole(el),
      activeElementValue: activeElementValue,
      selectionStart,
      selectionEnd,
    };
  }

  function clickPointOfRect(rect) {
    const docEl = document.documentElement || document.body;
    const viewportWidth = Math.max(1, Math.round(window.innerWidth || docEl?.clientWidth || 0));
    const viewportHeight = Math.max(1, Math.round(window.innerHeight || docEl?.clientHeight || 0));
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    if (viewportWidth <= 1 || viewportHeight <= 1) {
      return {
        x: Math.max(0, Math.round(centerX)),
        y: Math.max(0, Math.round(centerY)),
      };
    }
    const visibleLeft = Math.max(0, Math.min(viewportWidth, rect.left));
    const visibleTop = Math.max(0, Math.min(viewportHeight, rect.top));
    const visibleRight = Math.max(0, Math.min(viewportWidth, rect.right));
    const visibleBottom = Math.max(0, Math.min(viewportHeight, rect.bottom));
    const hasVisibleIntersection = visibleRight > visibleLeft && visibleBottom > visibleTop;
    const rawX = hasVisibleIntersection ? (visibleLeft + visibleRight) / 2 : centerX;
    const rawY = hasVisibleIntersection ? (visibleTop + visibleBottom) / 2 : centerY;
    return {
      x: Math.max(0, Math.min(viewportWidth - 1, Math.round(rawX))),
      y: Math.max(0, Math.min(viewportHeight - 1, Math.round(rawY))),
      // Outside the viewport x/y are clamped to its edge and would hit another element.
      offscreen: !hasVisibleIntersection,
    };
  }

  const SELECT_OPTION_LIMIT = 25;

  // Native <option>s have no box of their own, so the select line carries them:
  // `select` takes exact option values, and these are the values it accepts.
  function selectOptionsOf(el) {
    if (!(el instanceof HTMLSelectElement)) return undefined;
    const all = Array.from(el.options);
    return {
      total: all.length,
      multiple: el.multiple || undefined,
      items: all.slice(0, SELECT_OPTION_LIMIT).map((option) => ({
        label: textOf(option.label || option.textContent || '') || '',
        value: String(option.value ?? ''),
        selected: option.selected || undefined,
        disabled: (option.disabled || Boolean(option.closest('optgroup:disabled'))) || undefined,
      })),
    };
  }

  function buildElementPayload(el) {
    const role = deriveRole(el);
    const name = deriveName(el);
    const value = deriveValue(el, role);
    const description = textOf(el.getAttribute('aria-description') || el.getAttribute('title') || '');
    const rect = el.getBoundingClientRect();
    const clickPoint = clickPointOfRect(rect);
    const href = urlOf(el.getAttribute('href'));
    const src = urlOf(
      el.currentSrc ||
      (el instanceof HTMLImageElement ? el.src : '') ||
      (el instanceof HTMLVideoElement ? el.currentSrc || el.src : '') ||
      el.getAttribute('src') ||
      el.getAttribute('poster')
    );
    const inputType = inputTypeOf(el);
    return {
      role,
      name,
      value,
      raw_value: rawValueOf(el, role),
      checked: checkedOf(el, role),
      description,
      text: fullTextOf(el),
      context_text: contextTextOf(el),
      tag: el.tagName.toLowerCase(),
      tag_name: el.tagName.toLowerCase(),
      selector: selectorOf(el),
      element_token: elementTokenOf(el),
      href,
      src,
      input_type: inputType,
      is_content_editable: Boolean(el.isContentEditable),
      is_focusable: isFocusable(el),
      is_text_editable: isTextEditable(el, role),
      disabled: Boolean((el.disabled ?? false) || (el.getAttribute('aria-disabled') || '').toLowerCase() === 'true'),
      x: clickPoint.x,
      y: clickPoint.y,
      offscreen: clickPoint.offscreen,
      left: Math.round(rect.left),
      top: Math.round(rect.top),
      right: Math.round(rect.right),
      bottom: Math.round(rect.bottom),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  }

  function collectSnapshotNodes(rootElement) {
    const nodes = [];
    let scanned = 0;
    const hiddenFileInputs = uploadHiddenFileInputIndex(rootElement);

    function visit(el, semanticDepth, domDepth) {
      if (!(el instanceof Element)) return;
      if (nodes.length >= config.nodeLimit) return;
      if (semanticDepth > config.maxDepth) return;
      if (domDepth > config.maxDomDepth) return;
      // A non-rendered box is not necessarily a non-rendered subtree:
      // display:contents has no box, and visibility can be restored by a child.
      // display:none, unlike those cases, suppresses the entire subtree.
      if (window.getComputedStyle(el)?.display === 'none') return;
      const visible = isVisible(el);
      scanned += 1;

      if (visible && (el.localName === 'iframe' || el.localName === 'frame')) {
        // The frame document is read by the runtime in that frame; children of the
        // owner element are only fallback content.
        const payload = buildElementPayload(el);
        nodes.push({
          depth: semanticDepth,
          role: 'iframe',
          name: textOf(el.getAttribute('title') || el.getAttribute('aria-label') || el.getAttribute('name') || ''),
          frame_owner: true,
          selector: payload.selector,
          element_token: payload.element_token,
          x: payload.x,
          y: payload.y,
          left: payload.left,
          top: payload.top,
          right: payload.right,
          bottom: payload.bottom,
          width: payload.width,
          height: payload.height,
        });
        return;
      }

      const role = deriveRole(el);
      const name = deriveName(el);
      // Snapshot is readable evidence, not a password-value export.
      const value = inputTypeOf(el) === 'password' ? undefined : deriveValue(el, role);
      const description = textOf(el.getAttribute('aria-description') || el.getAttribute('title') || '');
      const interactive = interactiveRoles.has(role);
      const meaningfulContent = contentRoles.has(role) && Boolean(name);
      const semanticSignal = interactive || meaningfulContent || Boolean(name || value || description);
      const compactSkip = config.compact && structuralRoles.has(role) && !name;

      const shouldInclude = visible && !compactSkip && (
        interactive ||
        meaningfulContent ||
        (!config.interactiveOnly && (name || value || description))
      );

      if (shouldInclude) {
        const payload = buildElementPayload(el);
        nodes.push({
          depth: semanticDepth,
          role,
          name,
          value,
          description,
          options: selectOptionsOf(el),
          offscreen: payload.offscreen || undefined,
          selector: payload.selector,
          element_token: payload.element_token,
          x: payload.x,
          y: payload.y,
          left: payload.left,
          top: payload.top,
          right: payload.right,
          bottom: payload.bottom,
          width: payload.width,
          height: payload.height,
        });
        if (nodes.length >= config.nodeLimit) return;
      }

      const childSemanticDepth = semanticDepth + (shouldInclude ? 1 : 0);
      for (const input of hiddenFileInputs.get(el) || []) {
        nodes.push(uploadHiddenFileInputNode(input, childSemanticDepth));
        if (nodes.length >= config.nodeLimit) return;
      }

      for (const child of Array.from(el.children || [])) {
        visit(child, childSemanticDepth, domDepth + 1);
        if (nodes.length >= config.nodeLimit) return;
      }
    }

    visit(rootElement || document.body || document.documentElement, 0, 0);
    return { nodes, scanned };
  }

  function resolveRefTarget(role, name, nth) {
    const matches = [];

    function visit(el) {
      if (!(el instanceof Element)) return false;
      if (!isVisible(el)) return false;
      const derivedRole = deriveRole(el);
      const derivedName = deriveName(el);
      if (shouldCreateRef(derivedRole, derivedName) && derivedRole === role && (derivedName || '') === (name || '')) {
        matches.push(el);
      }
      for (const child of Array.from(el.children || [])) {
        visit(child);
      }
      return false;
    }

    visit(document.body || document.documentElement);
    return matches[nth] || null;
  }

  function matchesTarget(el, target) {
    if (!(el instanceof Element)) return false;
    if (!isVisible(el) && !(target.upload_target === true && uploadFileInputOf(el) === el)) return false;
    if (target.selector && !el.matches(target.selector)) return false;
    const payload = buildElementPayload(el);
    if (target.role && payload.role !== normalized(target.role)) return false;
    const exact = target.exact === true;
    let name = exact ? deriveName(el, Infinity) : payload.name;
    // Hidden file snapshot labels describe the upload control, not its ARIA
    // name. Recompute that same label only for an exact-token upload; all
    // other semantic checks and stale-token rejection remain unchanged.
    if (target.element_token && target.upload_target === true && !isVisible(el) && uploadFileInputOf(el) === el) {
      const uploadName = uploadHiddenFileInputNode(el, 0).name;
      if (target.name === uploadName) name = uploadName;
    }
    const text = exact ? (el.innerText || el.textContent || '') : payload.text;
    if (target.name && !textMatches(name, target.name, exact)) return false;
    if (target.text && !(textMatches(text, target.text, exact) || textMatches(name, target.text, exact))) return false;
    if (target.near_text && !textMatches(payload.context_text, target.near_text)) return false;
    return true;
  }

  function stabilizeTargetViewportPosition(el) {
    if (!(el instanceof Element)) return;
    // An already hit-testable center needs no scrolling. Centering it anyway
    // scrolls overflow:hidden ancestors (e.g. a canvas root), whose
    // scroll handler can reset them before native input consumes our geometry.
    // This is only a scroll admission check; normal enabled/hit guards still run.
    const currentRect = el.getBoundingClientRect();
    const currentX = currentRect.left + currentRect.width / 2;
    const currentY = currentRect.top + currentRect.height / 2;
    if (currentRect.width > 0 && currentRect.height > 0 &&
        currentX >= 0 && currentX < window.innerWidth && currentY >= 0 && currentY < window.innerHeight) {
      let currentHit = document.elementFromPoint(currentX, currentY);
      while (currentHit?.shadowRoot?.elementFromPoint) {
        const inner = currentHit.shadowRoot.elementFromPoint(currentX, currentY);
        if (!inner || inner === currentHit) break;
        currentHit = inner;
      }
      if (currentHit === el || (currentHit && el.contains(currentHit))) return;
    }
    try {
      el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    } catch (_error) {
      try { el.scrollIntoView(); } catch (_nested) {}
    }
    const docEl = document.documentElement || document.body;
    const viewportWidth = Math.max(1, Math.round(window.innerWidth || docEl?.clientWidth || 0));
    const viewportHeight = Math.max(1, Math.round(window.innerHeight || docEl?.clientHeight || 0));
    const needsViewportCorrection = () => {
      const rect = el.getBoundingClientRect();
      const centerX = rect.left + rect.width / 2;
      const centerY = rect.top + rect.height / 2;
      return centerX < 0 || centerX > viewportWidth - 1 || centerY < 0 || centerY > viewportHeight - 1;
    };
    if (!needsViewportCorrection()) return;
    const rect = el.getBoundingClientRect();
    const scrollX = Number(window.scrollX || docEl?.scrollLeft || 0);
    const scrollY = Number(window.scrollY || docEl?.scrollTop || 0);
    const absoluteCenterX = scrollX + rect.left + rect.width / 2;
    const absoluteCenterY = scrollY + rect.top + rect.height / 2;
    const nextLeft = Math.max(0, Math.round(absoluteCenterX - viewportWidth / 2));
    const nextTop = Math.max(0, Math.round(absoluteCenterY - viewportHeight / 2));
    try {
      window.scrollTo({ left: nextLeft, top: nextTop, behavior: 'instant' });
    } catch (_error) {
      window.scrollTo(nextLeft, nextTop);
    }
  }

  // Pointer input lands at the target's viewport point, so the target is scrolled
  // into view and must be the element hit there. Clicks also require it enabled;
  // hover and raw pointer input do not (Playwright's hover/click actionability).
  function pointerActionabilityError(el, target) {
    const requireClick = target.require_click_actionability === true;
    if (!requireClick && target.require_pointer_actionability !== true) return null;
    const failure = (reason) => ({
      ok: false, error: `Browser ${requireClick ? 'click' : 'pointer'} target is not actionable: ${reason}`,
      error_code: 'browser_target_not_actionable', reason, input_dispatched: false,
      side_effect_started: false,
    });
    if (requireClick) {
      if (el.matches(':disabled')) return failure('disabled');
      for (let current = el; current; current = current.parentElement) {
        if (current.getAttribute('aria-disabled')?.toLowerCase() === 'true' || current.hasAttribute('inert')) {
          return failure('disabled');
        }
      }
    }
    stabilizeTargetViewportPosition(el);
    const point = buildElementPayload(el);
    let hit = document.elementFromPoint(point.x, point.y);
    while (hit?.shadowRoot?.elementFromPoint) {
      const inner = hit.shadowRoot.elementFromPoint(point.x, point.y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    if (!hit || !(hit === el || el.contains(hit))) {
      // Bounded, read-only hit-test evidence; never force or dispatch through it.
      const describe = (node) => node ? {
        tag: String(node.localName || '').slice(0, 40),
        id: String(node.id || '').slice(0, 120),
        role: String(node.getAttribute?.('role') || '').slice(0, 60),
      } : null;
      return {
        ...failure('pointer_intercepted'),
        interception: {
          point: {x: point.x, y: point.y, coordinate_space: 'dom_client'},
          target: {...describe(el), selector: point.selector},
          blocker: describe(hit),
        },
        recovery: {safe_retry: true, next_action: 'inspect_blocker_then_retry',
          hint: 'Inspect or dismiss the overlay, or wait for it to leave; take a fresh snapshot before retrying. Do not force-click.'},
      };
    }
    return null;
  }

  function collectSemanticTargetMatches(target) {
    const matches = [];
    let order = 0;
    const shouldRankBySpecificText = !target.selector && (target.text || target.name);
    const queryText = normalized(target.text || target.name || '');
    function semanticMatchScore(el, depth) {
      const payload = buildElementPayload(el);
      const payloadName = normalized(payload.name);
      const payloadText = normalized(payload.text);
      const exactTextScore = queryText && (payloadName === queryText || payloadText === queryText) ? 1 : 0;
      const area = Math.max(1, Number(payload.width || 0)) * Math.max(1, Number(payload.height || 0));
      return { exactTextScore, depth, area };
    }
    function visit(el, depth = 0) {
      if (!(el instanceof Element)) return;
      if (matchesTarget(el, target)) {
        const score = semanticMatchScore(el, depth);
        matches.push({ el, order: order++, ...score });
      }
      for (const child of Array.from(el.children || [])) {
        visit(child, depth + 1);
      }
    }

    visit(document.body || document.documentElement);
    if (shouldRankBySpecificText) {
      matches.sort((a, b) =>
        (b.exactTextScore - a.exactTextScore) ||
        (b.depth - a.depth) ||
        (a.area - b.area) ||
        (a.order - b.order)
      );
    }
    return matches;
  }

  function resolveSemanticTarget(target, focusTarget) {
    if (target.element_token) {
      const exact = elementForToken(target.element_token);
      if (!(exact instanceof Element)) {
        return {
          ok: false,
          error: 'Snapshot ref element is stale or was replaced; run browser.snapshot again',
          error_code: 'browser_snapshot_ref_stale',
          side_effect_started: false,
          match_count: 0,
          target,
        };
      }
      if (!matchesTarget(exact, target)) {
        return {
          ok: false,
          error: 'Snapshot ref element no longer matches its captured semantic target; run browser.snapshot again',
          error_code: 'browser_snapshot_ref_stale',
          side_effect_started: false,
          match_count: 0,
          target,
        };
      }
      const pointerError = pointerActionabilityError(exact, target);
      if (pointerError) return pointerError;
      if (focusTarget) {
        stabilizeTargetViewportPosition(exact);
        try { exact.focus?.({ preventScroll: true }); } catch (_error) { try { exact.focus?.(); } catch (_nested) {} }
        stabilizeTargetViewportPosition(exact);
      } else if (target.scroll_into_view === true) {
        stabilizeTargetViewportPosition(exact);
      }
      const activeMatched = document.activeElement === exact || exact.contains(document.activeElement);
      return withUploadControl({ ok: true, match_count: 1, active_matched: activeMatched, ...buildElementPayload(exact) }, exact, target);
    }
    const matches = collectSemanticTargetMatches(target);
    const nth = Math.max(0, Number(target.nth || 0));
    const resolved = matches[nth]?.el;
    if (!resolved) {
      return {
        ok: false,
        error: target.upload_target === true ? `No element matched target` : `No visible element matched target`,
        target,
        match_count: matches.length,
      };
    }
    // Keep ambiguous requests side-effect free; Python owns their typed rejection.
    if (matches.length === 1 || target.nth != null) {
      const pointerError = pointerActionabilityError(resolved, target);
      if (pointerError) return pointerError;
    }
    if (focusTarget) {
      stabilizeTargetViewportPosition(resolved);
      try {
        resolved.focus?.({ preventScroll: true });
      } catch (_error) {
        try { resolved.focus?.(); } catch (_nested) {}
      }
      stabilizeTargetViewportPosition(resolved);
    } else if (target.scroll_into_view === true) {
      stabilizeTargetViewportPosition(resolved);
    }
    const activeMatched = document.activeElement === resolved || resolved.contains(document.activeElement);
    return withUploadControl({
      ok: true,
      match_count: matches.length,
      active_matched: activeMatched,
      ...buildElementPayload(resolved),
    }, resolved, target);
  }

  function collectVisibleMedia(limit) {
    const items = [];
    const seen = new Set();
    const candidates = document.querySelectorAll('img,video,canvas,picture,[role="img"]');
    for (const candidate of Array.from(candidates)) {
      if (!(candidate instanceof Element) || !isVisible(candidate)) continue;
      const payload = buildElementPayload(candidate);
      if (!payload.src && !payload.name && !payload.text) continue;
      const key = payload.src || `${payload.role}|${payload.name || ''}|${payload.x}|${payload.y}`;
      if (seen.has(key)) continue;
      seen.add(key);
      items.push({
        kind: 'media',
        title: payload.name,
        text: payload.text,
        role: payload.role,
        src: payload.src,
        href: payload.href,
        x: payload.x,
        y: payload.y,
        width: payload.width,
        height: payload.height,
      });
      if (items.length >= limit) break;
    }
    return items.sort((left, right) => left.y - right.y || left.x - right.x);
  }

  function collectCards(limit) {
    const selector = 'article,[role="article"],li,[role="listitem"],figure,section,a,button,div';
    const items = [];
    const seen = new Set();
    for (const candidate of Array.from(document.querySelectorAll(selector))) {
      if (!(candidate instanceof Element) || !isVisible(candidate)) continue;
      const payload = buildElementPayload(candidate);
      const mediaCount = candidate.querySelectorAll('img,video,canvas,picture,[role="img"]').length;
      const title =
        firstMeaningfulChildText(candidate, 'h1,h2,h3,h4,h5,h6,[role="heading"],strong,b') ||
        payload.name;
      const text = payload.text;
      const area = payload.width * payload.height;
      if (area < 2400) continue;
      if (!title && !text && mediaCount === 0) continue;
      const key = `${title || ''}|${payload.x}|${payload.y}|${payload.width}|${payload.height}`;
      if (seen.has(key)) continue;
      seen.add(key);
      items.push({
        kind: 'card',
        role: payload.role,
        title,
        text,
        media_count: mediaCount,
        href: payload.href,
        x: payload.x,
        y: payload.y,
        width: payload.width,
        height: payload.height,
      });
      if (items.length >= limit) break;
    }
    return items.sort((left, right) => left.y - right.y || left.x - right.x);
  }

  function cleanExtractedText(raw) {
    const normalizedText = textOf(raw || '');
    if (!normalizedText) return undefined;
    const lowered = normalizedText.toLowerCase();
    const blockedFragments = [
      'window.__oai_loghtml',
      'window.__',
      'self.__next',
      '__next_data__',
      'hydrate(',
      '<script',
      '</script>',
      'javascript:',
    ];
    if (blockedFragments.some((fragment) => lowered.includes(fragment))) return undefined;
    if (/^(window|self|document)\.__/.test(lowered)) return undefined;
    return normalizedText;
  }

  function elementDepth(el) {
    let depth = 0;
    let current = el?.parentElement || null;
    while (current) {
      depth += 1;
      current = current.parentElement;
    }
    return depth;
  }

  function collectReadableTextBlocks(limit) {
    const selector = [
      'main',
      'article',
      '[role="main"]',
      '[role="article"]',
      'section',
      '[role="region"]',
      '[aria-live]',
      'pre',
      'blockquote',
      'p',
      'li',
      'div',
    ].join(',');
    const candidates = [];
    for (const candidate of Array.from(document.querySelectorAll(selector))) {
      if (!(candidate instanceof Element) || !isVisible(candidate)) continue;
      const payload = buildElementPayload(candidate);
      const text = cleanExtractedText(payload.text || '');
      if (!text) continue;
      const childTextLength = Array.from(candidate.children || []).reduce((total, child) => total + String(child.innerText || child.textContent || '').replace(/\s+/g, ' ').trim().length, 0);
      const ownLength = text.length;
      const tag = payload.tag || candidate.tagName.toLowerCase();
      const role = payload.role || deriveRole(candidate);
      const heading = firstMeaningfulChildText(candidate, 'h1,h2,h3,h4,h5,h6,[role="heading"],strong,b');
      const area = payload.width * payload.height;
      const isSpecificTextContainer = ['article', 'blockquote', 'code', 'pre', 'li', 'p'].includes(tag) || ['article', 'heading', 'listitem'].includes(role);
      const density = ownLength - Math.min(childTextLength, ownLength);
      if (!isSpecificTextContainer && ownLength < 40) continue;
      if (area < 1200 && ownLength < 24) continue;
      if (!isSpecificTextContainer && density < 12 && ownLength < 120) continue;
      candidates.push({
        kind: 'text',
        role,
        tag,
        title: heading || payload.name,
        text,
        href: payload.href,
        x: payload.x,
        y: payload.y,
        width: payload.width,
        height: payload.height,
        depth: elementDepth(candidate),
        score: ownLength + Math.min(Math.max(area / 800, 0), 120),
        element: candidate,
      });
    }
    candidates.sort((left, right) => right.depth - left.depth || right.score - left.score || left.y - right.y || left.x - right.x);
    const items = [];
    const seen = new Set();
    const acceptedElements = [];
    let acceptedCount = 0;
    let acceptedTextChars = 0;
    for (const candidate of candidates) {
      const key = `${candidate.text}|${candidate.x}|${candidate.y}`;
      if (seen.has(key)) continue;
      if (acceptedElements.some((descendant) => candidate.element?.contains?.(descendant))) continue;
      seen.add(key);
      acceptedElements.push(candidate.element);
      acceptedCount += 1;
      const { element: _element, ...publicCandidate } = candidate;
      acceptedTextChars += (acceptedCount > 1 ? 2 : 0) + String(publicCandidate.text || '').length;
      if (items.length < limit) items.push(publicCandidate);
    }
    if (!items.length) {
      const body = document.body || document.documentElement;
      const bodyText = cleanExtractedText(body?.innerText || body?.textContent || '');
      if (bodyText) {
        items.push({
          kind: 'text',
          role: 'document',
          tag: body?.tagName?.toLowerCase() || 'body',
          title: document.title || null,
          text: bodyText,
          href: null,
          x: 0,
          y: 0,
          width: Math.round(window.innerWidth || 0),
          height: Math.round(window.innerHeight || 0),
          depth: 0,
          score: bodyText.length,
        });
        acceptedCount = 1;
        acceptedTextChars = bodyText.length;
      }
    }
    const returnedTextChars = items.map((item) => String(item.text || '')).join('\n\n').length;
    return {
      items: items.sort((left, right) => left.y - right.y || left.x - right.x),
      total_count: acceptedCount,
      truncated: acceptedCount > items.length,
      total_text_chars: acceptedTextChars,
      returned_text_chars: returnedTextChars,
      omitted_text_chars: Math.max(0, acceptedTextChars - returnedTextChars),
    };
  }

  function collectVisibleBodyText() {
    const body = document.body || document.documentElement;
    const text = normalizeVisibleText(body?.innerText || body?.textContent || '') || '';
    const lines = text ? text.split('\n').map((line) => line.trim()).filter(Boolean) : [];
    return {
      text,
      lines,
      items: lines.map((line, index) => {
        return { kind: 'visible_text_line', text: line, index };
      }),
    };
  }

  function latestMeaningfulItem(textItems, mediaItems) {
    const merged = [...textItems, ...mediaItems];
    merged.sort((left, right) => right.y - left.y || right.x - left.x);
    return merged[0] || null;
  }

  function textBounds(value, maxChars) {
    const text = String(value || '');
    const limit = Math.max(1, Number(maxChars || 12000));
    if (text.length <= limit) {
      return {
        text,
        truncated: false,
        total_chars: text.length,
        returned_chars: text.length,
        omitted_chars: 0,
        max_chars: limit,
      };
    }
    const minMarker = '... omitted ...';
    if (limit <= minMarker.length) {
      const bounded = minMarker.slice(0, limit);
      return {
        text: bounded,
        truncated: true,
        total_chars: text.length,
        returned_chars: bounded.length,
        omitted_chars: Math.max(0, text.length - bounded.length),
        max_chars: limit,
      };
    }
    let marker = minMarker;
    let available = limit - marker.length;
    let head = 0;
    let tail = 0;
    while (true) {
      head = Math.ceil(available / 2);
      tail = Math.max(0, available - head);
      marker = `\n... ${Math.max(0, text.length - head - tail)} chars omitted ...\n`;
      const nextAvailable = limit - marker.length;
      if (nextAvailable < 0) {
        marker = minMarker;
        available = limit - marker.length;
        head = Math.ceil(available / 2);
        tail = Math.max(0, available - head);
        break;
      }
      if (nextAvailable === available) break;
      available = nextAvailable;
    }
    const bounded = `${text.slice(0, head)}${marker}${tail ? text.slice(-tail) : ''}`;
    return {
      text: bounded,
      truncated: true,
      total_chars: text.length,
      returned_chars: bounded.length,
      omitted_chars: Math.max(0, text.length - head - tail),
      max_chars: limit,
    };
  }

  function boundedText(value, maxChars) {
    return textBounds(value, maxChars).text;
  }

  function boundedTextItem(item, maxChars) {
    if (!item || typeof item !== 'object') return item;
    const next = { ...item };
    let itemTruncated = false;
    let itemTotalChars = 0;
    let itemReturnedChars = 0;
    let itemOmittedChars = 0;
    for (const key of ['content', 'excerpt', 'text', 'markdown']) {
      if (typeof next[key] !== 'string') continue;
      const bounds = textBounds(next[key], maxChars);
      next[key] = bounds.text;
      itemTruncated = itemTruncated || bounds.truncated;
      itemTotalChars = Math.max(itemTotalChars, bounds.total_chars);
      itemReturnedChars = Math.max(itemReturnedChars, bounds.returned_chars);
      itemOmittedChars = Math.max(itemOmittedChars, bounds.omitted_chars);
    }
    if (itemTruncated) {
      next.truncated = true;
      next.total_chars = itemTotalChars;
      next.returned_chars = itemReturnedChars;
      next.omitted_chars = itemOmittedChars;
      next.max_chars = Math.max(1, Number(maxChars || 12000));
    }
    return next;
  }

  // --- primary reading projection (extract text/markdown) ------------------
  // The 140-char helpers above stay as they are: they feed element payloads and
  // find() matching, where a long string is noise. Reading the page is a
  // different job and gets its own functions.
  const PRIMARY_ROOT_SELECTORS = ['main', '[role="main"]', 'article', '[role="article"]'];
  const PRIMARY_MARKDOWN_BLOCK_SELECTOR = 'h1,h2,h3,h4,h5,h6,p,pre,blockquote,li,table,figcaption,dt,dd';
  // A wrapper that holds less than a quarter of the page is a layout shell, not
  // the article; falling back to the body is better than returning a fragment.
  const PRIMARY_ROOT_MIN_SHARE = 0.25;

  function elementTextLength(el) {
    if (!(el instanceof Element)) return 0;
    return String(el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().length;
  }

  function primaryReadingRoot() {
    const body = document.body || document.documentElement;
    const bodyChars = elementTextLength(body);
    let best = null;
    let bestSelector = null;
    let bestChars = 0;
    for (const selector of PRIMARY_ROOT_SELECTORS) {
      for (const candidate of Array.from(document.querySelectorAll(selector))) {
        if (!(candidate instanceof Element) || !isVisible(candidate)) continue;
        const chars = elementTextLength(candidate);
        if (chars > bestChars) {
          best = candidate;
          bestSelector = selector;
          bestChars = chars;
        }
      }
      if (best) break;
    }
    if (!best || bestChars < bodyChars * PRIMARY_ROOT_MIN_SHARE) {
      return {
        root: body,
        selector: 'body',
        root_text_chars: bodyChars,
        body_text_chars: bodyChars,
        fallback_from: best ? bestSelector : null,
      };
    }
    return {
      root: best,
      selector: bestSelector,
      root_text_chars: bestChars,
      body_text_chars: bodyChars,
      fallback_from: null,
    };
  }

  function headBounds(value, maxChars) {
    const text = String(value || '');
    const limit = Math.max(1, Number(maxChars || 12000));
    if (text.length <= limit) {
      return { text, truncated: false, total_chars: text.length, returned_chars: text.length, omitted_chars: 0, max_chars: limit };
    }
    let marker = `\n... ${text.length - limit} more chars ...`;
    let head = Math.max(0, limit - marker.length);
    const boundary = text.lastIndexOf('\n', head);
    if (boundary > 0 && boundary > head * 0.6) head = boundary;
    marker = `\n... ${text.length - head} more chars ...`;
    while (head > 0 && head + marker.length > limit) {
      head = Math.max(0, limit - marker.length);
      marker = `\n... ${text.length - head} more chars ...`;
    }
    const bounded = `${text.slice(0, head)}${marker}`;
    return {
      text: bounded,
      truncated: true,
      total_chars: text.length,
      returned_chars: bounded.length,
      omitted_chars: text.length - head,
      max_chars: limit,
    };
  }

  function primaryFrameCount(root) {
    if (!(root instanceof Element) && !(root instanceof Document)) return 0;
    try {
      return Array.from(root.querySelectorAll('iframe,frame')).length;
    } catch (error) {
      return 0;
    }
  }

  function collectPrimaryText(maxChars) {
    const picked = primaryReadingRoot();
    // innerText is the browser's own rendered-order, visibility-aware reading of
    // the page (shadow content included); it is the honest source here.
    const raw = normalizeVisibleText(picked.root?.innerText || picked.root?.textContent || '') || '';
    const bounds = headBounds(raw, maxChars);
    return {
      ...bounds,
      root: picked.selector,
      root_text_chars: picked.root_text_chars,
      page_text_chars: picked.body_text_chars,
      root_fallback_from: picked.fallback_from,
      frames_skipped: primaryFrameCount(picked.root),
    };
  }

  function primaryInlineText(el) {
    return String(el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  }

  function primaryListMarker(li) {
    const parent = li.parentElement;
    const ordered = parent && parent.tagName && parent.tagName.toLowerCase() === 'ol';
    let depth = 0;
    let ancestor = parent;
    while (ancestor && depth < 6) {
      const tag = ancestor.tagName ? ancestor.tagName.toLowerCase() : '';
      if (tag !== 'ul' && tag !== 'ol') break;
      ancestor = ancestor.parentElement?.closest?.('ul,ol') || null;
      depth += 1;
    }
    const indent = '  '.repeat(Math.max(0, depth - 1));
    if (!ordered) return `${indent}- `;
    const index = Array.from(parent.children || []).filter((child) => child.tagName?.toLowerCase() === 'li').indexOf(li) + 1;
    return `${indent}${index || 1}. `;
  }

  function primaryTableMarkdown(table) {
    const rows = Array.from(table.querySelectorAll('tr')).filter((row) => isVisible(row));
    if (!rows.length) return '';
    const lines = [];
    rows.forEach((row, rowIndex) => {
      const cells = Array.from(row.children || [])
        .filter((cell) => ['td', 'th'].includes(cell.tagName?.toLowerCase()))
        .map((cell) => primaryInlineText(cell).replace(/\|/g, '\\|'));
      if (!cells.length) return;
      lines.push(`| ${cells.join(' | ')} |`);
      if (rowIndex === 0) lines.push(`| ${cells.map(() => '---').join(' | ')} |`);
    });
    return lines.join('\n');
  }

  function primaryBlockMarkdown(el) {
    const tag = el.tagName.toLowerCase();
    if (/^h[1-6]$/.test(tag)) {
      const text = primaryInlineText(el);
      return text ? `${'#'.repeat(Number(tag.slice(1)))} ${text}` : '';
    }
    if (tag === 'pre') {
      const code = String(el.innerText || el.textContent || '').replace(/\s+$/, '');
      return code ? `\`\`\`\n${code}\n\`\`\`` : '';
    }
    if (tag === 'blockquote') {
      const text = primaryInlineText(el);
      return text ? `> ${text}` : '';
    }
    if (tag === 'table') return primaryTableMarkdown(el);
    if (tag === 'li') {
      const text = primaryInlineText(el);
      return text ? `${primaryListMarker(el)}${text}` : '';
    }
    if (tag === 'dt') {
      const text = primaryInlineText(el);
      return text ? `**${text}**` : '';
    }
    const text = primaryInlineText(el);
    return text || '';
  }

  function collectPrimaryMarkdown(maxChars) {
    const picked = primaryReadingRoot();
    const root = picked.root;
    const blocks = [];
    const emitted = [];
    for (const el of Array.from(root ? root.querySelectorAll(PRIMARY_MARKDOWN_BLOCK_SELECTOR) : [])) {
      if (!(el instanceof Element) || !isVisible(el)) continue;
      // Document order puts an ancestor first; a block already inside an emitted
      // block would repeat the same words.
      if (emitted.some((ancestor) => ancestor.contains(el))) continue;
      const line = primaryBlockMarkdown(el);
      if (!line) continue;
      emitted.push(el);
      blocks.push(line);
    }
    let markdown = blocks.join('\n\n');
    if (!markdown) {
      markdown = normalizeVisibleText(root?.innerText || root?.textContent || '') || '';
    }
    const bounds = headBounds(markdown, maxChars);
    return {
      ...bounds,
      root: picked.selector,
      block_count: blocks.length,
      root_text_chars: picked.root_text_chars,
      page_text_chars: picked.body_text_chars,
      root_fallback_from: picked.fallback_from,
      frames_skipped: primaryFrameCount(root),
    };
  }

  function primaryReadingResult(kind, primary, method) {
    return {
      ok: true,
      kind,
      content: primary.text || null,
      excerpt: primary.text || null,
      text: primary.text || null,
      count: primary.text ? 1 : 0,
      truncated: primary.truncated,
      method,
      root: primary.root,
      root_fallback_from: primary.root_fallback_from,
      page_text_chars: primary.page_text_chars,
      frames_skipped: primary.frames_skipped,
      full_text_chars: primary.total_chars,
      returned_text_chars: primary.returned_chars,
      omitted_text_chars: primary.omitted_chars,
      stats: {
        method,
        total_chars: primary.total_chars,
        returned_chars: primary.returned_chars,
        omitted_chars: primary.omitted_chars,
        max_chars: primary.max_chars,
        content_truncated: primary.truncated,
        root: primary.root,
        root_text_chars: primary.root_text_chars,
        page_text_chars: primary.page_text_chars,
      },
    };
  }

  function extractStructured(kind, limit, maxChars) {
    const resolvedLimit = Math.max(1, Number(limit || 8));
    if (kind === 'visible_media') {
      const items = collectVisibleMedia(resolvedLimit);
      return { ok: true, kind, items, count: items.length };
    }
    if (kind === 'cards') {
      const items = collectCards(resolvedLimit);
      return { ok: true, kind, items, count: items.length };
    }
    if (kind === 'visible_text') {
      const visible = collectVisibleBodyText();
      const bounds = textBounds(visible.text, maxChars);
      const items = visible.items.slice(0, resolvedLimit).map((item) => boundedTextItem(item, maxChars));
      return {
        ok: true,
        kind,
        content: bounds.text,
        excerpt: bounds.text,
        text: bounds.text,
        items,
        count: visible.lines.length,
        items_count: visible.lines.length,
        returned_count: visible.lines.length,
        returned_item_count: items.length,
        items_returned_count: items.length,
        truncated: bounds.truncated,
        items_truncated: items.length < visible.items.length,
        full_text_chars: bounds.total_chars,
        returned_text_chars: bounds.returned_chars,
        omitted_text_chars: bounds.omitted_chars,
        method: 'dom_body_inner_text',
        coverage: 'visible_body_inner_text',
        stats: {
          total_chars: bounds.total_chars,
          returned_chars: bounds.returned_chars,
          omitted_chars: bounds.omitted_chars,
          max_chars: bounds.max_chars,
          total_lines: visible.lines.length,
          returned_lines: visible.lines.length,
          returned_item_lines: items.length,
          content_truncated: bounds.truncated,
          items_truncated: items.length < visible.items.length,
        },
      };
    }
    if (kind === 'text' || kind === 'text_excerpt') {
      // text reads the page; text_excerpt is its lead, bounded to the smaller of
      // the caller's budget and the excerpt size.
      const budget = kind === 'text_excerpt' ? Math.min(Number(maxChars || 12000), 2000) : maxChars;
      return primaryReadingResult(kind, collectPrimaryText(budget), 'dom_main_text');
    }
    if (kind === 'markdown' || kind === 'content') {
      return primaryReadingResult(kind, collectPrimaryMarkdown(maxChars), 'dom_main_markdown');
    }
    if (kind === 'latest_text_result') {
      const readable = collectReadableTextBlocks(resolvedLimit);
      const items = readable.items.reverse().map((item) => boundedTextItem(item, maxChars));
      return {
        ok: true,
        kind,
        item: items[0] || null,
        items: items.slice(0, 1),
        excerpt: items[0]?.text || null,
        count: items.length,
        truncated: readable.truncated || items.some((item) => item?.truncated === true),
        total_count: readable.total_count,
      };
    }
    if (kind === 'latest_generated_assets') {
      const items = collectVisibleMedia(resolvedLimit).reverse();
      return { ok: true, kind, items, count: items.length };
    }
    if (kind === 'latest_result') {
      const readable = collectReadableTextBlocks(resolvedLimit);
      const textItems = readable.items;
      const mediaItems = collectVisibleMedia(resolvedLimit);
      const latestItem = boundedTextItem(latestMeaningfulItem(textItems, mediaItems), maxChars);
      return {
        ok: true,
        kind,
        item: latestItem,
        items: latestItem ? [latestItem] : [],
        count: textItems.length + mediaItems.length,
        excerpt: latestItem?.text || null,
        truncated: readable.truncated || latestItem?.truncated === true,
        total_text_count: readable.total_count,
      };
    }
    return { ok: false, error: `Unsupported extract kind: ${kind}` };
  }
""".replace("__CONFIG_JSON__", payload_json)
        .replace(UPLOAD_HELPERS_PLACEHOLDER, upload_helper_source())
    )

@lru_cache(maxsize=32)
def _build_electron_dom_snapshot_script_cached(
    max_depth: int,
    node_limit: int,
    interactive_only: bool,
    compact: bool,
) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
        "maxDepth": max_depth,
        "maxDomDepth": max(24, max_depth * 8),
        "nodeLimit": node_limit,
        "interactiveOnly": interactive_only,
        "compact": compact,
    }
    payload_json = json.dumps(script_payload, ensure_ascii=False)
    return rf"""
(() => {{
{_browser_dom_helper_source(payload_json)}
  const collected = collectSnapshotNodes();
  return {{
    ok: true,
    url: window.location.href,
    title: document.title || '',
    nodes: collected.nodes,
    stats: {{
      scanned: collected.scanned,
      returned: collected.nodes.length,
      limit: config.nodeLimit,
      maxDepth: config.maxDepth,
      interactiveOnly: config.interactiveOnly,
      compact: config.compact,
    }},
  }};
}})();
""".strip()


_SUBTREE_ROOT_TOKEN_PLACEHOLDER = "__BROWSER_CONTRACT_SUBTREE_ROOT_TOKEN_JSON__"


@lru_cache(maxsize=32)
def _build_electron_dom_subtree_snapshot_template(
    max_depth: int,
    node_limit: int,
    interactive_only: bool,
    compact: bool,
) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
        "maxDepth": max_depth,
        "maxDomDepth": max(24, max_depth * 8),
        "nodeLimit": node_limit,
        "interactiveOnly": interactive_only,
        "compact": compact,
    }
    payload_json = json.dumps(script_payload, ensure_ascii=False)
    return rf"""
(() => {{
{_browser_dom_helper_source(payload_json)}
  const rootElement = elementForToken({_SUBTREE_ROOT_TOKEN_PLACEHOLDER});
  if (!rootElement) {{
    return {{
      ok: false,
      error_code: 'browser_snapshot_ref_stale',
      error: 'Snapshot root element is stale or no longer in this document; run a full snapshot again.',
      url: window.location.href,
      title: document.title || '',
    }};
  }}
  const collected = collectSnapshotNodes(rootElement);
  return {{
    ok: true,
    url: window.location.href,
    title: document.title || '',
    nodes: collected.nodes,
    stats: {{
      scanned: collected.scanned,
      returned: collected.nodes.length,
      limit: config.nodeLimit,
      maxDepth: config.maxDepth,
      interactiveOnly: config.interactiveOnly,
      compact: config.compact,
    }},
  }};
}})();
""".strip()


BROWSER_SNAPSHOT_NODE_LIMIT = 300


def build_electron_dom_snapshot_script(
    *,
    max_depth: int = 6,
    node_limit: int = BROWSER_SNAPSHOT_NODE_LIMIT,
    interactive_only: bool = False,
    compact: bool = True,
    root_element_token: str | None = None,
) -> str:
    """Return a bounded DOM traversal script for Electron executeJavaScript().

    With ``root_element_token`` traversal starts at that exact live element; the
    token is substituted outside the template cache so each call does not evict it.
    """
    bounds = (max(0, int(max_depth)), max(1, int(node_limit)), bool(interactive_only), bool(compact))
    if root_element_token is None:
        return _build_electron_dom_snapshot_script_cached(*bounds)
    return _build_electron_dom_subtree_snapshot_template(*bounds).replace(
        _SUBTREE_ROOT_TOKEN_PLACEHOLDER,
        json.dumps(str(root_element_token)),
    )


@lru_cache(maxsize=1)
def _browser_dom_probe_helper_source() -> str:
    return (
        "function textOf(node) {\n"
        + "  const raw = (node ?? '').toString().replace(/\\s+/g, ' ').trim();\n"
        + "  if (!raw) return undefined;\n"
        + "  return raw.length > 140 ? `${raw.slice(0, 140)}…` : raw;\n"
        + "}\n"
        + "function deriveRole(el) {\n"
        + "  const explicit = textOf(el?.getAttribute?.('role'));\n"
        + "  if (explicit) return explicit.toLowerCase();\n"
        + "  const tag = String(el?.tagName || '').toLowerCase();\n"
        + "  if (tag === 'button') return 'button';\n"
        + "  if (tag === 'textarea' || (el.isContentEditable && !el.parentElement?.isContentEditable)) return 'textbox';\n"
        + "  if (tag === 'select') return 'combobox';\n"
        + "  if (tag === 'input') {\n"
        + "    const type = String(el.getAttribute('type') || 'text').toLowerCase();\n"
        + "    if (type === 'checkbox') return 'checkbox';\n"
        + "    if (type === 'radio') return 'radio';\n"
        + "    if (type === 'search') return 'searchbox';\n"
        + "    if (type === 'number') return 'spinbutton';\n"
        + "    if (type === 'button' || type === 'submit' || type === 'reset') return 'button';\n"
        + "    return 'textbox';\n"
        + "  }\n"
        + "  if (tag === 'a' && el.hasAttribute('href')) return 'link';\n"
        + "  return tag || 'generic';\n"
        + "}\n"
        + "function activeElementPayload() {\n"
        + "  const el = document.activeElement;\n"
        + "  if (!(el instanceof Element)) {\n"
        + "    return { activeElement: undefined, activeElementRole: undefined, activeElementValue: undefined, selectionStart: undefined, selectionEnd: undefined };\n"
        + "  }\n"
        + "  let activeElementValue;\n"
        + "  let selectionStart;\n"
        + "  let selectionEnd;\n"
        + "  if ('value' in el) {\n"
        + "    try { activeElementValue = String(el.value ?? ''); } catch (_error) { activeElementValue = undefined; }\n"
        + "  } else if (el.isContentEditable) {\n"
        + "    activeElementValue = String(el.textContent ?? '');\n"
        + "  }\n"
        + "  if ('selectionStart' in el && 'selectionEnd' in el) {\n"
        + "    try {\n"
        + "      selectionStart = typeof el.selectionStart === 'number' ? el.selectionStart : undefined;\n"
        + "      selectionEnd = typeof el.selectionEnd === 'number' ? el.selectionEnd : undefined;\n"
        + "    } catch (_error) {\n"
        + "      selectionStart = undefined;\n"
        + "      selectionEnd = undefined;\n"
        + "    }\n"
        + "  }\n"
        + "  return {\n"
        + "    activeElement: textOf(el.getAttribute?.('aria-label')) || textOf(el.id) || textOf(el.tagName?.toLowerCase()) || undefined,\n"
        + "    activeElementRole: deriveRole(el),\n"
        + "    activeElementValue,\n"
        + "    selectionStart,\n"
        + "    selectionEnd,\n"
        + "  };\n"
        + "}"
    )


@lru_cache(maxsize=1)
def build_browser_active_element_probe_script() -> str:
    """The focused element of one document, in the shape the action probes report."""
    return "(() => {\n" + _browser_dom_probe_helper_source() + "\n  return activeElementPayload();\n})();"


@lru_cache(maxsize=1)
def build_electron_dom_readiness_script() -> str:
    """Return a lightweight readiness probe for Electron DOM snapshotting."""
    helper_source = _browser_dom_probe_helper_source()
    return (
        "(() => {\n"
        + helper_source
        + "\n  const body = document.body || document.documentElement;\n"
        + "  const docEl = document.documentElement || body;\n"
        + "  const text = String(body?.innerText || body?.textContent || '').replace(/\\s+/g, ' ').trim();\n"
        + "  const title = document.title || '';\n"
        + "  const textSample = text.slice(0, 160);\n"
        + "  const interactiveCount = document.querySelectorAll(\n"
        + "    'a[href],button,input:not([type=\"hidden\"]),select,textarea,[role=\"button\"],[role=\"link\"],[role=\"textbox\"],[tabindex]'\n"
        + "  ).length;\n"
        + "  const readyState = document.readyState || '';\n"
        + "  const active = activeElementPayload();\n"
        + "  return {\n"
        + "    ok: true,\n"
        + "    url: window.location.href,\n"
        + "    documentToken: window.__BROWSER_CONTRACT_ELEMENT_TOKENS__?.document_token,\n"
        + "    title,\n"
        + "    documentReadyState: readyState,\n"
        + "    textLength: text.length,\n"
        + "    textSample,\n"
        + "    textExcerpt: textSample,\n"
        + "    interactiveCount,\n"
        + "    viewportWidth: Math.round(window.innerWidth || docEl?.clientWidth || 0),\n"
        + "    viewportHeight: Math.round(window.innerHeight || docEl?.clientHeight || 0),\n"
        + "    pageWidth: Math.round(Math.max(docEl?.scrollWidth || 0, docEl?.clientWidth || 0)),\n"
        + "    pageHeight: Math.round(Math.max(docEl?.scrollHeight || 0, docEl?.clientHeight || 0)),\n"
        + "    scrollX: Math.round(window.scrollX || 0),\n"
        + "    scrollY: Math.round(window.scrollY || 0),\n"
        + "    devicePixelRatio: Number(window.devicePixelRatio || 1),\n"
        + "    activeElement: active.activeElement,\n"
        + "    activeElementRole: active.activeElementRole,\n"
        + "    activeElementValue: active.activeElementValue,\n"
        + "    selectionStart: active.selectionStart,\n"
        + "    selectionEnd: active.selectionEnd,\n"
        + "    ready: readyState !== 'loading' && Boolean(body) && (text.length > 0 || interactiveCount > 0),\n"
        + "  };\n"
        + "})();"
    ).strip()


@lru_cache(maxsize=1)
def build_browser_viewport_metrics_script() -> str:
    """Return viewport/display metrics used for coordinate stabilization."""
    helper_source = _browser_dom_probe_helper_source()
    return (
        "(() => {\n"
        + helper_source
        + "\n  const body = document.body || document.documentElement;\n"
        + "  const docEl = document.documentElement || body;\n"
        + "  const text = String(body?.innerText || body?.textContent || '').replace(/\\s+/g, ' ').trim();\n"
        + "  const textSample = text.slice(0, 160);\n"
        + "  const interactiveCount = document.querySelectorAll(\n"
        + "    'a[href],button,input:not([type=\"hidden\"]),select,textarea,[role=\"button\"],[role=\"link\"],[role=\"textbox\"],[tabindex]'\n"
        + "  ).length;\n"
        + "  const readyState = document.readyState || '';\n"
        + "  const active = activeElementPayload();\n"
        + "  return {\n"
        + "    ok: true,\n"
        + "    url: window.location.href,\n"
        + "    documentToken: window.__BROWSER_CONTRACT_ELEMENT_TOKENS__?.document_token,\n"
        + "    title: document.title || '',\n"
        + "    documentReadyState: readyState,\n"
        + "    visibilityState: (() => { try { return document.visibilityState; } catch { return null; } })(),\n"
        + "    isLoading: readyState === 'loading',\n"
        + "    ready: readyState !== 'loading' && Boolean(body),\n"
        + "    textLength: text.length,\n"
        + "    textSample,\n"
        + "    textExcerpt: textSample,\n"
        + "    interactiveCount,\n"
        + "    viewportWidth: Math.round(window.innerWidth || docEl?.clientWidth || 0),\n"
        + "    viewportHeight: Math.round(window.innerHeight || docEl?.clientHeight || 0),\n"
        + "    pageWidth: Math.round(Math.max(docEl?.scrollWidth || 0, docEl?.clientWidth || 0)),\n"
        + "    pageHeight: Math.round(Math.max(docEl?.scrollHeight || 0, docEl?.clientHeight || 0)),\n"
        + "    scrollX: Math.round(window.scrollX || 0),\n"
        + "    scrollY: Math.round(window.scrollY || 0),\n"
        + "    devicePixelRatio: Number(window.devicePixelRatio || 1),\n"
        + "    activeElement: active.activeElement,\n"
        + "    activeElementRole: active.activeElementRole,\n"
        + "    activeElementValue: active.activeElementValue,\n"
        + "    selectionStart: active.selectionStart,\n"
        + "    selectionEnd: active.selectionEnd,\n"
        + "  };\n"
        + "})();"
    ).strip()


@lru_cache(maxsize=128)
def _build_resolve_browser_target_script_cached(target_json: str, focus: bool) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
        "maxDepth": 6,
        "nodeLimit": 2000,
        "interactiveOnly": False,
        "compact": False,
    }
    payload_json = json.dumps(script_payload, ensure_ascii=False)
    return rf"""
(() => {{
{_browser_dom_helper_source(payload_json)}
  return resolveSemanticTarget({target_json}, {str(bool(focus)).lower()});
}})();
""".strip()


def build_resolve_browser_target_script(
    *,
    target: dict[str, object],
    focus: bool = True,
) -> str:
    """Return a script that resolves a semantic target into live DOM coordinates."""
    return _build_resolve_browser_target_script_cached(json.dumps(target, ensure_ascii=False, sort_keys=True), bool(focus))


def build_browser_point_hit_script(*, element_token: str, x: float, y: float) -> str:
    """Return a script reporting whether the element at viewport (x, y) is the token's element.

    Checked after the pointer reaches the click point and before the press: moving the
    pointer can change layout itself (a hover menu collapsing), so the point resolved a
    moment earlier may now hit another element (Playwright's hit-target check).
    """
    return rf"""
(() => {{
  const token = {json.dumps(element_token)};
  const point = {{ x: {json.dumps(x)}, y: {json.dumps(y)} }};
  const registry = window.__BROWSER_CONTRACT_ELEMENT_TOKENS__;
  const el = registry && registry.byToken instanceof Map ? registry.byToken.get(token) : null;
  if (!(el instanceof Element) || el.isConnected === false) return {{ ok: false, reason: 'target_detached' }};
  let hit = document.elementFromPoint(point.x, point.y);
  while (hit && hit.shadowRoot && hit.shadowRoot.elementFromPoint) {{
    const inner = hit.shadowRoot.elementFromPoint(point.x, point.y);
    if (!inner || inner === hit) break;
    hit = inner;
  }}
  let landed = false;
  for (let node = hit; node; node = node.parentNode || node.host) {{
    if (node === el) {{ landed = true; break; }}
  }}
  const describe = (node) => node ? {{ tag: node.localName, id: node.id || undefined }} : null;
  return {{ ok: landed, hit: describe(hit), reason: landed ? undefined : 'pointer_target_moved' }};
}})()
""".strip()


@lru_cache(maxsize=128)
def _build_find_browser_targets_script_cached(target_json: str, limit: int) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
    }
    helper_source = _browser_dom_helper_source(json.dumps(script_payload, ensure_ascii=False))
    return rf"""
(() => {{
  const target = {target_json};
  const limit = {limit};
  // A frame find runs this same script inside the frame document; the runtime adds the chain.
  const frames = [];
  const base = {{
    action: 'find', items: [], match_count: 0, returned_count: 0, limit,
    truncated: false, side_effect_started: false,
    frame_selector: frames, coordinate_space: 'document_viewport',
  }};
  const failure = (error_code, reason, error, extra = {{}}) => ({{
    ...base, ok: false, error_code, reason, error, ...extra,
  }});
  if (target.nth != null && (!Number.isInteger(target.nth) || target.nth < 0)) {{
    return failure('browser_find_invalid_target', 'invalid_nth', 'nth must be a nonnegative integer');
  }}
  if (target.exact != null && typeof target.exact !== 'boolean') {{
    return failure('browser_find_invalid_target', 'invalid_exact', 'exact must be a boolean');
  }}
{helper_source}
  if (target.selector) {{
    try {{ document.querySelector(target.selector); }} catch (_error) {{
      return failure('browser_find_invalid_target', 'invalid_selector', 'Invalid target CSS selector');
    }}
  }}
  let matches;
  if (target.element_token) {{
    const el = elementForToken(target.element_token);
    if (!el || !matchesTarget(el, target)) {{
      return failure('browser_snapshot_ref_stale', 'stale_element_token',
        'Element token is stale or no longer matches; run browser.find again');
    }}
    matches = [{{ el }}];
  }} else {{
    matches = collectSemanticTargetMatches(target);
  }}
  // nth is a selection, not a page offset. Count describes the full set;
  // truncation only describes omission caused by the result limit.
  const selected = target.nth == null ? matches.slice(0, limit) : matches.slice(target.nth, target.nth + 1);
  const items = selected.map((match, index) => {{
    const payload = buildElementPayload(match.el);
    // Raw input values and unbounded media/data URLs are unnecessary for
    // discovery. Keep the same semantic descriptors used by action resolve.
    const {{ raw_value, href, src, ...descriptor }} = payload;
    return {{
      ...descriptor, nth: target.nth ?? index, frame_selector: frames,
      coordinate_space: 'document_viewport',
      target: {{ element_token: payload.element_token, selector: payload.selector }},
    }};
  }});
  return {{
    ...base, ok: true, items, match_count: matches.length, returned_count: items.length,
    nth: target.nth ?? null, truncated: target.nth == null && matches.length > limit,
  }};
}})();
""".strip()


def build_find_browser_targets_script(
    *,
    target: dict[str, object],
    limit: int = 20,
) -> str:
    """Find visible semantic targets without focus, scrolling or input dispatch.

    Uses the action resolver's role/name/text/near_text/selector filtering and
    ranking. ``exact=True`` opts into case-insensitive, whitespace-normalized
    full name/text equality; near_text retains contextual substring matching.
    ``nth`` selects one zero-based ranked match (not a pagination offset).
    ``match_count`` counts all matches before nth/limit; ``truncated`` indicates
    only limit omission. Empty searches succeed with an empty items list.

    Each item carries the shared semantic payload (except raw_value/href/src),
    a stable document element_token, a unique selector when derivable, and a
    reusable token target. Tokens are registered in the document's registry, but
    no DOM attributes, focus, scroll position or input is changed. Visibility is
    the existing DOM heuristic, not click-actionability: disabled and offscreen
    elements may be returned and are not scrolled or hit-tested.

    The script searches the document it runs in. ``frame_selector`` names a frame
    document, so it is not part of the in-document match: runtimes run this script
    inside that frame (services/browser/frames.py) and translate its geometry.
    """
    if dict(target).get("frame_selector") not in (None, [], ""):
        raise ValueError("frame_selector selects the frame document; run find inside that frame")
    resolved_limit = resolve_browser_result_limit(limit, default=20)
    return _build_find_browser_targets_script_cached(
        json.dumps(dict(target), ensure_ascii=False, sort_keys=True),
        resolved_limit,
    )


@lru_cache(maxsize=128)
def _build_scroll_browser_target_script_cached(target_json: str, delta_x: int, delta_y: int) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
        "maxDepth": 6,
        "nodeLimit": 2000,
        "interactiveOnly": False,
        "compact": False,
    }
    payload_json = json.dumps(script_payload, ensure_ascii=False)
    delta_json = json.dumps({"deltaX": int(delta_x or 0), "deltaY": int(delta_y or 0)}, ensure_ascii=False)
    return rf"""
(() => {{
{_browser_dom_helper_source(payload_json)}
  const __browser_contract_scroll_target_result__ = true;
  const scrollDelta = {delta_json};

  function findScrollTarget(target) {{
    const matches = [];
    function visit(el) {{
      if (!(el instanceof Element)) return;
      if (matchesTarget(el, target)) matches.push(el);
      for (const child of Array.from(el.children || [])) visit(child);
    }}
    visit(document.body || document.documentElement);
    const nth = Math.max(0, Number(target.nth || 0));
    const resolved = matches[nth];
    if (!resolved) {{
      return {{ ok: false, error: 'No visible element matched target', match_count: matches.length, target }};
    }}
    return {{ ok: true, element: resolved, match_count: matches.length }};
  }}

  function scrollStateOf(target) {{
    if (target === window || target === document || target === document.documentElement || target === document.body || target === document.scrollingElement) {{
      const docEl = document.documentElement || document.body;
      return {{
        kind: 'window',
        scrollLeft: Number(window.scrollX || docEl?.scrollLeft || 0),
        scrollTop: Number(window.scrollY || docEl?.scrollTop || 0),
        scrollWidth: Number(docEl?.scrollWidth || 0),
        scrollHeight: Number(docEl?.scrollHeight || 0),
        clientWidth: Number(window.innerWidth || docEl?.clientWidth || 0),
        clientHeight: Number(window.innerHeight || docEl?.clientHeight || 0),
      }};
    }}
    return {{
      kind: 'element',
      tag: target.tagName?.toLowerCase?.(),
      selector: selectorOf(target),
      role: deriveRole(target),
      name: deriveName(target),
      scrollLeft: Number(target.scrollLeft || 0),
      scrollTop: Number(target.scrollTop || 0),
      scrollWidth: Number(target.scrollWidth || 0),
      scrollHeight: Number(target.scrollHeight || 0),
      clientWidth: Number(target.clientWidth || 0),
      clientHeight: Number(target.clientHeight || 0),
    }};
  }}

  function canScroll(el) {{
    if (!(el instanceof Element)) return false;
    return Number(el.scrollHeight || 0) > Number(el.clientHeight || 0) || Number(el.scrollWidth || 0) > Number(el.clientWidth || 0);
  }}

  function nearestScrollable(el) {{
    let current = el;
    while (current && current instanceof Element) {{
      if (canScroll(current)) return current;
      current = current.parentElement;
    }}
    return document.scrollingElement || document.documentElement || document.body || window;
  }}

  function performScroll(target, dx, dy) {{
    if (target === window || target === document || target === document.documentElement || target === document.body || target === document.scrollingElement) {{
      try {{ window.scrollBy({{ left: dx, top: dy, behavior: 'instant' }}); }} catch (_error) {{ window.scrollBy(dx, dy); }}
      return;
    }}
    try {{ target.scrollBy({{ left: dx, top: dy, behavior: 'instant' }}); }} catch (_error) {{
      target.scrollLeft = Number(target.scrollLeft || 0) + dx;
      target.scrollTop = Number(target.scrollTop || 0) + dy;
    }}
  }}

  function compactTargetState(payload) {{
    if (!payload || typeof payload !== 'object') return {{}};
    return {{
      role: payload.role,
      name: payload.name,
      value: payload.value,
      raw_value: payload.raw_value,
      checked: payload.checked,
      text: payload.text,
      tag: payload.tag,
      disabled: payload.disabled,
      x: payload.x,
      y: payload.y,
      left: payload.left,
      top: payload.top,
      right: payload.right,
      bottom: payload.bottom,
      width: payload.width,
      height: payload.height,
    }};
  }}

  const found = findScrollTarget({target_json});
  if (!found.ok) return {{ ...found, dispatch_method: 'dom_semantic_scroll', side_effect_started: false }};
  const targetEl = found.element;
  stabilizeTargetViewportPosition(targetEl);
  const scrollTarget = nearestScrollable(targetEl);
  const before = scrollStateOf(scrollTarget);
  const targetBefore = buildElementPayload(targetEl);
  const dx = Number(scrollDelta.deltaX || 0);
  const dy = Number(scrollDelta.deltaY || 0);
  performScroll(scrollTarget, dx, dy);
  const after = scrollStateOf(scrollTarget);
  const targetAfter = buildElementPayload(targetEl);
  const effectObserved = before.scrollLeft !== after.scrollLeft || before.scrollTop !== after.scrollTop;
  return {{
    ok: effectObserved,
    error: effectObserved ? null : 'Scroll target did not move',
    dispatch_method: 'dom_semantic_scroll',
    action: 'scroll',
    side_effect_started: true,
    effect_observed: effectObserved,
    effect_status: effectObserved ? 'observed' : 'unobserved',
    delta_x: dx,
    delta_y: dy,
    match_count: found.match_count,
    scroll_target: {{ before, after }},
    before: compactTargetState(targetBefore),
    target: compactTargetState(targetAfter),
  }};
}})();
""".strip()


def build_scroll_browser_target_script(
    *,
    target: dict[str, object],
    delta_x: int = 0,
    delta_y: int = 0,
) -> str:
    """Return a script that scrolls the resolved target/nearest scroll container and reports movement."""
    return _build_scroll_browser_target_script_cached(
        json.dumps(target, ensure_ascii=False, sort_keys=True),
        int(delta_x or 0),
        int(delta_y or 0),
    )


@lru_cache(maxsize=128)
def _build_html5_drag_and_drop_script_cached(source_json: str, target_json: str) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
        "maxDepth": 6,
        "nodeLimit": 2000,
        "interactiveOnly": False,
        "compact": False,
    }
    payload_json = json.dumps(script_payload, ensure_ascii=False)
    descriptors_json = json.dumps(
        {
            "source": json.loads(source_json),
            "target": json.loads(target_json),
        },
        ensure_ascii=False,
    )
    return rf"""
(() => {{
{_browser_dom_helper_source(payload_json)}
  const __browser_contract_drag_and_drop_target_result__ = true;
  const descriptors = {descriptors_json};

  function findDragTarget(target) {{
    const matches = [];
    let order = 0;
    const shouldRankBySpecificText = !target.selector && (target.text || target.name);
    const queryText = normalized(target.text || target.name || '');
    function dragMatchScore(el, depth) {{
      const payload = buildElementPayload(el);
      const payloadName = normalized(payload.name);
      const payloadText = normalized(payload.text);
      const exactTextScore = queryText && (payloadName === queryText || payloadText === queryText) ? 1 : 0;
      const area = Math.max(1, Number(payload.width || 0)) * Math.max(1, Number(payload.height || 0));
      return {{ exactTextScore, depth, area }};
    }}
    function visit(el, depth = 0) {{
      if (!(el instanceof Element)) return;
      if (matchesTarget(el, target)) {{
        const score = dragMatchScore(el, depth);
        matches.push({{ el, order: order++, ...score }});
      }}
      for (const child of Array.from(el.children || [])) visit(child, depth + 1);
    }}
    visit(document.body || document.documentElement);
    if (shouldRankBySpecificText) {{
      matches.sort((a, b) =>
        (b.exactTextScore - a.exactTextScore) ||
        (b.depth - a.depth) ||
        (a.area - b.area) ||
        (a.order - b.order)
      );
    }}
    const nth = Math.max(0, Number(target.nth || 0));
    const resolved = matches[nth]?.el;
    if (!resolved) {{
      return {{ ok: false, error: 'No visible element matched target', match_count: matches.length, target }};
    }}
    return {{ ok: true, element: resolved, match_count: matches.length }};
  }}

  function elementTextOf(el) {{ return (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim(); }}
  function valueOf(el) {{ return el && 'value' in el ? String(el.value ?? '') : undefined; }}
  function compactElementPayload(el) {{
    if (!(el instanceof Element)) return {{}};
    const payload = buildElementPayload(el);
    return {{
      role: payload.role,
      name: payload.name,
      value: payload.value,
      raw_value: payload.raw_value,
      checked: payload.checked,
      text: payload.text,
      tag: payload.tag,
      selector: payload.selector,
      x: payload.x,
      y: payload.y,
      width: payload.width,
      height: payload.height,
    }};
  }}
  function makeDataTransfer(source) {{
    let dataTransfer = null;
    try {{ dataTransfer = new DataTransfer(); }} catch (_err) {{ dataTransfer = null; }}
    if (dataTransfer) {{
      const label = source.getAttribute('data-drag-token') || source.getAttribute('id') || deriveName(source) || elementTextOf(source) || 'drag-item';
      try {{ dataTransfer.effectAllowed = 'all'; }} catch (_err) {{}}
      try {{ dataTransfer.setData('text/plain', label); }} catch (_err) {{}}
    }}
    return dataTransfer;
  }}
  function makeDragEvent(type, dataTransfer) {{
    const eventInit = {{ bubbles: true, cancelable: true, composed: true, dataTransfer }};
    if (typeof DragEvent === 'function') {{
      try {{ return new DragEvent(type, eventInit); }} catch (_err) {{}}
    }}
    const ev = new Event(type, eventInit);
    if (dataTransfer) {{
      try {{ Object.defineProperty(ev, 'dataTransfer', {{ value: dataTransfer }}); }} catch (_err) {{}}
    }}
    return ev;
  }}

  const sourceResolution = findDragTarget(descriptors.source || {{}});
  const targetResolution = findDragTarget(descriptors.target || {{}});
  if (!sourceResolution.ok || !targetResolution.ok) {{
    return {{
      ok: false,
      error: [sourceResolution.error, targetResolution.error].filter(Boolean).join(', ') || 'Unable to resolve source or target element for drag_and_drop',
      source_match_count: sourceResolution.match_count || 0,
      target_match_count: targetResolution.match_count || 0,
      dispatch_method: 'dom_html5_drag_event',
      side_effect_started: false,
    }};
  }}
  const source = sourceResolution.element;
  const target = targetResolution.element;
  stabilizeTargetViewportPosition(source);
  stabilizeTargetViewportPosition(target);
  const beforeTargetText = elementTextOf(target);
  const beforeTargetValue = valueOf(target);
  const beforeBodyText = elementTextOf(document.body || document.documentElement);
  const beforeEventsLength = Array.isArray(window.__qaEvents) ? window.__qaEvents.length : null;
  const dataTransfer = makeDataTransfer(source);
  const dispatchResults = {{
    dragstart: source.dispatchEvent(makeDragEvent('dragstart', dataTransfer)),
    dragenter: target.dispatchEvent(makeDragEvent('dragenter', dataTransfer)),
    dragover: target.dispatchEvent(makeDragEvent('dragover', dataTransfer)),
    drop: target.dispatchEvent(makeDragEvent('drop', dataTransfer)),
    dragend: source.dispatchEvent(makeDragEvent('dragend', dataTransfer)),
  }};
  const afterTargetText = elementTextOf(target);
  const afterTargetValue = valueOf(target);
  const afterBodyText = elementTextOf(document.body || document.documentElement);
  const afterEventsLength = Array.isArray(window.__qaEvents) ? window.__qaEvents.length : null;
  const targetChanged = beforeTargetText !== afterTargetText || beforeTargetValue !== afterTargetValue;
  const bodyChanged = beforeBodyText !== afterBodyText;
  const eventObserved = beforeEventsLength !== null && afterEventsLength !== null && afterEventsLength > beforeEventsLength;
  const effectObserved = targetChanged || bodyChanged || eventObserved;
  return {{
    ok: effectObserved,
    error: effectObserved ? null : 'HTML5 drag/drop dispatch produced no observable target/effect change',
    verified: effectObserved,
    dispatch_method: 'dom_html5_drag_event',
    side_effect_started: true,
    effect_observed: effectObserved,
    effect_status: effectObserved ? 'observed' : 'unobserved',
    source_match_count: sourceResolution.match_count,
    target_match_count: targetResolution.match_count,
    source: compactElementPayload(source),
    target: compactElementPayload(target),
    verification: {{
      before_target_text: beforeTargetText,
      after_target_text: afterTargetText,
      before_target_value: beforeTargetValue,
      after_target_value: afterTargetValue,
      before_body_text: beforeBodyText,
      after_body_text: afterBodyText,
      before_events_length: beforeEventsLength,
      after_events_length: afterEventsLength,
      target_changed: targetChanged,
      body_changed: bodyChanged,
      event_observed: eventObserved,
      dispatch_results: dispatchResults,
    }},
  }};
}})();
""".strip()


def build_html5_drag_and_drop_script(
    *,
    source: dict[str, object],
    target: dict[str, object],
) -> str:
    """Return a script that performs HTML5 drag/drop events and reports observable effects."""
    return _build_html5_drag_and_drop_script_cached(
        json.dumps(source, ensure_ascii=False, sort_keys=True),
        json.dumps(target, ensure_ascii=False, sort_keys=True),
    )


@lru_cache(maxsize=128)
def _build_dispatch_browser_target_script_cached(target_json: str, action: str, action_payload_json: str) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
        "maxDepth": 6,
        "nodeLimit": 2000,
        "interactiveOnly": False,
        "compact": False,
    }
    payload_json = json.dumps(script_payload, ensure_ascii=False)
    action_payload = json.loads(action_payload_json)
    return rf"""
(() => {{
{_browser_dom_helper_source(payload_json)}
  function findDispatchTarget(target) {{
    if (target.element_token) {{
      const exact = elementForToken(target.element_token);
      if (!(exact instanceof Element) || !matchesTarget(exact, target)) {{
        return {{
          ok: false,
          error: 'Snapshot ref element is stale or was replaced; run browser.snapshot again',
          error_code: 'browser_snapshot_ref_stale',
          match_count: 0,
          target,
        }};
      }}
      return {{ ok: true, element: exact, match_count: 1 }};
    }}
    const matches = [];
    function visit(el) {{
      if (!(el instanceof Element)) return;
      if (matchesTarget(el, target)) matches.push(el);
      for (const child of Array.from(el.children || [])) visit(child);
    }}
    visit(document.body || document.documentElement);
    const nth = Math.max(0, Number(target.nth || 0));
    const resolved = matches[nth];
    if (!resolved) {{
      return {{ ok: false, error: 'No visible element matched target', match_count: matches.length, target }};
    }}
    return {{ ok: true, element: resolved, match_count: matches.length }};
  }}

  function compactTargetState(payload) {{
    if (!payload || typeof payload !== 'object') return {{}};
    return {{
      role: payload.role,
      name: payload.name,
      value: payload.value,
      raw_value: payload.raw_value,
      checked: payload.checked,
      text: payload.text,
      tag: payload.tag,
      disabled: payload.disabled,
      x: payload.x,
      y: payload.y,
      left: payload.left,
      top: payload.top,
      right: payload.right,
      bottom: payload.bottom,
      width: payload.width,
      height: payload.height,
    }};
  }}

  function semanticEffectObserved(before, after, activeBefore, activeAfter) {{
    if (!before || !after) return false;
    for (const key of ['value', 'raw_value', 'checked', 'text']) {{
      if (before[key] !== after[key]) return true;
    }}
    if (activeBefore !== activeAfter && activeAfter === true) return true;
    return false;
  }}

  function dispatchMouseEvent(el, type, detail) {{
    const rect = el.getBoundingClientRect();
    const point = clickPointOfRect(rect);
    const event = new MouseEvent(type, {{
      bubbles: true,
      cancelable: true,
      composed: true,
      view: window,
      detail,
      clientX: point.x,
      clientY: point.y,
      button: 0,
      buttons: type === 'mouseup' ? 0 : 1,
    }});
    return el.dispatchEvent(event);
  }}

  function dispatchDomSemanticTarget(target, action, actionPayload) {{
    const found = findDispatchTarget(target);
    if (!found.ok) return {{ ...found, dispatch_method: 'dom_semantic', side_effect_started: false }};
    const el = found.element;
    stabilizeTargetViewportPosition(el);
    const before = buildElementPayload(el);
    if (before.disabled) {{
      return {{ ok: false, error: 'Target is disabled', dispatch_method: 'dom_semantic', side_effect_started: false, target: compactTargetState(before), match_count: found.match_count }};
    }}
    if (action === 'fill' && (el.matches(':disabled') || el.readOnly || el.getAttribute('aria-readonly') === 'true' || el.closest('[aria-disabled="true"], [inert]'))) {{
      return {{ ok: false, error: 'Target is not editable', error_code: 'browser_target_not_editable', dispatch_method: 'dom_semantic', side_effect_started: false, match_count: found.match_count }};
    }}
    const activeBefore = document.activeElement === el || el.contains(document.activeElement);
    let eventCount = 0;
    let matchedEventCount = 0;
    const observedTypes = [];
    const listener = (event) => {{
      eventCount += 1;
      if (event.target === el || el.contains(event.target)) matchedEventCount += 1;
      observedTypes.push(event.type);
    }};
    for (const type of ['mousedown', 'mouseup', 'click', 'dblclick', 'input', 'change']) {{
      el.addEventListener(type, listener, true);
    }}
    let sideEffectStarted = false;
    let dispatchError = null;
    try {{
      try {{ el.focus?.({{ preventScroll: true }}); }} catch (_error) {{ try {{ el.focus?.(); }} catch (_nested) {{}} }}
      if (action === 'click') {{
        sideEffectStarted = true;
        if (typeof el.click === 'function') el.click();
        else dispatchMouseEvent(el, 'click', 1);
      }} else if (action === 'double_click') {{
        sideEffectStarted = true;
        dispatchMouseEvent(el, 'mousedown', 1);
        dispatchMouseEvent(el, 'mouseup', 1);
        dispatchMouseEvent(el, 'click', 1);
        dispatchMouseEvent(el, 'mousedown', 2);
        dispatchMouseEvent(el, 'mouseup', 2);
        dispatchMouseEvent(el, 'click', 2);
        dispatchMouseEvent(el, 'dblclick', 2);
      }} else if (action === 'fill') {{
        const nextValue = String(actionPayload?.value ?? '');
        if (!(el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el.isContentEditable)) {{
          return {{ ok: false, error: 'Target is not text editable', dispatch_method: 'dom_semantic', side_effect_started: false, target: compactTargetState(before), match_count: found.match_count }};
        }}
        if (el.isContentEditable) {{
          // Preserve editor-owned nodes and let beforeinput drive the application model.
          // textContent + synthetic input corrupts Slate while looking correct in the DOM.
          el.focus();
          if (el.ownerDocument.activeElement !== el) return {{ok:false, error:'Editing host did not acquire focus', side_effect_started:false}};
          const selection = el.ownerDocument.getSelection();
          const range = el.ownerDocument.createRange();
          range.selectNodeContents(el);
          selection.removeAllRanges();
          selection.addRange(range);
          return {{ ok: true, native_edit_required: true, side_effect_started: false, element_token: elementTokenOf(el),
            target: compactTargetState(buildElementPayload(el)), match_count: found.match_count }};
        }}
        sideEffectStarted = true;
        if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {{
          const prototype = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          const descriptor = Object.getOwnPropertyDescriptor(prototype, 'value');
          if (descriptor?.set) descriptor.set.call(el, nextValue);
          else el.value = nextValue;
        }}
        const inputEvent = typeof InputEvent === 'function'
          ? new InputEvent('input', {{ bubbles: true, composed: true, inputType: 'insertText', data: nextValue }})
          : new Event('input', {{ bubbles: true, composed: true }});
        el.dispatchEvent(inputEvent);
        el.dispatchEvent(new Event('change', {{ bubbles: true, composed: true }}));
      }} else {{
        return {{ ok: false, error: `Unsupported DOM semantic action: ${{action}}`, dispatch_method: 'dom_semantic', side_effect_started: false, target: compactTargetState(before), match_count: found.match_count }};
      }}
    }} catch (error) {{
      dispatchError = error?.message || String(error);
    }} finally {{
      for (const type of ['mousedown', 'mouseup', 'click', 'dblclick', 'input', 'change']) {{
        el.removeEventListener(type, listener, true);
      }}
    }}
    const after = buildElementPayload(el);
    const activeAfter = document.activeElement === el || el.contains(document.activeElement);
    const effectObserved = !dispatchError && semanticEffectObserved(before, after, activeBefore, activeAfter);
    return {{
      ok: !dispatchError,
      error: dispatchError,
      dispatch_method: 'dom_semantic',
      action,
      side_effect_started: sideEffectStarted,
      event_count: eventCount,
      matched_event_count: matchedEventCount,
      target_matched: matchedEventCount > 0,
      effect_observed: effectObserved,
      effect_status: effectObserved ? 'observed' : 'unobserved',
      observed_event_types: Array.from(new Set(observedTypes)),
      match_count: found.match_count,
      before: compactTargetState(before),
      target: compactTargetState(after),
      active_before: activeBefore,
      active_after: activeAfter,
    }};
  }}

  return dispatchDomSemanticTarget({target_json}, {json.dumps(action)}, {json.dumps(action_payload, ensure_ascii=False)});
}})();
""".strip()


def build_dispatch_browser_target_script(
    *,
    target: dict[str, object],
    action: str,
    action_payload: dict[str, object] | None = None,
) -> str:
    """Return a script that dispatches an internal DOM-semantic action for a resolved target.

    This is not a Playwright/native locator lane. It is an honest DOM semantic
    repair lane used by runtime adapters when coordinate dispatch is unsafe.
    """
    return _build_dispatch_browser_target_script_cached(
        json.dumps(target, ensure_ascii=False, sort_keys=True),
        str(action),
        json.dumps(action_payload or {}, ensure_ascii=False, sort_keys=True),
    )


def build_resolve_ref_target_script(
    *,
    role: str,
    name: str | None,
    nth: int,
) -> str:
    """Return a script that re-resolves a snapshot ref into live DOM target coordinates."""
    return build_resolve_browser_target_script(
        target={"role": role, "name": name, "nth": int(nth)},
        focus=True,
    )


@lru_cache(maxsize=64)
def _build_browser_dom_extract_script_cached(kind: str, limit: int, max_chars: int) -> str:
    script_payload = {
        "interactiveRoles": _INTERACTIVE_ROLES,
        "contentRoles": _CONTENT_ROLES,
        "structuralRoles": _STRUCTURAL_ROLES,
        "maxDepth": 6,
        "maxDomDepth": 48,
        "nodeLimit": 2000,
        "interactiveOnly": False,
        "compact": False,
    }
    payload_json = json.dumps(script_payload, ensure_ascii=False)
    return rf"""
(() => {{
{_browser_dom_helper_source(payload_json)}
  return extractStructured({json.dumps(kind, ensure_ascii=False)}, {int(limit)}, {int(max_chars)});
}})();
""".strip()


def build_browser_dom_extract_script(
    *,
    kind: str,
    limit: int = 8,
    max_chars: int = BROWSER_DEFAULT_TEXT_MAX_CHARS,
) -> str:
    """Return a script that extracts AI-friendly structured payloads from the visible page."""
    resolved_limit = resolve_browser_result_limit(limit, default=BROWSER_DEFAULT_EXTRACT_LIMIT)
    resolved_max_chars = resolve_browser_text_max_chars(max_chars, default=BROWSER_DEFAULT_TEXT_MAX_CHARS)
    return _build_browser_dom_extract_script_cached(str(kind), resolved_limit, resolved_max_chars)
