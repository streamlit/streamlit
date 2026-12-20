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

import time
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from playwright.sync_api import Page, expect

from e2e_playwright.conftest import (
    AsyncSubprocess,
    build_app_url,
    find_available_port,
    wait_for_app_run,
)
from e2e_playwright.shared.app_utils import expect_markdown, get_button

if TYPE_CHECKING:
    from collections.abc import Generator

# Filled in with str.format, so literal braces are doubled.
AUTH_SECRETS_TEMPLATE = """
[auth]
redirect_uri = "{redirect_uri}"
cookie_secret = "your_cookie_secret_here"
expose_tokens = ["id", "access"]
# The provider's own table below replaces this one, so it is never sent.
logout_params = {{ federated = "true" }}

[auth.testprovider]
client_id = "test-client-id"
client_secret = "test-client-secret"
server_metadata_url = "{server_metadata_url}"
logout_params = {{ logout_hint = "{{email}}", id_token_hint = "" }}
"""


def wait_for_oidc_server_to_start(port: int, timeout: int = 60) -> bool:
    """Wait for the OIDC mock server to start.

    Parameters
    ----------
    port : int
        The port on which the OIDC server is running.
    timeout : int
        The number of seconds to wait for the server to start.

    Returns
    -------
    bool
        True if the server started successfully, False otherwise.
    """
    print(f"Waiting for OIDC server to start on port {port}...")
    start_time = time.time()
    url = f"http://localhost:{port}/.well-known/openid-configuration"
    while time.time() - start_time < timeout:
        try:
            response = requests.get(url, timeout=1)
            if response.status_code == 200:
                return True
        except requests.RequestException:
            # Connection errors are expected while the mock server is starting
            pass
        time.sleep(0.5)
    return False


@pytest.fixture(scope="module")
def oidc_server_port() -> int:
    """Fixture that returns the port of the OIDC server."""
    return find_available_port()


@pytest.fixture(scope="module")
def fake_oidc_server(
    request: pytest.FixtureRequest, oidc_server_port: int
) -> Generator[AsyncSubprocess, None, None]:
    """Fixture that starts and stops the OIDC app server."""

    scenario = getattr(request, "param", "success")
    cmd = [
        "python",
        "shared/oidc_mock_server.py",
        "--port",
        str(oidc_server_port),
        "--failure" if scenario == "failure" else "--success",
    ]
    if scenario == "success_large_tokens":
        cmd.append("--large-tokens")

    oidc_server_proc = AsyncSubprocess(cmd, cwd=".")

    oidc_server_proc.start()
    if not wait_for_oidc_server_to_start(oidc_server_port):
        oidc_server_proc.terminate()
        raise RuntimeError(
            f"OIDC mock server failed to start on port {oidc_server_port}"
        )
    yield oidc_server_proc
    oidc_server_stdout = oidc_server_proc.terminate()
    print(oidc_server_stdout, flush=True)


@pytest.fixture(scope="module")
def prepare_secrets_file(app_base_url: str, oidc_server_port: int):
    """Create a temporary auth secrets TOML with correct redirect/provider URLs."""
    redirect_uri = build_app_url(app_base_url, path="/oauth2callback")
    server_metadata_url = build_app_url(
        f"http://localhost:{oidc_server_port}", path="/.well-known/openid-configuration"
    )
    rendered_secrets = AUTH_SECRETS_TEMPLATE.format(
        redirect_uri=redirect_uri, server_metadata_url=server_metadata_url
    )
    with NamedTemporaryFile(suffix=".toml", delete=False) as tmp_secrets_file:
        tmp_secrets_file.write(rendered_secrets.encode())
        tmp_secrets_file.flush()
        yield tmp_secrets_file.name


@pytest.fixture(scope="module")
def app_server_extra_args(prepare_secrets_file: str) -> list[str]:
    """Fixture that returns extra arguments to pass to the Streamlit app server."""
    return [
        "--secrets.files",
        prepare_secrets_file,
        "--server.enableAgentApi=true",
    ]


def _markdown_bodies(node: dict[str, Any]) -> list[str]:
    """Return the body of every markdown element in an agent API snapshot tree."""
    bodies = [node["props"]["body"]] if node["type"] == "markdown" else []
    for child in node.get("children") or []:
        bodies.extend(_markdown_bodies(child))
    return bodies


def _click_and_wait_for_oauth_redirect(
    app: Page, button_label: str, app_base_url: str
) -> None:
    """Click a button that triggers OAuth redirect and wait for navigation back to app.

    OAuth login/logout triggers external redirects (app -> OIDC server -> app).
    We wait for the URL to return to the app root instead of using a fixed timeout.
    """
    get_button(app, button_label).click()
    # Wait for OAuth redirect chain to complete and return to app root
    app.wait_for_url(build_app_url(app_base_url, path="/"))
    wait_for_app_run(app)


@pytest.mark.parametrize("fake_oidc_server", ["success"], indirect=True)
@pytest.mark.usefixtures("fake_oidc_server", "prepare_secrets_file")
def test_login_successful(app: Page, app_base_url: str):
    """Test authentication flow with test provider."""
    _click_and_wait_for_oauth_redirect(app, "TEST LOGIN", app_base_url)

    expect_markdown(app, "authtest@example.com")

    expect_markdown(app, "John Doe")
    expect_markdown(app, "TOKENS AVAILABLE")
    expect_markdown(app, "HAS ID TOKEN")
    expect_markdown(app, "HAS ACCESS TOKEN")


@pytest.mark.parametrize("fake_oidc_server", ["success_large_tokens"], indirect=True)
@pytest.mark.usefixtures("fake_oidc_server", "prepare_secrets_file")
def test_login_successful_with_large_oidc_tokens(app: Page, app_base_url: str):
    """Login still completes when the IdP returns large, compressible OIDC tokens."""
    _click_and_wait_for_oauth_redirect(app, "TEST LOGIN", app_base_url)

    expect_markdown(app, "authtest@example.com")
    expect_markdown(app, "John Doe")
    expect_markdown(app, "TOKENS AVAILABLE")
    expect_markdown(app, "HAS ID TOKEN")
    expect_markdown(app, "HAS ACCESS TOKEN")
    not_logged_in = app.get_by_test_id("stMarkdownContainer").filter(
        has_text="NOT LOGGED IN"
    )
    expect(not_logged_in).not_to_be_attached()


@pytest.mark.parametrize("fake_oidc_server", ["failure"], indirect=True)
@pytest.mark.usefixtures("fake_oidc_server", "prepare_secrets_file")
def test_login_failure(app: Page, app_base_url: str):
    """Test authentication flow with error response from oidc server."""
    _click_and_wait_for_oauth_redirect(app, "TEST LOGIN", app_base_url)

    text = app.get_by_test_id("stMarkdownContainer").filter(has_text="John Doe")
    expect(text).not_to_be_attached()


@pytest.mark.parametrize("fake_oidc_server", ["success"], indirect=True)
@pytest.mark.usefixtures("fake_oidc_server", "prepare_secrets_file")
def test_logout_with_end_session_endpoint(
    app: Page, app_base_url: str, oidc_server_port: int
):
    """Test that logout redirects through the provider's end_session_endpoint.

    The provider's ``logout_params`` from the secrets template shape the query.
    """
    # First login
    _click_and_wait_for_oauth_redirect(app, "TEST LOGIN", app_base_url)

    # Verify we're logged in, with an ID token that id_token_hint could send
    expect_markdown(app, "YOU ARE LOGGED IN")
    expect_markdown(app, "John Doe")
    expect_markdown(app, "HAS ID TOKEN")

    # Now logout (also goes through OIDC end_session_endpoint redirect)
    provider_logout_url = f"http://localhost:{oidc_server_port}/logout?"
    with app.expect_request(
        lambda request: request.url.startswith(provider_logout_url)
    ) as logout_request:
        _click_and_wait_for_oauth_redirect(app, "TEST LOGOUT", app_base_url)

    # Keep blank values so the absence checks below also catch an empty
    # id_token_hint= or federated= parameter.
    logout_query = parse_qs(
        urlparse(logout_request.value.url).query, keep_blank_values=True
    )
    # Logout fills {email} from the user's claim and keeps untouched defaults.
    assert logout_query["logout_hint"] == ["authtest@example.com"]
    assert logout_query["client_id"] == ["test-client-id"]
    assert logout_query["post_logout_redirect_uri"] == [
        build_app_url(app_base_url, path="/oauth2callback")
    ]
    # The ID token is stored, but id_token_hint = "" removes it.
    assert "id_token_hint" not in logout_query
    # The provider's table replaces the one in [auth].
    assert "federated" not in logout_query

    # Verify we're logged out
    expect_markdown(app, "NOT LOGGED IN")
    # Verify the logged-in content is no longer visible
    logged_in_text = app.get_by_test_id("stMarkdownContainer").filter(
        has_text="YOU ARE LOGGED IN"
    )
    expect(logged_in_text).not_to_be_attached()


@pytest.mark.parametrize("fake_oidc_server", ["success"], indirect=True)
@pytest.mark.usefixtures("fake_oidc_server", "prepare_secrets_file")
def test_login_cookie_does_not_authenticate_agent_api(app: Page, app_base_url: str):
    """The agent API ignores the browser login cookie even when it is sent.

    The browser context's request client shares the login cookie, as a
    cross-site request riding a visitor's session would.
    """
    _click_and_wait_for_oauth_redirect(app, "TEST LOGIN", app_base_url)
    expect_markdown(app, "YOU ARE LOGGED IN")
    assert any(
        cookie["name"].startswith("_streamlit_user") for cookie in app.context.cookies()
    )

    response = app.request.post(
        build_app_url(app_base_url, path="/_stcore/agent/interact"), data={}
    )

    assert response.status == 200, response.text()
    markdown_bodies = _markdown_bodies(response.json()["tree"])
    assert "NOT LOGGED IN" in markdown_bodies
    assert not any("YOU ARE LOGGED IN" in body for body in markdown_bodies)
