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

import streamlit as st
from streamlit.runtime.scriptrunner import StopException
from streamlit.runtime.scriptrunner_utils.script_requests import ScriptRequestType
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    RunLocation,
    ThreadState,
)
from tests.delta_generator_test_case import DeltaGeneratorTestCase


class StopTest(DeltaGeneratorTestCase):
    def test_stop(self):
        st.stop()
        assert self.script_run_ctx.script_requests._state == ScriptRequestType.STOP

    def test_stop_in_callback_raises_without_stop_request(self) -> None:
        """In a widget callback, st.stop() raises StopException directly and
        queues no stop request, so the script runner can still run the script.
        """
        with (
            ThreadState.scoped(run_location=RunLocation.CALLBACK),
            pytest.raises(StopException),
        ):
            st.stop()

        assert self.script_run_ctx.script_requests._state == ScriptRequestType.CONTINUE
