"""Console-style source compiler for the public browser ``evaluate`` action.

Pure module: no browser runtime, adapter or I/O imports.  It decides how the
caller's JavaScript source becomes the runner function that the evaluate
wrapper (``evaluate_script.py``) calls, with DevTools-console value semantics
and call-local declarations (owner decision D1):

* the source runs as the body of an async function, so top-level ``await`` and
  ``return`` work and ``let``/``const``/``var``/``function`` stay local to the
  call (no page-global pollution, ``var location`` never navigates);
* when the last top-level statement is an expression statement, its value is
  the result;
* a source that is exactly one function literal is invoked (``fn`` contract);
* when the scanner cannot classify the source it never guesses: the source is
  used untransformed and V8 stays the judge (completion ``"unknown"``).

The scanner (``evaluate_scanner.py``) is one forward pass over the source with
explicit stacks (no recursion), so deeply nested input degrades to
"untransformed" instead of raising ``RecursionError``.  Sources longer than
``EVALUATE_TRANSFORM_MAX_SOURCE_CHARS`` are never transformed, which bounds the
synchronous CPU time spent here inside the async adapters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from browser_contract.services.browser.evaluate_scanner import (
    EvaluateSourceScanError,
    ScanToken,
    StatementScanner,
    is_punct,
    partner_map,
    scanner_table_signature,
    strip_semicolons,
)

EVALUATE_TRANSFORM_MAX_SOURCE_CHARS = 100_000
_MAX_UNWRAP_LEVELS = 8

COMPLETION_EMPTY = "empty"
COMPLETION_EXPRESSION = "expression"
COMPLETION_FUNCTION = "function"
COMPLETION_STATEMENT = "statement"
COMPLETION_UNKNOWN = "unknown"

_LINE_BREAK_RE = re.compile(r"\r\n|[\n\r\u2028\u2029]")
_STATEMENT_KEYWORDS = frozenset({
    "var", "const", "if", "for", "while", "do", "switch", "try", "throw", "return", "break",
    "continue", "debugger", "with", "function", "class", "export",
})
_LITERAL_WORDS = frozenset({"true", "false", "null", "this"})


@dataclass(frozen=True)
class EvaluateRunner:
    """One JavaScript runner function expression built from the caller's source.

    ``source_start`` is the index in the caller's source where the embedded
    contiguous slice begins and ``prefix_line_breaks`` counts the line breaks
    of the runner text before that slice; both are ``None`` when the runner
    does not embed the source as one contiguous slice.
    """

    text: str
    source_start: int | None = None
    prefix_line_breaks: int | None = None


@dataclass(frozen=True)
class CompiledEvaluateSource:
    runner: EvaluateRunner
    completion: str
    invoke_function: bool = False
    # Only set when ``runner`` transformed the source: the untransformed body,
    # tried once when the transformed runner does not compile.
    untransformed_runner: EvaluateRunner | None = None
    detail: str = ""


def _strip_outer_parens(tokens: list[ScanToken], partners: list[int]) -> tuple[int, int]:
    lo, hi, levels = 0, len(tokens), 0
    while hi - lo >= 2 and is_punct(tokens[lo], "(") and partners[lo] == hi - 1 and levels < _MAX_UNWRAP_LEVELS:
        lo, hi, levels = lo + 1, hi - 1, levels + 1
    return lo, hi


def _is_function_literal(tokens: list[ScanToken], *, allow_bare_arrow: bool = True) -> bool:
    """True when the whole token run is one function or arrow literal (parens allowed).

    ``allow_bare_arrow=False`` rejects an unparenthesized arrow: in ``() => f()``
    the call belongs to the arrow body, so it is not an invoked literal.
    """
    partners = partner_map(tokens)
    lo, hi = _strip_outer_parens(tokens, partners)
    if lo >= hi:
        return False
    if lo > 0:
        allow_bare_arrow = True
    index = lo
    if (
        tokens[index].kind == "ident" and tokens[index].text == "async"
        and index + 1 < hi and not tokens[index + 1].nl_before and not is_punct(tokens[index + 1], "=>")
    ):
        index += 1
    head = tokens[index]
    if head.kind == "ident" and head.text == "function":
        cursor = index + 1
        if cursor < hi and is_punct(tokens[cursor], "*"):
            cursor += 1
        if cursor < hi and tokens[cursor].kind == "ident":
            cursor += 1
        if cursor >= hi or not is_punct(tokens[cursor], "("):
            return False
        close = partners[cursor]
        if close < 0 or close + 1 >= hi or not is_punct(tokens[close + 1], "{"):
            return False
        return partners[close + 1] == hi - 1
    if not allow_bare_arrow:
        return False
    if head.kind == "ident" and index + 1 < hi and is_punct(tokens[index + 1], "=>") and not tokens[index + 1].nl_before:
        arrow = index + 1
    elif is_punct(head, "("):
        close = partners[index]
        if close < 0 or close + 1 >= hi or not is_punct(tokens[close + 1], "=>"):
            return False
        arrow = close + 1
    else:
        return False
    body = arrow + 1
    if body >= hi:
        return False
    if is_punct(tokens[body], "{"):
        return partners[body] == hi - 1
    cursor = body
    while cursor < hi:
        tok = tokens[cursor]
        if tok.kind == "punct":
            if tok.text in {"(", "[", "{"} and partners[cursor] > cursor:
                cursor = partners[cursor] + 1
                continue
            if tok.text == ",":
                return False
        cursor += 1
    return True


def _is_invoked_function_literal(tokens: list[ScanToken]) -> bool:
    """True for an IIFE such as ``(() => x)()`` or ``(function () {})()``."""
    partners = partner_map(tokens)
    lo, hi = _strip_outer_parens(tokens, partners)
    if hi - lo < 3 or not is_punct(tokens[hi - 1], ")"):
        return False
    opener = partners[hi - 1]
    if opener <= lo:
        return False
    return _is_function_literal(tokens[lo:opener], allow_bare_arrow=False)


def _is_expression_statement(tokens: list[ScanToken]) -> bool:
    first = tokens[0]
    second = tokens[1] if len(tokens) > 1 else None
    if first.kind == "punct":
        return first.text not in {"{", "@", ";"}
    if first.kind != "ident":
        return True
    word = first.text
    if word in _STATEMENT_KEYWORDS:
        return False
    if word == "let":
        return not (second is not None and (second.kind == "ident" or second.text in {"[", "{"}))
    if word == "async" and second is not None and second.text == "function" and not second.nl_before:
        return False
    if word == "import":
        return second is not None and second.text in {"(", "."}
    if second is not None and is_punct(second, ":") and word not in _LITERAL_WORDS:
        return False  # label
    return True


def _looks_like_object_literal(tokens: list[ScanToken]) -> bool:
    """DevTools ``wrapObjectLiteral`` analogue for a whole-source ``{ ... }``."""
    inner = tokens[1:-1]
    if not inner:
        return True
    partners = partner_map(inner)
    first = inner[0]
    second = inner[1] if len(inner) > 1 else None
    if is_punct(first, "...") or is_punct(first, "*"):
        return True
    if first.kind == "ident" and first.text == "async" and second is not None and is_punct(second, "*"):
        return True
    if is_punct(first, "["):
        close = partners[0]
        return 0 <= close < len(inner) - 1 and inner[close + 1].text in {":", "("}
    if first.kind in {"str", "num"}:
        return second is not None and second.text in {":", ","}
    if first.kind == "ident":
        if second is None:
            return True
        if second.text in {":", ","}:
            return True
        if is_punct(second, "("):
            close = partners[1]
            return 0 <= close < len(inner) - 1 and is_punct(inner[close + 1], "{")
        if first.text in {"get", "set", "async"} and (second.kind in {"ident", "str", "num"} or is_punct(second, "[")):
            return True
    return False


def _line_breaks(text: str) -> int:
    return len(_LINE_BREAK_RE.findall(text))


def _slice_runner(prefix: str, source: str, start: int, end: int, suffix: str) -> EvaluateRunner:
    return EvaluateRunner(
        text=f"{prefix}{source[start:end]}{suffix}",
        source_start=start,
        prefix_line_breaks=_line_breaks(prefix),
    )


def _expression_runner(source: str, start: int, end: int) -> EvaluateRunner:
    return _slice_runner("async () => (\n", source, start, end, "\n)")


def _function_value_runner(source: str, start: int, end: int) -> EvaluateRunner:
    # Not async: the wrapper must receive the function value itself (never
    # awaited as a thenable) and then call it once.
    return _slice_runner("() => (\n", source, start, end, "\n)")


def _body_runner(source: str) -> EvaluateRunner:
    return _slice_runner("async () => {\n", source, 0, len(source), "\n}")


def _untransformed(source: str, *, force_function: bool, detail: str) -> CompiledEvaluateSource:
    if force_function:
        end = len(source.rstrip())
        while end and source[end - 1] == ";":
            end = len(source[: end - 1].rstrip())
        return CompiledEvaluateSource(
            runner=_function_value_runner(source, 0, end),
            completion=COMPLETION_FUNCTION,
            invoke_function=True,
            detail=detail,
        )
    return CompiledEvaluateSource(runner=_body_runner(source), completion=COMPLETION_UNKNOWN, detail=detail)


def _empty() -> CompiledEvaluateSource:
    return CompiledEvaluateSource(runner=EvaluateRunner(text="async () => undefined"), completion=COMPLETION_EMPTY)


def _compile_function_mode(source: str, statements: list[list[ScanToken]]) -> CompiledEvaluateSource:
    # fn is one expression, so statement boundaries do not apply: `function () {}()`
    # is an invoked function expression here, not a declaration plus `()`.
    only = strip_semicolons([tok for statement in statements for tok in statement])
    if only and _is_invoked_function_literal(only):
        # An already-invoked IIFE passed as fn: its value is the result.
        return CompiledEvaluateSource(
            runner=_expression_runner(source, only[0].start, only[-1].end),
            completion=COMPLETION_EXPRESSION,
        )
    last = strip_semicolons(statements[-1]) or statements[-1]
    # Any other source is evaluated as one expression whose value must be a
    # function (typeof-checked by the wrapper, then called).  Several statements
    # do not compile in that position, which V8 reports as a syntax error.
    return CompiledEvaluateSource(
        runner=_function_value_runner(source, statements[0][0].start, last[-1].end),
        completion=COMPLETION_FUNCTION,
        invoke_function=True,
    )


def _compile_script_mode(source: str, statements: list[list[ScanToken]]) -> CompiledEvaluateSource:
    untransformed = _body_runner(source)
    for _level in range(_MAX_UNWRAP_LEVELS + 1):
        if len(statements) > 1:
            tail = strip_semicolons(statements[-1])
            if not tail or not _is_expression_statement(tail):
                return CompiledEvaluateSource(runner=untransformed, completion=COMPLETION_STATEMENT)
            head_start = statements[0][0].start
            runner = EvaluateRunner(
                text=(
                    "async () => {\n"
                    f"{source[head_start:tail[0].start]}\n;return (\n"
                    f"{source[tail[0].start:tail[-1].end]}\n);\n}}"
                )
            )
            return CompiledEvaluateSource(
                runner=runner,
                completion=COMPLETION_EXPRESSION,
                untransformed_runner=untransformed,
            )
        only = strip_semicolons(statements[0])
        if _is_function_literal(only):
            return CompiledEvaluateSource(
                runner=_function_value_runner(source, only[0].start, only[-1].end),
                completion=COMPLETION_FUNCTION,
                invoke_function=True,
                untransformed_runner=untransformed,
            )
        whole_block = is_punct(only[0], "{") and partner_map(only)[0] == len(only) - 1
        if whole_block and _looks_like_object_literal(only):
            return CompiledEvaluateSource(
                runner=_expression_runner(source, only[0].start, only[-1].end),
                completion=COMPLETION_EXPRESSION,
                untransformed_runner=untransformed,
            )
        if whole_block:
            # A whole-source block: with call-local scope its body is the script.
            inner_start, inner_end = only[0].end, only[-1].start
            if not source[inner_start:inner_end].strip():
                return CompiledEvaluateSource(runner=untransformed, completion=COMPLETION_STATEMENT)
            try:
                statements = StatementScanner(source, inner_start, inner_end).scan()
            except (EvaluateSourceScanError, RecursionError) as exc:
                return CompiledEvaluateSource(runner=untransformed, completion=COMPLETION_UNKNOWN, detail=f"scan_failed: {exc}")
            if not statements:
                return CompiledEvaluateSource(runner=untransformed, completion=COMPLETION_STATEMENT)
            continue
        if _is_expression_statement(only):
            return CompiledEvaluateSource(
                runner=_expression_runner(source, only[0].start, only[-1].end),
                completion=COMPLETION_EXPRESSION,
                untransformed_runner=untransformed,
            )
        return CompiledEvaluateSource(runner=untransformed, completion=COMPLETION_STATEMENT)
    return CompiledEvaluateSource(runner=untransformed, completion=COMPLETION_STATEMENT, detail="nested_blocks")


def compile_browser_evaluate_source(source: str | None, *, force_function: bool = False) -> CompiledEvaluateSource:
    """Compile caller source into the runner the evaluate wrapper calls.

    ``force_function`` is the public ``fn`` field: an IIFE is evaluated as an
    expression; any other source is evaluated as one expression whose value is
    typeof-checked and called (Playwright ``isFunction`` semantics).
    """

    text = str(source or "")
    if not text.strip():
        return _empty()
    if len(text) > EVALUATE_TRANSFORM_MAX_SOURCE_CHARS:
        return _untransformed(text, force_function=force_function, detail="source_too_long_for_transform")
    try:
        statements = StatementScanner(text, 0, len(text)).scan()
    except (EvaluateSourceScanError, RecursionError) as exc:
        return _untransformed(text, force_function=force_function, detail=f"scan_failed: {exc}")
    if not statements:
        return _empty()
    if force_function:
        return _compile_function_mode(text, statements)
    return _compile_script_mode(text, statements)


def evaluate_source_scanner_signature() -> str:
    """Deterministic text of the scanner and policy tables (runtime fingerprint input)."""

    tables = (
        ("scanner", scanner_table_signature()),
        ("statement", tuple(sorted(_STATEMENT_KEYWORDS))),
        ("literal_words", tuple(sorted(_LITERAL_WORDS))),
        ("limits", (EVALUATE_TRANSFORM_MAX_SOURCE_CHARS, _MAX_UNWRAP_LEVELS)),
    )
    return repr(tables)


__all__ = [
    "COMPLETION_EMPTY",
    "COMPLETION_EXPRESSION",
    "COMPLETION_FUNCTION",
    "COMPLETION_STATEMENT",
    "COMPLETION_UNKNOWN",
    "CompiledEvaluateSource",
    "EVALUATE_TRANSFORM_MAX_SOURCE_CHARS",
    "EvaluateRunner",
    "EvaluateSourceScanError",
    "compile_browser_evaluate_source",
    "evaluate_source_scanner_signature",
]
