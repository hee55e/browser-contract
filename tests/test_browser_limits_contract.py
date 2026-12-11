from __future__ import annotations

import pytest

from browser_contract.contracts.browser import (
    BROWSER_DEFAULT_EXTRACT_LIMIT,
    BROWSER_DEFAULT_TEXT_MAX_CHARS,
    BrowserLimitValidationError,
    resolve_browser_result_limit,
    resolve_browser_result_limit_from_sources,
    resolve_browser_text_max_chars_from_sources,
)


def test_browser_limits_reject_bool_and_string_without_coercion_contract() -> None:
    for value in (True, "8"):
        with pytest.raises(BrowserLimitValidationError):
            resolve_browser_result_limit(value, default=BROWSER_DEFAULT_EXTRACT_LIMIT)


def test_browser_limits_accept_matching_alias_sources_contract() -> None:
    assert resolve_browser_text_max_chars_from_sources(12000, {"max_chars": 12000}) == 12000


def test_browser_limits_reject_conflicting_alias_sources_contract() -> None:
    with pytest.raises(BrowserLimitValidationError) as exc_info:
        resolve_browser_text_max_chars_from_sources(12000, {"max_chars": 24000})

    detail = exc_info.value.to_detail()
    assert detail["field"] == "max_chars"
    assert detail["received"] == {"max_chars": 12000, "params.max_chars": 24000}


def test_browser_result_limit_uses_default_when_absent_contract() -> None:
    assert resolve_browser_result_limit_from_sources(None, {}, default=BROWSER_DEFAULT_EXTRACT_LIMIT) == BROWSER_DEFAULT_EXTRACT_LIMIT
    assert resolve_browser_text_max_chars_from_sources(None, {}, default=BROWSER_DEFAULT_TEXT_MAX_CHARS) == BROWSER_DEFAULT_TEXT_MAX_CHARS
