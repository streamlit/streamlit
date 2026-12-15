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

from typing import TYPE_CHECKING, Literal, assert_type

# Perform some "type checking testing"; mypy should flag any assignments that are incorrect.
if TYPE_CHECKING:
    from streamlit.elements.widgets.button_group import ButtonGroupMixin

    segmented_control = ButtonGroupMixin().segmented_control

    options: list[int] = [1, 2, 3]
    assert_type(
        segmented_control("foo", options),
        int | None,
    )
    assert_type(
        segmented_control("foo", options, default=1),
        int | None,
    )
    assert_type(
        segmented_control("foo", options, selection_mode="single"),
        int | None,
    )
    assert_type(
        segmented_control("foo", options, selection_mode="single", default=1),
        int | None,
    )
    assert_type(
        segmented_control("foo", options, selection_mode="multi"),
        list[int],
    )
    assert_type(
        segmented_control("foo", options, selection_mode="multi", default=1),
        list[int],
    )
    assert_type(
        segmented_control("foo", options, selection_mode="multi", default=[1]),
        list[int],
    )
    optional_default: list[int] | None = None
    # Sequence overload includes None so this matches without union expansion.
    assert_type(
        segmented_control(
            "foo", options, selection_mode="multi", default=optional_default
        ),
        list[int],
    )

    # Check bind parameter
    assert_type(segmented_control("foo", options, bind="query-params"), int | None)
    assert_type(segmented_control("foo", options, bind=None), int | None)
    assert_type(
        segmented_control("foo", options, selection_mode="single", bind="query-params"),
        int | None,
    )
    assert_type(
        segmented_control("foo", options, selection_mode="multi", bind="query-params"),
        list[int],
    )

    # Check required parameter with type narrowing
    assert_type(
        segmented_control("foo", options, required=False),
        int | None,
    )
    assert_type(
        segmented_control("foo", options, default=1, required=True),
        int,  # Guaranteed non-None because required=True with default set
    )
    assert_type(
        segmented_control("foo", options, required=True),
        int | None,  # Can still be None initially (no default set)
    )
    assert_type(
        segmented_control("foo", options, default=None, required=True),
        int | None,  # Explicitly None default still returns V | None
    )

    # A variable typed as the full Literal union returns both result types.
    selection_mode: Literal["single", "multi"] = "single"
    # ty infers `int | None` rather than the union of both overloads.
    assert_type(  # ty: ignore[type-assertion-failure]
        segmented_control("foo", options, selection_mode=selection_mode),
        int | list[int] | None,
    )
    # Non-literal required still infers V | None in the default single-select mode.
    required: bool = False
    assert_type(segmented_control("foo", options, required=required), int | None)

    # required=True with selection_mode="multi" raises StreamlitAPIException at
    # runtime, so the overloads reject it statically too.
    segmented_control(  # type: ignore[call-overload]  # ty: ignore[no-matching-overload]
        "foo", options, selection_mode="multi", required=True
    )
    # Inherent limitation of the Literal[False] discriminator: a required: bool
    # variable matches no multi-select overload, even when it is False
    # (mypy only; ty accepts this call).
    segmented_control(  # type: ignore[call-overload]
        "foo", options, selection_mode="multi", required=required
    )

    # Check wrap parameter
    assert_type(segmented_control("foo", options, wrap=True), int | None)
    assert_type(segmented_control("foo", options, wrap=False), int | None)
    assert_type(segmented_control("foo", options, wrap=None), int | None)

    # Check size parameter
    assert_type(segmented_control("foo", options, size=None), int | None)
    assert_type(segmented_control("foo", options, size="xsmall"), int | None)
    assert_type(segmented_control("foo", options, size="small"), int | None)
    assert_type(segmented_control("foo", options, size="medium"), int | None)
    assert_type(segmented_control("foo", options, size="large"), int | None)
    assert_type(
        segmented_control("foo", options, selection_mode="multi", wrap=False),
        list[int],
    )

    # Check on_change parameter modes
    assert_type(segmented_control("foo", options, on_change=None), int | None)
    assert_type(segmented_control("foo", options, on_change="rerun"), int | None)
    assert_type(segmented_control("foo", options, on_change="ignore"), int | None)
    assert_type(segmented_control("foo", options, on_change=lambda: None), int | None)
    assert_type(
        segmented_control("foo", options, selection_mode="single", on_change="ignore"),
        int | None,
    )
    assert_type(
        segmented_control("foo", options, selection_mode="multi", on_change=None),
        list[int],
    )
    assert_type(
        segmented_control("foo", options, selection_mode="multi", on_change="rerun"),
        list[int],
    )
    assert_type(
        segmented_control("foo", options, selection_mode="multi", on_change="ignore"),
        list[int],
    )
    assert_type(
        segmented_control(
            "foo", options, selection_mode="multi", on_change=lambda: None
        ),
        list[int],
    )
    assert_type(
        segmented_control("foo", options, default=1, required=True, on_change="ignore"),
        int,
    )
    assert_type(
        segmented_control("foo", options, required=True, on_change="ignore"),
        int | None,
    )
