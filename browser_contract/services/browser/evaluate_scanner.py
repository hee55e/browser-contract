"""Single-pass JavaScript statement splitter for the browser ``evaluate`` compiler.

Not a parser: it tokenizes strings, nested template substitutions, comments
(including ``<!--`` and line-start ``-->``), regular expressions versus division,
brackets and ASI line breaks, and reports the top-level statements as token runs.
Explicit stacks only (no recursion), so deeply nested input never raises
``RecursionError``; anything it cannot classify raises ``EvaluateSourceScanError``
and the compile policy (``evaluate_source.py``) then leaves the source untransformed.
"""

from __future__ import annotations

import re

_LINE_TERMINATORS = frozenset("\n\r\u2028\u2029")
_WHITESPACE = frozenset(
    " \t\v\f\u00a0\ufeff\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u202f\u205f\u3000"
)
_PUNCTUATORS = (
    ">>>=", "...", "===", "!==", "**=", "<<=", ">>=", ">>>", "&&=", "||=", "??=",
    "=>", "==", "!=", "<=", ">=", "&&", "||", "??", "?.", "++", "--", "+=", "-=", "*=", "/=",
    "%=", "&=", "|=", "^=", "**", "<<", ">>",
    "{", "}", "(", ")", "[", "]", ";", ",", "<", ">", "+", "-", "*", "/", "%", "&", "|", "^",
    "!", "~", "?", ":", "=", ".", "@",
)
_PUNCT_RE = re.compile("|".join(re.escape(item) for item in sorted(_PUNCTUATORS, key=len, reverse=True)))
_ID_START = (
    "A-Za-z_$\u0080-\u009f\u00a1-\u167f\u1681-\u1fff\u200b-\u2027\u202a-\u202e"
    "\u2030-\u205e\u2060-\u2fff\u3001-\ufefe\uff00-\uffff\U00010000-\U0010ffff"
)
_UNICODE_ESCAPE = r"\\u(?:\{[0-9a-fA-F]+\}|[0-9a-fA-F]{4})"
_IDENT_RE = re.compile(rf"#?(?:[{_ID_START}]|{_UNICODE_ESCAPE})(?:[{_ID_START}0-9]|{_UNICODE_ESCAPE})*")
_NUMBER_RE = re.compile(
    r"(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d[\d_]*)?)n?",
    re.ASCII,
)
_DIGITS = frozenset("0123456789")
_STRING_RES = {
    "'": re.compile(r"'(?:[^'\\\n\r]|\\(?:\r\n|[\s\S]))*'"),
    '"': re.compile(r'"(?:[^"\\\n\r]|\\(?:\r\n|[\s\S]))*"'),
}
_REGEX_LITERAL_RE = re.compile(
    r"/(?:[^\\/\[\n\r\u2028\u2029]|\\[^\n\r\u2028\u2029]|\[(?:[^\]\\\n\r\u2028\u2029]|\\[^\n\r\u2028\u2029])*\])+/[\w$]*"
)
_LINE_TERMINATOR_RE = re.compile(r"[\n\r\u2028\u2029]")
_TEMPLATE_SPECIAL_RE = re.compile(r"[`\\$]")
# Keywords after which a `/` starts a regular expression literal.
_REGEX_AFTER_KEYWORDS = frozenset({
    "return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case",
    "do", "else", "yield", "await", "extends",
})
# Tokens that cannot end an expression, so a following newline never inserts a semicolon.
_NON_ENDING_KEYWORDS = frozenset({
    "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else",
    "yield", "await", "extends", "var", "let", "const", "if", "for", "while", "with", "switch",
    "try", "catch", "finally", "function", "class", "import", "export", "default",
})
# Tokens that continue the previous expression when they begin the next line (no ASI before them).
_CONTINUATION_PUNCT = frozenset({
    "(", "[", ".", "?.", ",", "?", ":", "=", "==", "===", "!=", "!==", "<", ">", "<=", ">=",
    "+", "-", "*", "/", "%", "**", "&", "|", "^", "&&", "||", "??", "<<", ">>", ">>>", "+=", "-=",
    "*=", "/=", "%=", "**=", "&=", "|=", "^=", "<<=", ">>=", ">>>=", "&&=", "||=", "??=", "=>",
})
_CONTINUATION_KEYWORDS = frozenset({"in", "instanceof"})
_HEADER_KEYWORDS = frozenset({"if", "while", "for", "with", "catch", "switch"})
_BLOCK_AFTER_KEYWORDS = frozenset({"else", "do", "try", "finally"})
_BLOCK_LIKE_FRAMES = frozenset({"block", "decl", "arrow_body", "fn_body"})
_STATEMENT_BLOCK_FRAMES = frozenset({"block", "decl"})


class EvaluateSourceScanError(ValueError):
    """The scanner could not classify the source; callers leave it untransformed."""


class ScanToken:
    __slots__ = (
        "kind", "text", "start", "end", "nl_before", "is_property",
        "closes_header", "block_like", "closes_statement_block",
    )

    def __init__(self, kind: str, text: str, start: int, end: int, nl_before: bool, is_property: bool) -> None:
        self.kind = kind
        self.text = text
        self.start = start
        self.end = end
        self.nl_before = nl_before
        self.is_property = is_property
        self.closes_header = False
        self.block_like = False
        self.closes_statement_block = False


class _Frame:
    __slots__ = ("char", "kind")

    def __init__(self, char: str, kind: str) -> None:
        self.char = char
        self.kind = kind


class _LexContext:
    """Bracket/regex context of the top level or of one template substitution."""

    __slots__ = ("stack", "prev", "prev2", "is_top")

    def __init__(self, *, is_top: bool, prev: ScanToken | None = None) -> None:
        self.stack: list[_Frame] = []
        self.prev = prev
        self.prev2: ScanToken | None = None
        self.is_top = is_top


class _TemplateContext:
    __slots__ = ("start", "nl_before", "parent")

    def __init__(self, start: int, nl_before: bool, parent: _LexContext) -> None:
        self.start = start
        self.nl_before = nl_before
        self.parent = parent


_CLOSERS = {")": "(", "]": "[", "}": "{"}


def _regex_allowed(prev: ScanToken | None) -> bool:
    if prev is None:
        return True
    if prev.kind in {"num", "str", "template", "regex"}:
        return False
    if prev.kind == "ident":
        return not prev.is_property and prev.text in _REGEX_AFTER_KEYWORDS
    if prev.text == ")":
        return prev.closes_header
    if prev.text == "}":
        return prev.block_like
    return prev.text not in {"]", "++", "--"}


class StatementScanner:
    """Single-pass statement splitter over ``source[start:end]`` (absolute positions)."""

    def __init__(self, source: str, start: int, end: int) -> None:
        self.s = source
        self.i = start
        self.begin = start
        self.end = end
        self.top = _LexContext(is_top=True)
        self.statements: list[list[ScanToken]] = [[]]
        self.pending_boundary = False
        self.do_open = False
        self.do_while_header_pending = False
        self.saw_decl_body = False

    # ---- lexical helpers -------------------------------------------------
    def _skip_trivia(self, *, at_line_start: bool) -> bool:
        s, end = self.s, self.end
        saw_newline = False
        line_start = at_line_start
        while self.i < end:
            ch = s[self.i]
            if ch in _LINE_TERMINATORS:
                saw_newline = True
                line_start = True
                self.i += 1
            elif ch in _WHITESPACE:
                self.i += 1
            elif s.startswith("//", self.i) or s.startswith("<!--", self.i) or (line_start and s.startswith("-->", self.i)):
                match = _LINE_TERMINATOR_RE.search(s, self.i, end)
                self.i = match.start() if match else end
            elif s.startswith("/*", self.i):
                close = s.find("*/", self.i + 2, end)
                if close < 0:
                    raise EvaluateSourceScanError("unterminated block comment")
                if _LINE_TERMINATOR_RE.search(s, self.i, close):
                    saw_newline = True
                    line_start = True
                self.i = close + 2
            else:
                break
        return saw_newline

    def _read_token(self, ctx: _LexContext, nl_before: bool) -> ScanToken | None:
        """Read one non-template token; return None when a template literal starts."""
        s, start = self.s, self.i
        ch = s[start]
        prev = ctx.prev
        is_property = prev is not None and prev.kind == "punct" and prev.text in {".", "?."}
        if ch == "`":
            return None
        if ch in _STRING_RES:
            match = _STRING_RES[ch].match(s, start, self.end)
            if match is None:
                raise EvaluateSourceScanError("unterminated string")
            self.i = match.end()
            return ScanToken("str", match.group(0), start, self.i, nl_before, False)
        if ch in _DIGITS or (ch == "." and start + 1 < self.end and s[start + 1] in _DIGITS):
            match = _NUMBER_RE.match(s, start, self.end)
            self.i = match.end() if match and match.end() > start else start + 1
            return ScanToken("num", s[start:self.i], start, self.i, nl_before, False)
        if ch == "/" and _regex_allowed(prev):
            match = _REGEX_LITERAL_RE.match(s, start, self.end)
            if match is None:
                raise EvaluateSourceScanError("unterminated regular expression")
            self.i = match.end()
            return ScanToken("regex", match.group(0), start, self.i, nl_before, False)
        match = _IDENT_RE.match(s, start, self.end)
        if match is not None:
            self.i = match.end()
            return ScanToken("ident", match.group(0), start, self.i, nl_before, is_property)
        match = _PUNCT_RE.match(s, start, self.end)
        if match is None:
            raise EvaluateSourceScanError(f"unexpected character {ch!r}")
        text = match.group(0)
        if text == "?." and start + 2 < self.end and s[start + 2] in _DIGITS:
            text = "?"  # `a?.5:1` is a conditional, not optional chaining
        self.i = start + len(text)
        return ScanToken("punct", text, start, self.i, nl_before, False)

    def _scan_template_chars(self) -> bool:
        """Advance inside template characters; True when the template closed, False on `${`."""
        s, end = self.s, self.end
        while True:
            match = _TEMPLATE_SPECIAL_RE.search(s, self.i, end)
            if match is None:
                raise EvaluateSourceScanError("unterminated template literal")
            self.i = match.start()
            ch = s[self.i]
            if ch == "\\":
                self.i += 2
                continue
            if ch == "`":
                self.i += 1
                return True
            if s.startswith("${", self.i):
                self.i += 2
                return False
            self.i += 1

    # ---- structure ----------------------------------------------------------
    def _current(self) -> list[ScanToken]:
        return self.statements[-1]

    def _boundary(self) -> None:
        if self._current():
            self.statements.append([])
        self.do_open = False
        self.do_while_header_pending = False
        self.saw_decl_body = False

    @staticmethod
    def _can_end(tok: ScanToken) -> bool:
        if tok.kind in {"num", "str", "template", "regex"}:
            return True
        if tok.kind == "ident":
            return tok.is_property or tok.text not in _NON_ENDING_KEYWORDS
        if tok.text == ")":
            return not tok.closes_header
        return tok.text in {"]", "}", "++", "--"}

    @staticmethod
    def _continues(tok: ScanToken) -> bool:
        if tok.kind == "template":
            return True
        if tok.kind == "punct":
            return tok.text in _CONTINUATION_PUNCT
        return tok.kind == "ident" and tok.text in _CONTINUATION_KEYWORDS

    def _before_top_token(self, tok: ScanToken, prev: ScanToken | None) -> None:
        continuing = tok.kind == "ident" and (
            tok.text in {"else", "catch", "finally"} or (tok.text == "while" and self.do_open)
        )
        if self.pending_boundary:
            self.pending_boundary = False
            if not continuing:
                self._boundary()
        elif tok.nl_before and prev is not None and self._current() and not continuing:
            if tok.kind == "punct" and tok.text in {"++", "--"}:
                if self._can_end(prev):
                    self._boundary()
            elif self._can_end(prev) and not self._continues(tok):
                self._boundary()
        if not self._current() and tok.kind == "ident" and tok.text == "do":
            self.do_open = True

    def _classify_brace(self, ctx: _LexContext, prev: ScanToken | None, depth: int) -> str:
        if ctx.is_top and depth == 0:
            stmt = self._current()
            if not stmt:
                return "block"
            first = stmt[0]
            second = stmt[1] if len(stmt) > 1 else None
            decl_head = first.kind == "ident" and (
                first.text in {"function", "class"}
                or (first.text == "async" and second is not None and second.text == "function" and not second.nl_before)
            )
            if decl_head and not self.saw_decl_body and (first.text == "class" or (prev is not None and prev.text == ")")):
                return "decl"
            if prev is not None and prev.text == ":" and len(stmt) == 2 and stmt[0].kind == "ident":
                return "block"  # labelled block
        if prev is None:
            return "block"
        if prev.kind == "punct":
            if prev.text == ")":
                return "block" if prev.closes_header else "fn_body"
            if prev.text == "=>":
                return "arrow_body"
            return "expr"
        if prev.kind == "ident" and not prev.is_property and prev.text in _BLOCK_AFTER_KEYWORDS:
            return "block"
        return "expr"

    def _apply_token(self, ctx: _LexContext, tok: ScanToken) -> None:
        prev = ctx.prev
        depth = len(ctx.stack)
        top_level = ctx.is_top and depth == 0
        if top_level:
            self._before_top_token(tok, prev)
        if tok.kind == "punct":
            text = tok.text
            if text == "(":
                header = prev is not None and prev.kind == "ident" and not prev.is_property and (
                    prev.text in _HEADER_KEYWORDS
                    or (prev.text == "await" and ctx.prev2 is not None and ctx.prev2.text == "for")
                )
                if top_level and header and prev is not None and prev.text == "while" and self.do_open:
                    self.do_while_header_pending = True
                ctx.stack.append(_Frame("(", "header" if header else "paren"))
            elif text == "[":
                ctx.stack.append(_Frame("[", "bracket"))
            elif text == "{":
                kind = self._classify_brace(ctx, prev, depth)
                if top_level and kind == "decl":
                    self.saw_decl_body = True
                ctx.stack.append(_Frame("{", kind))
            elif text in _CLOSERS:
                if not ctx.stack:
                    raise EvaluateSourceScanError(f"unbalanced {text!r}")
                frame = ctx.stack.pop()
                if frame.char != _CLOSERS[text]:
                    raise EvaluateSourceScanError("mismatched brackets")
                if text == ")" and frame.kind == "header":
                    tok.closes_header = True
                if text == "}":
                    tok.block_like = frame.kind in _BLOCK_LIKE_FRAMES
                    tok.closes_statement_block = frame.kind in _STATEMENT_BLOCK_FRAMES
        ctx.prev2 = prev
        ctx.prev = tok
        if not ctx.is_top:
            return
        self._current().append(tok)
        if ctx.stack:
            return
        if tok.kind == "punct" and tok.text == ";":
            self.pending_boundary = True
        elif tok.text == "}" and tok.closes_statement_block:
            self.pending_boundary = True
        elif tok.text == ")" and tok.closes_header and self.do_while_header_pending:
            self.pending_boundary = True
            self.do_open = False

    def scan(self) -> list[list[ScanToken]]:
        contexts: list[_LexContext | _TemplateContext] = [self.top]
        line_start = True
        while True:
            ctx = contexts[-1]
            if isinstance(ctx, _TemplateContext):
                if self._scan_template_chars():
                    contexts.pop()
                    parent = ctx.parent
                    tok = ScanToken("template", self.s[ctx.start:self.i], ctx.start, self.i, ctx.nl_before, False)
                    self._apply_token(parent, tok)
                else:
                    contexts.append(_LexContext(is_top=False, prev=ScanToken("punct", "${", self.i - 2, self.i, False, False)))
                line_start = False
                continue
            nl_before = self._skip_trivia(at_line_start=line_start)
            line_start = False
            if self.i >= self.end:
                if len(contexts) > 1 or ctx.stack:
                    raise EvaluateSourceScanError("unclosed bracket or template")
                break
            start = self.i
            tok = self._read_token(ctx, nl_before)
            if tok is None:
                self.i += 1
                contexts.append(_TemplateContext(start, nl_before, ctx))
                continue
            if not ctx.is_top and tok.kind == "punct" and tok.text == "}" and not ctx.stack:
                contexts.pop()  # substitution closed: back to template characters
                continue
            self._apply_token(ctx, tok)
        return [stmt for stmt in self.statements if stmt and not all(t.kind == "punct" and t.text == ";" for t in stmt)]


def strip_semicolons(tokens: list[ScanToken]) -> list[ScanToken]:
    end = len(tokens)
    while end and tokens[end - 1].kind == "punct" and tokens[end - 1].text == ";":
        end -= 1
    return tokens[:end]


def partner_map(tokens: list[ScanToken]) -> list[int]:
    partners = [-1] * len(tokens)
    stack: list[int] = []
    for index, tok in enumerate(tokens):
        if tok.kind != "punct":
            continue
        if tok.text in {"(", "[", "{"}:
            stack.append(index)
        elif tok.text in _CLOSERS and stack:
            opener = stack.pop()
            partners[index] = opener
            partners[opener] = index
    return partners


def is_punct(tok: ScanToken, text: str) -> bool:
    return tok.kind == "punct" and tok.text == text


def scanner_table_signature() -> str:
    """Deterministic text of the lexer tables (runtime fingerprint input)."""

    tables = (
        ("punctuators", tuple(sorted(_PUNCTUATORS))),
        ("regex_after", tuple(sorted(_REGEX_AFTER_KEYWORDS))),
        ("non_ending", tuple(sorted(_NON_ENDING_KEYWORDS))),
        ("continuation_punct", tuple(sorted(_CONTINUATION_PUNCT))),
        ("continuation_keywords", tuple(sorted(_CONTINUATION_KEYWORDS))),
        ("header", tuple(sorted(_HEADER_KEYWORDS))),
        ("block_after", tuple(sorted(_BLOCK_AFTER_KEYWORDS))),
        ("block_like", tuple(sorted(_BLOCK_LIKE_FRAMES))),
        ("statement_block", tuple(sorted(_STATEMENT_BLOCK_FRAMES))),
        ("whitespace", tuple(sorted(_WHITESPACE))),
        ("line_terminators", tuple(sorted(_LINE_TERMINATORS))),
        ("patterns", (_IDENT_RE.pattern, _NUMBER_RE.pattern, _REGEX_LITERAL_RE.pattern,
                      _STRING_RES["'"].pattern, _STRING_RES['"'].pattern)),
    )
    return repr(tables)


__all__ = [
    "EvaluateSourceScanError",
    "ScanToken",
    "StatementScanner",
    "is_punct",
    "partner_map",
    "scanner_table_signature",
    "strip_semicolons",
]
