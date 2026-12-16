"""About page."""

from __future__ import annotations

import streamlit as st

st.markdown(
    "This project uses Streamlit's multipage layout with `st.navigation`, "
    "`uv`, Ruff, `ty`, and `pytest`."
)
st.caption(f"Running Streamlit {st.__version__}")
