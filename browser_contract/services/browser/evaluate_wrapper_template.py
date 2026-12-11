"""JavaScript wrapper template for the browser ``evaluate`` action.

Owned by ``evaluate_script.py`` (placeholders ``__MARKER__``, ``__BUDGET__``,
``__COMPLETION__``, ``__INVOKE_FUNCTION__`` are substituted there before the
caller's runner is appended, so caller text is never rewritten).  The wrapper
never rejects: every outcome is a marker envelope.  It serializes the value with
a weighted budget (ASCII 1, JSON-escaped ASCII 2, other UTF-16 units 3) and
records every cut as truncation metadata.
"""

from __future__ import annotations

# Wrapper names live only inside this arrow; the user runner is created at
# script top level (argument position), so user code sees page globals only.
EVALUATE_WRAPPER_PREFIX = r"""
(async (run) => {
  const MARKER = __MARKER__;
  const BUDGET = __BUDGET__;
  const COMPLETION = __COMPLETION__;
  const INVOKE_FUNCTION = __INVOKE_FUNCTION__;
  let userStarted = false;
  try {
    const MAX_DEPTH = 20;
    const MAX_NOTES = 20;
    const MAX_PATH = 200;
    const RESERVE = Math.min(3000, Math.floor(BUDGET / 10));
    const IDENT = /^[A-Za-z_$][\w$]*$/;
    const LIST_TAGS = new Set(['NodeList', 'HTMLCollection', 'Arguments', 'DOMTokenList', 'FileList',
      'HTMLAllCollection', 'HTMLOptionsCollection', 'HTMLFormControlsCollection', 'RadioNodeList',
      'DOMStringList', 'StyleSheetList', 'CSSRuleList', 'MediaList', 'TouchList', 'DOMRectList', 'NamedNodeMap']);
    let remaining = BUDGET - RESERVE;
    let noteUnits = 0;
    let noteCount = 0;
    const notes = [];
    const ancestors = [];
    const unitsOf = (text) => {
      let units = text.length;
      for (let index = 0; index < text.length; index += 1) {
        const code = text.charCodeAt(index);
        if (code > 127) units += 2;
        else if (code < 32 || code === 34 || code === 92) units += 1;
      }
      return units;
    };
    const fitPrefix = (text, allowance) => {
      let units = 0;
      let index = 0;
      while (index < text.length) {
        const code = text.charCodeAt(index);
        const cost = code > 127 ? 3 : (code < 32 || code === 34 || code === 92) ? 2 : 1;
        if (units + cost > allowance) break;
        units += cost;
        index += 1;
      }
      if (index > 0 && index < text.length) {
        const last = text.charCodeAt(index - 1);
        if (last >= 0xd800 && last <= 0xdbff) { index -= 1; units -= 3; }
      }
      return [index, units];
    };
    const clip = (value, max) => { const text = String(value); return text.length > max ? `${text.slice(0, max)}…` : text; };
    const clipPath = (path) => (path.length > MAX_PATH ? `${path.slice(0, MAX_PATH)}…` : path);
    const errorText = (error) => { try { return clip(String((error && error.message) || error), 300); } catch (_) { return 'unprintable error'; } };
    const note = (entry) => {
      noteCount += 1;
      const cost = unitsOf(entry.path) + 64;
      if (notes.length < MAX_NOTES && (notes.length === 0 || noteUnits + cost <= RESERVE)) {
        notes.push(entry);
        noteUnits += cost;
      }
    };
    const child = (path, key) => {
      if (path.length > MAX_PATH) return path;
      if (typeof key === 'number') return clipPath(`${path}[${key}]`);
      const shown = key.length > 60 ? `${key.slice(0, 60)}…` : key;
      return clipPath(IDENT.test(shown) ? `${path}.${shown}` : `${path}[${JSON.stringify(shown)}]`);
    };
    const tagOf = (value) => { try { return Object.prototype.toString.call(value).slice(8, -1); } catch (_) { return 'Object'; } };
    const preview = (type, description, extra) => {
      const out = { type, description: clip(description, 500), unserializable: true };
      if (extra) Object.assign(out, extra);
      remaining -= 48 + unitsOf(out.description) + (extra ? unitsOf(JSON.stringify(extra)) : 0);
      return out;
    };
    const nodeLabel = (node) => {
      if (node.nodeType !== 1) return String(node.nodeName || 'node');
      const tag = String(node.tagName || node.nodeName).toLowerCase();
      const id = node.id ? `#${node.id}` : '';
      const cls = typeof node.className === 'string' && node.className
        ? `.${node.className.split(/\s+/).filter(Boolean).slice(0, 3).join('.')}` : '';
      return `<${tag}${id}${cls}>`;
    };
    const describeSpecial = (value, tag) => {
      if (value === globalThis || tag === 'Window') return preview('window', value === globalThis ? 'window' : 'Window');
      if (typeof value.nodeType === 'number' && typeof value.nodeName === 'string') {
        return preview('node', nodeLabel(value), { node_name: value.nodeName });
      }
      if (value instanceof Error || tag === 'Error' || tag === 'DOMException') {
        const name = String(value.name || tag);
        const message = String(value.message || '');
        const stack = typeof value.stack === 'string' ? value.stack : '';
        return preview('error', `${name}: ${message}`, { name: clip(name, 200), message: clip(message, 1000), stack: clip(stack, 1000) });
      }
      if (typeof value.then === 'function') return preview('promise', tag === 'Promise' ? 'Promise' : `thenable ${tag}`);
      if (tag === 'RegExp') return preview('regexp', String(value));
      if (tag === 'ArrayBuffer' || tag === 'SharedArrayBuffer' || tag === 'DataView') {
        return preview(tag.toLowerCase(), `${tag}(${value.byteLength})`);
      }
      if (tag === 'WeakMap' || tag === 'WeakSet' || tag === 'WeakRef') return preview(tag.toLowerCase(), tag);
      return null;
    };
    const orNull = (encoded) => { if (encoded === undefined) { remaining -= 4; return null; } return encoded; };
    let serialize;
    const serializeList = (value, path, depth, tag) => {
      let length;
      try { length = value.length >>> 0; } catch (error) { return preview(tag, `unreadable ${tag}: ${errorText(error)}`); }
      const out = [];
      remaining -= 2;
      for (let index = 0; index < length; index += 1) {
        if (remaining <= 0) { note({ path, type: 'array', length, returned: index }); break; }
        let item;
        try { item = value[index]; } catch (error) { out.push(preview('error', `read failed: ${errorText(error)}`)); continue; }
        out.push(orNull(serialize(item, child(path, index), depth + 1, String(index))));
        remaining -= 1;
      }
      return out;
    };
    const serializeCollection = (value, path, depth, isMap) => {
      const items = [];
      const listPath = child(path, isMap ? 'entries' : 'values');
      let size = 0;
      try { size = value.size; } catch (_) { size = 0; }
      remaining -= 32;
      let index = 0;
      for (const entry of value) {
        if (remaining <= 0) { note({ path, type: isMap ? 'map' : 'set', length: size, returned: index }); break; }
        const entryPath = child(listPath, index);
        if (isMap) {
          items.push([orNull(serialize(entry[0], child(entryPath, 0), depth + 2, '0')), orNull(serialize(entry[1], child(entryPath, 1), depth + 2, '1'))]);
        } else {
          items.push(orNull(serialize(entry, entryPath, depth + 1, String(index))));
        }
        remaining -= 1;
        index += 1;
      }
      return isMap ? { type: 'map', size, entries: items } : { type: 'set', size, values: items };
    };
    const serializeObject = (value, path, depth, key, tag) => {
      let proto = null;
      try { proto = Object.getPrototypeOf(value); } catch (_) { proto = undefined; }
      const plain = proto === null || proto === Object.prototype;
      if (!plain) {
        let toJSON;
        try { toJSON = value.toJSON; } catch (error) { return preview(tag, `toJSON unreadable: ${errorText(error)}`); }
        if (typeof toJSON === 'function') {
          let converted;
          try { converted = toJSON.call(value, key); } catch (error) { return preview(tag, `toJSON threw: ${errorText(error)}`); }
          if (converted !== value) return serialize(converted, path, depth + 1, key);
        }
      }
      let keys;
      try { keys = Object.keys(value); } catch (error) { return preview(tag, `unreadable ${tag}: ${errorText(error)}`); }
      if (keys.length === 0 && !plain) {
        let name = tag;
        try { const ctor = value.constructor; if (ctor && typeof ctor.name === 'string' && ctor.name) name = ctor.name; } catch (_) { name = tag; }
        return preview(tag, name, { own_properties: 0 });
      }
      const out = Object.create(null);
      remaining -= 2;
      for (let index = 0; index < keys.length; index += 1) {
        const itemKey = keys[index];
        const keyCost = unitsOf(itemKey) + 4;
        if (keyCost > remaining) { note({ path, type: 'object', length: keys.length, returned: index }); break; }
        let item;
        try { item = value[itemKey]; } catch (error) {
          remaining -= keyCost;
          out[itemKey] = preview('error', `getter threw: ${errorText(error)}`);
          continue;
        }
        if (item === undefined) continue;
        remaining -= keyCost;
        const encoded = serialize(item, child(path, itemKey), depth + 1, itemKey);
        if (encoded !== undefined) out[itemKey] = encoded;
      }
      return out;
    };
    serialize = (value, path, depth, key) => {
      if (value === undefined) return undefined;
      if (value === null) { remaining -= 4; return null; }
      const kind = typeof value;
      if (kind === 'string') {
        const [kept, used] = fitPrefix(value, Math.max(0, remaining - 2));
        if (kept === value.length) { remaining -= used + 2; return value; }
        note({ path, type: 'string', length: value.length, returned: kept });
        remaining = 0;
        return value.slice(0, kept);
      }
      if (kind === 'number') {
        if (!Number.isFinite(value)) return preview('number', String(value));
        remaining -= String(value).length;
        return value;
      }
      if (kind === 'boolean') { remaining -= value ? 4 : 5; return value; }
      if (kind === 'bigint') return preview('bigint', `${value}n`);
      if (kind === 'symbol') return preview('symbol', String(value));
      if (kind === 'function') {
        let name = '';
        try { name = String(value.name || ''); } catch (_) { name = ''; }
        return preview('function', name ? `[function ${name}]` : '[function]');
      }
      if (ancestors.includes(value)) return preview('object', 'Circular reference', { circular: true });
      const tag = tagOf(value);
      if (depth >= MAX_DEPTH) { note({ path, type: 'depth', depth }); return preview(tag, tag, { depth_limited: true }); }
      let special = null;
      try { special = describeSpecial(value, tag); } catch (error) { return preview(tag, `unreadable ${tag}: ${errorText(error)}`); }
      if (special) return special;
      ancestors.push(value);
      try {
        let listLike = false;
        try { listLike = Array.isArray(value) || LIST_TAGS.has(tag) || (ArrayBuffer.isView(value) && tag !== 'DataView'); } catch (_) { listLike = false; }
        if (listLike) return serializeList(value, path, depth, tag);
        if (tag === 'Map' || tag === 'Set') {
          try { return serializeCollection(value, path, depth, tag === 'Map'); } catch (error) { return preview(tag, `unreadable ${tag}: ${errorText(error)}`); }
        }
        return serializeObject(value, path, depth, key, tag);
      } finally {
        ancestors.pop();
      }
    };
    const describeFailure = (error) => {
      let name = 'Error';
      let message = 'Unprintable thrown value';
      try { if (error && error.name) name = String(error.name); } catch (_) { name = 'Error'; }
      try { message = String((error && (error.stack || error.message)) || error); } catch (_) {
        try { message = Object.prototype.toString.call(error); } catch (__) { message = 'Unprintable thrown value'; }
      }
      return { name: clip(name, 200), error: clip(message, 4000) };
    };
    let raw;
    try {
      userStarted = true;
      if (INVOKE_FUNCTION) {
        const target = run();
        if (typeof target !== 'function') throw new TypeError('Browser evaluate fn did not resolve to a function');
        raw = await target();
      } else {
        raw = await run();
      }
    } catch (error) {
      return { [MARKER]: 2, ok: false, stage: 'run', ...describeFailure(error) };
    }
    const envelope = { [MARKER]: 2, ok: true, completion: COMPLETION, budget: BUDGET };
    if (raw === undefined) {
      envelope.value_type = 'undefined';
    } else {
      try { envelope.value = serialize(raw, '$', 0, ''); } catch (error) {
        return { [MARKER]: 2, ok: false, stage: 'serialize', ...describeFailure(error) };
      }
    }
    if (noteCount) {
      envelope.truncated = true;
      envelope.truncations = notes;
      envelope.truncation_count = noteCount;
    }
    return envelope;
  } catch (_wrapperError) {
    return { [MARKER]: 2, ok: false, stage: 'wrapper', name: 'EvaluateWrapperError', error: 'Browser evaluate wrapper failed', user_code_started: userStarted };
  }
})(
""".lstrip("\n")
EVALUATE_WRAPPER_SUFFIX = "\n)"
EVALUATE_WRAPPER_PREFIX_LINE_BREAKS = EVALUATE_WRAPPER_PREFIX.count("\n")

__all__ = ["EVALUATE_WRAPPER_PREFIX", "EVALUATE_WRAPPER_PREFIX_LINE_BREAKS", "EVALUATE_WRAPPER_SUFFIX"]
