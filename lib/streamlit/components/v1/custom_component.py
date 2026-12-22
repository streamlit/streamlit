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

import json
from typing import TYPE_CHECKING, Any, Final, Never, overload

from streamlit import dataframe_util
from streamlit.components.types.base_custom_component import BaseCustomComponent
from streamlit.dataframe_util import is_dataframe_like
from streamlit.delta_generator_singletons import get_dg_singleton_instance
from streamlit.elements.lib import agent_spec
from streamlit.elements.lib.form_utils import current_form_id
from streamlit.elements.lib.policies import check_cache_replay_rules
from streamlit.elements.lib.utils import compute_and_register_element_id
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidParameterTypeError,
    StreamlitValueError,
)
from streamlit.proto.Components_pb2 import ArrowTable as ArrowTableProto
from streamlit.proto.Components_pb2 import SpecialArg
from streamlit.proto.Element_pb2 import Element
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.runtime.state import (
    register_widget,
    validate_on_change_mode,
    widget_checks,
)
from streamlit.type_util import is_bytes_like, to_bytes

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.state.common import ValueFieldName, WidgetCallback

# The wire fields a component's frontend sends its value in: JSON, bytes, or
# an Arrow table, chosen per message by the type of the component's value.
_COMPONENT_VALUE_FIELDS: Final[frozenset[ValueFieldName]] = frozenset(
    {"json_value", "bytes_value", "arrow_value"}
)


def _check_component_value(
    ui_value: Any,
    *,
    previous: Any = None,  # noqa: ARG001
    value: Any = None,  # noqa: ARG001
) -> widget_checks.Violation | None:
    """Refuse a changed Arrow table that does not read as a dataframe.

    The component's deserializer keeps the proto, which is only read after
    callbacks run, so an unreadable table is caught here instead.
    """
    # Below 14.0.1, arrow_proto_to_dataframe raises an upgrade error instead of
    # reading the table. Skip validation here so that error surfaces after
    # callbacks rather than refusing a legitimate table as unreadable.
    if not isinstance(ui_value, ArrowTableProto) or (
        dataframe_util.is_pyarrow_version_less_than("14.0.1")
    ):
        return None

    from streamlit.components.v1 import component_arrow

    try:
        component_arrow.arrow_proto_to_dataframe(ui_value)
    except Exception:
        return widget_checks.Violation("unreadable")
    return None


class MarshallComponentException(StreamlitAPIException):
    """Class for exceptions generated during custom component marshalling."""


class CustomComponent(BaseCustomComponent):
    """A Custom Component declaration."""

    # Repeat the base overloads. Overriding ``create_instance`` would
    # otherwise replace them with ``*args: Any``, which accepts positional calls.
    @overload
    def create_instance(self, *args: Never, **kwargs: Never) -> Any: ...

    @overload
    def create_instance(
        self,
        *,
        default: Any = ...,
        key: str | None = ...,
        on_change: WidgetCallback | None = ...,
        tab_index: int | None = ...,
        **kwargs: Any,
    ) -> Any: ...

    @gather_metrics("create_instance")
    def create_instance(
        self,
        *args: Any,
        default: Any = None,
        key: str | None = None,
        on_change: WidgetCallback | None = None,
        tab_index: int | None = None,
        **kwargs: Any,
    ) -> Any:
        """Create a new instance of the component.

        Parameters
        ----------
        *args
            Must be empty; all args must be named. (This parameter exists to
            enforce correct use of the function.)
        default: any or None
            The default return value for the component. This is returned when
            the component's frontend hasn't yet specified a value with
            `setComponentValue`.
        key: str or None
            If not None, this is the user key we use to generate the
            component's "widget ID".
        on_change: WidgetCallback or None
            An optional callback invoked when the widget's value changes. No arguments are passed to it.
        tab_index : int, optional
            Specifies the tab order of the iframe containing the component.
            Possible values are:
            - ``None`` (default): Browser default behavior.
            - ``-1``: Removes the iframe from the natural tab order, but it can still be focused programmatically.
            - ``0`` or positive integer: Includes the iframe in the natural tab order.
        **kwargs
            Keyword args to pass to the component.

        Returns
        -------
        any or None
            The component's widget value.

        """
        if len(args) > 0:
            raise MarshallComponentException(f"Argument '{args[0]}' needs a label")

        on_change = validate_on_change_mode(
            on_change,
            supported_modes=(),
        )

        # -1 is valid per the HTML tabindex spec: focusable, but not tab-reachable.
        if tab_index is not None:
            if isinstance(tab_index, bool) or not isinstance(tab_index, int):
                raise StreamlitInvalidParameterTypeError(
                    "tab_index",
                    type(tab_index).__name__,
                    ["int"],
                )
            if tab_index < -1:
                raise StreamlitValueError(
                    "tab_index", ["None", "-1", "a non-negative integer"]
                )

        from streamlit.components.v1 import component_arrow

        check_cache_replay_rules()
        # In addition to the custom kwargs passed to the component, we also
        # send the special 'default' and 'key' params to the component
        # frontend.
        all_args = dict(kwargs, default=default, key=key)

        json_args = {}
        special_args = []
        for arg_name, arg_val in all_args.items():
            if is_bytes_like(arg_val):
                bytes_arg = SpecialArg()
                bytes_arg.key = arg_name
                bytes_arg.bytes = to_bytes(arg_val)
                special_args.append(bytes_arg)
            elif is_dataframe_like(arg_val):
                dataframe_arg = SpecialArg()
                dataframe_arg.key = arg_name
                component_arrow.marshall(dataframe_arg.arrow_dataframe.data, arg_val)
                special_args.append(dataframe_arg)
            else:
                json_args[arg_name] = arg_val

        try:
            serialized_json_args = json.dumps(json_args)
        except Exception as ex:
            raise MarshallComponentException(
                "Could not convert component args to JSON", ex
            )

        def marshall_component(dg: DeltaGenerator, element: Element) -> Any:
            element.component_instance.component_name = self.name
            element.component_instance.form_id = current_form_id(dg)
            if self.url is not None:
                element.component_instance.url = self.url
            if tab_index is not None:
                element.component_instance.tab_index = tab_index

            element.component_instance.json_args = serialized_json_args
            element.component_instance.special_args.extend(special_args)

            computed_id = compute_and_register_element_id(
                "component_instance",
                user_key=key,
                # Ensure that the component identity is kept stable when key is provided,
                # Only the name and url are whitelisted to result in a new identity
                # if they are changed.
                key_as_main_identity={"name", "url"},
                dg=dg,
                name=self.name,
                url=self.url,
                json_args=serialized_json_args,
                special_args=special_args,
            )
            element.component_instance.id = computed_id

            def deserialize_component(ui_value: Any) -> Any:
                # ui_value is an object from json, an ArrowTable proto, or a bytearray
                return ui_value

            component_state = register_widget(
                element.component_instance.id,
                deserializer=deserialize_component,
                serializer=lambda x: x,
                ctx=get_script_run_ctx(),
                on_change_handler=on_change,
                value_type="json_value",
                accepted_value_fields=_COMPONENT_VALUE_FIELDS,
                validator=_check_component_value,
            )
            widget_value = component_state.value

            if widget_value is None:
                widget_value = default
            elif isinstance(widget_value, ArrowTableProto):
                widget_value = component_arrow.arrow_proto_to_dataframe(widget_value)
            return widget_value

        # We currently only support writing to st._main, but this will change
        # when we settle on an improved API in a post-layout world.
        dg = get_dg_singleton_instance().main_dg

        element = Element()
        return_value = marshall_component(dg, element)

        # Component JavaScript is never executed server-side. JSON arguments
        # are visible here. Bytes arguments live in special_args and are
        # reported as their length, without their contents. Dataframe
        # arguments stay omitted until table payloads land. The arguments are
        # nested because their names are the component's own, not Streamlit's.
        # An empty argument set is omitted, the same way an unset parameter is.
        # Built only while recording: a browser session would throw the work away.
        agent_props = None
        if agent_spec.is_recording():
            component_args = {
                name: value
                for name, value in json_args.items()
                if name not in {"key", "default"}
            }
            component_default = json_args.get("default")
            for special in special_args:
                if special.WhichOneof("value") != "bytes":
                    continue
                if special.key == "default":
                    component_default = special.bytes
                elif special.key != "key":
                    component_args[special.key] = special.bytes
            agent_props = agent_spec.element(
                "components.v1.declare_component",
                key=element.component_instance.id or None,
                support="browser_required",
                component_name=self.name,
                args=agent_spec.Content(component_args) if component_args else None,
                default=agent_spec.Content(component_default)
                if component_default is not None
                else None,
            )
        dg._enqueue(
            "component_instance",
            element.component_instance,
            agent_props=agent_props,
        )
        return return_value

    def __eq__(self, other: object) -> bool:
        """Equality operator."""
        return (
            isinstance(other, CustomComponent)
            and self.name == other.name
            and self.path == other.path
            and self.url == other.url
            and self.module_name == other.module_name
        )

    __hash__ = BaseCustomComponent.__hash__

    def __ne__(self, other: object) -> bool:
        """Inequality operator."""

        # we have to use "not X == Y"" here because if we use "X != Y"
        # we call __ne__ again and end up in recursion
        return not self == other

    def __str__(self) -> str:
        return f"'{self.name}': {self.path if self.path is not None else self.url}"
