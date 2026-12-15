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

"""AppTest smoke tests for the app and project templates bundled with the agent skill."""

from __future__ import annotations

import importlib.util
import sys
import time
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import streamlit as st
from streamlit.testing.v1 import AppTest

if TYPE_CHECKING:
    from collections.abc import Iterator

_TEMPLATES_DIR = (
    Path(__file__).resolve().parents[3]
    / "streamlit"
    / ".agents"
    / "skills"
    / "developing-with-streamlit"
    / "assets"
    / "templates"
)
_APPS_DIR = _TEMPLATES_DIR / "apps"
_PROJECT_STARTER_DIR = _TEMPLATES_DIR / "project-starter"
_TEMPLATES = sorted(path.name for path in _APPS_DIR.iterdir() if path.is_dir())
# These templates import packages from the integration dependency group.
_INTEGRATION_TEMPLATES = {"act-review-queue"}  # sqlalchemy, for st.connection
# These templates draw charts only after a table click or a chat message.
_NO_DEFAULT_CHART = {"act-review-queue", "chat-analyst", "dashboard-companies"}


def _param(template: str, *values: Any) -> Any:
    marks = (
        [pytest.mark.require_integration] if template in _INTEGRATION_TEMPLATES else []
    )
    return pytest.param(template, *values, marks=marks)


# Widget states that reach branches the default run skips, by template. Keys
# are widget keys, so each state runs as if the user had set those widgets.
_ALTERNATE_STATES: list[tuple[str, dict[str, Any]]] = [
    # The audit log of decided proposals.
    ("act-review-queue", {"view": "Decided"}),
    # The review drawer, and a rejection that is missing its required note.
    (
        "act-review-queue",
        {"reviewing": "PO-1001", "drafts": {"PO-1001": {"decision": "Reject"}}},
    ),
    (
        "compute-demand-simulator",
        {"product": "Tents", "price": 10, "promo": 20, "marketing": 0.0, "supply": 70},
    ),
    (
        "dashboard-metrics",
        {"users_view": "table", "channel_chart": "bar", "channel_pct": True},
    ),
    (
        "dashboard-metrics",
        {"channel_chart": "line", "channel_select": [], "revenue_lines": []},
    ),
    # No account type selected shows every company, ranked by growth over all time.
    (
        "dashboard-companies",
        {"types": [], "ranking": "growth_asc", "window": "All time"},
    ),
    # The MRR chart's share view, with its forecast range.
    ("dashboard-revenue", {"growth_view": "%", "mrr_forecast": True}),
    ("dashboard-seattle-weather", {"years": [2015]}),
    ("dashboard-stock-peers", {"stocks": ["AAPL"], "horizon": "1 Year"}),
    # GOOG has no prices before 2004, so its normalization needs bfill().
    ("dashboard-stock-peers", {"stocks": ["AAPL", "GOOG"], "horizon": "All"}),
]


@pytest.fixture
def isolated_template(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """Run a template in a temporary directory, with fresh modules and caches.

    Several templates import helpers with the same names (``data``,
    ``charts``), so a module cached by one template would shadow another's.
    ``act-review-queue`` creates its SQLite database in the working directory,
    and its cached resources point at that file.
    """
    template_dir = _APPS_DIR / request.node.callspec.params["template"]
    names = [path.stem for path in template_dir.glob("*.py")]
    saved = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    # The templates sleep to simulate data-source latency. A cap, not a no-op,
    # keeps short polling sleeps elsewhere from turning into busy loops.
    real_sleep = time.sleep
    monkeypatch.setattr(time, "sleep", lambda seconds: real_sleep(min(seconds, 0.01)))
    monkeypatch.chdir(tmp_path)
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()
    for name in names:
        sys.modules.pop(name, None)
    sys.modules.update(saved)


def _run_template(template: str, state: dict[str, Any] | None = None) -> AppTest:
    at = AppTest.from_file(
        str(_APPS_DIR / template / "streamlit_app.py"), default_timeout=60
    )
    for key, value in (state or {}).items():
        at.session_state[key] = value
    return at.run()


def _assert_renders_cleanly(at: AppTest) -> None:
    assert [exc.value for exc in at.exception] == []
    # The skill ranks ECharts first, so no template draws a Vega-Lite or Plotly chart.
    assert at.get("vega_lite_chart") == []
    assert at.get("plotly_chart") == []
    for chart in at.echarts_chart:
        assert (chart.alt or "").strip(), "every template chart needs an alt"


def test_templates_are_discovered() -> None:
    """Discovery finds the templates, and each alternate state names one of them."""
    assert "dashboard-metrics" in _TEMPLATES
    assert {template for template, _ in _ALTERNATE_STATES} <= set(_TEMPLATES)


@pytest.mark.usefixtures("isolated_template")
@pytest.mark.parametrize("template", [_param(template) for template in _TEMPLATES])
def test_template_runs(template: str) -> None:
    """Each template runs without exceptions, and every ECharts chart has alt text."""
    at = _run_template(template)
    _assert_renders_cleanly(at)
    # Catches a template that stops before its charts.
    if template not in _NO_DEFAULT_CHART:
        assert at.echarts_chart, "the default run should draw a chart"


@pytest.mark.usefixtures("isolated_template")
@pytest.mark.parametrize(
    ("template", "state"),
    list(starmap(_param, _ALTERNATE_STATES)),
)
def test_template_runs_with_alternate_state(
    template: str, state: dict[str, Any]
) -> None:
    """Templates also run with widget states that reach their other branches."""
    at = _run_template(template, state)
    _assert_renders_cleanly(at)


def _stopped_chat() -> dict[str, Any]:
    """A chat whose run was interrupted before the agent answered its question."""
    return {
        "chat_id": "c1",
        "chats": {
            "c1": [{"role": "user", "id": "m1", "content": "Why did sales drop?"}]
        },
    }


@pytest.mark.usefixtures("isolated_template")
# The isolated_template fixture reads the template name from this parameter.
@pytest.mark.parametrize("template", ["chat-analyst"])
def test_chat_analyst_answers_suggestions_and_retries(template: str) -> None:
    """Suggestions and follow-ups get answers, and an interrupted question gets one on retry."""
    picked = _run_template(
        template,
        {"chat_id": "c0", "suggestion_c0": ":material/trending_down: Why revenue fell"},
    )
    _assert_renders_cleanly(picked)
    assert picked.echarts_chart, "the suggested analysis should draw its chart"

    # Follow-up to "Why revenue fell". set_value takes the full option string,
    # icon included; AppTest's listed options drop the icon, so they can't be
    # used to look it up.
    picked.pills[0].set_value(":material/leaderboard: Compare regions").run()
    _assert_renders_cleanly(picked)
    roles = [message["role"] for message in picked.session_state["chats"]["c0"]]
    assert roles == ["user", "assistant"] * 2

    interrupted = "This response was interrupted."
    stopped = _run_template(template, _stopped_chat())
    _assert_renders_cleanly(stopped)
    assert interrupted in [caption.value for caption in stopped.caption]

    retried = _run_template(template, {**_stopped_chat(), "retry": True})
    _assert_renders_cleanly(retried)
    # The retry answers the stored question without appending it again.
    roles = [message["role"] for message in retried.session_state["chats"]["c1"]]
    assert roles == ["user", "assistant"]
    assert interrupted not in [caption.value for caption in retried.caption]


@pytest.fixture
def isolated_project_starter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Run project-starter in a temporary directory with fresh utils modules and caches."""

    def _pop_utils_modules() -> dict[str, Any]:
        return {
            name: sys.modules.pop(name)
            for name in list(sys.modules)
            if name == "utils" or name.startswith("utils.")
        }

    saved = _pop_utils_modules()
    monkeypatch.chdir(tmp_path)
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()
    _pop_utils_modules()
    sys.modules.update(saved)


@pytest.mark.usefixtures("isolated_project_starter")
def test_project_starter_multipage_flows() -> None:
    """The project-starter template runs both pages cleanly with filters and search."""
    at = AppTest.from_file(
        str(_PROJECT_STARTER_DIR / "streamlit_app.py"), default_timeout=60
    ).run()
    _assert_renders_cleanly(at)
    assert len(at.metric) == 3
    assert len(at.echarts_chart) == 1

    at.pills(key="regions").set_value(["Europe"]).run()
    _assert_renders_cleanly(at)
    assert at.session_state["regions"] == ["Europe"]

    reset_btn = next(b for b in at.button if b.label == "Reset")
    reset_btn.click().run()
    _assert_renders_cleanly(at)
    assert at.session_state["regions"] == []

    at.pills(key="regions").set_value(["Europe"]).run()
    at.switch_page("app_pages/explorer.py").run()
    _assert_renders_cleanly(at)
    assert at.session_state["regions"] == ["Europe"]
    assert len(at.dataframe) == 1
    assert len(at.dataframe[0].value) == 12

    at.text_input(key="explorer_search").set_value("Jan").run()
    _assert_renders_cleanly(at)
    assert len(at.dataframe[0].value) == 1


@pytest.mark.usefixtures("isolated_project_starter")
@pytest.mark.parametrize("test_file", ["test_data.py", "test_app.py"])
def test_project_starter_bundled_tests_pass(
    test_file: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unit and AppTest tests shipped inside project-starter/ pass."""
    monkeypatch.syspath_prepend(str(_PROJECT_STARTER_DIR))
    path = _PROJECT_STARTER_DIR / "tests" / test_file
    spec = importlib.util.spec_from_file_location(f"starter_{path.stem}", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    test_funcs = [
        fn
        for name, fn in vars(module).items()
        if name.startswith("test_") and callable(fn)
    ]
    assert test_funcs, f"expected at least one test function in {test_file}"
    for fn in test_funcs:
        fn()
