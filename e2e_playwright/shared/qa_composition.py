# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Composition fixtures for AI QA of layout/container/sizing changes.

Import into a QA ``test_app.py`` and render troublemaker children / parents
instead of inventing a thin catalog. Pair with
``e2e_playwright.shared.geometry_utils`` for assertions.

Start the app with ``PYTHONPATH=. make debug <app.py>`` so these imports
resolve in the Streamlit process.

Shapes are seeded from the interaction catalog in
``.claude/skills/debugging-streamlit/references/interaction-catalog.md``.

Elements without a ``key`` parameter are wrapped in ``st.container(key=...)``
so Playwright can target them via ``get_element_by_key``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pandas as pd

import streamlit as st

if TYPE_CHECKING:
    from collections.abc import Callable

# Small dataframe for denser children without huge payloads.
_SMALL_DF = pd.DataFrame({"x": list(range(4)), "y": [i * i for i in range(4)]})


def _metric(
    label: str,
    value: Any,
    delta: Any = None,
    *,
    key: str,
    border: bool = True,
    height: str | int | None = None,
    delta_description: str | None = None,
) -> None:
    """Render a metric inside a keyed container (``st.metric`` has no ``key``)."""
    kwargs: dict[str, Any] = {"border": border}
    if height is not None:
        kwargs["height"] = height
    if delta_description is not None:
        kwargs["delta_description"] = delta_description
    with st.container(key=key):
        st.metric(label, value, delta, **kwargs)


def render_troublemaker_children(
    *,
    key_prefix: str = "qa_child",
    include_metrics: bool = True,
    include_stretch_metrics: bool = True,
    include_dataframe: bool = True,
    include_chart: bool = True,
    include_expander: bool = True,
    metric_count: int = 6,
) -> None:
    """Render children that commonly break under layout/sizing changes.

    Covers catalog shapes L1-L3 and related: default metrics, stretch-height
    metrics, dataframe, chart, expander.
    """
    if include_metrics:
        for i in range(metric_count):
            _metric(
                f"Metric {i}",
                "12,345",
                "+3%",
                key=f"{key_prefix}_metric_{i}",
            )
    if include_stretch_metrics:
        for label in ("Activation", "Invites", "Paid"):
            _metric(
                label,
                "44.4%",
                "+4.4 pts",
                delta_description="vs. previous period",
                height="stretch",
                key=f"{key_prefix}_stretch_{label.lower()}",
            )
    if include_dataframe:
        with st.container(key=f"{key_prefix}_df"):
            st.dataframe(_SMALL_DF, width="stretch")
    if include_chart:
        with st.container(key=f"{key_prefix}_chart"):
            st.line_chart(_SMALL_DF, x="x", y="y")
    if include_expander:
        with st.expander("Details", expanded=False):
            st.write("Expander body")
            st.text_input("Inside expander", key=f"{key_prefix}_exp_input")


def render_metric_row_default(
    *,
    key_prefix: str = "qa_l1",
    count: int = 8,
    horizontal: bool = True,
    wrap: bool = False,
    **container_kwargs: Any,
) -> None:
    """Catalog L1: horizontal no-wrap row of default metrics (scroll vs crush)."""
    with st.container(
        horizontal=horizontal,
        wrap=wrap,
        key=f"{key_prefix}_row",
        **container_kwargs,
    ):
        for i in range(count):
            _metric(
                f"Metric {i}",
                "12,345",
                "+3%",
                key=f"{key_prefix}_m_{i}",
            )


def render_stretch_metrics_in_short_column(
    *,
    key_prefix: str = "qa_l2",
    tall_neighbor_height: int = 360,
) -> None:
    """Catalog L2: stretch-height metrics in a short column beside a tall neighbor.

    Stretch metrics are rendered without an extra keyed wrapper so ``height="stretch"``
    participates in the horizontal container's flex layout (wrapping them in a
    content-sized container hides #18568-style overflows).
    """
    left, right = st.columns([3, 2])
    with left.card("Tall neighbor"):
        st.container(height=tall_neighbor_height, border=True, key=f"{key_prefix}_tall")
    with right.card("Short card"):
        with st.container(horizontal=True, key=f"{key_prefix}_row"):
            for label in ("Activation", "Invites", "Paid"):
                st.metric(
                    label,
                    "44.4%",
                    "+4.4 pts",
                    delta_description="vs. previous period",
                    border=True,
                    height="stretch",
                )
    st.subheader("Content below the row", anchor=False)


def render_stretch_in_fixed_height(
    *,
    key_prefix: str = "qa_l3",
    parent_height: int = 200,
) -> None:
    """Catalog L3: stretch children inside a fixed-height parent."""
    with st.container(height=parent_height, border=True, key=f"{key_prefix}_parent"):
        _metric("Stretch A", 1, 1, height="stretch", key=f"{key_prefix}_a")
        _metric("Stretch B", 2, 2, height="stretch", key=f"{key_prefix}_b")


def render_in_parent_contexts(
    render_feature: Callable[[str], None],
    *,
    key_prefix: str = "qa_parent",
    include_sidebar: bool = False,
) -> None:
    """Catalog N1-N3: invoke ``render_feature(suffix)`` inside common parents.

    ``render_feature`` should render the feature under test and use ``suffix``
    in widget keys to keep them unique across contexts.
    """
    st.header("Parent: main")
    render_feature("main")

    c1, c2 = st.columns([2, 1])
    with c1:
        st.caption("Parent: columns[0]")
        render_feature("col0")
    with c2:
        st.caption("Parent: columns[1]")
        render_feature("col1")

    with st.card("Parent: card"):
        render_feature("card")

    with st.form(f"{key_prefix}_form"):
        st.caption("Parent: form")
        render_feature("form")
        st.form_submit_button("Submit")

    with st.expander("Parent: expander", expanded=True):
        render_feature("expander")

    with st.container(border=True, key=f"{key_prefix}_outer"):
        st.caption("Parent: nested container")
        with st.container(border=True, key=f"{key_prefix}_inner"):
            render_feature("nested")

    if include_sidebar:
        with st.sidebar:
            st.caption("Parent: sidebar")
            render_feature("sidebar")


def render_layout_smoke_section(*, key_prefix: str = "qa_layout") -> None:
    """Render L1-L3 seed shapes in one app section for layout/container PRs."""
    st.header("L1: horizontal wrap=False metrics")
    render_metric_row_default(key_prefix=f"{key_prefix}_l1")

    st.header("L2: stretch metrics in short column")
    render_stretch_metrics_in_short_column(key_prefix=f"{key_prefix}_l2")

    st.header("L3: stretch in fixed-height parent")
    render_stretch_in_fixed_height(key_prefix=f"{key_prefix}_l3")
