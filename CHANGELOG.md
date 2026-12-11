# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.4] - 2026-12-11

### Fixed

- README install section contradicted itself: it announced the PyPI release
  while still presenting the `git+https` URL as "the install path that works
  today", with no `pip install browser-contract` command anywhere. Both paths
  are now shown, PyPI first.

## [1.0.3] - 2026-12-11

### Changed

- Published to PyPI as `browser-contract`. `pip install browser-contract` now
  resolves; the `git+https` form still works and installs identical code.
- README no longer claims the package is absent from PyPI.
- `__version__` fallback literal realigned with packaging metadata (it still
  said 1.0.1 while `pyproject.toml` said 1.0.2).

## [1.0.2] - 2026-12-11

### Fixed

- **The package did not import on Python 3.10, which it declares support for.**
  Six modules imported `UTC` from `datetime`, but that name was added in 3.11,
  so on 3.10 the package raised `ImportError: cannot import name 'UTC'` before
  any test could run. `timezone.utc` is the same object and has existed since
  3.2; it now lives once in `browser_contract/_compat.py` and the six modules
  import from there. Behaviour is identical on 3.11 and 3.12.

  This was invisible to the entire 3.12 development environment — the name
  exists on the interpreter running the tests. CI caught it only because the
  matrix includes 3.10.

### Added

- **`tests/test_python_floor.py`**: a static guard that reads the package source
  and fails on any name added after 3.10 (`datetime.UTC`, `typing.Self`,
  `tomllib`, `itertools.batched`, and a short explicit list), so the declared
  floor is enforced on every interpreter rather than only on the 3.10 CI leg.
  It carries a negative control: the scanner is asserted to reject the exact
  import that shipped broken, and to accept the compat form.

## [1.0.1] - 2026-12-11

### Fixed

- **Three README examples did not run.** The unverified-viewport block called
  `build_display_snapshot` without importing it (`NameError`), and two
  navigation-admission blocks used top-level `await` (`SyntaxError` in a plain
  script); one of those also referenced a `mixed` resolver that was never
  defined. All five blocks are now self-contained and run as written.
- **Packaging metadata that would stop building.** `project.license` was a TOML
  table and the classifiers carried `License :: OSI Approved :: MIT License`.
  setuptools rejects both from 2027-02-18. Replaced with the SPDX string plus
  `license-files`, so the wheel emits `License-Expression: MIT`.
- **`__version__` had a second owner.** It was a hardcoded literal while
  `pyproject.toml` owned the released version, so an installed package could
  report a version that was never published. It now resolves from installed
  distribution metadata with a literal fallback.

### Added

- **`tests/test_readme_examples.py`**: every fenced Python block is compiled and
  each is executed in a fresh interpreter, so a block cannot pass by borrowing a
  name from an earlier one. Verified by negative control: restoring the old
  README fails three tests.

### Tests

265 passed, 16 skipped (the skips need a local Node Playwright install), up from
259 passed.

## [1.0.0] - 2026-12-11

First release. Extracted from a working browser automation layer, reduced to the
decisions that are independent of any transport, and hardened so that every
retained fact is asserted by a test.

### Added

- **Coordinate and viewport contract.** `build_display_snapshot`,
  `clamp_coordinate_transform`, `build_resolved_target`,
  `target_coordinates_are_suspect`, `element_rect_from_payload`,
  `resolved_target_geometry_error`, and the projection helpers. The central
  distinction: clamping after resolution against a *verified* viewport is
  intended (requested 1183,785 → resolved 973,767, `clamped=True`), while
  building a ceiling from an *unverified* viewport is a defect and yields no
  ceiling at all. 44 tests, with the two facts adjacent and separately asserted.
- **Navigation admission** (`url_safety`). Scheme, embedded credentials and every
  resolved address are checked before anything connects. The resolver is
  injected, so the entire matrix is covered without a live socket. IPv4-mapped
  IPv6 addresses are unwrapped; one private answer among public ones refuses the
  host. 55 tests.
- **Frame geometry** (`services/browser/frames`). Owner transform composition
  top → innermost, geometry translation, path rules for refs/selectors/find/drag/
  fields, depth and node budgets, and typed refusals that state whether a side
  effect started.
- **Frame router** (`runtime_adapters/browser_use_frames`). A pure protocol
  implementation that takes an injected `send` callable and never opens a
  connection.
- **Snapshot and evaluate surfaces.** DOM script builders, the snapshot
  formatter, bounded truncation, evaluate source compilation and scanning.
- **Contract shapes** (`contracts/browser`). Action, snapshot, policy, limits,
  occupancy, emulation, tab, keys, timeouts and compatibility, as typed
  dataclasses with runtime payload round trips.
- **Provenance document** (`docs/observed-behavior.md`) recording every contract
  fact with a `DOC` / `OBS` / `OBS+` / `SPEC` class and a way to re-check it.
- **CI** on Python 3.10, 3.11 and 3.12, plus an AST guard that fails if a
  third-party import enters the package, and a clean-interpreter import check
  over every submodule.

### Deliberately excluded

- **Browser drivers and transports.** No module holds a browser handle, opens a
  connection, or reads a session store. Adapters that drive a live browser are
  the runtime, not the contract.
- **HTTP client dependencies.** The SSRF transport classes were dropped; only the
  two pure admission functions are kept. The package has no third-party
  dependencies at all.
- **Service-layer orchestration.** Session stores, authority services, credential
  resolution and tool handlers are consumers of these contracts, not part of them.
- **Adapter-specific response validation.** Where a rule existed only inside one
  adapter — how it validates a malformed transport response, which settle and
  keyboard preambles it skips — it was not asserted here. A test that asserts one
  adapter's stub is a tautology wearing a contract's name, and it would have
  inflated the test count while proving nothing about the contract.

### Notes on scope

The extracted tree was measured by dependency closure rather than by directory
listing: 39 leaf modules plus package facades. Two modules needed small
adjustments to be includable — one inlined a single string constant it imported
from a service module, and one facade dropped exports for modules outside the
closure.

Tests were recovered by re-expressing real knowledge against the pure modules,
not by stubbing the excluded adapters. 259 tests pass; 16 skip because they need
a real browser engine, which this package does not ship.
