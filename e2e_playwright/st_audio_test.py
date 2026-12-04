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

import pytest
from playwright.sync_api import Page, expect

from e2e_playwright.conftest import (
    ImageCompareFunction,
    build_app_url,
    wait_until,
)
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    click_button,
    click_checkbox,
    get_element_by_key,
    goto_app,
)

AUDIO_ELEMENTS_WITH_PATH = 5
AUDIO_ELEMENTS_WITH_URL = 5


def check_audio_source_error_count(messages: list[str], expected_count: int):
    """Check that the expected number of audio source error messages are logged."""
    assert (
        len(
            [
                message
                for message in messages
                if "Client Error: Audio source error" in message
            ]
        )
        # when test run on webkit, it will sometimes log extra instances of the error
        # for the same source - so we use >= expected_count to avoid flakiness
        >= expected_count
    )


def test_audio_has_correct_properties(app: Page):
    """Test that `st.audio` renders correct properties, including `alt`."""
    audio_elements = app.get_by_test_id("stAudio")
    expect(audio_elements).to_have_count(10)
    expect(audio_elements.nth(0)).to_be_visible()
    expect(audio_elements.nth(0)).to_have_attribute("controls", "")
    expect(audio_elements.nth(0)).to_have_attribute("src", re.compile(r".*media.*mp3"))

    # `alt` becomes the player's accessible name. Assert the *computed* name and
    # not just the attribute: `<audio>` has no mapped ARIA role, so the name
    # computation is less well specified than for role-bearing elements.
    labeled_audio = get_element_by_key(app, "audio_alt").get_by_test_id("stAudio")
    expect(labeled_audio).to_have_attribute("aria-label", "A cat purring contentedly")
    expect(labeled_audio).to_have_accessible_name("A cat purring contentedly")

    # Audio without `alt` must not get an accessible name at all - an empty
    # aria-label would be worse than none.
    unlabeled_audio = get_element_by_key(app, "audio_no_alt").get_by_test_id("stAudio")
    expect(unlabeled_audio).not_to_have_attribute("aria-label", re.compile(r".*"))
    expect(unlabeled_audio).to_have_accessible_name("")


@pytest.mark.skip_browser("webkit")
def test_audio_end_time(app: Page):
    """Test that `st.audio` end_time property works correctly."""
    audio_element = app.get_by_test_id("stAudio").nth(1)
    expect(audio_element).to_be_visible()
    audio_element.evaluate("el => el.play()")
    app.wait_for_timeout(5000)
    expect(audio_element).to_have_js_property("paused", True)
    wait_until(app, lambda: int(audio_element.evaluate("el => el.currentTime")) == 13)


@pytest.mark.skip_browser("webkit")
def test_audio_end_time_loop(app: Page):
    """Test that `st.audio` end_time and loop properties work correctly."""
    audio_element = app.get_by_test_id("stAudio").nth(2)
    audio_element.evaluate("el => el.play()")
    # The corresponding element definition looks like this:
    # > st.audio(url2, start_time=15, end_time=19, loop=True)
    # We wait for 6 seconds, which mean the current time should be
    # approximately 17 (4 seconds until end_time and 2 seconds starting from start time)
    app.wait_for_timeout(6000)
    expect(audio_element).to_have_js_property("paused", False)
    wait_until(app, lambda: 16 < audio_element.evaluate("el => el.currentTime") < 18)


def test_audio_autoplay(app: Page):
    """Test that `st.audio` autoplay property works correctly."""
    audio_element = app.get_by_test_id("stAudio").nth(5)
    expect(audio_element).to_have_js_property("paused", True)
    expect(audio_element).to_have_js_property("autoplay", False)

    # To prevent flakiness, we wait for the audio to load and start playing
    wait_until(
        app, lambda: audio_element.evaluate("el => el.readyState") == 4, timeout=15000
    )

    click_checkbox(app, "Autoplay")

    expect(audio_element).to_have_js_property("autoplay", True)
    expect(audio_element).to_have_js_property("paused", False)


@pytest.mark.skip_browser("firefox")
def test_audio_width_configurations(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that `st.audio` width configurations are applied correctly."""
    audio_pixel_width = app.get_by_test_id("stAudio").nth(6)
    wait_until(
        app,
        lambda: audio_pixel_width.evaluate("el => el.readyState") == 4,
        timeout=15000,
    )
    # Hide the timeline to prevent flakiness in screenshots
    hide_timeline_style = """
    audio::-webkit-media-controls-timeline { display: none; }
    """
    assert_snapshot(
        audio_pixel_width, name="st_audio-width_300px", style=hide_timeline_style
    )

    audio_stretch_width = app.get_by_test_id("stAudio").nth(7)
    wait_until(
        app,
        lambda: audio_stretch_width.evaluate("el => el.readyState") == 4,
        timeout=15000,
    )

    assert_snapshot(
        audio_stretch_width, name="st_audio-width_stretch", style=hide_timeline_style
    )


def test_audio_remount_no_autoplay(app: Page):
    """Test that `st.audio` remounts correctly without autoplay."""
    audio_element = app.get_by_test_id("stAudio").nth(5)
    expect(audio_element).to_have_js_property("paused", True)
    expect(audio_element).to_have_js_property("autoplay", False)

    # To prevent flakiness, we wait for the audio to load and start playing
    wait_until(
        app, lambda: audio_element.evaluate("el => el.readyState") == 4, timeout=15000
    )

    click_checkbox(app, "Autoplay")

    expect(audio_element).to_have_js_property("autoplay", True)
    expect(audio_element).to_have_js_property("paused", False)

    click_checkbox(app, "Autoplay")
    click_button(app, "Create some elements to unmount component")

    expect(audio_element).to_have_js_property("autoplay", False)
    expect(audio_element).to_have_js_property("paused", True)


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stAudio")


def test_audio_uses_unified_height(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Check that the audio component uses our default element height."""
    audio_element = themed_app.get_by_test_id("stAudio").first

    # To prevent flakiness, we wait for the audio to be fully buffered. Firefox
    # paints the buffered range on its scrubber, which can't be hidden via CSS,
    # and readyState === 4 doesn't guarantee the whole file has been buffered.
    wait_until(
        themed_app,
        lambda: audio_element.evaluate(
            """el => el.readyState === 4
                && Number.isFinite(el.duration) && el.duration > 0
                && el.buffered.length > 0
                && el.buffered.end(el.buffered.length - 1) >= el.duration"""
        ),
        timeout=15000,
    )

    expect(audio_element).to_have_css("height", "40px")

    # Hide the timeline to prevent flakiness in screenshots (same approach as
    # test_audio_width_configurations). Native media controls can still paint
    # the scrubber inconsistently even after readyState === 4.
    hide_timeline_style = """
    audio::-webkit-media-controls-timeline { display: none; }
    """
    assert_snapshot(
        audio_element, name="st_audio-unified_height", style=hide_timeline_style
    )


# TODO(mgbarnes): Figure out why this test is flaky on firefox & webkit.
@pytest.mark.only_browser("chromium")
def test_audio_source_error_with_url(app: Page, app_base_url: str):
    """Test `st.audio` source error when data is a url."""
    # Ensure audio source request return a 404 status
    app.route(
        "https://mdn.github.io/learning-area/html/multimedia-and-embedding/video-and-audio-content/viper.mp3",
        lambda route: route.fulfill(
            status=404, headers={"Content-Type": "text/plain"}, body="Not Found"
        ),
    )

    # Capture console messages
    messages = []
    app.on("console", lambda msg: messages.append(msg.text))

    # Navigate to the app
    goto_app(app, app_base_url)

    # Wait until the expected error is logged, indicating CLIENT_ERROR was sent
    # Wait for one error per audio element loaded from an external URL
    wait_until(
        app, lambda: check_audio_source_error_count(messages, AUDIO_ELEMENTS_WITH_URL)
    )


# TODO(mgbarnes): Figure out why this test is flaky on firefox & webkit.
@pytest.mark.only_browser("chromium")
def test_audio_source_error_with_path(app: Page, app_base_url: str):
    """Test `st.audio` source error when data is path (media endpoint)."""
    # Ensure audio source request return a 404 status
    app.route(
        build_app_url(app_base_url, path="/media/**"),
        lambda route: route.fulfill(
            status=404, headers={"Content-Type": "text/plain"}, body="Not Found"
        ),
    )

    # Capture console messages
    messages = []
    app.on("console", lambda msg: messages.append(msg.text))

    # Navigate to the app
    goto_app(app, app_base_url)

    # Wait until the expected errors are logged, indicating CLIENT_ERROR was sent
    # Wait for one error per audio element loaded from a media-endpoint path
    wait_until(
        app, lambda: check_audio_source_error_count(messages, AUDIO_ELEMENTS_WITH_PATH)
    )
