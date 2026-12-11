# browser-contract

[![CI](https://github.com/hee55e/browser-contract/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/hee55e/browser-contract/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**A verified contract layer for browser automation: it encodes the rules a browser
controller has to obey, and refuses the requests that only look valid.**

Browser automation fails in ways that are hard to attribute. A click lands on
nothing and the code reports a stale snapshot. A coordinate is clamped to a
ceiling built from the wrong number, so a valid point becomes a wrong one. A
navigation to a URL the caller was never granted reaches a cloud metadata
endpoint. A find re-runs a name search after the page changed and acts on a
different element than the one that was found.

This library owns those decisions. It has no browser driver, no transport, and no
dependencies — standard library only.

```bash
pip install browser-contract
```

From the repository instead, if you prefer to track `main`:

```bash
pip install git+https://github.com/hee55e/browser-contract
```

Published on PyPI as [`browser-contract`](https://pypi.org/project/browser-contract/).
Both install paths resolve to the same code.

## Try it in five seconds

`validate_public_http_url` is `async` because it resolves the host before deciding.
Paste this and watch it refuse five requests that look fine:

```python
import asyncio
from browser_contract.url_safety import validate_public_http_url

URLS = [
    "https://example.com/ok",
    "file:///etc/passwd",
    "http://user:pass@example.com/",
    "http://169.254.169.254/latest/meta-data/",
    "http://localhost:3001/",
]

async def main():
    for url in URLS:
        r = await validate_public_http_url(url)
        print(f"{str(r.ok):5} {r.error_code or '-':<26} {url}")

asyncio.run(main())
```

Actual output on Python 3.12:

```text
True  -                          https://example.com/ok
False blocked_url_scheme         file:///etc/passwd
False blocked_url_credentials    http://user:pass@example.com/
False blocked_private_url        http://169.254.169.254/latest/meta-data/
False blocked_private_url        http://localhost:3001/
```

A refusal is not a boolean. `error_code` names which rule fired, and `detail`
carries the evidence — for the metadata endpoint it reports the blocked address,
for `localhost` it reports the host. A caller can log that, and a reviewer can
check it.

To verify the claims yourself, clone and run the suite:

```bash
git clone https://github.com/hee55e/browser-contract
cd browser-contract
pip install -e ".[test]"
python -m pytest tests -q
```

The suite is green on 3.10, 3.11 and 3.12. A count is not printed here on purpose:
the number depends on the machine. Tests that need a real browser skip
without `PLAYWRIGHT_MODULE`, and the README examples are collected as tests, so
editing this file changes the total. A pinned number would be wrong on your
machine the moment you ran it, and this file would be claiming something it
cannot know.

Requires Python 3.10+. CI runs the suite on Python 3.10, 3.11 and 3.12.

The 16 skips are browser-backed tests that need a real engine (Playwright). They
skip rather than fail because this package does not ship one. Set
`PLAYWRIGHT_MODULE` to a Playwright install directory to run them.

---

## Where this comes from

This library is the contract layer of a larger system that runs AI agents against
a real browser, and it is the part that can be published on its own. The system
behind it is documented with measured numbers, a demo video captured from the
running instance, and its known limits stated plainly:

**[github.com/hee55e/kait-proof](https://github.com/hee55e/kait-proof)**

The case study there is deliberately unflattering in places — it lists what is
not built, what is not verified, and what has zero external users. If you are
evaluating whether to depend on this code, that document is the honest starting
point, not this README.

---

## What it guarantees

Six properties, each enforced by tests:

1. **A clamp is only applied against a verified viewport.** Clamping after
   resolution is intended behavior; building a ceiling from an unverified
   viewport is a defect. The two are distinguished, not conflated.
2. **A coordinate that cannot be pressed is not pressed.** A point outside a
   verified viewport, outside its own bounding box, or at `0,0` when the element
   is elsewhere routes to the semantic lane instead of dispatching input.
3. **A frame target stays in its frame.** A frame-local point composes to the top
   viewport exactly once, and a runtime that cannot reach the frame refuses
   rather than acting on the top page.
4. **Navigation admission is decided before anything connects.** Scheme,
   credentials and every resolved address are checked; one private answer among
   public ones refuses the whole host.
5. **A token identifies the element that was captured.** A hydrated ref targets
   its token, never a re-run name search.
6. **A refusal says what did not happen.** Errors carry `side_effect_started` and
   a `recovery` hint, so a caller can distinguish "nothing happened" from
   "something happened and then failed".

---

## The two coordinate facts

This is the part most implementations get wrong, and the reason the library
exists. Two facts look contradictory and are not.

### Clamping after resolution is correct

The caller asked for a point, the point was resolved against a **verified**
viewport, and the resolved point sits outside it. Clamping to the last reachable
pixel honours the request as closely as the surface allows, and the transform
records that it happened:

```python
from browser_contract.services.browser.interaction import (
    build_display_snapshot, clamp_coordinate_transform,
)

snapshot = build_display_snapshot({"source_viewport_width": 974, "source_viewport_height": 768})
transform = clamp_coordinate_transform(1183, 785, snapshot)

transform.requested_x, transform.requested_y   # (1183, 785)
transform.resolved_x, transform.resolved_y     # (973, 767)
transform.clamped                              # True  <- a signal, not an error
```

The ceiling is `viewport - 1`: a 974-column viewport addresses 0..973.

### Clamping against an unverified viewport is a lie

If the runtime could not read `window.innerWidth`/`innerHeight` and reported only
the outer window size, that number is **not** the DOM viewport and cannot be a
ceiling. Observed: a window reporting 827x704 while the page's own `innerHeight`
was 761. Substituting the window size clamped a valid point at y=770 down to 703,
the press landed on nothing, and the miss was reported as a stale snapshot.

So an unverified viewport produces **no** ceiling rather than a wrong one:

```python
from browser_contract.services.browser.interaction import build_display_snapshot

build_display_snapshot({
    "dom_viewport_verified": False,
    "viewport_width": 827, "viewport_height": 704,
})   # None
```

No ceiling is better than a wrong one. `clamp_coordinate_transform(x, y, None)`
returns `None` and the coordinate passes through untouched.

Both facts are tested, adjacent and separately:
`tests/test_browser_coordinate_viewport_contract.py`.

---

## Navigation admission: the probe is injected, the logic is pure

A navigation request asks the process to reach a host the page chose, which makes
the URL an attack surface. This library decides admission without opening a
socket.

Name resolution is the only part that needs the outside world, so it is the only
part that is injected:

```python
import asyncio
from browser_contract.url_safety import validate_public_http_url

async def resolver(hostname: str, port: int):
    return ["93.184.216.34"]

async def main():
    result = await validate_public_http_url("https://example.test/", resolver=resolver)
    print(result.ok)                 # True
    print(result.resolved_addresses)  # ('93.184.216.34',)

asyncio.run(main())
```

**The network probe is injected; the admission logic is pure and testable
without a live socket.** Every blocked range, credential-bearing URL, bad scheme,
unresolvable host and rebinding shape is covered by passing a resolver that
returns a literal address list. No test in this repository opens a connection,
and the package has no HTTP client dependency — not `httpx`, not `httpcore`, not
`requests`.

What is deliberately out of scope: transport-level enforcement. A client that
resolves once, verifies every answer, and then connects to the *pinned* address
so a second lookup cannot change the destination is a property of that client's
transport. This module hands the caller the verified address set and a verdict;
what the caller pins is the caller's business. That split is why the package can
stay dependency-free and still be tested exhaustively.

### Every answer must be public

A host that resolves to one public address and one loopback address is refused.
The caller cannot choose which one a connection will use, and accepting the
public half is exactly how DNS rebinding succeeds.

```python
import asyncio
from browser_contract.url_safety import validate_public_http_url

async def mixed(hostname: str, port: int):
    return ["93.184.216.34", "127.0.0.1"]

async def main():
    result = await validate_public_http_url("http://example.test/", resolver=mixed)
    print(result.error_code)   # 'blocked_private_url'

asyncio.run(main())
```

IPv4-mapped IPv6 addresses are unwrapped first: `::ffff:127.0.0.1` is loopback
wearing an IPv6 costume, and checking only the IPv6 properties lets it through.

---

## Frames

A frame-local coordinate has to compose through every owner to reach the top
viewport, and exactly once:

```python
from browser_contract.services.browser.frames import (
    compose_browser_frame_transform, translate_browser_frame_geometry,
)

transform = compose_browser_frame_transform([{"origin_x": 300, "origin_y": 100, "scale": 1}])
translate_browser_frame_geometry({"x": 40, "y": 30}, transform)   # {'x': 340, 'y': 130}
```

The frame *input payload* keeps the local point. Sending the composed point would
apply the owner offset a second time.

A point the owner intercepts, or one outside the visible frame area, is not
actionable and is refused with `input_dispatched: False`. A runtime that cannot
reach the frame document reports `browser_frame_unsupported` rather than typing
into whatever happens to be focused on the top page.

---

## What it refuses to do

- **No silent fallback to the top page.** A frame-scoped target stays frame-scoped.
- **No re-search by name for a hydrated ref.** The token is the identity.
- **No clamp without a verified ceiling.** `None`, not a guess.
- **No partial DNS acceptance.** One private answer refuses the host.
- **No `0,0` press when the element is elsewhere.** That coordinate is the
  signature of a resolution that silently failed.

---

## Layout

```
browser_contract/
  contracts/browser/       typed shapes: action, snapshot, policy, limits, emulation, tab
  services/browser/
    interaction.py         coordinate resolution, clamping, suspect-point routing
    frames.py              frame geometry composition, path rules, budgets
    navigation_guard.py    navigation admission built on url_safety
    policy.py              policy evaluation
    snapshot/              DOM scripts and the formatter that builds the snapshot
    runtime_adapters/      pure emulation projection and the frame router
    evaluate_*.py          evaluate source compilation, scanning, wrapping
  url_safety.py            URL admission with an injected resolver
  utils/                   text coercion and bounded truncation
```

The `runtime_adapters` package contains only adapters that hold no browser
handle. Adapters that drive a live browser are the runtime, not the contract, and
are deliberately absent.

---

## Evidence

Every contract fact is recorded in [`docs/observed-behavior.md`](docs/observed-behavior.md)
with a provenance class — `DOC`, `OBS`, `OBS+` or `SPEC` — and a way to
re-check it. The rule that document enforces: **if a fact is not listed there
with a provenance class, it does not belong in the code.**

There are no adoption claims, no performance claims, and no roadmap presented as
fact in this repository. Where behavior was not verified, the code refuses or
reports `None` rather than filling the gap.

---

## License

MIT. See [LICENSE](LICENSE).
