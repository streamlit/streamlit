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

import pytest
from playwright.sync_api import Page, expect

from e2e_playwright.shared.app_utils import get_multiselect


@pytest.mark.performance
def test_large_multiselect_options_render(app: Page) -> None:
    """Load and open multiselects with long option lists.

    The performance workflow records this run. A regression that builds a
    collection row for every option on first load shows up as a multi-second
    task before the widgets become visible.
    """
    for index in range(3):
        expect(get_multiselect(app, f"Filter {index}")).to_be_visible()

    multiselect = get_multiselect(app, "Filter 0")
    multiselect.locator("input").click()
    expect(app.get_by_role("option").first).to_be_visible()
    multiselect.locator("input").type("a-00001")
    expect(app.get_by_role("option", name="a-00001")).to_be_visible()
