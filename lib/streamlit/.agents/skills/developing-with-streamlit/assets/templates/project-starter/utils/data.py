"""Cached data loader and pure transformations.

Replace ``load_sales`` with your own query (e.g. ``st.connection(...)``).
Keep cached loaders returning source data before UI filters (after any
authorization checks) and apply interactive filters in pure functions so they
stay fast and easy to unit-test.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st

REGIONS = ["North America", "Europe", "APAC"]


@st.cache_data(ttl="15m")
def load_sales() -> pd.DataFrame:
    """Return 12 months of synthetic regional sales data."""
    # Use a local Generator instead of np.random.seed to avoid shared global state.
    rng = np.random.default_rng(7)
    months = pd.date_range("2026-01-01", periods=12, freq="MS").strftime("%b %Y")
    rows = []
    for idx, month in enumerate(months):
        growth = 1.0 + idx * 0.03
        for region, base in (
            ("North America", 120_000),
            ("Europe", 85_000),
            ("APAC", 65_000),
        ):
            revenue = round(base * growth * rng.uniform(0.92, 1.10))
            orders = round(revenue / rng.uniform(180, 220))
            rows.append(
                {
                    "month": month,
                    "region": region,
                    "revenue": revenue,
                    "orders": orders,
                }
            )
    return pd.DataFrame(rows)


def filter_sales(df: pd.DataFrame, regions: list[str]) -> pd.DataFrame:
    """Filter rows to selected regions; an empty selection means all regions."""
    if not regions:
        return df
    return df[df["region"].isin(regions)]


def monthly_revenue_by_region(df: pd.DataFrame) -> pd.DataFrame:
    """Pivot monthly revenue with one column per region for charting."""
    # Keep chronological month order; pivot_table sorts string indexes alphabetically.
    months = list(dict.fromkeys(df["month"]))
    pivot = (
        df.pivot_table(
            index="month",
            columns="region",
            values="revenue",
            aggfunc="sum",
            fill_value=0,
        )
        .reindex(index=months)
        .reset_index()
    )
    pivot.columns.name = None
    return pivot
