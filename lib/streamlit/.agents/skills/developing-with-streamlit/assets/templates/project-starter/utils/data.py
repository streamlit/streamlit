"""Cached data loaders and pure helpers.

Replace ``load_starter_items`` with your own loader (for example,
``st.connection(...)``). Keep cached loaders returning source data before
UI filters and apply interactive filters in pure functions so they stay fast
and easy to unit-test.
"""

from __future__ import annotations

from typing import TypedDict

import streamlit as st


class StarterItem(TypedDict):
    """Minimal item shown on the starter home page."""

    title: str
    description: str


@st.cache_data(ttl="15m")
def load_starter_items() -> list[StarterItem]:
    """Return starter items that highlight the project layout."""
    return [
        {
            "title": "Pages",
            "description": (
                "Add page scripts in app_pages/ and register them with st.Page."
            ),
        },
        {
            "title": "Helpers",
            "description": "Put cached loaders and pure functions in utils/.",
        },
        {
            "title": "Tests",
            "description": "Run pytest for utils/ unit tests and AppTest UI tests.",
        },
    ]


def filter_items(items: list[StarterItem], query: str) -> list[StarterItem]:
    """Return items whose title or description matches ``query``."""
    term = query.strip().lower()
    if not term:
        return items
    return [
        item
        for item in items
        if term in item["title"].lower() or term in item["description"].lower()
    ]
