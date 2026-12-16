"""UI behavior tests for the multipage app using st.testing.v1.AppTest."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

# Always initialize multipage AppTest from the entrypoint (not a child page).
APP_PATH = Path(__file__).resolve().parent.parent / "streamlit_app.py"


def test_home_page_renders_and_filters() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()

    assert not at.exception
    assert len(at.title) == 1
    assert at.title[0].value == "Home"
    assert len(at.caption) == 3

    at.text_input(key="home_search").set_value("pytest").run()
    assert not at.exception
    assert len(at.caption) == 1

    at.text_input(key="home_search").set_value("nonexistent").run()
    assert not at.exception
    assert len(at.info) == 1


def test_about_page_navigation() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    # switch_page() takes the file path relative to the entrypoint, then needs .run().
    at.switch_page("app_pages/about.py").run()

    assert not at.exception
    assert len(at.title) == 1
    assert at.title[0].value == "About"
    assert len(at.caption) == 1
