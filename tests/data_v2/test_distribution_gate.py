"""Unit tests for the public distribution gate in data_v2.release.

Synthetic status inputs only. No raw files are read.
"""

from __future__ import annotations

from data_v2.release import PUBLIC_DISTRIBUTION_STATUSES, distribution_gate

IDS = ["src_a", "src_b", "src_c"]


def test_all_permitted_allows_public_distribution():
    statuses = {"src_a": "permitted", "src_b": "permitted", "src_c": "permitted"}
    assert distribution_gate(statuses, IDS) == {
        "public_distribution_allowed": True,
        "blocking_sources": [],
    }


def test_permitted_with_attribution_counts_as_permitted():
    statuses = {"src_a": "permitted", "src_b": "permitted with attribution", "src_c": "permitted"}
    assert distribution_gate(statuses, IDS)["public_distribution_allowed"] is True


def test_unknown_source_blocks_and_is_listed():
    statuses = {"src_a": "permitted", "src_b": "UNKNOWN", "src_c": "permitted"}
    assert distribution_gate(statuses, IDS) == {
        "public_distribution_allowed": False,
        "blocking_sources": ["src_b"],
    }


def test_non_commercial_and_no_redistribution_block():
    statuses = {"src_a": "non-commercial only", "src_b": "no redistribution", "src_c": "permitted"}
    result = distribution_gate(statuses, IDS)
    assert result["public_distribution_allowed"] is False
    assert result["blocking_sources"] == ["src_a", "src_b"]


def test_missing_status_counts_as_blocking():
    statuses = {"src_a": "permitted", "src_c": "permitted"}
    result = distribution_gate(statuses, IDS)
    assert result["public_distribution_allowed"] is False
    assert result["blocking_sources"] == ["src_b"]


def test_status_match_is_exact_not_substring():
    statuses = {"src_a": "permitted-ish", "src_b": "permitted", "src_c": "Permitted"}
    assert distribution_gate(statuses, IDS)["blocking_sources"] == ["src_a", "src_c"]


def test_blocking_list_is_sorted_and_no_entry_is_extra():
    statuses = {"src_c": "UNKNOWN", "src_a": "UNKNOWN", "src_b": "permitted"}
    result = distribution_gate(statuses, IDS)
    assert result["blocking_sources"] == ["src_a", "src_c"]


def test_status_for_unlisted_source_is_ignored():
    statuses = {"src_a": "permitted", "src_b": "permitted", "src_c": "permitted", "extra": "UNKNOWN"}
    assert distribution_gate(statuses, IDS)["public_distribution_allowed"] is True


def test_allowed_statuses_constant():
    assert PUBLIC_DISTRIBUTION_STATUSES == {"permitted", "permitted with attribution"}
