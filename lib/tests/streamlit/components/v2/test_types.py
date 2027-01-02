# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

"""Unit tests for the public types of ``st.components.v2``."""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from streamlit.components.v2 import component
from streamlit.components.v2.types import ComponentRenderer

if TYPE_CHECKING:
    from collections.abc import Callable


def _parameters(func: Callable[..., Any]) -> list[tuple[str, Any, Any]]:
    """Name, kind, and default of each parameter, without ``self``."""
    return [
        (param.name, param.kind, param.default)
        for param in inspect.signature(func).parameters.values()
        if param.name != "self"
    ]


def test_component_renderer_matches_the_mount_callable() -> None:
    """``ComponentRenderer`` declares the parameters the mount callable accepts."""
    with patch(
        "streamlit.components.v2._register_component", return_value="my_component"
    ):
        mount = component("my_component", html="<p>Hi</p>")

    assert _parameters(ComponentRenderer.__call__) == _parameters(mount)
