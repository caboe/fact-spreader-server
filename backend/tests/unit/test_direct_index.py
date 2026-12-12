# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pure direct-index decision and its contractual reason order (PROTOCOL §8.5, D155).

The decision is a pure function over plain data by design: every failing condition and the
first-reason order are pinned here without a database. The service layer that loads the
mode, the account and the document is covered by the integration tests.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.services.direct_index import (
    DIRECT_INDEX_WARNING_ALLOWLIST,
    direct_index_reason,
)


def _inputs(**overrides: Any) -> dict[str, Any]:
    """The clean case: every condition passes, so any failure is the caller's override."""
    values: dict[str, Any] = {
        "mode_enabled": True,
        "four_eyes": False,
        "user_allowed": True,
        "user_totp_enabled": True,
        "license_confirmed": True,
        "force": False,
        "document_state": "ready",
        "duplicate_of": None,
        "source_quality_basis": {"source": "shipped_list", "entry": "destatis"},
        "warning_codes": [],
    }
    values.update(overrides)
    return values


def test_the_clean_case_is_approved() -> None:
    assert direct_index_reason(**_inputs()) is None


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"mode_enabled": False}, "mode_disabled"),
        ({"four_eyes": True}, "four_eyes"),
        ({"user_allowed": False}, "not_allowed"),
        ({"user_totp_enabled": False}, "totp_required"),
        ({"license_confirmed": False}, "license_not_confirmed"),
        ({"force": True}, "force_not_supported"),
        ({"document_state": "duplicate"}, "duplicate"),
        ({"duplicate_of": "doc_original"}, "duplicate"),
        ({"document_state": "failed"}, "not_eligible_state"),
        ({"document_state": "parsed"}, "not_eligible_state"),
        (
            {"source_quality_basis": {"source": "document_override", "entry": "editorial:usr_1"}},
            "source_quality_override",
        ),
        ({"warning_codes": ["injection_suspected"]}, "blocking_warning"),
        ({"warning_codes": ["license_missing"]}, "blocking_warning"),
        ({"warning_codes": ["ocr_transcription"]}, "blocking_warning"),
        ({"warning_codes": ["a_future_code"]}, "blocking_warning"),
    ],
)
def test_each_failing_condition_names_its_reason(overrides: dict[str, Any], reason: str) -> None:
    assert direct_index_reason(**_inputs(**overrides)) == reason


def test_the_allowlisted_warnings_do_not_block() -> None:
    assert (
        direct_index_reason(**_inputs(warning_codes=["low_source_grade", "unsupported_language"]))
        is None
    )
    assert {"low_source_grade", "unsupported_language"} == DIRECT_INDEX_WARNING_ALLOWLIST


def test_the_order_is_part_of_the_contract() -> None:
    """Several failures at once always report the first one in the documented order."""
    all_broken = _inputs(
        mode_enabled=False,
        four_eyes=True,
        user_allowed=False,
        user_totp_enabled=False,
        license_confirmed=False,
        force=True,
        document_state="duplicate",
        duplicate_of="doc_original",
        source_quality_basis={"source": "document_override"},
        warning_codes=["injection_suspected"],
    )
    assert direct_index_reason(**all_broken) == "mode_disabled"
    assert (
        direct_index_reason(**{**all_broken, "mode_enabled": True, "four_eyes": False})
        == "not_allowed"
    )
    assert (
        direct_index_reason(
            **{
                **all_broken,
                "mode_enabled": True,
                "four_eyes": False,
                "user_allowed": True,
                "user_totp_enabled": True,
                "license_confirmed": True,
                "force": False,
                "document_state": "ready",
                "duplicate_of": None,
                "source_quality_basis": {"source": "shipped_list"},
                "warning_codes": [],
            }
        )
        is None
    )


def test_a_duplicate_is_refused_before_the_state_check() -> None:
    """The API reason for a duplicate is 'duplicate', not 'not_eligible_state'."""
    assert (
        direct_index_reason(**_inputs(document_state="duplicate", duplicate_of="doc_original"))
        == "duplicate"
    )


def test_an_unknown_warning_is_never_trusted() -> None:
    assert (
        direct_index_reason(**_inputs(warning_codes=["low_source_grade", "new_code"]))
        == "blocking_warning"
    )
