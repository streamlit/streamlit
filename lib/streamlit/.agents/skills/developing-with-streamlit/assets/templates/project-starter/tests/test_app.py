"""UI behavior tests for the multipage app using st.testing.v1.AppTest."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

# Always initialize multipage AppTest from the entrypoint (not a child page).
APP_PATH = Path(__file__).resolve().parent.parent / "streamlit_app.py"


def test_overview_page_and_global_filter() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.query_params["regions"] = "Europe"
    at.run()

    assert not at.exception
    assert len(at.metric) == 3
    assert len(at.echarts_chart) == 1
    assert at.session_state["regions"] == ["Europe"]
    assert at.caption[0].value.startswith("Europe")

    reset_btn = next(b for b in at.button if b.label == "Reset filters")
    reset_btn.click().run()
    assert not at.exception
    assert at.session_state["regions"] == []
    assert "regions" not in at.query_params
    assert at.caption[0].value.startswith("All regions")

    at.pills(key="regions").set_value(["APAC"]).run()
    assert not at.exception
    assert at.caption[0].value.startswith("APAC")


def test_explorer_page_navigation_and_search() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    # switch_page() takes the file path relative to the entrypoint, then needs .run().
    at.switch_page("app_pages/explorer.py").run()

    assert not at.exception
    assert len(at.dataframe) == 1
    assert len(at.dataframe[0].value) == 36

    at.text_input(key="explorer_search").set_value("Jan").run()
    assert not at.exception
    assert len(at.dataframe[0].value) == 3
