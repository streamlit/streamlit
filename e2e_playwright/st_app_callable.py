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

"""E2E test for single-file callable entrypoints with st.App(main)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.responses import JSONResponse
from starlette.routing import Route

import streamlit as st

if TYPE_CHECKING:
    from starlette.requests import Request


_main_guard_entered = False


async def api_ping(request: Request) -> JSONResponse:  # noqa: ARG001
    """Return a JSON payload from a custom ASGI route alongside the callable app."""
    return JSONResponse({"status": "ok", "mode": "callable"})


@st.fragment
def counter_fragment() -> None:
    """Fragment that reruns independently of the top-level callable entrypoint."""
    if "fragment_counter" not in st.session_state:
        st.session_state["fragment_counter"] = 0

    if st.button("Increment fragment"):
        st.session_state["fragment_counter"] += 1

    st.write(f"Fragment counter: {st.session_state['fragment_counter']}")


def home_page() -> None:
    """Default page rendered via st.navigation inside the callable entrypoint."""
    st.title("Callable st.App Test")
    st.write(f"Main runs: {st.session_state['main_runs']}")
    st.write(f"Main guard entered: {_main_guard_entered}")

    if "counter" not in st.session_state:
        st.session_state["counter"] = 0

    if st.button("Increment main"):
        st.session_state["counter"] += 1

    st.write(f"Counter: {st.session_state['counter']}")

    name = st.text_input("Enter name")
    if name:
        st.write(f"Hello, {name}!")

    counter_fragment()


def details_page() -> None:
    """Secondary page rendered via st.navigation inside the callable entrypoint."""
    st.title("Details Page")
    st.write("Rendered from callable multipage navigation")


def main() -> None:
    """Zero-argument callable entrypoint for st.App."""
    st.session_state["main_runs"] = st.session_state.get("main_runs", 0) + 1

    pg = st.navigation(
        [
            st.Page(home_page, title="Home", default=True),
            st.Page(details_page, title="Details"),
        ]
    )
    pg.run()


app = st.App(
    main,
    routes=[Route("/api/ping", api_ping)],
)

if __name__ == "__main__":
    _main_guard_entered = True
    app.run()
