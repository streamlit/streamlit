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
from google.protobuf.descriptor import FieldDescriptor
from parameterized import parameterized

from streamlit.proto.Alert_pb2 import Alert
from streamlit.proto.AppPage_pb2 import AppPage
from streamlit.proto.Common_pb2 import FileURLs, FileURLsRequest, FileURLsResponse
from streamlit.proto.Exception_pb2 import Exception as Exception_
from streamlit.proto.ForwardMsg_pb2 import RunIdentity
from streamlit.proto.NewSession_pb2 import (
    Config,
    CustomThemeConfig,
    EnvironmentInfo,
    FontFace,
    FontSource,
    Initialize,
    NewSession,
    UserInfo,
)
from streamlit.proto.ParentMessage_pb2 import ParentMessage
from streamlit.proto.SessionStatus_pb2 import SessionStatus

FD = FieldDescriptor

# Suppress protobuf label() deprecation warning. This test validates proto schema
# stability by accessing field label/type constants, which triggers the warning.
pytestmark = pytest.mark.filterwarnings(
    "ignore:label\\(\\) is deprecated:DeprecationWarning"
)


@parameterized.expand(
    [
        (
            AppPage,
            {
                ("page_script_hash", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("page_name", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("icon", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("is_default", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("section_header", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("url_pathname", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("is_hidden", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("external_url", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("help", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
        (
            NewSession,
            {
                ("initialize", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("name", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("main_script_path", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("config", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("custom_theme", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("app_pages", FD.LABEL_REPEATED, FD.TYPE_MESSAGE),
                ("page_script_hash", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("main_script_hash", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
        (
            RunIdentity,
            {
                ("script_run_id", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("fragment_ids", FD.LABEL_REPEATED, FD.TYPE_STRING),
                ("rerun_request_id", FD.LABEL_OPTIONAL, FD.TYPE_UINT32),
            },
        ),
        (
            Initialize,
            {
                ("user_info", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("environment_info", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("session_status", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("session_id", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("is_hello", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("recommend_skills_install", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                (
                    "skills_nudge_suppressed_reason",
                    FD.LABEL_OPTIONAL,
                    FD.TYPE_STRING,
                ),
            },
        ),
        (
            Config,
            {
                ("gather_usage_stats", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("max_cached_message_age", FD.LABEL_OPTIONAL, FD.TYPE_INT32),
                ("allow_run_on_save", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("hide_top_bar", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("hide_sidebar_nav", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("toolbar_mode", FD.LABEL_OPTIONAL, FD.TYPE_ENUM),
                ("show_error_links", FD.LABEL_OPTIONAL, FD.TYPE_ENUM),
                ("disable_data_export", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
            },
        ),
        (
            CustomThemeConfig,
            {
                ("primary_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("secondary_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("base", FD.LABEL_OPTIONAL, FD.TYPE_ENUM),
                ("heading_font", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("body_font", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("code_font", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("code_font_size", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("code_font_weight", FD.LABEL_OPTIONAL, FD.TYPE_INT32),
                ("font_faces", FD.LABEL_REPEATED, FD.TYPE_MESSAGE),
                ("font_sources", FD.LABEL_REPEATED, FD.TYPE_MESSAGE),
                ("base_radius", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("button_radius", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("border_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("dataframe_border_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("show_widget_border", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("link_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("link_underline", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("base_font_size", FD.LABEL_OPTIONAL, FD.TYPE_INT32),
                ("base_font_weight", FD.LABEL_OPTIONAL, FD.TYPE_INT32),
                ("heading_font_sizes", FD.LABEL_REPEATED, FD.TYPE_STRING),
                ("heading_font_weights", FD.LABEL_REPEATED, FD.TYPE_INT32),
                ("code_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("code_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                (
                    "dataframe_header_background_color",
                    FD.LABEL_OPTIONAL,
                    FD.TYPE_STRING,
                ),
                (
                    "dataframe_header_text_color",
                    FD.LABEL_OPTIONAL,
                    FD.TYPE_STRING,
                ),
                ("show_sidebar_border", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("chart_categorical_colors", FD.LABEL_REPEATED, FD.TYPE_STRING),
                ("chart_sequential_colors", FD.LABEL_REPEATED, FD.TYPE_STRING),
                ("chart_diverging_colors", FD.LABEL_REPEATED, FD.TYPE_STRING),
                ("red_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("orange_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("yellow_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("blue_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("green_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("violet_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("gray_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("red_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("orange_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("yellow_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("blue_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("green_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("violet_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("gray_background_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("red_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("orange_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("yellow_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("blue_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("green_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("violet_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("gray_text_color", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("metric_value_font_size", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("metric_value_font_weight", FD.LABEL_OPTIONAL, FD.TYPE_INT32),
                ("padding_top", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("padding_bottom", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("sidebar", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("light", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
                ("dark", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
            },
        ),
        (
            FontFace,
            {
                ("url", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("family", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("weight_range", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("style", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("unicode_range", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
        (
            FontSource,
            {
                ("config_name", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("source_url", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
        (
            UserInfo,
            {
                ("installation_id", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("installation_id_v3", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("installation_id_v4", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
        (
            EnvironmentInfo,
            {
                ("streamlit_version", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("python_version", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("server_os", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("has_display", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
            },
        ),
        (
            SessionStatus,
            {
                ("run_on_save", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
                ("script_is_running", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
            },
        ),
    ]
)
def test_new_session_protos_stable(proto_class, expected_fields):
    d = proto_class.DESCRIPTOR

    assert {(f.name, f.label, f.type) for f in d.fields} == expected_fields


@parameterized.expand(
    [
        (
            FileURLsRequest,
            {
                ("request_id", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("file_names", FD.LABEL_REPEATED, FD.TYPE_STRING),
                ("session_id", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
        (
            FileURLs,
            {
                ("file_id", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("upload_url", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("delete_url", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
        (
            FileURLsResponse,
            {
                ("response_id", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
                ("file_urls", FD.LABEL_REPEATED, FD.TYPE_MESSAGE),
                ("error_msg", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
            },
        ),
    ]
)
def test_file_uploader_protos_stable(proto_class, expected_fields):
    d = proto_class.DESCRIPTOR

    assert {(f.name, f.label, f.type) for f in d.fields} == expected_fields


def test_alert_proto_stable():
    d = Alert.DESCRIPTOR

    assert {(f.name, f.label, f.type) for f in d.fields} == {
        ("body", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
        ("format", FD.LABEL_OPTIONAL, FD.TYPE_ENUM),
        ("icon", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
        ("title", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
        ("width_config", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
    }


def test_exception_proto_stable():
    d = Exception_.DESCRIPTOR

    assert {(f.name, f.label, f.type) for f in d.fields} == {
        ("type", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
        ("message", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
        ("message_is_markdown", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
        ("stack_trace", FD.LABEL_REPEATED, FD.TYPE_STRING),
        ("is_warning", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
        ("width_config", FD.LABEL_OPTIONAL, FD.TYPE_MESSAGE),
        ("is_streamlit_exception", FD.LABEL_OPTIONAL, FD.TYPE_BOOL),
    }


def test_parent_message_proto_stable():
    d = ParentMessage.DESCRIPTOR

    assert {(f.name, f.label, f.type) for f in d.fields} == {
        ("message", FD.LABEL_OPTIONAL, FD.TYPE_STRING),
    }
