"""Overview page: KPI summary cards and monthly revenue trend."""

from __future__ import annotations

import streamlit as st

from utils import data

# streamlit_app.py renders the shared page title and `regions` filter.
sales = data.filter_sales(data.load_sales(), st.session_state.get("regions", []))

monthly_totals = sales.groupby("month", sort=False).agg(
    revenue=("revenue", "sum"),
    orders=("orders", "sum"),
)
total_revenue = int(sales["revenue"].sum())
total_orders = int(sales["orders"].sum())
avg_order_value = total_revenue / total_orders if total_orders else 0.0

with st.grid(3):
    st.metric(
        "Total revenue",
        f"${total_revenue:,.0f}",
        border=True,
        chart_data=monthly_totals["revenue"],
        chart_type="area",
        icon=":material/payments:",
    )
    st.metric(
        "Orders",
        f"{total_orders:,}",
        border=True,
        chart_data=monthly_totals["orders"],
        chart_type="bar",
        icon=":material/shopping_cart:",
    )
    st.metric(
        "Avg. order value",
        f"${avg_order_value:,.0f}",
        border=True,
        chart_data=(monthly_totals["revenue"] / monthly_totals["orders"]).round(1),
        chart_type="line",
        icon=":material/receipt_long:",
    )

with st.card("Monthly revenue by region", icon=":material/stacked_line_chart:"):
    wide = data.monthly_revenue_by_region(sales)
    active_regions = [region for region in data.REGIONS if region in wide.columns]
    # Pass DataFrames via dataset.source (sent as Arrow, enables "Show data")
    # and leave series colors unset so they follow the active Streamlit theme.
    st.echarts_chart(
        {
            "dataset": {"source": wide},
            "tooltip": {"trigger": "axis", "valueFormatter": "dollar"},
            "legend": {"top": 0, "left": 0},
            "grid": {"left": 8, "right": 12, "top": 36, "bottom": 4},
            "xAxis": {"type": "category", "boundaryGap": False},
            "yAxis": {"type": "value", "axisLabel": {"formatter": "$%,.0f"}},
            "series": [
                {
                    "name": region,
                    "type": "line",
                    "stack": "revenue",
                    "smooth": 0.3,
                    "showSymbol": False,
                    "areaStyle": {"opacity": 0.2},
                    "encode": {"x": "month", "y": region},
                }
                for region in active_regions
            ],
        },
        height=340,
        alt="Monthly sales revenue stacked by region across 2026",
    )
