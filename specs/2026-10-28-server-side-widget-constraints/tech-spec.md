---
author: lukasmasuch
created: 2026-10-28
---

# Server-side enforcement of widget constraints: mechanism

## Summary

This covers how the [product spec](product-spec.md)'s contract is built. One function
checks each client-sent `WidgetState` when it enters the session, before any callback
runs. It checks against the metadata of the run that rendered the widget, and it returns
a structured violation instead of acting on it. `SessionState` drops violating values and
re-syncs the browser. The agent API calls the same function before it queues a run and
refuses the request. What a widget accepts stays inside its own implementation: a
`validate` method on its serde, next to `serialize` and `deserialize`, registered through a
new `WidgetMetadata.validator` callback. A bound widget that can fix a link's value it
refuses, such as text past `max_chars`, also has a `repair` method, registered as
`WidgetMetadata.url_repairer`.

## Problem

### How a client value flows today

1. `AppSession.request_rerun` builds `RerunData` from `ClientState.widget_states`.
   `_coalesce_widget_states` merges queued messages: newer values win, pending triggers
   are kept.
2. `SessionState.on_script_will_rerun` (`runtime/state/session_state.py:880`) does three
   things in order:
   1. Resets triggers and compacts state into `_old_state`.
   2. Stores the incoming protos as `Serialized` (`set_widgets_from_proto`, `:871`). Its
      only check is the total size limit, `server.maxWidgetStateSize`.
   3. Calls `_call_callbacks`.
3. `_call_callbacks` calls `_widget_changed` for every incoming widget. That
   deserializes the value through `WStates.__getitem__` (`:170`), using the **previous
   run's** deserializer, and **overwrites `metadata.value_type` with whichever wire field
   arrived**. Callbacks then run. The disabled check (#16209) skips callbacks whose
   previous-run metadata says `disabled`, but only *after* the deserializer has run.
   An entry with no metadata, such as one a reconnecting browser resends to a new
   session, reads as unchanged, and no callback runs.
4. The script body runs. `register_widget` (`:1591`) installs this run's metadata and
   resolves the value from the cached `Value`, so the new deserializer is not reapplied.
   An entry that had no metadata is still `Serialized`, so this run's deserializer reads
   it. It discards a value for a widget that is disabled *now*. Widget code then
   reconciles options and bounds (`elements/lib/options_selector_utils.py`, plus
   per-widget checks).
5. `on_script_finished` prunes stale widget *states* (`:1354`), including every entry
   whose widget never registered, but never prunes `widget_metadata`.

### Consequences

| # | Gap | Effect |
| --- | --- | --- |
| a | Constraints are checked after callbacks | Callbacks see unknown options, out-of-range pages, and over-limit selections. |
| b | The wire field is trusted | A wrong field raises in the deserializer, and because the value stays stored, every later run raises too. `_compact_state` and `__contains__` only catch `KeyError`. |
| c | Metadata is never pruned | A trigger or value for a widget an earlier run rendered still fires its callback. |
| d | Deserializer corrections don't set `value_changed` | The browser keeps showing a value the server replaced. |
| e | `disabled` is decided twice, against two metadata generations | When `disabled` flips during the run, the callback and the return value disagree. |

The agent API avoids (a), (b), and (c) for its own requests by validating against its last
snapshot (`runtime/agent/widget_writes.py`). That validation exists only for agent
requests, and its constraint facts come from agent descriptions.

## Proposal

### The boundary check

The check sits between storing the incoming states and running callbacks:

```python
# SessionState.on_script_will_rerun. Validate fresh browser states, after
# omitting URL-bound values for history navigation. Replayed triggers were
# validated when captured and are overlaid after callbacks.
self.set_widgets_from_proto(fresh_widget_states)
changed, self._rejected_client_values = self._check_incoming_widget_states()
self._call_callbacks(changed, ...)  # reuses the boundary's comparison
```

```python
def _check_incoming_widget_states(self) -> tuple[tuple[str, ...], frozenset[str]]:
    """Return accepted changes in first-occurrence order, and the rejected IDs."""
    changed: list[str] = []
    rejected: set[str] = set()
    # After compaction the states hold this message only. set_widgets_from_proto
    # kept the last entry of a repeated ID at the position of its first, so each
    # ID is checked once, on its last entry, and callbacks run in the order the
    # IDs first appear.
    for widget_id, wstate in list(self._new_widget_state.states.items()):
        state = wstate.value
        metadata = self._new_widget_state.widget_metadata.get(widget_id)
        if metadata is None:
            # Never registered in this session, as after a reconnect: a value
            # or trigger is checked when its widget registers.
            self._unregistered_client_ids.add(widget_id)
            continue
        is_rendered = widget_id in self._new_widget_state.rendered_ids
        result = widget_checks.check_client_value(
            state,
            metadata=metadata,
            previous=self._old_state.get(widget_id),
            is_rendered=is_rendered,
        )
        # A browser sends a shared format_func label as is; only the agent API
        # refuses it. browser_refuses says which kinds a browser session drops.
        if not widget_checks.browser_refuses(result.violation):
            # Cache the deserialized value so the run does not deserialize it again.
            self._new_widget_state.cache_value(
                widget_id, result.value, state.WhichOneof("value")
            )
            if result.changed:
                changed.append(widget_id)
            continue
        if result.partial is not None:
            # A data editor keeps its payload minus the violating entries (item 6).
            self._new_widget_state.cache_value(
                widget_id, result.partial, state.WhichOneof("value")
            )
            if result.changed:
                changed.append(widget_id)
        else:
            self._new_widget_state.drop(widget_id)  # previous value stays in _old_state
            rejected.add(widget_id)
            if is_rendered and metadata.value_type not in _TRIGGER_PROTO_FIELDS:
                self._pending_resync.add(widget_id)  # see Browser re-sync
        # Never logs the value. The dedup set holds only IDs with metadata.
        widget_checks.log_violation(
            widget_id, result.violation, warned=self._warned_widget_ids
        )
    return tuple(changed), frozenset(rejected)
```

`changed` is ordered because callbacks run in the order the IDs first appear in the
message, which the agent API relies on when it sorts its states into snapshot order.
Compaction clears every stored entry before the message arrives, including entries with
no metadata that an interrupted run left behind (`MutableMapping.clear` used to stop at
the first of them), so the states hold exactly this message.

`check_client_value` is a function in a new `runtime/state/widget_checks.py`. It reports
a violation and never acts on it. Its only side effect comes from the chat input
deserializer, which consumes upload records (see below). It applies these checks in order
and returns the first violation, together with the deserialized value once step 2 has
read it:

1. **The wire field is one the widget accepts** (`wrong_type`). Item 1 derives each
   widget's accepted fields from what the frontend actually sends, audited per widget,
   not from the registered `value_type`. `register_widget`'s docstring
   (`runtime/state/widgets.py`) calls that a "best-effort guess" that is "updated to be
   the correct type" once a proto arrives, which is why `WStates.__getitem__` overwrites
   it today. Most widgets turn out to accept the `value_type` they registered.
   - `number_input`, which registers `double_value`, also accepts `int_value`, within
     ±2^53, where a double holds every integer exactly. Its frontend sends an `INT`
     input's value as `int_value`, and a keyed input keeps its ID when its type
     changes, so it accepts both fields whatever its type. No other widget accepts
     the paired numeric field: the slider always sends `double_array_value`, and
     `pagination` always sends `int_value`. A paired field for those would be kept as
     the field it arrived in, which their serializers cannot write, so the next
     `get_widget_states()` would raise.
   - Components v1, which register `json_value`, also accept `bytes_value` and
     `arrow_value`.
   - `WStates.__getitem__` stops overwriting `metadata.value_type`. The field that
     actually arrived is kept on the cached `Value`, and `get_serialized` reads it from
     there, so a Components v1 value that arrived as `bytes_value` is not passed to
     `json.dumps`.
2. **The deserializer can read it** (`unreadable`). Unpacking (`json.loads` for
   `json_value`) and the shown run's deserializer run in one `try`, as
   `_widget_changed` deserializes today. Any exception counts, including the
   `StreamlitAPIException` that upload deserializers raise for a disallowed file name
   (`enforce_filename_restriction`), so item 1 turns that raise into a drop. The browser
   filters the same extensions, so only a forged upload loses today's error. The result
   is cached as the `Value`, so it is computed once. With check 1, this keeps a
   wrong-type or malformed value for a disabled widget from crashing the session, the
   first hole #16209 left.
3. **Unchanged values pass.** The deserialized value is compared with `_old_state`.
   This is the comparison `_widget_changed` makes today, moved here, so no wire form is
   stored, and `_call_callbacks` takes the changed IDs instead of comparing again. Both
   of its paths iterate those IDs. Its Components v2 path keeps its own per-key diff and
   sees only the changed entries the boundary kept: a dropped value diffed against the
   old map would read as every key changing. So its `disabled` check goes away too. A
   deserializer never replaces a value its validator refuses, apart from the button
   groups' stale-label recovery (see [below](#where-constraints-live-in-each-widgets-serde)),
   so a violation cannot read as unchanged. Only a conversion can map a forged value onto
   the stored one, such as `2.9` onto `2` for an `INT` input, and that changes nothing. Most
   entries end here: the browser resends its whole widget map on every rerun. An active
   trigger always differs, because `_reset_triggers` cleared the stored one first, and an
   inactive one, such as `trigger_value: false`, is unchanged.
   - The agent API compares wire values instead, so even such a value reaches the
     validator, except for a state with no value field, which reads as the default
     without a conversion. See [Agent API integration](#agent-api-integration).
4. **The widget is rendered** (`not_rendered`). See the
   [rendered-widget gate](#rendered-widget-gate).
5. **It is not disabled** (`disabled`).
6. **The widget's own validator** (`metadata.validator`, the serde's `validate`, see
   below), on the unpacked wire value. This covers the widget's options, bounds, shapes,
   lengths, and whether an empty value is allowed.

`check_client_value` never raises. A validator that raises is logged at warning level
and refuses the value as `unreadable`, so a validator bug cannot stick a session.

Step 2 runs the deserializer before the rendered and `disabled` checks, which is
today's order: `_widget_changed` deserializes every incoming entry before
`_call_callbacks` reads `disabled`. The one deserializer with a side effect is chat
input's, which removes the upload and audio records it reads from
`MemoryUploadedFileManager`, so a refused chat value consumes its records, as a disabled
one does today. Nothing can read them afterwards: a chat value is a trigger the browser
never resends, so keeping them would only hold the files until the session ends.

**Widgets this session never registered.** An entry with no metadata skips the boundary
check. This is what a browser sends when it reconnects to a new session, after a server
restart, a move to another replica, or an expired `server.disconnectedSessionTTL`. The
browser does not rerun when it reconnects, so the user's first interaction carries its
whole widget map, and the trigger of that interaction if it is a click, a form submit, a
`st.menu_button` pick, or a chat message, to a session that has registered nothing. When
the widget registers, its value or trigger runs through checks 1, 2, 3, 5, and 6 against
this run's metadata, and check 4 passes, because registering renders the widget. Check 3
compares it with the default, so an untouched, empty `required` widget passes, and an
active trigger always differs from its unfired default. A violation is handled as at the
boundary: `ambiguous_option` is accepted, and any other violation drops the value as never
sent, which in a new session means the default. A refused value re-syncs the browser; a
refused trigger needs no re-sync. The drop also clears `incoming_serialized_value(s)`, as
the `disabled` discard does today, so option reconciliation cannot fall back to the
refused label. So state restoration keeps working, and skipping the boundary is safe:

- No callback can fire for the entry, because `_call_callbacks` needs metadata.
- An entry whose widget never registers is discarded at the end of the run, because
  `_is_stale_widget` treats missing metadata as stale. A forged trigger for a widget the
  run does not render therefore does nothing, and one for a disabled widget is refused
  when the widget registers.

An accepted trigger counts in the run: the button returns `True`, the form submits with
the values the message carries, `st.menu_button` returns its label, and `st.chat_input`
returns the message. Its callback does not run, which is what happens without this spec
too. Callbacks run before the script body, and a widget gets metadata only when the body
registers it. Running the callback at registration instead would run it in the middle of
the script, after the elements above the widget were sent, and a callback that sets one
of their keys, such as clearing a text input, would raise
`StreamlitWidgetAlreadyInstantiatedError`. So the trigger keeps its return value only.
Firing the callback would need a run that registers the widgets first and a rerun with
the trigger after it, or a frontend that reruns when it reconnects; both are follow-ups.

Replayed trigger states (`replay_trigger_states`) are server-held and were checked when
they first arrived, so they skip the check. That holds only if replay capture skips the
rejected entries: it reads the raw message (`_current_interaction_widget_states`), so it
takes the last entry per ID, as the boundary does, and filters out the IDs in
`_rejected_client_values`. Otherwise a rejected trigger sent beside a legal callback that
requests a targeted rerun would come back unchecked in the next run. It filters out
triggers for widgets this session never registered too: they wait for the check at
registration, which a replay skips. The targeted rerun preempts the body they would
register in, so such a trigger is lost, which only a session that has already registered
some widgets, and so not a fresh reconnect, can see.

### Violations

```python
class Violation(NamedTuple):
    kind: ViolationKind
    # Facts that explain the refusal, such as the options or bounds. Never the
    # sent value, which may be a password. The default is read-only because
    # every Violation shares it.
    detail: Mapping[str, Any] = MappingProxyType({})


class CheckResult(NamedTuple):
    violation: Violation | None
    # The deserialized value, once readable. Cached as the widget's Value.
    value: Any = None
    # A data editor payload without its violating entries (item 6).
    partial: Any = None
    # Whether the value kept, `value` or `partial`, differs from the stored one.
    # False for every refused value except a shared label (`ambiguous_option`),
    # which a browser session keeps.
    changed: bool = False
```

| `kind` | Reported by | Browser session | Agent API code |
| --- | --- | --- | --- |
| `not_rendered` | gate | drop, debug log | `not_on_page` (the snapshot check usually answers first) |
| `disabled` | gate | drop | `disabled_widget` |
| `wrong_type`, `unreadable` | integrity | drop, warning | `invalid_value` |
| `not_an_option`, `too_many_items`, `duplicate_items` | options | drop | `invalid_value`, with the options listed |
| `ambiguous_option` | options | **accepted**: duplicate `format_func` labels are legal, the browser sends the shared label, and the widget resolves it as today: `st.multiselect` to the first option with that label, the other option widgets to the last (`create_mappings`) | `invalid_value`, as today |
| `out_of_range`, `unavailable`, `bad_shape`, `malformed`, `too_long` | bounds, available dates, shapes, length | drop | `invalid_value`, with the bound or the parameter |
| `empty_required` | `required` | drop | `invalid_value` |
| `form_not_submitted`, `form_invalid` | forms (item 7) | drop the form's changes | `missing_form_submit`, `invalid_value` |

A rejection is logged at debug level when a correct browser can cause it in a sync race:
`not_rendered`, `disabled` (a `run_every` rerun disables the widget before the click
lands), `not_an_option`, `too_many_items`, `out_of_range`, `unavailable` (a keyed
`st.date_input`'s identity is only its `format`, so a rerun can change `enabled_dates`
under the user), and `empty_required` (`required` is outside keyed identity). A forged value of these kinds cannot be told
apart from a race, so it is logged at debug level too. Any other rejection is logged at
warning level, once per widget per session: `wrong_type`, `unreadable`,
`duplicate_items`, `bad_shape`, `malformed`, and `too_long`, which a correct browser
never sends. `max_chars` is part of a keyed text or chat input's identity, so no rerun
lowers it under the user, and the widget cuts text app code wrote before the browser
shows it. A browser that reconnects to a new session can still send back a repeated
option that app code wrote, which logs `duplicate_items` when its widget registers.
Under the
hidden `global.e2eTest` option every rejection is logged at warning level and never
deduplicated, for the e2e parity gate. That dedup set only holds IDs with metadata: an
unknown ID is checked only when its widget registers, and an entry whose widget never
registers is discarded without a log line. So the set is bounded by the widgets this
session registered, not by what a client sends.

### Where constraints live: in each widget's serde

What a widget accepts is defined by the widget, in its own module, beside how it reads
and writes its value. Each serde gets a `validate` method next to `serialize` and
`deserialize`. It is registered through a new `WidgetMetadata` callback, the same way the
other two are:

```python
# runtime/state/common.py
class WidgetValidator(Protocol):
    def __call__(
        self,
        ui_value: Any,
        *,
        previous: Any = None,
        value: Any = None,
        exact: bool = False,
    ) -> Violation | None:
        """Return a violation for one changed client value, or None.

        `ui_value` is the unpacked wire value, `value` is that value after
        `deserialize`, and `previous` is the stored value. Only the multiselect
        and the data editor read them. `exact`, which the agent API sets, holds
        the value to the author's constraints as written, without the allowance
        a browser needs for its rounding; only a float slider has one.
        """


# Returns the repaired wire value of a refused URL value, or None.
WidgetUrlRepairer: TypeAlias = Callable[[Any, Violation], Any]


class WidgetMetadata(Generic[T]):
    deserializer: WidgetDeserializer[T]
    serializer: WidgetSerializer[T]
    # What a client may send. The boundary calls it with the unpacked wire value
    # of a changed entry, before callbacks run, and URL seeding calls it too.
    # None accepts anything the deserializer reads.
    validator: WidgetValidator | None = None
    # How a bound widget repairs a URL value its validator refuses. None
    # repairs nothing, so URL seeding clears the parameter.
    url_repairer: WidgetUrlRepairer | None = None
```

```python
# number_input.py
@dataclass
class NumberInputSerde:
    value: Number | None
    data_type: int
    min_value: Number
    max_value: Number
    required: bool = False

    def validate(
        self, ui_value: Number | None, *, previous: Any = None, value: Any = None
    ) -> Violation | None:
        if ui_value is None:
            # An unset value reads as the default, as the browser commits the
            # default when the user empties a field that has one. It is empty
            # only without a default, and then a required widget refuses it.
            return widget_checks.filled(self.value, required=self.required)
        # Refuse non-finite values for every type: NaN fails every comparison, and
        # check 1 lets an INT input receive a double such as 2.5.
        if not math.isfinite(ui_value):
            return Violation("malformed")
        if self.data_type == NumberInputProto.INT and not float(ui_value).is_integer():
            return Violation("malformed")
        # An unset bound is the JavaScript safe-number limit, which the
        # violation does not name as a bound (item 4).
        return widget_checks.within(ui_value, self.min_value, self.max_value)

    def deserialize(self, ui_value: Number | None) -> Number | None:
        # Converts a value, but never swaps an invalid one for the default:
        # check 3 compares the result with the stored value, and validate
        # refuses what a client may not send.
        val = ui_value if ui_value is not None else self.value
        is_int = self.data_type == NumberInputProto.INT
        if is_int and val is not None and math.isfinite(val):
            val = int(val)  # a URL value of 2.9 still becomes 2, as today
        return val


register_widget(
    ...,
    deserializer=serde.deserialize,
    serializer=serde.serialize,
    validator=serde.validate,
)
```

**`deserialize` converts and never replaces.** It keeps its conversions, such as `int()`
or `st.select_slider` sorting a reversed range, but it no longer falls back to the default
for a value `validate` refuses. The text serdes drop their `max_chars` slice entirely: their
`repair` cuts a link's text, and the widget cuts its default and text app code wrote when it
registers (see [Other value sources](#other-value-sources-url-binding-and-session-state)).
Check 3 compares its result with the stored
value, so a replaced value would read as unchanged whenever the widget holds its default,
with no log and no re-sync, and a correct browser can send such a value in a sync race.
A conversion can still map a forged value onto the stored one, but a correct browser
never sends that form, so nothing needs a re-sync. A value a deserializer cannot
represent, such as an unknown `select_slider` label, passes through as the label, as
`selectbox` already does, and an `st.slider` or `st.select_slider` value with the wrong
number of items passes through as a tuple of its items. `st.feedback` keeps an index outside its options, and
`st.menu_button` still reads an unknown label as no click: a trigger resets anyway, and
the agent API's wire comparison still reaches its validator.

One deliberate exception stays. A keyed `st.pills` or `st.segmented_control` maps a
label it cannot resolve to the selection it holds in session state. After a relabel, such
as a language switch, a correct browser can echo the old labels until it applies the new
ones, and the recovery reads that echo as unchanged, so it fires no `on_change` and is
not refused. A forged unknown label therefore also reads as unchanged for these two
widgets: no callback runs and the value is kept, but the browser is not re-synced.

These two widgets' labels are the ones the browser sends. The frontend shows a leading
icon apart from the rest of the label and rebuilds the label as
`` `${icon} ${rest}`.trim() ``, so a `format_func` label with an icon and edge
whitespace, such as `"🔥 Fire "`, arrives as `"🔥 Fire"`. The serde maps, counts, and
serializes that form, which URL binding, `AppTest`, and the agent API use too, so the
click selects its option, and a value from session state reaches the browser in a form
it matches. Before, such a click was a no-op.

URL seeding relies on today's fallback and truncation, so it
takes both over. It calls `validate` itself, on the deserialized value serialized again,
after the array repairs it already makes (`_sanitize_url_array` filters, deduplicates,
and truncates a multiselect's or button group's array until the URL-binding refactor
below). A refused value goes to the widget's own `repair` method, which returns the
repaired wire value or `None`, and a repaired value is validated again. Three serdes have
one, each repairing what its widget can:

- `TextInputSerde` and `TextAreaSerde` cut text to `max_chars`, as today's deserializers
  did. The cut counts UTF-16 code units, as the check does, and never splits a character,
  so the repaired text always passes the check, including when a reconnect to a new
  session checks it at registration. For text with astral characters, such as emoji, that
  keeps fewer characters than today's code-point slicing, which the product spec lists as
  a behavior change.
- `SelectSliderSerde` replaces an unknown label with the default's label at that
  position, as today's deserializer did, because a widget that is never empty keeps its
  default's shape.
- `SliderSerde` sorts a range whose ends are reversed, as the browser sends it. Its
  deserializer never sorted, so such a link used to seed the reversed range unchecked.

Every other violation clears the parameter, including a reversed `st.date_input` range,
which [#17960](https://github.com/streamlit/streamlit/pull/17960) made clear the
parameter, and a wrong number of items. `ambiguous_option` is accepted, as at the
boundary. So `?q=abcd` for `max_chars=3` still seeds `"abc"`, `?n=2.9` still seeds `2`,
and an out-of-range value is still cleared. As today, a repaired value that equals the
default clears the parameter instead of seeding it. Each widget makes this change in the
item that gives it a validator (items 2 and 4).

**Why the serde is the right home:**

- **It already holds the facts.** Options, bounds, `max_chars`, and `format_func` are
  already on the serde, captured from the run that rendered the widget, which is exactly
  the contract the client was shown. Metadata keeps that run's serde until the widget
  registers again, so validating against it needs no extra bookkeeping.
- **Each rule lives in one place per widget.** Today the same bounds or options rule is
  written twice: in the deserializer, for URL values, and again in the widget function
  after registration. `validate` replaces the deserializer's copy.
- **A widget is reviewed in one file:** what it renders, what it accepts, and how it reads
  values. A coverage test, `lib/tests/streamlit/runtime/state/validator_coverage_test.py`,
  reads every `register_widget` call in `lib/streamlit` and fails for one without a
  validator, unless its `_WITHOUT_VALIDATOR` list names the calling function with the
  reason. Any value of the right wire type is legal for `checkbox`, `toggle`, buttons,
  and the open state of `st.expander`, `st.popover`, and `st.dialog`, and custom
  components declare no constraints. The data editor (item 6), dataframe and chart
  selections (items 8 and 12), and uploads (item 11) are listed until their items land.
  Unlike the agent description test, it reads the calls instead of running the element
  mocks, so a call no mock reaches, such as a `ButtonColumn` click, is covered too.

**What does not belong in the serde.** Rules about the protocol or about containers stay
in `widget_checks.check_client_value`, which calls `metadata.validator` as step 6:

- the wire field
- readability (by running the deserializer)
- unchanged values pass
- the rendered gate
- `disabled`
- form membership (item 7), a property of the form rather than of a value

None of these differs per widget, and putting them in each serde would copy them 20
times.

**Shared helpers** keep serdes from repeating the same comparisons. They are small pure
functions in `widget_checks` that return a `Violation` with its details:

- `one_of(counts, value, accept_new)`,
  `items_of(counts, values, max_items, unique, accept_new, held)`
- `within(value, min, max)`, `finite`, `whole_number`, `item_count(values, allowed)`,
  `ordered(values)`
- `is_empty(value)`, and `filled(value, required)`, which refuses an empty value for a
  required widget

A rule that only one widget family needs stays with that widget, following the
element self-containment rule in `lib/streamlit/AGENTS.md`:

- `time_widgets.py` reads the date and time layouts the browser sends, each a full
  match, and checks `enabled_dates` and `disabled_dates`.
- `color_picker.py` checks for `#rgb` or `#rrggbb`.
- `elements/lib/browser_text.py` holds the text rules the browser applies, which the text
  inputs, `st.chat_input`, and the button groups share: `text_length(text, max_chars)`
  and `truncate_utf16(text, max_chars)` count UTF-16 code units, and `browser_trim`
  removes what JavaScript's `trim()` removes. The text inputs trim before `filled`, so a
  required one refuses text of only whitespace, and the button groups rebuild the label
  the browser sends.

Bound and shape details name the constraint, never the value: `out_of_range` carries
`min_value` and `max_value`, `unavailable` the parameter, `enabled_dates` or
`disabled_dates`, that excludes the date, `bad_shape` the allowed `item_counts` or
`order`, `malformed` what the widget `expected`, and `too_long` its `max_chars`.

An options serde builds its label counts (a `Counter`) lazily with a `cached_property`, so
a browser session whose widgets never change pays nothing. Counts rather than a set,
because `ambiguous_option` needs to know when a label is shared, which the agent API
refuses. `one_of` and `items_of` report
`ambiguous_option` only when the value has no other violation, so a browser session can
accept it. A shared label repeated at most as often as options share it is
`ambiguous_option` too, not `duplicate_items`: the multiselect's "Select all" adds every
option's label. A violation's detail never holds a sent label: `not_an_option` lists the
`options` and the `positions` of the items that failed, and `duplicate_items` the position
of the first extra repeat. With `accept_new`, which `accept_new_options` sets, any
non-empty label is legal, a shared label included, because the browser lets the user type
one. `max_items` and `unique` still apply, and a new label can be listed once.

A multiselect may also list a label as often as the value it holds or its default lists
it, which `items_of` takes as `held` (`widget_checks.repeats` counts them). An author's
`default` or a session-state value can repeat an option, such as `default=["a", "a"]`,
and the browser keeps every item it holds when the user adds options, so "Select all"
then sends `["a", "a", "b", "c"]`. A form that clears on submit sends the default back
whatever the widget holds, so a submit of `["b"]` followed by a cleared submit sends
`["a", "a"]`. Multi-select `st.pills` and `st.segmented_control` take the default's
repeats only, because a toggle in the browser builds a set. The browser never adds a
repeat, so a label listed more often than the options, the held value, and the default
list it is still `duplicate_items`.

**The previous value.** Check 3 already passes unchanged values, so a validator sees only
changes and rarely needs the previous value. The multiselect reads it for the repeats
above. The data editor needs it most: its payload is cumulative, so
`DataEditorSerde.validate` uses the `previous` keyword to check only new or changed
entries. `previous` is the deserialized `_old_state` value, so `check_client_value` also
passes check 2's deserialized payload as `value`. Both then have integer row keys, and
the JSON is parsed once. Every other serde ignores both keywords.

URL seeding reuses `validate` as well. See
[Other value sources](#other-value-sources-url-binding-and-session-state).

### Rendered-widget gate

`WStates` gains `rendered_ids`: the widgets registered by the latest run that covered
them. A full run covers every widget, and a fragment run covers its fragment's widgets
and those of the nested fragments it removed.

"Registered" is deliberately broader than "displayed". A widget the app removes later in
the same run still counts, for example after `placeholder.empty()` or another element
written to the same placeholder: the app emitted it, and its ID stays in
`widget_ids_this_run`. Tracking replaced delta paths would add cost to every run's hot
path, so the guarantee names registration instead.

The prune reads registration from `widget_ids_this_run`, which every widget enters when
its ID is computed. A Components v2 component also registers a trigger aggregator under
an ID derived from its own, so the component records that ID in the set as well, and
the aggregator is rendered exactly when its component is. Like a button, the aggregator
therefore keeps its unfired state across stale cleanup and reserves its derived key,
`"<component key>__events"`, once it renders. Assigning that key then raises
`StreamlitValueAssignmentNotAllowedError`, which says the key holds the component's
events, rather than the instantiated-widget error, whose advice to assign the key
before creating the widget does not apply: app code never creates that widget.

The set changes at three points:

- **When a run registers a widget,** the widget is added. A run in progress, including
  one later interrupted, already sent that element to the browser.
- **Where `_remove_stale_widgets` runs,** the set is pruned: it removes the widgets the
  run covered but did not register, and it never adds one. This happens in
  `on_script_finished` with `remove_stale_widgets=True`, and uses the same rule that
  scopes states to `fragment_ids_this_run`. After a fragment run, only that fragment's
  widgets are pruned, plus those of the nested fragments the run removed.
  - A parent fragment that runs without calling a nested one removes it from fragment
    storage (`clear_stale_descendants`), and the browser removes the nested
    fragment's elements inside the parent. `fragment_ids_this_run` names only the
    fragments the client asked for, so the state rule keeps those widgets. The prune
    therefore also drops a widget the run did not register whose fragment is gone from
    storage. Their states stay, as before. An element the nested fragment wrote to a
    container outside the parent stays in the browser until a full run, but
    `AppSession.request_rerun` already drops a rerun request from a fragment that is
    gone, so that widget no longer works either.
  - A nested fragment that runs again but stops rendering one of its widgets keeps
    that widget in the set until a run covers the nested fragment itself or the whole
    app. The browser removes such a widget inside the parent's elements, but keeps one
    the nested fragment wrote to a container outside the parent, because its stale-node
    pass only collects the wrappers of the fragments in `fragment_ids_this_run`, and
    that widget still works. Telling the two apart needs delta paths, which the set does
    not track.
- **When a run ends in `st.stop()` or an uncaught exception,** the set is pruned the
  same way (`SessionState.prune_rendered_widgets`). That path sets `premature_stop`, so
  `_on_script_finished` skips `on_script_finished` and no state is pruned, which keeps
  widget values as today. The browser still removes every element the run did not send.
  Without this prune, a widget hidden behind `if not logged_in: st.stop()` would stay in
  the set, and a forged trigger would still fire its callback.
  - The prune needs `has_script_started`: a callback that raises or calls `st.stop()`
    ends the run before anything registers, so the set is left alone.
  - A stop that the session requests from outside the script raises the same
    `StopException`, but it interrupts the run. With `runner.fastReruns`, the session
    replaces a running script runner with a new one and ignores the old runner's
    events, so the browser never sees the stopped run end and keeps its widgets.
    Pruning there would also race with the new runner's check of the message that
    caused the rerun. `ScriptRunner.request_stop` therefore marks the runner, and a
    marked runner prunes nothing. The user's stop button takes the same path, which
    only leaves the set larger than the page.
  - `ScriptRunner._on_script_finished` and AppTest's copy of it apply the same rule.

Pruning rather than replacing matters on a page transition. There, `script_runner.py`
calls `on_script_finished` with IDs taken from the client's `rerun_data.widget_states`,
before `on_script_will_rerun` runs the check. Replacing the set with those IDs would let
a forged ID into `rendered_ids` just before the check. Only registration adds an ID.

- The page-change message itself is therefore checked against the previous page's
  widgets: no run has covered them since the browser showed them. A trigger for one of
  them passes, as it would have one message earlier, so a client gains nothing. The new
  page's first completed run prunes them.
- When a run's widget list is incomplete (`remove_stale_widgets=False`: the body never
  ran, or `st.rerun()` interrupted it), the set is not pruned, exactly as states are not
  pruned.

Metadata itself stays, because `persist_state` and page-scoped values need it.

Check 4 refuses a change for a widget outside `rendered_ids` as `not_rendered`. It runs
after check 3, so a value the browser resends unchanged, as it does for every widget it
holds, passes. The boundary passes `is_rendered=widget_id in rendered_ids`, and the
check of a widget this session never registered passes `True`, because it runs while
the widget registers. The agent API asks `SessionState.is_widget_rendered`. A refusal is
logged at debug level, a correct browser causes one only in the races below, and a
refused widget waits for a re-sync only if it is rendered: the browser removed the
others.

A dialog closed by a full rerun stops rendering its widgets, so they leave the set at
the next cleanup. A dialog the browser dismissed with `on_dismiss="ignore"` is unknown to
the server and stays out of scope.

The gate creates one new race. Here is how each race plays out:

| Race | Today | After |
| --- | --- | --- |
| A server-initiated rerun (`run_every`, `st.rerun` from another fragment, a file change) hides widget W. The user clicks W before the browser applies that run. | W's callback fires on a page that no longer has W. | Dropped. The browser was about to remove W. |
| A run is interrupted after registering W with new options. The browser still shows W's old options, and the user picks an old option. | The value is reset to the default after registration. | Checked against the newer options and dropped. The previous value stays instead of the default. |
| W's options or bounds change in the run the click causes. | Reconciled after registration. | Unchanged: the click is checked against what the user saw, then reconciled. |

### `disabled` consolidation

The `disabled` decision moves to the boundary, against the metadata the client saw. The
registration-time discard of client values goes away, apart from the check of
[widgets this session never registered](#the-boundary-check). This closes the holes
#16209 left:

- A wrong-type or unreadable value for a disabled widget is refused by checks 1 and 2,
  inside their `try`, so it can no longer crash the session.
- A widget that becomes disabled during the run its click caused keeps the click's value.
  Its callback has already fired, so the return value now agrees with it.
- A disabled bound widget ignores its URL parameter (below).

A widget that was disabled when shown and is enabled during the run is still refused.

A `st.dialog` with `dismissible=False` and an `on_dismiss` callback registers its
dismiss trigger with `disabled=True`. The browser gives the user no way to close such a
dialog, so a forged dismiss is refused and `on_dismiss` never runs. The agent API
already reports that trigger without an action.

**A disabled widget accepts no client input from any channel.** The URL parameter of a
disabled bound widget is ignored on initial load and on back/forward navigation, and the
widget keeps its default or previous value. The server rewrites the parameter to the
widget's actual value, or removes it, the way it already corrects an invalid URL value,
so the address bar never claims a value the widget does not hold. Today #16209 exempts
URL seeding: the priority check in `_handle_query_param_binding` lets a disabled widget
seed, and `url_binding_resolved` then skips the disabled discard in `register_widget`.
That leaves two holes:

- With `disabled=not st.user.is_admin` and `bind="query-params"`, a user who cannot
  change the filter in the UI can set it by editing the URL.
- The agent API refuses a disabled widget in `widget_state` with `disabled_widget`, but
  `query_params` on a navigation request still sets it. Blocking makes both paths agree.

Removing the two exemptions would not close these holes. On a clean initial load,
seeding never reaches the priority check, and `_seed_widget_from_url` writes the value
into `_new_session_state`, which wins resolution even after the widget-state entry is
discarded. So `_handle_query_param_binding` returns early for a disabled widget, before
anything is seeded. The correction then needs its own forward message, through
`remove_param` or `set_corrected_value` as `_clear_url_param` does. The regular sync in
`register_widget` would not send one: it drops a parameter at the default only on the
server (`discard_param_no_forward_msg`), and it leaves a parameter that is already present.
The correction is sent only where the URL would have seeded an enabled widget: the
parameter is present and binding's priority rules give the URL the value, which is the
case on initial load, on history navigation, and when a page change brings the widget
back. Elsewhere the browser has already dropped the parameter, and correcting it on every
rerun would rebroadcast `page_info_changed`. Seeding and the correction share one helper
for those priority rules, so they cannot drift apart.

An app that wants a link to preset a filter shown as locked reads `st.query_params` in
app code and passes the value to the widget. App code is trusted, and the author owns
that check. This rule is part of item 1, which moves the `disabled` decision, and not of
the URL-binding refactor, which keeps behavior unchanged.

### Browser re-sync

Each rejected ID in `_rejected_client_values` that is in `rendered_ids` stays pending in
`_pending_resync` until its widget next registers. There, `register_widget` sets
`value_changed` when no programmatic value takes over, and removes the ID. That is the
same condition as `disabled_value_discarded` today, so the widget's proto carries
`set_value` and the browser shows the server's value. A violation found at registration,
for a widget this session never registered, sets it the same way. Once a widget has a
validator, its deserializer no longer corrects a client value (see
[above](#where-constraints-live-in-each-widgets-serde)), so every correction is a refusal
with this re-sync, which closes gap (d).

A fragment run does not register widgets outside the fragment, yet it still receives the
browser's whole widget map. So a value refused for such a widget is corrected at the next
run that covers it, usually the next full run. Until then the browser resends it and the
check refuses it again. Only a benign race needs this, because a correct browser's value
is refused only when a rerun changed the widget first. The pending set is pruned together
with `rendered_ids`, so it is bounded by the rendered widgets.

Trigger widgets need no re-sync: a trigger resets anyway. Some widgets have no
`set_value` channel: `st.data_editor`, `st.tabs` (`TabContainer` has no `set_value`,
and `Tabs.tsx` re-syncs only when `default_tab_index` changes), the open state of
`st.expander` and `st.popover`, `st.file_uploader`, `st.camera_input`, `st.audio_input`,
and dataframe and chart selections (items 8 and 12). `Dataframe.selection_state` does
not qualify: `DataFrame.tsx` skips a value it already applied, so a second correction to
the same value would not show. The browser keeps showing a refused change for them
until they remount or the user changes them again. For `st.data_editor`, item 6
therefore drops only the refused entries. A frontend re-sync for the others, such as a
forced flag on `TabContainer`, is a follow-up.

### Other value sources: URL binding and session state

A widget's value can come from three places. The serde's `validate` is the one definition
of what the widget accepts, and each source applies its own policy to a violation:

| Source | Trusted? | Policy on a violation | In this spec |
| --- | --- | --- | --- |
| Client `WidgetStates` | No | Drop it as never sent; the agent API refuses the request | Yes |
| A bound widget's URL parameter | No: the client sends the query string in `ClientState` | Ignore it for a disabled widget. Otherwise repair it, then validate it, then clear or correct the parameter | The `disabled` rule in item 1, and a refactor onto `validate`, below |
| Programmatic `st.session_state` writes | Yes: it is app code | Mixed today, apart from text past `max_chars`, which is cut | The `max_chars` cut, below; the rest is a follow-up |

**URL binding: a behavior-preserving refactor after item 4.** `_seed_widget_from_url`
already validates the query string. Items 2 and 4 have it call `validate` where a
deserializer used to fall back to the default or truncate (see
[above](#where-constraints-live-in-each-widgets-serde)). Its other checks are comparisons
on metadata fields that exist only for this purpose. Once every serde has a validator:

- **Membership and bounds come from `validate`.** The URL path still repairs array
  parameters, but the violation details drive the repair:
  - drop items reported as `not_an_option`
  - deduplicate after `duplicate_items`
  - truncate to the `max_items` that `too_many_items` reports
- **Three metadata fields go away.** `max_array_length`, `allow_url_duplicates`, and
  `formatted_options` leave `WidgetMetadata`, because the serde already holds all three
  facts: `max_selections`, whether a range may repeat a value, and the labels.
  `formatted_options` is read only by the URL membership check in `_seed_widget_from_url`,
  which moves to `validate`. `pills`, `segmented_control`, and `select_slider` already
  send labels over `string_array_value`, and `_auto_correct_url_if_needed` writes a
  corrected value back with `metadata.serializer`, so no other role is left. `st.tabs`
  also passes `formatted_options`, so `_TabsSerde` gains the tab labels and a `validate`
  in item 2.
- **`clearable` stays.** It is not a validation fact. It says what an empty parameter
  means: an empty value, or no value at all.

This is a pure refactor. The query-param unit tests and `st_query_params_test.py` /
`st_query_params_history_test.py` cover it. It should be its own PR, so a regression is
easy to bisect.

**The URL is a second client channel, and it deliberately has fewer rules.** A bound
widget's parameter gets the same *value* rules, through the same serde, and `disabled`
(see [`disabled` consolidation](#disabled-consolidation)). It does not get the form rule,
and that is by design: an author who binds a widget is accepting that a shared link can
set it, so on load a URL can set a form field without a submit.

Binding's priority rules limit when the URL applies at all: on initial load and on
browser back/forward navigation. Otherwise session state and user interaction win. If
the boundary check drops a client value for a bound widget, seeding can run in the same
rerun only under those rules. Its value then passes the same `validate`, and a disabled
widget ignores it, so the URL cannot be used to get around the drop. The security docs
should spell this out.

**Text past `max_chars`: cut at registration, whatever its source.** Today the
deserializer cuts text past `max_chars`, but only text it reads: the author's `value`
and a link's text, so the app gets those cut at once. Text app code wrote is not
deserialized on the run that wrote it, so the widget returns it uncut. The browser shows
the full text, and its echo reaches the deserializer on a later rerun, which cuts it,
reads as a change, and fires `on_change`. Once deserializers stop cutting (item 4), the
widgets cut it themselves, with `truncate_utf16`, the helper the text serdes' `repair`
uses:

- `st.text_input` and `st.text_area` cut the author's `value` before it fills the
  proto's `default` and the serde, after the element ID has hashed it as written, so no
  ID changes. The browser shows the cut default, a form with `clear_on_submit` sends it
  back within the limit, and `validate` needs no exemption for the author's value.
- After `register_widget`, a value past `max_chars` can only be text app code wrote: a
  client's is refused and a link's is cut. The widget writes the cut text back with
  `reset_state_value` and sets `value_changed`, so the proto carries `set_value` and app
  code after the widget reads the cut text. A bound widget's parameter is corrected too,
  because registration has already written the uncut text there. The browser's echo
  then reads as unchanged, and a reconnect to a new session sends back text that passes.
- `st.chat_input` does not echo. The browser writes the text into the field without its
  `max_chars` check, and Enter sends it as a new message, which `validate` would refuse
  and the cleared field would lose. So it cuts the text it pushes with the same helper,
  and the message lands cut to the limit, as the deserializer used to cut it.

The cut counts UTF-16 code units, as the check does, so text with astral characters
keeps fewer characters than the old code-point slice. `truncate_utf16` returns text
within the limit after the comparison `text_length` makes, so a registration with
`max_chars` pays one comparison for the default and one for the value, and only text
longer than half the limit is counted, with one `encode`.

**Other programmatic writes: a follow-up, not part of this spec.** App code is trusted,
so a programmatic value raises no security question. It also does not affect agents:
the browser and the agent API echo it back unchanged, and unchanged values pass check 3,
apart from the browser's echo of a color below. But today an out-of-constraint write has
four different outcomes, depending on the widget:

- **Reset to the default:** an unknown option, or a number or date out of range.
- **A clean error:** more than `max_selections`, or a slider above `max_value`.
- **Accepted unchecked:** a failed `validate`, or the color `"red"`.
  - A color such as `"red"` is reset to the default one rerun later, and `"ff0000"`
    gets its `#`, both with an `on_change`. Once the color picker's deserializer stops
    falling back to the default (item 4), the color stays as written, but the
    deserializer still adds the `#` a link may leave out. So the browser's echo of either
    reads as a change, which `validate` refuses at warning level. An empty string is
    kept, so its echo is unchanged.
- **A raw `TypeError`:** `"abc"` for a number input, `123` for a text input, or `"yes"`
  for a checkbox.

With `validate` on every serde, registration can decide all four in one place. The
follow-up should:

- Turn each raw `TypeError` into a `streamlit.errors` exception that names the widget and
  the expected type. This is a pure improvement.
- Keep resetting values made stale by options or bounds that changed since an earlier
  run. That is reconciliation, not an author mistake.
- Decide whether an explicit write that violates a constraint raises, following the "fail
  fast" API principle, or resets. Apps may rely on today's resets, such as
  `st.session_state.choice = None` to reset a selectbox, so raising needs a deprecation
  path.

That last decision changes API behavior, so it belongs in its own spec or papercut,
together with the follow-up that makes `AppTest.set_value` raise for an invalid value
(see the product spec's [Out of scope](product-spec.md#out-of-scope)).

### Per-item notes

Items 1–3 are covered above.

**Item 4: bounds, shapes, formats, length.**
- `number_input`: a finite value within `min`/`max`. An unset bound is the JavaScript
  safe-number limit the browser is sent, so the `out_of_range` detail names only the
  bounds the author set, and a whole number past a limit that stands in for an unset
  bound is `malformed`, with the limit in `expected`. A double holds every finite float,
  so only an `INT` input reaches it.
- Every integer-valued widget accepts a whole number only: an `INT` `number_input`, an
  `INT` `slider`, and `pagination`. An `INT` `number_input` can receive a
  `double_value`, which AppTest and the agent API send, and an `INT` slider receives
  doubles, so their validators refuse a fraction and their deserializers truncate a
  whole one (`int()`). `pagination` accepts only `int_value`, so a page is always
  whole.
- A float `slider` can commit a value just past a bound. React Aria clamps a thumb to
  the bounds and then rounds it to the step's precision, one decimal place more than
  the step has (`snapValueToStep`). So `min_value=0.123` with `step=0.1` commits
  `0.12`, and `max_value=0.9996` commits `1.0`. At the top it clamps to
  `min_value + n * step` with `n` from a rounded quotient, which can pass `max_value`
  by more than the rounding: `max_value=2.49` with `step=2.5` commits `2.5`.
  `SliderSerde` mirrors that arithmetic, which is the same in Python, to get the lowest
  and highest values the browser commits, and accepts them. Its deserializer reads a
  value between a bound and the browser's rounding of it as the bound, so the app never
  sees a value past a bound. A value past the browser's extremes is still
  `out_of_range`, and the detail names the author's bounds. A whole step never rounds,
  so integer, date, and time sliders keep exact bounds. The mirror matched React Aria
  for every end and step of 4,000 random float sliders, and an e2e test drives both
  ends. `number_input` needs no such band: its frontend refuses an out-of-range commit
  itself (`commitValue`). The band is only for the browser. The agent API's wire mode
  passes `exact=True` to the validator, which then checks the bounds as written, so a
  request is never moved onto a bound: `0.12` is refused with the author's bounds.
- `slider`, `select_slider`, `date_input` ranges: the item count is fixed. `date_input`
  allows up to two items, and an empty or start-only range. The values must be ordered,
  which the browser guarantees. A `select_slider` label that several options share can
  stand for any of them, because the browser sends the labels of the options it holds,
  so such a range is ordered if some choice of those options is. With
  `format_func=lambda o: o[:3]` over `["jan1", "feb1", "mar1", "jan2"]`, the range Jan
  to Mar arrives as `["jan", "mar"]`, and `"jan"` resolves to `jan2`, after `mar1`.
- `date_input` `enabled_dates` and `disabled_dates`: a date, or each end of a range, must
  be one they leave available (`_DateAvailability.is_available`), as the browser's
  calendar enforces. The dates between a range's ends may be unavailable, as in the
  browser. The violation, `unavailable`, names the parameter. URL seeding clears a link
  to an unavailable date, as the deserializer's fallback did.
- The layouts the browser sends:
  - `date_input`: `YYYY-MM-DD`.
  - `datetime_input`: `YYYY-MM-DDTHH:MM`, or `YYYY-MM-DDTHH:MM:SS` when `step` is not a
    whole number of minutes (`calendarDateTimeToIso`).
  - `time_input`: `HH:MM`, or `HH:MM:SS` when `step` is not a whole number of minutes
    (`timeToString`).
  - Both layouts are accepted for any `step`. A minute step drops the seconds when it
    deserializes them.
  - The deserializers also read the legacy `YYYY/MM/DD` and `YYYY/MM/DD, HH:MM`, which
    only URL values use. URL seeding validates them after deserializing, so those links
    keep working.
  - Text in no layout a deserializer reads makes it raise instead of falling back to
    the default. The boundary refuses that as `unreadable`, and URL seeding clears the
    parameter.
- `color_picker`: `#rgb` or `#rrggbb` in either case, as `_HEX_COLOR_RE` accepts, checked
  with `fullmatch`, which also fixes `$` matching before a trailing newline. The author's
  `value` passes as written, because `st.color_picker` checks it with `re.match`, which
  allows that newline, and the browser sends it back. react-color's hex field also
  accepts the word `transparent`, which the picker used to commit. The frontend now
  keeps the previous color instead (`BaseColorPicker`), and the server refuses the word.
  `deserialize` reads only a missing value as the default, so an empty string reaches
  `validate` even while the widget holds the default. An empty URL parameter is cleared
  before deserializing, as for any widget that is not clearable. `deserialize` still
  adds the `#` a link may leave out, so a forged `000000` reads as unchanged while the
  widget holds `#000000`, the conversion check 3 allows.
- `pagination`: an integer in `1..num_pages`.
- `feedback`: `""` or an index in range (`"0"` to `"n-1"`). The browser sends `""` when
  the user clicks the selected face again to clear it, and `FeedbackSerde` reads it as
  `None`.
- `max_chars`: counted in UTF-16 code units (`len(text.encode("utf-16-le")) // 2`), as
  the browser counts them, so an astral character counts as two and nothing a browser
  accepts is refused. `0` means no limit, as in the browser (`maxChars !== 0`). The text
  serdes used to cut any text to `""` for `max_chars=0`; item 4 drops that slice along
  with the rest. The widget cuts its default and text app code wrote to `max_chars`
  when it registers (see [Other value sources](#other-value-sources-url-binding-and-session-state)),
  so `validate` has no exemption for the author's `value`: a form with
  `clear_on_submit` restores the cut default, which is within the limit.
- `chat_input`: a message has text unless it carries a file or audio, as the browser's
  send button requires (`value !== ""` or an uploaded file; recorded audio is sent at
  once). A submit sends only uploaded files, so `ChatInput` no longer counts a file that
  failed to upload, such as a disallowed type, toward enabling send: it used to send an
  empty message. Text of only whitespace can be sent. A file or audio the widget does not
  accept is ignored by its deserializer, so it does not count. The agent API's own
  empty-text check goes away: a request cannot carry an attachment, so the shared check
  refuses its empty text, naming what the widget takes.
- The deserializers stop replacing refused values and keep their conversions, such as
  `int()`, and the text serdes stop slicing to `max_chars`. See
  [above](#where-constraints-live-in-each-widgets-serde).

**Item 5: `required`.** `required` limits what a user can submit, not what the widget
holds, so an untouched required widget legitimately stays empty. The check is therefore a
rule about changes: a required widget may not *change* to empty. An unchanged value
passes check 3, so an empty default is never refused. An agent's `null` sent to an empty
widget is a no-op, and its `null` sent to a filled one with an empty default is
`empty_required`. The stricter form rule, that a submit needs every required field
filled, belongs to item 7.
- The widgets with `required` are `text_input`, `text_area`, `number_input`,
  `selectbox`, `date_input`, `time_input`, `datetime_input`, and single-select
  `st.pills` and `st.segmented_control`. Each serde holds the flag, and `validate`
  checks emptiness first with `filled`.
- Emptiness follows the widget: `None`, `[]`, `()`, or text that is only whitespace. An
  unset value reads as the widget's default, because the browser commits the default
  when the user empties a field that has one, so it is empty only when the default is.
  `datetime_input` reads `[]` as its default too. Three cases differ:
  - `date_input`: `[]` is empty even with a default, because `DateInputSerde` reads it
    as `None` (`()` for a range), and a `required` range with only a start date is
    empty, as in the browser's `isRequiredEmptyDateValue`. Once a required range holds
    both ends, its agent `value_schema` has `minItems: 2`; one still empty or holding
    its start reports that value, which a request may send back, so it keeps the
    partial schema.
  - `st.pills` and `st.segmented_control`: `[]` is a deselection, whatever the default.
    Inside a form, a required one without a default may return to that empty default:
    a form that clears on submit restores it, and the browser does not keep a form from
    submitting while these widgets are empty. Outside a form, the browser never deselects
    a required one. Limiting this to forms that clear on submit needs the form's
    `clear_on_submit` on the server, which item 7 can bring with form membership.
  - `selectbox`: only an unset value is empty, and only without a default option
    (`index=None`). Any label is a selection, even blank text, as in the browser,
    which checks for a missing value. Inside a form it gets no exception: the browser
    keeps a form from submitting while a required selectbox is empty, so a form that
    clears on submit never sends it empty.
- Whitespace uses the ECMAScript `trim()` set, so the server is never stricter than the
  browser. Python's `str.strip()` also strips `U+001C`–`U+001F` and `U+0085`, which the
  browser keeps, and keeps `U+FEFF`, which the browser strips.
- `required` stays out of keyed identity, per the
  [required spec](../2026-08-18-required-widgets/product-spec.md). So a key whose
  `required` flips from false to true keeps its empty value until the user changes it.
  `empty_required` is therefore a race kind: a rerun can turn `required` on just before
  a user's change to empty arrives.
- App code may still empty a required widget through session state, and the browser's
  echo of that value is unchanged. A reconnect to a new session refuses it at
  registration, as it refuses an option app code repeated in a multiselect, so the
  widget falls back to its default.
- URL seeding runs the same `validate`, so a link cannot empty a required widget: an
  empty parameter, or a range link with only its start, clears the parameter when the
  default is not empty. A link equal to an empty default is cleared before the check,
  as before.

**Item 6: data editor.** `DataEditorSerde` gains an edit policy, captured at registration,
and its `validate` checks the payload against it:
- `editing_mode`
- the row count
- the editable columns: not disabled, not auto-disabled for Arrow incompatibility, and
  not a type that cannot be edited. A hidden column stays editable, because the
  toolbar's column menu lets a user show and edit it.
- whether the index can be edited (never for a `RangeIndex`)

Positional keys (`_pos:N`, or integer column keys) are resolved to the names the payload
uses. The payload is cumulative, so only entries that are **new or changed** relative to
the stored payload are checked. Edits accepted earlier, for example to a column disabled
since, are kept as they are today.

On a violation, only the violating entries are dropped and the rest is accepted:
`validate` lists them in the violation's detail, and `check_client_value` returns the
payload without them as `CheckResult.partial`, which the boundary caches. A dropped entry
keeps its previous accepted value: a refused change to a cell edited earlier keeps the
earlier edit instead of falling back to the source data.

The editor has no `set_value` channel, so refused entries stay visible in the browser
until the editor remounts or the user undoes them. The browser keeps resending them, and
they are refused each time, but nothing locks up: later legal edits still land. The agent
API refuses the request, as for any violation.

Out-of-range or negative row indices and unknown columns become violations instead of
raising. Added rows are applied in one `concat`, not row by row: today about 2 ms per
row, so 10k rows cost about 22 s of script time.

**Item 7: forms.** `WidgetMetadata` gains `form_id` and `is_form_submitter`, which today
exist only on the protos. The check groups a message by form:
- A changed field is accepted only if the same message fires a rendered, enabled submit
  button of that field's form (`form_not_submitted`). Another trigger in the form, such
  as a Components v2 event, is not a submit.
- When a submit fires, every rendered required field of that form must be non-empty after
  the per-field checks: a field whose change one of them dropped counts with its previous
  value. Otherwise the trigger and all of that form's field changes are dropped together
  (`form_invalid`). This is the only atomic rule, because a submit is a transaction.
  A required single-select `st.pills` or `st.segmented_control` counts only once the
  browser blocks a submit while it is empty, which it does not do today.
- A disabled submit drops the form's field changes too. Today the fields still apply.
- Changes outside the form in the same message are judged on their own. The browser can
  legitimately send them, for example values buffered by `on_change="ignore"`.

This matches the browser: edits stage in the form's pending map, and so do the defaults
that `clear_on_submit` restores, because that handler writes with `fromUser: true`. It
also matches `AppTest`, which stages form values until submit.

With form membership on the server, the agent API can apply `clear_on_submit` itself for
agent sessions, which the agent spec lists as follow-up #8.

**Item 8: selections.** `_validate_selection_state` (`elements/arrow.py:463`) already
checks mode and bounds, but only for programmatic selections. The dataframe selection
serde's `validate` calls it for client values. A `ButtonColumn` click is checked for
`row < num_rows`.

**Item 9: fragments.** `AppSession.request_rerun` accepts a `fragment_id` only if the
fragment was registered by the last run that covered it. Item 9 also clears stale
fragments when a full-script run ends with `st.stop()` or an exception. Today that path
re-raises before `FragmentStorage.clear()` and skips it (`script_runner.py:925-936`). A
fragment run already prunes its own in `clear_stale_descendants`. Dialog fragments and
`run_every` fragments need tests.

**Items 10–12** need their own designs:
- **Data editor cells (10)** must mirror each column type's browser semantics. Some clamp,
  some reject, and some truncate. The rule is to refuse only what the browser can never
  produce. The browser clamps a `NumberColumn` value above `max_value` and never sends the
  original number, so the server refuses a cell that is still above `max_value`. It does
  not clamp on the server.
- **Uploads (11)** live on the HTTP path. A per-widget `max_upload_size` must use the
  browser's larger unit: it computes MB as ×1024 on Windows and ×1000 elsewhere.
- **Chart selections (12)** are specific to each library.

### Agent API integration

`widget_writes.build_widget_states` already encodes each value into the `WidgetState` the
runtime will see. After encoding, it calls `widget_checks.check_client_value` with the
session's metadata and stored values, maps the `Violation` to its code and message, and
refuses the request. This runs while no run can start, so there is no race.

A request carries only the widgets it addresses, so the agent API can afford the stricter
form of check 3. A written value counts as unchanged only if its wire value equals the
stored value serialized. Otherwise the validator runs, so `2.5` sent to an `INT`
`number_input` that holds `2` is refused with `invalid_value`, instead of being truncated
to `2` and reported as success. A mismatch that only differs in form, such as
`int_value` against `double_value`, just runs the validator, which accepts a legal value.
A state with no value field is the unset form, which `null` sends unless it clears the
widget. It reads as the default without a conversion, so it is compared after
deserializing, as in a browser session, and an empty array equals a missing field. So a
`null` sent to an empty widget still matches, even for a `required` text input whose
stored `""` has a field on the wire, or a `required` `st.pills` whose stored `None`
serializes as `[]`, and item 5's no-op holds. A `null` that would empty a filled required
widget is refused with `invalid_value`: "'name' is required and cannot be emptied."

The snapshot-based addressing checks stay first, so the existing error codes win where
they apply. Each item deletes the agent's own copy of its constraint, as listed in the
[product spec](product-spec.md#agent-interaction-api). Item 2 deletes
`_validate_options` and the `max_selections` half of `ElementState.max_items`, and item 4
deletes the rest of it, the length of a range, and the agent's empty-text check for an
`st.chat_input` message. A value a widget used to reset, sort, or cut is refused instead,
and the error names the constraint: the `min_value` and `max_value` the author set,
written as a request sends them (a time of day to the minute unless it has seconds), the
`enabled_dates` or `disabled_dates` that exclude a date, the item count or order of a
range, the layout, such as `YYYY-MM-DD` or a whole number, or `max_chars`. A `required` refusal says why only where
the value is not plainly empty: text of only whitespace, or a date range without both
ends.
`ElementState.options` stays, but only as an encoding fact: for a widget with a closed
list, a JSON number is sent as its text, such as `st.feedback`'s index, and the
validator decides whether it names an option, while free text, including a widget with
`accept_new_options`, takes no number. Its errors still list the options. An option
error quotes the sent candidate, because options are not secrets and the client holds
the value; every other error names only the constraint. A shared label that is
unchanged on the wire, such as the reported value sent back, is accepted. Every value
that is unchanged on the wire is left out of the `WidgetStates` the request sends, so it
changes nothing. Sent, a shared label would resolve as for a browser, to the last option
with that label except in `st.multiselect`, which need not be the option the widget
holds, and so flip the widget and fire `on_change`.

### Performance

This is the rerun hot path (`runtime/state/session_state.py`). The cost per message:

| Case | Cost |
| --- | --- |
| Unchanged entry, which is most of every browser message | One wire-field lookup. The deserialize and the comparison are the ones `_widget_changed` makes today, each run once, because `_call_callbacks` reuses the comparison. |
| Changed scalar | Adds one set lookup and the validator |
| Changed list | Linear in the list |
| Data editor | Linear in the changed entries |

No wire form is stored, so memory does not grow. A browser session's registration path
builds nothing new: the validator is a bound method of the serde each widget already
creates, and option lookups are built lazily. Item 1 adds the first session-state
benchmarks (`lib/tests/streamlit/runtime/state/session_state_perf_test.py`): 1,000
widgets with one change, a 10,000-option selectbox changing its value, and an unchanged
data editor payload of about 20 MB. The budget is no measurable regression in the
unchanged case. Item 1 makes the 1,000-widget case about twice as fast, because reading
a client value no longer rebuilds the widget's metadata.

### Testing

- **Unit tests** for every helper, both accept and refuse, including the edges in the
  [inventory](constraint-inventory.md): astral characters against `max_chars`, the
  whitespace set, partial date ranges, and the paired numeric fields. Also fractions for
  every integer-valued widget, and a `json_value` that fails `json.loads`. Accept cases
  include every sentinel and layout the shipped frontend sends, because the browser
  parity run only catches an over-strict validator when some e2e app happens to send that
  value. Examples are the `st.feedback` clear `""`, a shared `format_func` label, also
  repeated by "Select all", a new option on an `accept_new_options` widget, `max_chars=0`,
  and each date and time layout above.
- **`max_chars` parity**: the same table of strings, each at its length in UTF-16 code
  units, is checked on both sides. `_MAX_CHARS_PARITY` in `browser_text_test.py` checks
  the server's count, and `MAX_CHARS_PARITY` in `useOnInputChange.test.ts` and
  `ChatInput.test.tsx` checks that the frontend accepts each string at the limit and
  refuses it one unit past. The table holds ASCII, CJK, astral emoji, combining marks,
  a ZWJ sequence, a flag, and line breaks. E2E tests for `st.text_input`,
  `st.text_area`, and `st.chat_input` send text of exactly `max_chars` units made of
  astral emoji and combining sequences, check that it reaches the app unchanged under
  the parity gate, and check that one unit more is blocked.
- **Per widget**, forged `WidgetStates` through `AppTest._run(widget_state=...)`. Assert
  that the callback did not fire, the previous value was kept, and `set_value` was sent,
  also while the widget still holds its default. Also assert that an unchanged default
  passes.
- **Session state**: a widget map sent to a new session keeps its values, including an
  empty `required` default and a shared `format_func` label, and fires no callback. A
  violating entry falls back to the default at registration. A trigger in that map is
  returned by its widget without its callback, refused at registration for a disabled
  widget or one whose validator refuses it, and dropped when its widget does not
  register. A message that repeats an ID is judged on its last entry only, for callbacks
  and for replay capture alike. A value refused for a widget outside a fragment is
  corrected at the next full run. A run that ends in `st.stop()` or an exception before a
  widget registers keeps that widget's value, and a forged trigger for it is then
  refused. Text past `max_chars` from app code or a default, astral emoji included,
  reaches the browser and the app cut to `max_chars`, a bound widget's parameter holds
  the cut text, its echo fires no `on_change`, and a reconnect keeps it. A chat input's
  reaches the browser cut too, so its submit is accepted.
- **Forms**: a submit whose required field gets filler that a per-field check drops, such
  as text past `max_chars`, is refused as a whole. A trigger in the form that is not a
  submit button commits no field changes.
- **Script runner**: a page-change message adds no ID to `rendered_ids`, and the previous
  page's widgets are refused once the new page's run completes. `AppTest`'s runner
  inherits `ScriptRunner._run_script`, so `switch_page` followed by a forged message
  takes this path. The early-stop prune is tested on both runners' `_on_script_finished`,
  including a stop the session requested.
- **Agent API**: new `invalid_value` cases for each item, and the deleted checks keep
  their behavior. `query_params` on a navigation request cannot set a disabled bound
  widget.
- **URL binding**: a disabled bound widget ignores its parameter on initial load and on
  back/forward navigation, and the parameter is corrected or removed.
- **Browser parity**, a permanent CI gate from item 1 on: run the full e2e suite with
  every rejection logged at warning level, and fail on any. A correct browser must never
  be refused, including after a later frontend change, so this guards against false
  positives, which is the main risk (see the product spec's
  [Rollout](product-spec.md#rollout)). The e2e conftest reads the output of every app
  server it started after each test, and a test fails on any line with the refusal
  marker. Reruns are disabled for that failure, so a flaky retry cannot hide it. A test
  that provokes a sync race on purpose opts out with
  `@pytest.mark.allow_refused_widget_values(reason=...)`, and that list should stay
  short. A refusal logged after a test's teardown read belongs to that test: the next
  test reports it, naming the earlier one, unless the earlier one carries the marker.
  Forged values cannot be sent from a browser, so
  the new e2e tests cover only what a correct browser can produce: re-sync, values that
  survive a reconnect to a new session (`websocket_reconnects_test.py` only resumes the
  same session), a click, form submit, and chat message that land as the first
  interaction after such a reconnect, a self-disabling button that returns `True`, a
  link that names a disabled bound widget, and a keyed form field whose staged option a
  rerun outside the form removed, which carries the marker. The `run_every` hide race is
  timing-dependent, so a session-state test replays its message order instead.

## Alternatives considered

- **Validate at registration only, against this run's constraints.** Callbacks have
  already run by then, so it cannot protect them. It would also refuse a legitimate click
  whenever the click itself changes the widget's constraints.
- **Validate inside each deserializer.** A deserializer has no way to report a violation,
  it runs lazily wherever a value is first read, and a value it replaced would read as
  unchanged in check 3.
- **Keep validation in the agent API.** That leaves the browser path open, keeps two
  definitions that disagree within a release, and ties validation to agent descriptions.
- **Only declarative constraint fields interpreted centrally**, extending
  `formatted_options` and friends. Date, range, and data editor semantics would leak into
  the state layer, and a widget's rules would no longer be in the widget.
- **Composing helpers at the `register_widget` call site** instead of a serde method. The
  call site would refuse client values while URL seeding needed a second copy of the same
  rule. A method keeps one definition per widget, beside the facts it needs.
- **Folding validation into `deserialize`**, for example by having it raise or return a
  sentinel. `deserialize` also reads defaults and URL values, and it runs lazily wherever
  a value is first read, so a refusal would surface wherever that happens. A separate
  method keeps the decision at the boundary and both on the serde.
- **Reject the whole message, or close the connection.** See the product spec's options.
  Both are hostile to benign races.
- **An opt-out config, public or hidden.** A public one invites disabling a security fix
  to paper over a race we should fix instead. A hidden kill switch such as
  `server.enforceWidgetConstraints` only helps once someone has noticed a bug, so the
  plan mitigates bugs directly: the e2e parity gate, wire fields taken from what the
  frontend sends, and a dedicated QA pass before the one release that ships Phases 1
  and 2. See the product spec's [Rollout](product-spec.md#rollout).

## Open questions

1. **Deserializers that replace refused values.** Check 3 compares deserialized values,
   so a deserializer that falls back to the default lets a refused value read as
   unchanged whenever the widget holds its default, with no log and no `set_value`. A
   correct browser can send such a value in a sync race. This spec closes that gap: in
   items 2 and 4, each deserializer stops replacing refused values, and URL seeding takes
   over today's fallback and truncation through `validate` (see
   [Where constraints live](#where-constraints-live-in-each-widgets-serde)).
   The alternatives keep the fallback and add hot-path cost: compare wire values, as the
   agent API does, or run the validator on unchanged entries. Is changing each
   deserializer acceptable?
