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

from pathlib import Path
from uuid import uuid4

from playwright.sync_api import Locator, Page, expect

from e2e_playwright.shared.app_utils import get_radio_option


def _markdown(app: Page, label: str) -> Locator:
    return app.get_by_test_id("stMarkdown").filter(has_text=label)


def test_data_freshness_reruns_full_app_or_listed_fragment(app: Page) -> None:
    data_file_text = _markdown(app, "Data file:").text_content()
    assert data_file_text is not None
    data_file = Path(data_file_text.removeprefix("Data file: ").strip())

    try:
        initial_app_run = _markdown(app, "App run:").text_content()
        assert initial_app_run is not None

        full_app_value = f"full-{uuid4()}"
        data_file.write_text(full_app_value, encoding="utf-8")

        expect(_markdown(app, "Full app data:")).to_contain_text(full_app_value)
        expect(_markdown(app, "App run:")).not_to_have_text(initial_app_run)

        get_radio_option(app, "Listed fragment").click()
        expect(_markdown(app, "Fragment data:")).to_be_visible()
        listed_app_run = _markdown(app, "App run:").text_content()
        listed_fragment_run = _markdown(app, "Fragment run:").text_content()
        assert listed_app_run is not None
        assert listed_fragment_run is not None

        fragment_value = f"fragment-{uuid4()}"
        data_file.write_text(fragment_value, encoding="utf-8")

        expect(_markdown(app, "Fragment data:")).to_contain_text(fragment_value)
        expect(_markdown(app, "Fragment run:")).not_to_have_text(listed_fragment_run)
        expect(_markdown(app, "App run:")).to_have_text(listed_app_run)
    finally:
        data_file.unlink(missing_ok=True)
