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

from __future__ import annotations

from typing import TYPE_CHECKING, assert_type

# Verify that all valid InitialSideBarState literals and run_every types are accepted.
if TYPE_CHECKING:
    from datetime import timedelta

    from streamlit.commands.page_config import set_page_config

    set_page_config(initial_sidebar_state="auto")
    set_page_config(initial_sidebar_state="expanded")
    set_page_config(initial_sidebar_state="collapsed")
    set_page_config(initial_sidebar_state="locked")
    set_page_config(initial_sidebar_state=300)
    set_page_config(initial_sidebar_state=None)

    set_page_config(run_every=5)
    set_page_config(run_every=2.5)
    set_page_config(run_every="10s")
    set_page_config(run_every=timedelta(seconds=30))
    set_page_config(run_every=None)

    assert_type(
        set_page_config(
            page_title="Analytics",
            page_icon="📊",
            layout="wide",
            menu_items={
                "Get help": "https://example.com/help",
                "About": "Analytics dashboard",
            },
            run_every="5s",
        ),
        None,
    )

    # run_every is keyword-only and rejects unsupported types.
    set_page_config(None, None, None, None, None, 5)  # type: ignore[call-arg]  # ty: ignore[too-many-positional-arguments]
    set_page_config(run_every=[5])  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
