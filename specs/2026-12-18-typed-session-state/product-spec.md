---
author: lukasmasuch
created: 2026-12-18
---

# Typed Session State

## Summary

Add `st.session_state.bind(cls)`, which takes a dataclass and returns a typed handle to
Session State. Each dataclass field declares a Session State key with its name, its type,
and its default. Streamlit seeds missing keys with the defaults on every run, and the
handle's attributes read and write the same keys as `st.session_state`. Apps get IDE
autocompletion and type checking without the per-key initialization boilerplate. Widgets,
callbacks, and existing `st.session_state` code keep working unchanged.

## Problem

Every Streamlit app that keeps state starts with the same boilerplate, and none of it is
typed:

```python
import streamlit as st

st.session_state.setdefault("count", 0)
st.session_state.setdefault("messages", [])
st.session_state.setdefault("theme", "light")

st.session_state.count += 1  # Any: no autocompletion, no type checking
st.session_state.cuont += 1  # Typo: AttributeError at runtime only
```

- **No types.** `st.session_state` is a `MutableMapping[str, Any]`, so every read is `Any`.
  IDEs can't autocomplete keys or the methods of stored objects, and type checkers can't
  catch a wrong value or a misspelled key.
  [#9455](https://github.com/streamlit/streamlit/issues/9455) ("Type-hint values in
  session_state", 34 👍) asks for this.
- **Initialization boilerplate.** Each key needs its own `setdefault` or
  `if "key" not in st.session_state` block, usually repeated at the top of every page.
  [#10089](https://github.com/streamlit/streamlit/issues/10089) asks for a bulk
  initializer and points out that one guard key isn't enough: when a widget stops
  rendering, Streamlit cleans up its key, so a "check one key, set all keys" guard leaves
  the others missing.
- **Missing keys raise.** Reading a key before it's initialized raises `KeyError` or
  `AttributeError`. [#16242](https://github.com/streamlit/streamlit/issues/16242) asks for
  missing keys to return `None` instead, which would break existing apps and hide typos.
- **State is scattered.** Keys are initialized wherever they're first needed, so there is
  no single place that lists what an app stores and in what shape.

### Current workarounds

1. **`TypedDict` plus `cast`.** `state = cast(AppState, st.session_state)` gives typed
   bracket access but no defaults, no attribute access, and a type that hides
   `st.session_state`'s own methods. A `TypedDict` can't describe a mapping that isn't a
   `dict`, and no current typing PEP changes that.
2. **Hand-written wrapper classes** with one property per key that reads and writes
   `st.session_state`. They work but repeat each key name three times.
3. **Storing one object under one key** (`st.session_state.setdefault("app", AppState())`).
   This types the object, but widgets can't bind to its fields with `key`, and a class
   defined in the main script is recreated on every rerun, so the stored instance keeps the
   class from the first run: `isinstance` fails and edits to the class don't apply until a
   new session starts ([#8180](https://github.com/streamlit/streamlit/issues/8180)).

### Earlier exploration

An earlier spec and prototype proposed `@st.session_state` as a class decorator with
class-level and instance-level access. Prototyping showed problems that shaped this
proposal:

- The decorator initialized state when the class was defined. A class in a shared module
  is defined once per process, so sessions after the first one weren't initialized.
- Turning `st.session_state` into a decorator overloads one object as both a mapping and a
  class decorator, and makes `AppState.count` (a class attribute) mean "this session's
  value", which no other Python class does.
- `AppState()` returned a shared proxy instead of a new object, against what every Python
  developer expects from a constructor.
- Keys were prefixed with the class name (`"Counter.count"`), which isn't usable with
  attribute syntax and silently merges same-named classes from different modules.
- The decorator reimplemented mutable-default handling that `dataclasses` already defines.

## Prior art

| Framework | Per-session state | Typing |
| --- | --- | --- |
| [Mesop](https://mesop-dev.github.io/mesop/guides/state-management/) | `@me.stateclass` dataclass, read with `me.state(State)` | `state(cls: type[T]) -> T` |
| [Reflex](https://reflex.dev/docs/state/overview/) | Subclass of `rx.State`; Reflex creates one instance per user | Metaclass with `dataclass_transform` |
| [NiceGUI](https://nicegui.io/documentation/storage) | `app.storage.user["count"]` dict; `@binding.bindable_dataclass` binds fields to UI | Storage untyped; bindable dataclasses use `dataclass_transform` |
| [Solara](https://solara.dev/documentation/api/utilities/reactive) | `count = solara.reactive(0)` at module level, one value per session | `Reactive[T]`, read through `.value` |
| [Shiny](https://shiny.posit.co/py/api/core/reactive.value.html), [Marimo](https://docs.marimo.io/api/state/) | `reactive.value(0)`, `mo.state(0)` value boxes | Generic `T` per value |
| [Gradio](https://www.gradio.app/guides/state-in-blocks) | `gr.State([])` passed into and out of event handlers; values are deep-copied | None between state and handler parameters |
| [Taipy](https://docs.taipy.io/en/latest/userman/gui/binding/) | Module variables, accessed as `state.x` in callbacks | None (`Any`) |
| [Dash](https://dash.plotly.com/dash-core-components/store) | `dcc.Store` holds JSON in the browser | None |
| Streamlit community packages | Classes stored under a hidden nested key, such as `st.session_state["_state_model"][class][field]` | Per package; widgets need sync helpers |

What this proposal takes from them:

- **A typed accessor instead of a typed base class.** Mesop's `me.state(State)` shows that
  `type[T] -> T` types a session's state with no type-checker plugin. An early Streamlit
  forum pattern did the same with a typed `get_state()` that returned a dataclass.
- **Per-session copies of defaults.** Reflex copies mutable defaults per user and Gradio
  deep-copies `gr.State` values. Mesop's docs warn that a hashable custom-object default
  is shared by every session.
- **Module-level declarations with per-session values.** Solara declares `reactive`
  values once at module level, and each session sees its own value. A `bind` handle works
  the same way.
- **Flat keys.** The community packages nest values under a hidden key, so widgets can't
  bind to fields with `key` and need sync helpers. Using the field name as the key keeps
  widget binding as it is today.

What it doesn't take:

- **Implicit defaults from types.** Mesop fills a missing default with `0`, `""`, or an
  empty list based on the annotation. Requiring an explicit default follows $6.
- **State in the browser.** Mesop and Dash serialize state to JSON for the client.
  Session State stays on the server ($39, $48) and holds any Python object.
- **Per-value boxes.** Solara, Shiny, and Marimo add `.value` or `.get()` to every read and
  don't group related values in one declaration.

## Proposal

### API

Add one method to `st.session_state`:

```python
T = TypeVar("T", bound=DataclassInstance)  # From _typeshed, for type checkers


class SessionStateProxy(MutableMapping[Key, Any]):
    def bind(self, cls: type[T], /) -> T: ...
```

- `cls : type`
  A dataclass type. Each field declares one Session State key: the field's name is the
  key, its annotation is the value's type, and its `default` or `default_factory` is the
  initial value.
- **Returns** an instance of `cls` whose fields read and write the current session's
  Session State. Methods and properties defined on `cls` work as usual.

Plain generics are enough for full static typing: type checkers infer `T` from the class
argument, so the handle has the class's attribute types, methods, and properties
($12, $14). Bounding `T` to typeshed's `DataclassInstance` protocol also makes type
checkers flag a class that isn't a dataclass, or a dataclass instance, before the app
runs ($23). No type-checker plugin or `dataclass_transform` is needed.

### Examples

#### A typed counter

```python
from dataclasses import dataclass

import streamlit as st


@dataclass
class State:
    count: int = 0


state = st.session_state.bind(State)

if st.button("Increment"):
    state.count += 1

st.metric("Count", state.count)
```

#### Methods as callbacks and mutable defaults

```python
from dataclasses import dataclass, field

import streamlit as st


@dataclass
class Chat:
    messages: list[dict[str, str]] = field(default_factory=list)

    def clear(self) -> None:
        self.messages = []


chat = st.session_state.bind(Chat)

if prompt := st.chat_input("Say something"):
    chat.messages.append({"role": "user", "content": prompt})

for message in chat.messages:
    st.chat_message(message["role"]).write(message["content"])

st.button("Clear chat", on_click=chat.clear)
```

#### Typed widget values

Fields and widgets share keys, so a keyed widget starts from the field's default and the
field reads the widget's value:

```python
from dataclasses import dataclass
from typing import Literal

import streamlit as st


@dataclass
class Filters:
    region: Literal["EMEA", "AMER", "APAC"] = "EMEA"
    min_revenue: int = 0


filters = st.session_state.bind(Filters)

st.selectbox("Region", ["EMEA", "AMER", "APAC"], key="region")
st.number_input("Minimum revenue", min_value=0, key="min_revenue")

st.write(filters.region, filters.min_revenue)  # Typed, never missing
```

Type checkers flag `filters.region = "LATAM"`, because `"LATAM"` isn't one of the
`Literal` values.

#### One state class for a multipage app

```python
# state.py
from dataclasses import dataclass, field

import streamlit as st


@dataclass
class AppState:
    user_name: str = "Anonymous"
    cart: list[str] = field(default_factory=list)
    # Factories run in the session's script run, so they can read per-session context.
    tab: str = field(default_factory=lambda: st.query_params.get("tab", "overview"))
```

```python
# streamlit_app.py
import streamlit as st
from state import AppState

state = st.session_state.bind(AppState)  # Seeds the keys before any page runs
st.sidebar.write(f"Signed in as {state.user_name}")
st.navigation(["shop.py", "checkout.py"]).run()
```

```python
# shop.py
import streamlit as st
from state import AppState

state = st.session_state.bind(AppState)
if st.button("Add a book"):
    state.cart.append("book")
```

#### Incremental adoption

A class can describe keys an app already uses. Existing `st.session_state` code keeps
working, so an app can migrate one call site at a time ($26):

```python
@dataclass
class Legacy:
    messages: list[dict[str, str]] = field(default_factory=list)


state = st.session_state.bind(Legacy)
st.session_state.messages.append({"role": "user", "content": "hi"})  # Still works
st.write(len(state.messages))  # Same list, now typed
```

### Behavior

#### Fields are Session State keys

- Each field maps to the Session State key with the same name, with no prefix.
  `state.count` and `st.session_state["count"]` are the same value. Reading, assigning, or
  deleting one reads, assigns, or deletes the other. The class adds types and defaults,
  not separate storage.
- Fields follow `dataclasses.fields()`: inherited fields are included, and `ClassVar`
  attributes are ordinary class attributes, not keys.
- Two classes that declare the same field name share that key, like two parts of an app
  that use the same key today. Whichever default seeds the key first wins.
- Annotations are for type checkers. Streamlit doesn't validate values at runtime, so a
  value written through `st.session_state[...]` or a widget can differ from the annotation.

#### Defaults

- `bind` seeds every field whose key is missing in the current session, the same as calling
  `st.session_state.setdefault(name, default)` for each field. It never overwrites an
  existing value, even when parallel fragments seed the same key at once: the first value
  stored wins.
- `default_factory` runs once per seeding, inside the session's script run, so factories
  can read `st.query_params`, `st.context`, or `st.user`.
- Plain defaults are deep-copied each time they seed a key, so sessions, and resets within a
  session, never share a default object. A class in an imported module is created once
  per process, and `dataclasses` only rejects unhashable defaults such as lists, dicts, and
  DataFrames. An instance of an ordinary class is hashable, so a default like
  `cart: Cart = Cart()` would otherwise be one object shared by every session, and an
  in-place edit in one session would show up in all of them ($41). Numbers, strings, and
  `None` cost nothing to copy.
- A field is never missing. Reading a field whose key is absent, because the key was
  deleted, cleared, or removed by widget cleanup, seeds the default again and returns it.
  So `del state.count` resets a field to its default; reset a widget-bound field from a
  callback (see [Widgets](#widgets)).

#### The handle

- The handle is an instance of `cls`: `isinstance(state, cls)` is `True`, and methods and
  properties work, with `self.count` reading and writing Session State. `repr(state)`
  shows the name of `cls` and the current values. When `cls` uses dataclass equality (the
  default), a handle equals an instance of `cls` with the same field values, in either
  operand order, and is unhashable even when `cls` is frozen, because its values can
  change.
- The handle is a live view, not a copy. Like `st.session_state` itself, it looks up the
  current session on every access, so a handle kept in a module global or passed to a
  callback always reads the session that is running, never the session that created it.
  Calling `bind` again is cheap and returns an equivalent handle.
- Copies of a handle are snapshots, not live views. `copy.deepcopy(state)` returns a plain
  instance of `cls` with copies of the current values, and `copy.copy(state)` returns one
  that shares them. `dataclasses.asdict(state)` returns the values as a dict.
- Assigning an attribute that isn't a field or a property with a setter raises
  `AttributeError`, so a typo can't create an attribute that silently disappears on the
  next rerun. A frozen dataclass gives a read-only handle: assigning or deleting a field
  raises `FrozenInstanceError`.
- Streamlit never calls `__init__` or `__post_init__`; defaults are the only initial
  values. `dataclasses.replace(state, ...)` would construct a new handle and write every
  field to Session State, so it raises a `StreamlitAPIException`
  (`error_id="session-state-bind-handle-constructed"`) before writing anything and points
  to `dataclasses.asdict(state)`.

#### Widgets

- **Keyed widgets.** A widget whose `key` matches a field starts from the field's default
  and the field returns the widget's value, as with `setdefault` today. Assigning the field
  after the widget is created in the same run raises
  `StreamlitWidgetAlreadyInstantiatedError`, and deleting it then can leave the widget
  showing its old value, which the browser sends back on the next rerun. Assign or delete
  the field from a callback instead. If the widget also passes a `value`, `index`, or
  `default`, the field's default wins and Streamlit logs its existing duplicate-default
  warning, so declare the default in one place. A form with `clear_on_submit=True` resets
  the widget to its own default, not the field's, as it does for a `setdefault` value
  today.
- **Read-only widgets** (buttons and other triggers, file and media inputs,
  `st.data_editor`, chart and `ButtonColumn` selections) can't take a value from Session
  State, so a seeded `setdefault` value makes them raise
  `StreamlitValueAssignmentNotAllowedError`. Seeding by `bind` doesn't count as an
  assignment. Until the widget renders, the field returns its default. When the widget
  first renders, in this run or a later one, it discards the seeded value, including any
  in-place edits to it, and from then on the field returns what the widget stores at
  `st.session_state[key]`: for `st.data_editor`, that is its edit state, not the edited
  data. Assigning the field yourself still raises, as it does today.
- **Forms** hold no value, so a field can't share a form's `key`. `st.form` raises
  `StreamlitValueAssignmentNotAllowedError`, which asks for a different key, whenever its
  key holds a value that `bind` seeded, so the error doesn't depend on which run first
  renders the form. As today, a value assigned to that key in an earlier run doesn't make
  the form raise.
- **Hidden widgets and page switches.** Widget cleanup doesn't change. When a keyed widget
  stops rendering, Streamlit cleans up its value as today, and the field reads its default
  again, unless the app assigned the key in an earlier run, before the widget first
  rendered: as today, cleanup keeps that value. To keep the widget's value while it is
  hidden, set `persist_state="page"` on the widget; to also keep it across page switches,
  set `persist_state="session"` ($19).
- **`bind="query-params"`.** On initial page load, a URL value wins over the field's
  default, as it does over a `setdefault` value today. Because Streamlit leaves a widget's
  own default out of the URL, a URL value equal to the widget's default is ignored and the
  field's default stays. To avoid this, give the field the widget's own default, such as
  its first option.

#### Reruns and placement

- `bind` doesn't trigger a rerun and sends nothing to the browser.
- Call `bind` at the top of the entrypoint or each page, on every run, before any widget
  that shares its keys. `bind` seeds every missing field up front, while reading a field
  seeds only that field. Don't create the handle at import time in a shared module: the
  import runs once per process, so in later sessions a keyed widget rendered before its
  field is first read starts from the widget's own default. Such a handle still reads and
  writes the running session; it only loses the up-front seeding.
- Callbacks, fragments, forms, dialogs, and threads behave as they do for the
  corresponding Session State keys. Methods work as `on_click` and `on_change` callbacks,
  and callbacks run before the script body, so they can update widget-bound fields.
- A cached function hashes a handle argument by its current field values, like any
  dataclass. `st.cache_data` can't return a handle, because a handle can't be pickled;
  return `dataclasses.asdict(state)` instead.
- Without `streamlit run`, `bind` uses the same fallback state as `st.session_state`. In a
  running app, that fallback is one mapping for all sessions, so calling `bind` or using a
  handle in a thread without a script run context raises `NoSessionContext` instead, with
  a message asking to read the values in the script run and pass them to the thread.

#### Reruns redefine classes

Streamlit re-executes the main script on every rerun, so a class defined there is a new
class object each time. `bind` uses the class passed on the current run, and values live
under field names rather than in a stored instance:

- A field added while the app is running is seeded on the next rerun, and edited methods
  take effect immediately.
- Values survive edits to the class. A renamed or removed field leaves its old key in
  Session State, and changing a field's type doesn't convert the stored value.

#### Errors

All of these raise from the `bind` call and fail the same way on every run ($23). `bind`
checks each class object before it first binds it, including a trial deep copy of each
plain default, so the errors don't depend on which keys already exist:

| Mistake | Error |
| --- | --- |
| `cls` isn't a dataclass type, or is a dataclass instance | `StreamlitInvalidParameterTypeError` (`parameter="cls"`); for an instance, the message says to pass the class |
| A field has neither `default` nor `default_factory` | `StreamlitAPIException` (`error_id="session-state-bind-missing-default"`) naming the field |
| The class defines or inherits `__post_init__` | `StreamlitAPIException` (`error_id="session-state-bind-post-init"`), asking to move the logic into a `default_factory` or a method |
| The class defines or inherits a `functools.cached_property` | `StreamlitAPIException` (`error_id="session-state-bind-cached-property"`), asking for a `@property`: the cached value would live on the handle, outside Session State, so a handle in a module global would share it between sessions |
| A plain default can't be deep-copied | `StreamlitAPIException` (`error_id="session-state-bind-uncopyable-default"`), asking for a `default_factory` |
| `cls` is a Pydantic dataclass (`@pydantic.dataclasses.dataclass`) | `StreamlitAPIException` (`error_id="session-state-bind-pydantic-dataclass"`), saying that `bind` doesn't run Pydantic validation yet and asking for a standard dataclass |

Pydantic dataclasses are standard dataclasses, so `bind` could accept them, but their
validation would silently never run ($43). See the Pydantic follow-up under
[Out of scope](#out-of-scope-future-work). Starting strict follows $4: accepting
`__post_init__`, `cached_property`, or other schema types later is backward compatible.

#### Data exposure, cost, and compatibility

- **Data exposure ($48):** Nothing new reaches the browser or the logs. Usage telemetry
  records only that `bind` was called. Command telemetry records a class argument as its
  module and name, so `bind` leaves `cls` out, and no class names, field names, or values
  are recorded.
- **Cost ($52):** Apps that don't call `bind` pay nothing. A call checks each field's key
  once, and a field access is one Session State lookup, the same as
  `st.session_state.count`. Validation and the generated handle class happen once per class
  object, which for a class defined in the main script means once per rerun.
- **Compatibility ($42):** The method is additive, and every value stays an ordinary
  Session State key. One change: an app that reads a key named `bind` with attribute
  syntax (`st.session_state.bind`) now gets the method. Bracket access and attribute
  assignment are unaffected, as they already are for keys named `get`, `items`, or
  `update`. In a GitHub code search sample, `bind` appeared as a key only a few times,
  against dozens of times each for `init` and `view`.
- **Other clients ($54):** AppTest runs scripts that call `bind` unchanged, and tests read
  the values as ordinary keys (`at.session_state["count"]`). The agent API doesn't expose
  Session State, and widget values flow as before. With
  `runner.enforceSerializableSessionState`, field values are checked like any other value;
  the handle itself is never stored.

### How it works

`bind` validates `cls` and creates a subclass of it once per class object. It stores the
subclass in `cls.__dict__` and looks it up there, not through inheritance, so a subclass
of a bound class gets its own handle class, and a class that a rerun redefines is freed
together with its subclass. The subclass keeps the `__name__` and `__qualname__` of `cls`,
so `repr` shows the user's class name, and it overrides:

- each field, with a data descriptor that reads, writes, and deletes
  `st.session_state[field_name]`
- `__setattr__`, which rejects undeclared attributes
- `__eq__`, when `cls` uses dataclass equality, which compares field values like the
  generated one, against plain instances of `cls` and other handles of `cls`. The
  generated `__eq__` returns `NotImplemented` for any other class, subclasses included.
  Python calls the handle's `__eq__` first in either operand order, because the handle
  class is a subclass of `cls`, and defining it makes handles unhashable.
- `__copy__` and `__deepcopy__`, which return plain `cls` snapshots
- `__init__`, which raises, so `dataclasses.replace` fails before writing anything

`bind` creates the handle with `object.__new__`, so no constructor runs.

Session State tracks which keys still hold a value that `bind` seeded, until something
else assigns them. In whichever run a widget or form with such a key first renders:

- A read-only widget discards the seeded value instead of raising.
- `st.form` raises, because a form's key can't hold a value.

Only read-only widgets and forms check this, and the check is one set lookup ($52).

A throwaway prototype checked these behaviors with AppTest: keyed widgets start from the
default, methods work as callbacks, a module-level default isn't shared between two
sessions, `del` resets a field, a URL value wins over the default, and cleanup of a hidden
widget matches `setdefault` (with `persist_state="session"` keeping the value). It also
showed why the read-only-widget rule is needed: without it, a field that shares a
`st.button` key raises on the first run and works on the second. mypy and ty both infer
the handle's class and flag invalid `Literal` values, wrong types, and unknown fields.

### Options considered

**Option 1: `st.session_state.bind(cls)` with a dataclass** ✅ PREFERRED

- Pros: One new method on the existing object ($18). Standard dataclasses ($27) bring
  `default_factory`, inheritance, and mutable-default checks that Python developers
  already know. Plain generics give full typing ($12). Fields are ordinary keys, so
  widgets, callbacks, AppTest, and existing code keep working, and adoption can be
  incremental ($26). Seeding happens per run, so it works for classes in shared modules.
- Cons: Two concepts to learn (a dataclass and `bind`) and two lines instead of one.
  Widget keys are still strings that type checkers don't verify.

**Option 2: `@st.session_state` class decorator** (the earlier exploration)

- Pros: Declaration and binding in one decorator.
- Cons: See [Earlier exploration](#earlier-exploration): initialization tied to class
  definition, a mapping that is also a decorator ($46), class attributes and constructors
  with non-Python semantics ($35), and prefixed keys.

**Option 3: Store one instance under one key** (as in Mesop's `me.state(State)`)

- Pros: The state is a real object with plain Python semantics.
- Cons: Widgets can't bind to its fields with `key`, AppTest sees one opaque value, and a
  class defined in the main script goes stale after the first rerun (see
  [Current workarounds](#current-workarounds)).

**Option 4: A base class, such as `class AppState(st.SessionState)`** (as in Reflex's
`rx.State`)

- Pros: No separate `@dataclass` decorator.
- Cons: A new top-level class next to `st.session_state` ($46), metaclass machinery,
  mutable-default rules to reinvent, and an ambiguous constructor: does `AppState()`
  create an object or return this session's state?

**Option 5: A bulk initializer, such as `st.session_state.setdefault({...})`**

- Pros: Smallest change. Addresses [#10089](https://github.com/streamlit/streamlit/issues/10089).
- Cons: No types, so [#9455](https://github.com/streamlit/streamlit/issues/9455) stays
  open. A dict argument changes the meaning of a standard `MutableMapping` method ($10),
  and a loop over `setdefault` already does the same in two lines. With `bind`, the
  dataclass is the bulk initializer.

**Option 6: Missing keys return `None`** ([#16242](https://github.com/streamlit/streamlit/issues/16242))

- Pros: No initialization needed for `None`-tolerant code.
- Cons: Breaks apps that rely on `KeyError` and `in` checks ($42), turns typos into silent
  `None` values ($43), and adds no types. `st.session_state.get("key")` already returns
  `None` for a missing key, and bound fields are never missing.

### Naming

`bind` matches Streamlit's existing vocabulary: `bind="query-params"` binds a widget's
value to the URL, and `st.session_state.bind(cls)` binds a class's fields to Session State
keys. Returning a bound object also matches Python precedent such as `structlog`'s
`logger.bind()`. Alternatives:

- `init`: matches "initialize", but it's a common Session State key name. Attribute reads
  such as `if st.session_state.init:` would start returning the always-truthy method, a
  silent change in existing apps. It also suggests a one-time call, while `bind` runs on
  every run.
- `view`: very common as a key name (`st.session_state.view = "home"`).
- `typed`: names the technique rather than what the call does ($8) and is a common key
  prefix.
- `declare` or `use`: `declare` doesn't say a value is returned, and `use` borrows a React
  idiom.

## Out of scope (future work)

- **Key prefix:** a `prefix` parameter to bind one class to several key namespaces, for
  example one per instance of a reusable component.
- **Typed widget keys:** passing a field reference as a widget's `key`, so type checkers
  catch renamed fields and typos.
- **Pydantic models:** accept `pydantic.BaseModel` subclasses and Pydantic dataclasses, so
  that assignments through the handle are validated and coerced. This needs no new
  dependency:
  - Streamlit already detects Pydantic models by class name without importing Pydantic,
    as `st.json` does.
  - Everything else goes through the user's own class: defaults come from `model_fields`,
    and `state.age = "7"` is checked by running the class's validator on a copy of the
    current values. A prototype with Pydantic 2.14 confirmed that this coerces `"7"` to
    `7` and enforces constraints such as `Field(ge=0)`.

  Two limits to settle first:
  - The handle can't be a full model. Pydantic's methods read values stored on the
    instance itself, and a live view keeps them in Session State instead. In the
    prototype, `model_dump()` returned `{}` and `==` returned `False`. Making them work
    means depending on Pydantic internals. The follow-up therefore decides which model
    methods the handle supports, or points users to a validated snapshot: a real model
    built from the current values with `cls.model_validate(...)`.
  - Validation covers only assignments through the handle. Widget values,
    `st.session_state[...]` writes, and in-place edits such as `state.tags.append(...)`
    skip it, just as in-place edits skip Pydantic's own `validate_assignment`.

  attrs classes could follow the same path.
- **Typed AppTest access:** a typed handle for test code, such as
  `at.session_state.bind(cls)`.
- **Bulk reset:** resetting every field of a class in one call. `del state.field` resets one
  field today.

## Checklist

| Item                       | ✅ or comment |
| -------------------------- | ------------- |
| Works on SiS, Cloud, etc?  | ✅ Pure Python on top of the existing Session State. |
| No breaking API changes    | ✅ Additive. Attribute reads of a key named `bind` return the method (see [Compatibility](#data-exposure-cost-and-compatibility)). |
| No new dependencies        | ✅ Standard library `dataclasses` and `copy` only. |
| Metrics collected          | ✅ `gather_metrics("session_state.bind")`, a usage count only, without the `cls` argument. |
| Any security/legal impact? | ✅ Defaults are copied per session, and handles always read the running session, so sessions never share state through this API. |
| Any docs changes needed?   | ✅ `st.session_state` API reference and docstring, the Session State concept guide, and the embedded `developing-with-streamlit` skill (`references/session-state.md`). |
