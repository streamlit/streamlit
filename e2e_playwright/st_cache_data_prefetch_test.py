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

import re

from playwright.sync_api import Page, expect

from e2e_playwright.conftest import wait_for_app_run


def test_opened_tab_reads_value_computed_by_prefetch(app: Page):
    """The Details tab shows a value that a prefetch thread computed."""
    app.get_by_role("tab", name="Details").click()
    wait_for_app_run(app)

    expect(
        app.get_by_text(re.compile(r"^Details loaded by CachePrefetch"))
    ).to_be_visible()


def test_tab_opened_before_prefetch_finishes_shows_value(app: Page):
    """Opening the Report tab while its prefetch runs shows the value once the
    prefetch finishes, with no further interaction.
    """
    app.get_by_role("tab", name="Report").click()

    expect(app.get_by_text(re.compile(r"^Report loaded by "))).to_be_visible(
        timeout=10000
    )
