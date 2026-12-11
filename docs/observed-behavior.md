# Observed behavior and evidence

Every contract fact in this library is recorded here with the evidence it rests
on. The rule this document enforces is simple: **if a fact is not listed here
with a provenance class, it does not belong in the code.**

## Provenance classes

| Class | Meaning |
|---|---|
| **`DOC`** | Stated in the documentation of the browser engine, the CDP protocol, or the Web platform specification the behavior derives from. |
| **`OBS`** | Observed empirically against a live browser while building the automation layer this library was extracted from — typically a value the page reported that differed from what was assumed. |
| **`OBS+`** | Observed empirically *and* contradicted the documented or intuitive expectation. These are the facts most likely to be wrong in a hand-written implementation, and they are the reason this library exists. |
| **`SPEC`** | A decision this library makes about its own contract: an ordering, a refusal, a budget. Not a claim about any browser. |

A `DOC` fact can be re-checked by reading the engine documentation. An `OBS` fact
can be re-checked by running the probe in the "Reproduce" column. A `SPEC` fact is
re-checkable by reading the code and the test named beside it.

Nothing here is inferred from a blog post, a third-party wrapper, or a guess about
what a browser "probably" does.

## What is deliberately absent

- **No adoption claims.** This document does not state who uses the library or
  where it runs in production. There is nothing to cite for such claims.
- **No performance claims.** No latency, throughput or cost numbers appear
  anywhere in this repository, because none were measured under conditions that
  would make them meaningful.
- **No roadmap presented as fact.** Where behavior was not verified, the code
  refuses or reports `None` rather than filling the gap, and this document says
  so explicitly.

---

## 1. Coordinates and the viewport

This is the most consequential section in the library. Two facts live here that
look contradictory and are not.

### 1.1 Clamping after resolution is intended

| Fact | Class | Reproduce |
|---|---|---|
| A resolved point outside a **verified** viewport is clamped to the last reachable pixel | `SPEC` | `clamp_coordinate_transform(1183, 785, snapshot_974x768)` → resolved `(973, 767)`, `clamped=True` |
| The ceiling is `viewport - 1`, not `viewport` | `SPEC` | A 974-column viewport addresses 0..973. `clamp_coordinate_transform(974, 768, ...)` clamps; `(973, 767)` does not |
| `clamped=True` is a signal, not an error | `SPEC` | The transform reports both requested and resolved values, and the action succeeds |
| With no verified snapshot there is no clamp at all | `SPEC` | `clamp_coordinate_transform(1183, 785, None)` → `None` |

`tests/test_browser_coordinate_viewport_contract.py::test_clamp_after_resolution_is_the_intended_contract`

### 1.2 Clamping against an unverified viewport is a lie

| Fact | Class | Reproduce |
|---|---|---|
| The outer window size is **not** the DOM viewport | `OBS+` | An Electron window reported 827x704 while the page's own `innerHeight` was 761 |
| Using the window size as a ceiling clamps a *valid* point to a *wrong* coordinate | `OBS+` | A valid point at y=770 was clamped to 703; the press landed on nothing and the miss was reported as a stale snapshot |
| Therefore an unverified viewport yields **no** ceiling rather than a substituted one | `SPEC` | `build_display_snapshot({"dom_viewport_verified": False, "viewport_width": 827, ...})` → `None` |

`tests/test_browser_coordinate_viewport_contract.py::test_unverified_dom_viewport_never_becomes_a_clamp_ceiling`

The two facts are adjacent on purpose and tested separately. The library's value
is that it encodes *which* clamp is correct, not that clamping is good or bad.

### 1.3 The verification flag has three states, not two

| Fact | Class | Reproduce |
|---|---|---|
| `dom_viewport_verified: False` **with** a source viewport uses the source viewport | `SPEC` | The guard rejects a *substitute*, not a real measurement |
| `dom_viewport_verified: False` **without** a source viewport yields `None` | `SPEC` | No ceiling |
| The key **absent** falls back to the reported viewport | `SPEC` | Pinned as a known residual risk: a runtime that never reports the flag keeps the older behavior |

The third row is recorded deliberately. It is a boundary of the contract, not an
oversight, and a change to it should be a decision rather than a surprise.
`tests/test_browser_coordinate_viewport_contract.py::test_an_absent_verification_flag_falls_back_to_the_reported_viewport`

### 1.4 DOM client pixels are not rescaled

| Fact | Class | Reproduce |
|---|---|---|
| Snapshot nodes and target payloads are **not** rescaled to an input surface | `OBS+` | A probe reporting source 774x763 and input 1280x720 must leave nodes unchanged; scaling them corrupts every click target |
| Diagnostic fields (page size, scroll, origin) *are* rescaled | `SPEC` | They describe the page, not a click target, so a verification summary compares like with like |

`tests/test_browser_coordinate_viewport_contract.py::test_snapshot_nodes_are_not_rescaled_to_the_input_surface`

### 1.5 Suspect points route instead of pressing

| Fact | Class | Reproduce |
|---|---|---|
| A point outside a verified viewport is suspect | `SPEC` | `target_coordinates_are_suspect({"x": 640, "y": 770}, snapshot_950x761)` → `True` |
| The edge comparison is `>=`, so the last reachable pixel is reachable | `SPEC` | `x=949` is fine; `x=950` is suspect on a 950-wide viewport |
| `0,0` is suspect when the bounding box places the element elsewhere | `OBS+` | `0,0` is the classic "resolution silently failed" coordinate |
| `0,0` is accepted when the element really is at the origin | `SPEC` | The rule is a heuristic, not a blanket ban |

---

## 2. Frames

| Fact | Class | Reproduce |
|---|---|---|
| A frame-local point composes to the top viewport through every owner transform | `DOC` | Owner at (300,100) scale 1: local `(40,30)` → `(340,130)` |
| Composition is top → innermost, and an inner scale applies to the inner offset only | `DOC` | Owners `(10,20)` then `(5,6,0.5)` → origin `(15,26)`, scale `0.5` |
| The frame input payload carries the **local** point, not the composed one | `SPEC` | Sending the composed point would apply the owner offset twice |
| A point the owner intercepts is not actionable | `SPEC` | `point_hits_owner: False` → reason `frame_pointer_intercepted`, `input_dispatched: False` |
| A point outside the visible frame area is not actionable | `SPEC` | `point_inside: False` → reason `frame_point_outside_visible_frame` |
| A runtime that cannot reach a frame refuses rather than acting on the top page | `SPEC` | `browser_frame_unsupported` / `frame_cdp_unavailable`, `side_effect_started: False` |
| A vanished frame owner is a stale ref with a safe retry, not a generic failure | `SPEC` | `browser_snapshot_ref_stale` with `recovery.safe_retry: True` |
| Frame depth is bounded | `SPEC` | `BROWSER_FRAME_MAX_DEPTH`; exceeding it marks the frame `skipped` with `frame_depth_exceeded` |
| A frame that cannot be read keeps its owner line with a reason | `SPEC` | `frame_status` / `frame_reason` rather than a silent omission |

`tests/test_browser_frames_contract.py`

---

## 3. Find

| Fact | Class | Reproduce |
|---|---|---|
| A hydrated ref targets the captured token, not a re-run name search | `SPEC` | The token appears in the generated script; re-searching by name would retarget the action when the page changed |
| A token target needs no name or selector | `SPEC` | `{"element_token": "..."}` alone is a valid target |
| A non-empty `frame_selector` is refused by the top-page builder | `SPEC` | Raises `ValueError("frame_selector selects the frame document; run find inside that frame")` |
| `""` and `[]` mean "no frame" and pass | `SPEC` | They must not trigger the refusal |
| `exact=True` is case-insensitive, whitespace-normalized full equality | `DOC` | Not prefix truncation |
| `nth` selects one zero-based ranked match, not a pagination offset | `SPEC` | `match_count` counts before `nth`/`limit`; `truncated` indicates limit omission only |
| Find does not focus, scroll, click, or mutate the DOM | `SPEC` | The generated script contains no `focus(`, `.click(`, `dispatchEvent`, or `.value =`; `scrollIntoView` appears only for visibility measurement |
| Visibility is a DOM heuristic, not click-actionability | `SPEC` | Disabled and offscreen elements may be returned and are not scrolled or hit-tested |
| An empty search succeeds with an empty list | `SPEC` | Absence is a result, not an error |
| Find items carry the frame they were found in | `SPEC` | The frame survives the runtime payload round trip, so a later click cannot lose it |

`tests/test_browser_semantic_find_contract.py`

---

## 4. Navigation admission

| Fact | Class | Reproduce |
|---|---|---|
| Only `http` and `https` are admissible schemes | `SPEC` | `file://`, `ftp://`, `javascript:`, `data:`, `ws://` → `blocked_url_scheme` |
| Scheme is checked before the host is read | `SPEC` | `file:///etc/passwd` is a scheme violation, never a hostname |
| Embedded credentials are refused before resolution | `SPEC` | `http://user:pass@host` → `blocked_url_credentials`; the secret has already leaked to every layer that logs the URL |
| Loopback, private, link-local, reserved, multicast and unspecified addresses are blocked | `DOC` | RFC 6890 special-purpose ranges; expressed as address properties so a future reservation is still caught |
| IPv4-mapped IPv6 addresses are unwrapped before classification | `OBS+` | `::ffff:127.0.0.1` is loopback in an IPv6 costume; checking only IPv6 properties lets it through |
| **Every** answer must be public | `OBS+` | A host answering with one public and one loopback address is refused; accepting the public half is how DNS rebinding wins |
| `localhost`, `localhost.localdomain`, `metadata.google.internal` and `*.localhost` are refused by name | `SPEC` | Resolving them is the thing being refused |
| A literal IP is classified directly and never reaches a resolver | `SPEC` | No resolution is needed to know what `127.0.0.1` is |
| A scoped IPv6 literal (`fe80::1%eth0`) is still classified | `SPEC` | The zone selects an interface, not a different destination |
| A resolver returning junk produces a refusal, not a crash | `SPEC` | `url_dns_resolution_failed` |
| An empty answer is a resolution failure | `SPEC` | Distinct from a blocked answer |

`tests/test_url_safety_contract.py`

### 4.1 The probe is injected

Name resolution is the only part of the admission decision that needs the outside
world, so it is the only part that is injected. Every function takes an optional
`resolver` of shape `(hostname, port) -> Iterable[address]`.

**The admission logic is pure and testable without a live socket.** The full
matrix above — blocked ranges, credential-bearing URLs, bad schemes, unresolvable
hosts, rebinding — is covered by passing a resolver that returns a literal address
list. No test in this repository opens a network connection.

What is deliberately **not** here: transport-level enforcement. A client that
resolves once, verifies every answer, and then connects to the pinned address so a
second lookup cannot change the destination is a property of that client's
transport, not of the admission decision. This module gives a caller the verified
address set and a verdict; what the caller pins is the caller's business.

---

## 5. Snapshots and evaluate

| Fact | Class | Reproduce |
|---|---|---|
| Snapshot node budgets are bounded and reported | `SPEC` | A bounded snapshot says how much it omitted rather than silently truncating |
| A subtree snapshot starts at an exact token and fails closed when stale | `SPEC` | A replaced node with the same semantics is rejected |
| The element token registry is per-document | `SPEC` | `document_token` identifies the registry generation |
| An evaluate result is bounded and marked | `SPEC` | The result marker distinguishes a real payload from page content |
| A repeated screenshot frame is annotated rather than silently returned | `SPEC` | `REPEATED_FRAME_NOTE`; an unchanged frame is information, not a new observation |

---

## 6. Emulation

| Fact | Class | Reproduce |
|---|---|---|
| `emulate(mobile=true)` names one concrete device | `SPEC` | Exact width, height, scale factor and touch points, not a device class |
| The user-agent template renders the Chrome major version | `DOC` | The rendered string is what a site reads, so it is compared rather than the template |
| A product string and a bare version both yield the major | `OBS` | `HeadlessChrome/151.0.7049.114` and `151.0.7042.0` both → `151` |
| An unreadable version yields nothing rather than a guess | `SPEC` | `None`, not a default |
| Verified and observed-only facts are disjoint | `SPEC` | A fact cannot be both |
| The probe reports exactly the declared fact names | `SPEC` | A probe reporting an undeclared fact invites trust in something unlisted |

`tests/test_browser_emulation_contract_parity.py`

---

## 7. What this library does not claim

- It does not claim to drive a browser. It has no driver and no transport.
- It does not claim to be a security boundary on its own. It decides admission;
  the caller must still pin the verified address in its transport (§4.1).
- It does not claim browser-version coverage. Facts here are about the Web
  platform and CDP, which are stable, not about one engine release.
- It does not claim that a passing test proves a behavior absent. A test is
  coverage evidence for what it asserts, nothing more.
