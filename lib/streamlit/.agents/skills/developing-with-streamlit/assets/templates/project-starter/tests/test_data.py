"""Unit tests for pure helper logic in utils.data."""

from __future__ import annotations

from utils import data


def test_filter_items_empty_returns_all() -> None:
    items = data.load_starter_items()
    assert data.filter_items(items, "") == items


def test_filter_items_matches_title_or_description() -> None:
    items = data.load_starter_items()
    filtered = data.filter_items(items, "pytest")
    assert [item["title"] for item in filtered] == ["Tests"]


def test_filter_items_returns_empty_when_no_match() -> None:
    items = data.load_starter_items()
    assert data.filter_items(items, "nonexistent") == []
