"""Unit tests for pure data logic in utils.data."""

from __future__ import annotations

from utils import data


def test_filter_sales_empty_returns_all() -> None:
    df = data.load_sales()
    assert len(data.filter_sales(df, [])) == len(df)


def test_filter_sales_narrows_regions() -> None:
    df = data.load_sales()
    filtered = data.filter_sales(df, ["Europe"])
    assert set(filtered["region"]) == {"Europe"}


def test_monthly_revenue_by_region_pivots_columns() -> None:
    df = data.filter_sales(data.load_sales(), ["North America", "APAC"])
    wide = data.monthly_revenue_by_region(df)
    assert list(wide.columns) == ["month", "APAC", "North America"]
    assert len(wide) == 12
