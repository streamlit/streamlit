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

import contextlib
import inspect
import os
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Sequence, Sized
from functools import lru_cache, wraps
from typing import Any, Final, NamedTuple, TypeVar, cast, overload

from streamlit import config, file_util, type_util, util
from streamlit.errors import LocalizableStreamlitException, StreamlitAPIException
from streamlit.logger import get_logger
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.PageProfile_pb2 import (
    Argument,
    CacheUsage,
    Command,
    PageProfile,
    ParallelFragmentRun,
)
from streamlit.runtime.agent import usage as agent_usage
from streamlit.runtime.scriptrunner_utils.cache_run_stats import RunCacheTotals
from streamlit.runtime.scriptrunner_utils.exceptions import RerunException
from streamlit.runtime.scriptrunner_utils.query_run_stats import (
    QueryTotals,
)
from streamlit.runtime.scriptrunner_utils.run_stats import read_thread_cpu_time
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    FragmentThreadState,
    ScriptRunContext,
    ThreadState,
    get_script_run_ctx,
)

_LOGGER: Final = get_logger(__name__)

# Limit the number of commands to keep the page profile message small
_MAX_TRACKED_COMMANDS: Final = 400
# Only track a maximum of 25 uses per unique command since some apps use
# commands excessively (e.g. calling write thousands of times in one rerun)
# making the page profile useless.
_MAX_TRACKED_PER_COMMAND: Final = 25
# Maximum parallel fragment runs that get their own page profile entry.
# _fill_parallel_fragment_usage combines later runs into one overflow entry to
# cap the payload for apps that start a fragment per item in a loop.
_MAX_PARALLEL_FRAGMENT_RUNS: Final = 25
# Maximum fragments listed in a fragment-only run's page profile, for coalesced
# reruns of many fragments, such as one per item in a loop with run_every.
_MAX_FRAGMENT_RERUN_IDS: Final = 25

# A mapping to convert from the actual name to preferred/shorter representations
_OBJECT_NAME_MAPPING: Final = {
    "streamlit.delta_generator.DeltaGenerator": "DG",
    # pandas 2.x paths
    "pandas.core.frame.DataFrame": "DataFrame",
    "pandas.core.indexes.base.Index": "PandasIndex",
    "pandas.core.series.Series": "PandasSeries",
    # pandas 3.x paths (module changed from pandas.core.* to pandas.*)
    "pandas.DataFrame": "DataFrame",
    "pandas.Index": "PandasIndex",
    "pandas.Series": "PandasSeries",
    "plotly.graph_objs._figure.Figure": "PlotlyFigure",
    "matplotlib.figure.Figure": "MatplotlibFigure",
    "pandas.io.formats.style.Styler": "PandasStyler",
    "streamlit.connections.sql_connection.SQLConnection": "SQLConnection",
}

# Import names (``sys.modules`` keys, not PyPI distribution names) reported as
# attributions when the app's process has imported them. Dotted submodules work.
_ATTRIBUTIONS_TO_CHECK: Final = [
    # DB Clients:
    "pymysql",
    "MySQLdb",
    "mysql",
    "pymongo",
    "ibis",
    "boto3",
    "psycopg2",
    "psycopg",
    "sqlalchemy",
    "elasticsearch",
    "pyodbc",
    "pymssql",
    "cassandra",
    "azure",
    "redis",
    "sqlite3",
    "neo4j",
    "duckdb",
    "opensearchpy",
    "supabase",
    "databricks",
    # Data Warehouses & Query Engines:
    "google.cloud.bigquery",
    "pandas_gbq",
    "sqlalchemy_bigquery",
    "redshift_connector",
    "pyathena",
    "awswrangler",
    "clickhouse_connect",
    "clickhouse_driver",
    "trino",
    "pyhive",
    "oracledb",
    "cx_Oracle",
    "teradatasql",
    "vertica_python",
    "singlestoredb",
    "firebolt",
    "ibm_db",
    # Dataframe Libraries:
    "polars",
    "dask",
    "vaex",
    "modin",
    "pyspark",
    "cudf",
    "xarray",
    "geopandas",
    "mars",
    "tables",
    "zarr",
    "datasets",
    "daft",
    # ML & LLM Tools:
    "mistralai",
    "openai",
    "langchain",
    "llama_index",
    "llama_cpp",
    "anthropic",
    "pyllamacpp",
    "cohere",
    "transformers",
    "nomic",
    "diffusers",
    "semantic_kernel",
    "replicate",
    "huggingface_hub",
    "wandb",
    "torch",
    "tensorflow",
    "trubrics",
    "comet_ml",
    "clarifai",
    "reka",
    "hegel",
    "fastchat",
    "assemblyai",
    "openllm",
    "embedchain",
    "haystack",
    "vllm",
    "alpa",
    "jinaai",
    "guidance",
    "litellm",
    "comet_llm",
    "instructor",
    "xgboost",
    "lightgbm",
    "catboost",
    "sklearn",
    "pydantic_ai",
    "datachain",
    "docling",
    "litserve",
    "crawl4ai",
    "baml_client",
    "browser_use",
    "crewai",
    "unsloth",
    "langgraph",
    "dspy",
    "ultralytics",
    "ragas",
    "swarm",
    "faster_whisper",
    "memori",
    "autogen_agentchat",
    "xai_sdk",
    "agno",
    "langfuse",
    "smolagents",
    "ollama",
    "groq",
    "together",
    "ai21",
    "marvin",
    "outlines",
    "guardrails",
    "promptflow",
    "semantic_router",
    "mem0",
    "aisuite",
    "mlflow",
    "optuna",
    "keras",
    "jax",
    "shap",
    "evidently",
    "great_expectations",
    "bentoml",
    "modal",
    "sagemaker",
    "vertexai",
    "tiktoken",
    "sentence_transformers",
    "spacy",
    "nltk",
    "onnxruntime",
    "llama_api_client",
    # Workflow Tools:
    "prefect",
    "luigi",
    "airflow",
    "dagster",
    "celery",
    # Vector Stores:
    "pgvector",
    "faiss",
    "annoy",
    "pinecone",
    "chromadb",
    "weaviate",
    "qdrant_client",
    "pymilvus",
    "lancedb",
    # Others:
    "snowflake",
    "pydantic",
    "fastapi",
    "playwright",
    "folium",
    "httpx",
    "pyecharts",
    "fastplotlib",
    "pygfx",
    "highcharts_core",
    # Optional streamlit dependencies:
    "seaborn",
    "graphviz",
    "matplotlib",
    "uvloop",
    "orjson",
    "rich",
    "streamlit_extras",
    "streamlit_pydantic",
    "pygwalker",
    "plotly",
    "bokeh",
    "plost",
    "authlib",
    # Document Processing:
    "pypdf",
    "pdfplumber",
    "docx",
    "openpyxl",
    "xlsxwriter",
    # Image/Vision:
    "cv2",
    "mediapipe",
]

_ETC_MACHINE_ID_PATH = "/etc/machine-id"
_DBUS_MACHINE_ID_PATH = "/var/lib/dbus/machine-id"

# Matches CPython's ``got an unexpected keyword argument 'name'`` TypeError.
_UNEXPECTED_KWARG_RE: Final = re.compile(
    r"got an unexpected keyword argument '([^']+)'"
)
# ``foo() missing 1 required positional argument: 'bar'`` (also keyword-only).
_MISSING_ARG_RE: Final = re.compile(
    r"missing \d+ required (?:positional |keyword-only )?arguments?: '(\w+)'"
)
# The ``co_qualname`` of the ``wrapped_func`` that ``gather_metrics`` puts
# around each command. Renaming that wrapper drops the ``TypeError:<param>``
# labels.
_COMMAND_WRAPPER_QUALNAME: Final = "gather_metrics.<locals>.wrapped_func"
_NO_MODULE_RE: Final = re.compile(r"No module named ['\"]([^'\"]+)['\"]")
_CANNOT_IMPORT_FROM_RE: Final = re.compile(r"cannot import name '[^']+' from '([^']+)'")
# pandas 1.x and 2.x raise these without a module ``name`` or a chained cause:
# ``import_optional_dependency`` failures, and Styler methods such as
# ``background_gradient``. Newer pandas chains the original error instead.
_MISSING_OPTIONAL_DEPENDENCY_RE: Final = re.compile(
    r"Missing optional dependency '([^']+)'"
)
_STYLER_REQUIRES_MODULE_RE: Final = re.compile(r"\w+ requires ([\w.]+)\.")
# NumPy's C-API import failure, usually from an extension module built against
# a different NumPy major version.
_NUMPY_C_API_IMPORT_RE: Final = re.compile(
    r"(numpy\.(?:_core|core)\.\w+) failed to import"
)
_STREAMLIT_ATTRIBUTE_RE: Final = re.compile(
    r"module 'streamlit' has no attribute '([^']+)'"
)
# Import namespaces used by Streamlit itself or by its optional features. Only
# these names are appended to telemetry to avoid recording private app modules.
_STREAMLIT_IMPORT_MODULE_PREFIXES: Final = frozenset(
    {
        "altair",
        "anyio",
        "authlib",
        "click",
        "google.protobuf",
        "graphviz",
        "httptools",
        "httpx",
        "itsdangerous",
        "matplotlib",
        "multipart",
        "numpy",
        "orjson",
        "packaging",
        "pandas",
        "PIL",
        "plotly",
        "pyarrow",
        "pydeck",
        "python_multipart",
        "requests",
        "rich",
        "snowflake",
        "sqlalchemy",
        "starlette",
        "streamlit",
        "streamlit_pdf",
        "toml",
        "typing_extensions",
        "uvicorn",
        "uvloop",
        "watchdog",
        "websockets",
    }
)


def _get_machine_id_v3() -> str:
    """Get the machine ID.

    This is a unique identifier for a user for tracking metrics,
    that is broken in different ways in some Linux distros and Docker images.
    - at times just a hash of '', which means many machines map to the same ID
    - at times a hash of the same string, when running in a Docker container
    """

    if os.path.isfile(_ETC_MACHINE_ID_PATH):
        with open(_ETC_MACHINE_ID_PATH, encoding="utf-8") as f:
            machine_id = f.read()

    elif os.path.isfile(_DBUS_MACHINE_ID_PATH):
        with open(_DBUS_MACHINE_ID_PATH, encoding="utf-8") as f:
            machine_id = f.read()

    else:
        machine_id = str(uuid.getnode())

    return machine_id


def _get_machine_id_v4() -> str:
    """Get a random ID that is stable for each machine, generating if needed.

    This is a unique identifier for a user for tracking metrics.
    Instead of relying on a hardware address in the container or host we'll
    generate a UUID and store it in the ~/.streamlit hidden folder.
    """
    # If gatherUsageStats is False skip this whole code.
    # This is just for people who don't want the extra machine_id_v4 file
    # in their file system.
    if not config.get_option("browser.gatherUsageStats"):
        # This value will never be sent to our telemetry. Just including it here
        # to help debug.
        return "no-machine-id-v4"

    filepath = file_util.get_streamlit_file_path("machine_id_v4")
    stable_id = None

    if os.path.exists(filepath):
        with file_util.streamlit_read(filepath) as file:
            stable_id = file.read()

    if not stable_id:
        stable_id = str(uuid.uuid4())
        with file_util.streamlit_write(filepath) as output:
            output.write(stable_id)

    return stable_id


class Installation:
    _instance_lock = threading.Lock()
    _instance: Installation | None = None

    @classmethod
    def instance(cls) -> Installation:
        """Returns the singleton Installation."""
        # We use a double-checked locking optimization to avoid the overhead
        # of acquiring the lock in the common case:
        # https://en.wikipedia.org/wiki/Double-checked_locking
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = Installation()

        return cls._instance

    def __init__(self) -> None:
        self.installation_id_v3 = str(
            uuid.uuid5(uuid.NAMESPACE_DNS, _get_machine_id_v3())
        )

        self.installation_id_v4 = _get_machine_id_v4()

    def __repr__(self) -> str:
        return util.repr_(self)

    @property
    def installation_id(self) -> str:
        return self.installation_id_v3


def _get_type_name(obj: object) -> str:
    """Get a simplified name for the type of the given object."""
    with contextlib.suppress(Exception):
        obj_type = obj if inspect.isclass(obj) else type(obj)
        type_name = "unknown"
        if hasattr(obj_type, "__qualname__"):
            type_name = obj_type.__qualname__
        elif hasattr(obj_type, "__name__"):
            type_name = obj_type.__name__

        if obj_type.__module__ != "builtins":
            # Add the full module path
            type_name = f"{obj_type.__module__}.{type_name}"

        if type_name in _OBJECT_NAME_MAPPING:
            type_name = _OBJECT_NAME_MAPPING[type_name]
        return type_name
    return "failed"


def _get_top_level_module(func: Callable[..., Any]) -> str:
    """Get the top level module for the given function."""
    module = inspect.getmodule(func)
    if module is None or not module.__name__:
        return "unknown"
    return module.__name__.split(".")[0]


def _get_arg_metadata(arg: object) -> str | None:
    """Get metadata information related to the value of the given object."""
    with contextlib.suppress(Exception):
        if isinstance(arg, (bool)):
            return f"val:{arg}"

        if isinstance(arg, Sized):
            return f"len:{len(arg)}"

    return None


@lru_cache(maxsize=256)
def _get_arg_keywords_cached(func: Callable[..., Any]) -> tuple[str, ...]:
    """Return POSITIONAL_ONLY and POSITIONAL_OR_KEYWORD parameter names as an immutable tuple.

    Results are cached by function identity. Callers must pass ``func.__func__``
    for bound methods — this function operates on unbound callables only.

    On Python 3.14+, PEP 649 causes annotation evaluation to be deferred until
    accessed. This can fail with NameError when annotations reference types
    imported under TYPE_CHECKING. Since we only need parameter names (not
    annotations), we use ``annotation_format=Format.STRING`` to avoid evaluation.

    See: https://github.com/streamlit/streamlit/issues/14324
    """
    params = type_util.get_func_parameters(func)
    return tuple(
        p.name
        for p in params
        if p.kind
        in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
    )


def _get_arg_keywords(func: Callable[..., Any]) -> list[str]:
    """Return argument names from a function's signature.

    This returns argument names matching the behavior of getfullargspec().args:
    - Both POSITIONAL_ONLY and POSITIONAL_OR_KEYWORD parameters (not keyword-only)
    - Includes 'self' for bound methods

    Uses caching to avoid repeated expensive inspect.signature() calls.

    Note: The underlying LRU cache holds strong references to function objects.
    This is fine for typical Streamlit usage with module-level functions, but
    dynamically created callables (e.g., closures, partials) may be retained
    until evicted from the cache.
    """
    # For bound methods, use __func__ as cache key: this ensures cache hits
    # across different bound instances of the same method, and
    # get_func_parameters(__func__) already includes 'self'.
    if inspect.ismethod(func):
        return list(_get_arg_keywords_cached(func.__func__))
    return list(_get_arg_keywords_cached(func))


def _get_command_telemetry(
    _command_func: Callable[..., Any],
    _command_name: str,
    *args: Any,
    _positional_arg_offset: int = 0,
    **kwargs: Any,
) -> Command:
    """Get telemetry information for the given callable and its arguments."""
    arg_keywords = _get_arg_keywords(_command_func)
    self_arg: Any | None = None
    arguments: list[Argument] = []
    is_method = inspect.ismethod(_command_func)
    name = _command_name

    for i, arg in enumerate(args):
        # Offset the recorded position so a decorated method's first real
        # argument lands at position 0, matching a plain-function command that
        # has no leading ``self`` argument (see ``_positional_arg_offset``).
        pos = i - _positional_arg_offset
        if is_method:
            # If func is a method, ignore the first argument (self)
            i += 1  # noqa: PLW2901

        keyword = arg_keywords[i] if len(arg_keywords) > i else f"{i}"
        if keyword == "self":
            self_arg = arg
            continue
        argument = Argument(k=keyword, t=_get_type_name(arg), p=pos)

        arg_metadata = _get_arg_metadata(arg)
        if arg_metadata:
            argument.m = arg_metadata
        arguments.append(argument)
    for kwarg, kwarg_value in kwargs.items():
        argument = Argument(k=kwarg, t=_get_type_name(kwarg_value))

        arg_metadata = _get_arg_metadata(kwarg_value)
        if arg_metadata:
            argument.m = arg_metadata
        arguments.append(argument)

    top_level_module = _get_top_level_module(_command_func)
    if top_level_module != "streamlit":
        # If the gather_metrics decorator is used outside of streamlit library
        # we enforce a prefix to be added to the tracked command:
        name = f"external:{top_level_module}:{name}"

    if (
        name == "create_instance"
        and self_arg
        and hasattr(self_arg, "name")
        and self_arg.name
    ):
        name = f"component:{self_arg.name}"

    if name == "_bidi_component" and len(args) > 1 and isinstance(args[1], str):
        # Bound DeltaGenerator methods always receive `self` as args[0], so args[1]
        # is the user-supplied component name.
        component_name = args[1]
        name = f"component_v2:{component_name}"

    return Command(name=name, args=arguments)


def to_microseconds(seconds: float) -> int:
    """Convert seconds into microseconds."""
    return int(seconds * 1_000_000)


class CpuClocks(NamedTuple):
    """CPU clock readings, in seconds."""

    thread: float
    process: float


def read_cpu_clocks() -> CpuClocks | None:
    """Read the calling thread's and the process's CPU clocks, or return None if
    either can't be read.
    """
    thread = read_thread_cpu_time()
    if thread is None:
        return None
    try:
        process = time.process_time()
    except Exception as ex:
        _LOGGER.debug("Failed to read the process CPU clock", exc_info=ex)
        return None
    return CpuClocks(thread, process)


def _is_streamlit_import_module(module: str) -> bool:
    """Return whether an import namespace is relevant to Streamlit internals."""
    return any(
        module == prefix or module.startswith(f"{prefix}.")
        for prefix in _STREAMLIT_IMPORT_MODULE_PREFIXES
    )


def _is_command_argument_error(exc: TypeError) -> bool:
    """Return whether Python raised ``exc`` binding a tracked command's arguments.

    Python raises argument-binding failures in the caller's frame. When the
    innermost frame is the ``gather_metrics`` wrapper, the call targeted a
    Streamlit command, not an app or third-party function whose parameter
    names must stay out of telemetry.
    """
    tb = exc.__traceback__
    if tb is None:
        return False
    while tb.tb_next is not None:
        tb = tb.tb_next
    return tb.tb_frame.f_code.co_qualname == _COMMAND_WRAPPER_QUALNAME


def _import_error_module(exc: ImportError) -> str | None:
    """Return the module name that failed to import, or ``None`` if unknown."""
    module = getattr(exc, "name", None)
    if isinstance(module, str) and module:
        return module
    msg = str(exc)
    match = (
        _NO_MODULE_RE.search(msg)
        or _CANNOT_IMPORT_FROM_RE.search(msg)
        or _MISSING_OPTIONAL_DEPENDENCY_RE.search(msg)
        or _NUMPY_C_API_IMPORT_RE.search(msg)
        or _STYLER_REQUIRES_MODULE_RE.fullmatch(msg)
    )
    if match:
        return match.group(1)
    # Code that re-raises a failed import as a new ``ImportError`` without a
    # name (``raise ImportError(...) from err``) keeps the module on the cause.
    cause = exc.__cause__
    if isinstance(cause, ImportError) and isinstance(cause.name, str) and cause.name:
        return cause.name
    return None


def format_uncaught_exception(exc: BaseException) -> str:
    """Return a page-profile label for an uncaught exception.

    Uses the exception type name, appending a short suffix when a stable
    category is known:

    - ``TypeError`` from calling a Streamlit command with an unexpected keyword
      argument → ``"TypeError:<param>"``, or without a required argument
      → ``"TypeError:missing:<param>"``. Argument errors of other functions
      stay unsuffixed because app and third-party code define those names.
    - allowlisted ``ImportError`` / ``ModuleNotFoundError``
      → ``"<Type>:<module>"``. The module comes from the exception's ``name``,
      its message (including pandas optional-dependency and NumPy C-API
      errors), or the ``name`` of the ``ImportError`` it was raised from.
    - missing top-level ``streamlit`` attributes → ``"AttributeError:<attribute>"``
    - ``LocalizableStreamlitException`` with a ``parameter`` kwarg
      → ``"<Type>:<parameter>"``
    - ``StreamlitAPIException`` with ``error_id`` (when there is no
      ``parameter``) → ``"<Type>:<error_id>"``

    Does not append user values such as widget keys or file paths.
    Enrichment failures are swallowed so telemetry cannot interrupt script
    execution or drop the page-profile payload.
    """
    name = type(exc).__name__
    with contextlib.suppress(Exception):
        if isinstance(exc, TypeError):
            if _is_command_argument_error(exc):
                msg = str(exc)
                match = _UNEXPECTED_KWARG_RE.search(msg)
                if match:
                    return f"{name}:{match.group(1)}"
                match = _MISSING_ARG_RE.search(msg)
                if match:
                    return f"{name}:missing:{match.group(1)}"
        elif isinstance(exc, ImportError):
            module = _import_error_module(exc)
            if module and _is_streamlit_import_module(module):
                return f"{name}:{module}"
        elif isinstance(exc, AttributeError):
            attribute = getattr(exc, "name", None)
            obj = getattr(exc, "obj", None)
            if (
                obj is sys.modules.get("streamlit")
                and isinstance(attribute, str)
                and attribute
            ):
                return f"{name}:{attribute}"
            if obj is None and attribute is None:
                match = _STREAMLIT_ATTRIBUTE_RE.fullmatch(str(exc))
                if match:
                    return f"{name}:{match.group(1)}"
        elif isinstance(exc, StreamlitAPIException):
            if isinstance(exc, LocalizableStreamlitException):
                parameter = exc.exec_kwargs.get("parameter")
                if isinstance(parameter, str) and parameter:
                    return f"{name}:{parameter}"
            error_id = exc.error_id
            if isinstance(error_id, str) and error_id:
                return f"{name}:{error_id}"
    return name


F = TypeVar("F", bound=Callable[..., Any])


def _record_command_time(
    ctx: ScriptRunContext | None,
    command_telemetry: Command,
    seconds: float,
    *,
    is_command_listed: bool,
    cpu_start: float | None,
) -> None:
    """Set a tracked command's time, and report it if the command is listed.

    Adds the time, and the CPU time since ``cpu_start``, to the calling
    thread's stats. On a parallel fragment worker those stats belong to the
    fragment run, which is how that run's command times are totaled. A recorded
    cached call open on the thread also leaves the time out of its cache times.
    """
    try:
        command_telemetry.time = to_microseconds(seconds)
        if ctx is None or not is_command_listed:
            return
        stats = ctx.shared.stats.current_thread_stats()
        stats.command_time += seconds
        stats.cache.record_tracked_command_time(seconds)
        cpu_end = read_thread_cpu_time()
        # A missing reading marks the thread's command CPU time as missing,
        # which leaves the run's CPU fields unset.
        if cpu_start is None or cpu_end is None:
            stats.command_cpu_time = None
        elif stats.command_cpu_time is not None:
            stats.command_cpu_time += cpu_end - cpu_start
    except Exception as ex:
        # This runs after the command returns or raises RerunException, so
        # telemetry must never replace its result.
        _LOGGER.debug("Failed to record command time", exc_info=ex)


@overload
def gather_metrics(
    name: str,
    func: F,
    *,
    _positional_arg_offset: int = 0,
) -> F: ...


@overload
def gather_metrics(
    name: str,
    func: None = None,
    *,
    _positional_arg_offset: int = 0,
) -> Callable[[F], F]: ...


def gather_metrics(
    name: str,
    func: F | None = None,
    *,
    _positional_arg_offset: int = 0,
) -> Callable[[F], F] | F:
    """Function decorator to add telemetry tracking to commands.

    Parameters
    ----------
    name : str
        The name to use for telemetry tracking.
    func : callable or None
        The function to track for telemetry. If ``None`` (default), returns a
        decorator that can be applied to a function.
    _positional_arg_offset : int
        How many leading positional arguments to skip when assigning recorded
        position indexes. The arguments are still tracked; only their stored
        position (``p``) is shifted. Set this to ``1`` when decorating a method
        (such as a class ``__init__``) so that its first real argument is
        recorded at position ``0``, matching an equivalent plain-function
        command.

    Examples
    --------
    >>> @st.gather_metrics("my_command")
    ... def my_command(url):
    ...     return url
    """

    if not name:
        _LOGGER.warning("gather_metrics: name is empty")
        name = "undefined"

    if func is None:
        # Support passing the params via function decorator
        def wrapper(f: F) -> F:
            return gather_metrics(
                name=name,
                func=f,
                _positional_arg_offset=_positional_arg_offset,
            )

        return wrapper
    # To make mypy type narrow F | None -> F
    non_optional_func = func

    @wraps(non_optional_func)
    def wrapped_func(*args: Any, **kwargs: Any) -> Any:
        from timeit import default_timer as timer

        exec_start = timer()
        ctx = get_script_run_ctx(suppress_warning=True)

        thread_state: FragmentThreadState | None = None
        if ctx is not None and ctx.gather_usage_stats:
            # Skip tracking rather than raise into user code when this thread
            # has a ScriptRunContext but no ThreadState.
            with contextlib.suppress(RuntimeError):
                thread_state = ThreadState.get()

        # Fast path: skip building telemetry once the list is full. This check is
        # not atomic with track_command(), which enforces the exact cap.
        tracking_activated = (
            ctx is not None
            and thread_state is not None
            and not thread_state.command_tracking_deactivated
            and ctx.shared.tracked_commands_count < _MAX_TRACKED_COMMANDS
        )

        command_telemetry: Command | None = None
        # Only the command that deactivated tracking may restore it, so nested
        # commands cannot reactivate tracking for an outer command.
        has_set_command_tracking_deactivated = False
        is_command_listed = False

        if ctx and tracking_activated:
            try:
                command_telemetry = _get_command_telemetry(
                    non_optional_func,
                    name,
                    *args,
                    _positional_arg_offset=_positional_arg_offset,
                    **kwargs,
                )

                is_command_listed = ctx.shared.track_command(
                    command_telemetry,
                    max_per_command=_MAX_TRACKED_PER_COMMAND,
                    max_total=_MAX_TRACKED_COMMANDS,
                )
                # Deactivate tracking to prevent calls inside already tracked commands
                ThreadState.update(
                    command_tracking_deactivated=True,
                    in_listed_command=is_command_listed,
                )
                has_set_command_tracking_deactivated = True
            except Exception as ex:
                # Always capture all exceptions since we want to make sure that
                # the telemetry never causes any issues.
                _LOGGER.debug("Failed to collect command telemetry", exc_info=ex)
        cpu_start = read_thread_cpu_time() if is_command_listed else None
        try:
            result = non_optional_func(*args, **kwargs)
        except RerunException:
            # Duplicated from below, because static analysis tools get confused
            # by deferring the rethrow.
            if tracking_activated and command_telemetry:
                _record_command_time(
                    ctx,
                    command_telemetry,
                    timer() - exec_start,
                    is_command_listed=is_command_listed,
                    cpu_start=cpu_start,
                )
            raise
        finally:
            if has_set_command_tracking_deactivated:
                ThreadState.update(
                    command_tracking_deactivated=False, in_listed_command=False
                )

        if tracking_activated and command_telemetry:
            # Set the execution time to the measured value
            _record_command_time(
                ctx,
                command_telemetry,
                timer() - exec_start,
                is_command_listed=is_command_listed,
                cpu_start=cpu_start,
            )

        return result

    with contextlib.suppress(AttributeError, NameError):
        # Make this a well-behaved decorator by preserving important function
        # attributes.
        # NameError: Python 3.14 PEP 649 deferred annotation evaluation can raise
        # NameError for TYPE_CHECKING-only imports in inspect.signature()
        wrapped_func.__dict__.update(non_optional_func.__dict__)
        wrapped_func.__signature__ = inspect.signature(non_optional_func)  # type: ignore
    return cast("F", wrapped_func)


def _copy_cache_totals(run_totals: RunCacheTotals, cache_usage: CacheUsage) -> None:
    recorded = False
    for totals, usage in (
        (run_totals.cache_data, cache_usage.cache_data),
        (run_totals.cache_resource, cache_usage.cache_resource),
    ):
        if totals.calls == 0:
            continue
        recorded = True
        usage.hits = totals.hits
        usage.misses = totals.misses
        usage.stale_hits = totals.stale_hits
        usage.expired_misses = totals.expired_misses
        usage.evicted_misses = totals.evicted_misses
        usage.compute_time = to_microseconds(totals.compute_time)
        usage.wait_time = to_microseconds(totals.wait_time)
        usage.overhead_time = to_microseconds(totals.overhead_time)
        usage.evicted_miss_compute_time = to_microseconds(
            totals.evicted_miss_compute_time
        )
        if totals.expired_misses:
            usage.expired_miss_compute_time_by_staleness.extend(
                to_microseconds(seconds)
                for seconds in totals.expired_miss_compute_time_by_staleness
            )
        usage.longest_compute_time = to_microseconds(totals.longest_compute_time)
    if recorded:
        cache_usage.time = to_microseconds(run_totals.time)


def _fill_cache_usage(
    page_profile: PageProfile, ctx: ScriptRunContext, now: float
) -> None:
    """Copy the run's cached-call totals onto the profile."""
    totals = RunCacheTotals.combine(
        (stats.cache for stats in ctx.shared.stats.all_thread_stats()), now
    )
    _copy_cache_totals(totals, page_profile.cache_usage)


def _sum_if_all_set(values: Iterable[float | None]) -> float | None:
    """Return the sum of ``values``, or None if any of them is None."""
    total = 0.0
    for value in values:
        if value is None:
            return None
        total += value
    return total


def _fill_query_usage(page_profile: PageProfile, ctx: ScriptRunContext) -> None:
    """Copy the run's query totals onto the profile."""
    totals = QueryTotals()
    for stats in ctx.shared.stats.all_thread_stats():
        totals.add(stats.query)
    if totals.queries == 0:
        return
    usage = page_profile.query_usage
    usage.queries = totals.queries
    usage.time = to_microseconds(totals.time)
    usage.time_in_cache = to_microseconds(totals.time_in_cache)
    usage.time_in_commands = to_microseconds(totals.time_in_commands)
    usage.longest_time = to_microseconds(totals.longest_time)


def _fill_snowflake_queries(page_profile: PageProfile, ctx: ScriptRunContext) -> None:
    """Copy the run's Snowflake queries onto the profile."""
    queries, dropped = ctx.shared.stats.snowflake_queries.snapshot()
    if not queries and not dropped:
        return
    snowflake_queries = page_profile.snowflake_queries
    for query in queries:
        entry = snowflake_queries.queries.add(
            query_id=query.query_id,
            run_location=query.run_location,
            in_cache=query.in_cache,
            in_command=query.in_command,
        )
        for file_hash, line in query.app_frames:
            entry.app_frames.add(file_hash=file_hash, line=line)
    snowflake_queries.dropped = dropped


def _fill_fragment_rerun(page_profile: PageProfile, ctx: ScriptRunContext) -> None:
    """Copy the IDs of the fragments that this run reran onto the profile."""
    fragment_ids = ctx.shared.fragment_rerun_ids
    if not fragment_ids:
        return
    fragment_rerun = page_profile.fragment_rerun
    fragment_rerun.fragment_ids.extend(fragment_ids[:_MAX_FRAGMENT_RERUN_IDS])
    fragment_rerun.dropped = max(0, len(fragment_ids) - _MAX_FRAGMENT_RERUN_IDS)


def _set_parallel_fragment_run_times(
    entry: ParallelFragmentRun,
    exec_time: float,
    command_time: float,
    cpu_time: float | None,
    cache: RunCacheTotals,
    queries: QueryTotals,
) -> None:
    entry.exec_time = to_microseconds(exec_time)
    entry.command_time = to_microseconds(command_time)
    if cpu_time is not None:
        entry.cpu_time = to_microseconds(cpu_time)
    entry.cache_time = to_microseconds(cache.time)
    entry.query_time = to_microseconds(queries.time)
    entry.query_time_in_cache = to_microseconds(queries.time_in_cache)
    entry.query_time_in_commands = to_microseconds(queries.time_in_commands)
    entry.longest_query_time = to_microseconds(queries.longest_time)


def _fill_parallel_fragment_usage(
    page_profile: PageProfile, ctx: ScriptRunContext, run_start: float, now: float
) -> None:
    """Copy the times of the run's parallel fragments onto the profile.

    ``run_start`` and ``now`` are ``time.perf_counter()`` values: when the script
    run started, and when the profile is built.
    """
    fragment_stats = ctx.shared.parallel_fragments
    runs = fragment_stats.runs
    if not runs:
        return
    usage = page_profile.parallel_fragment_usage
    usage.run_count = len(runs)
    usage.wait_time = to_microseconds(fragment_stats.wait_time)

    all_runs_cache = RunCacheTotals()
    overflow_exec_time = 0.0
    overflow_command_time = 0.0
    overflow_cache = RunCacheTotals()
    overflow_queries = QueryTotals()
    for index, run in enumerate(runs):
        run_cache = RunCacheTotals()
        run.stats.cache.add_to(run_cache, now)
        all_runs_cache.add(run_cache)
        run_queries = run.stats.query
        exec_time = (run.end if run.end is not None else now) - run.start
        command_time = run.stats.command_time
        if index < _MAX_PARALLEL_FRAGMENT_RUNS:
            entry = usage.runs.add(
                start_time=to_microseconds(run.start - run_start),
                fragment_id=run.fragment_id,
            )
            _set_parallel_fragment_run_times(
                entry, exec_time, command_time, run.cpu_time, run_cache, run_queries
            )
        else:
            overflow_exec_time += exec_time
            overflow_command_time += command_time
            overflow_cache.add(run_cache)
            overflow_queries.add(run_queries)
    if len(runs) > _MAX_PARALLEL_FRAGMENT_RUNS:
        _set_parallel_fragment_run_times(
            usage.overflow,
            overflow_exec_time,
            overflow_command_time,
            _sum_if_all_set(run.cpu_time for run in runs[_MAX_PARALLEL_FRAGMENT_RUNS:]),
            overflow_cache,
            overflow_queries,
        )
    _copy_cache_totals(all_runs_cache, usage.cache_usage)
    # The page-level longest times include the fragment workers, and the main
    # script's longest can't be recovered from them, so take the max over every
    # other thread. A thread a fragment attaches has its own stats, so it counts
    # toward the main script.
    fragment_stat_ids = {id(run.stats) for run in runs}
    main_cache_data_longest = 0.0
    main_cache_resource_longest = 0.0
    main_query_longest = 0.0
    for stats in ctx.shared.stats.all_thread_stats():
        if id(stats) in fragment_stat_ids:
            continue
        main_cache_data_longest = max(
            main_cache_data_longest, stats.cache.cache_data.longest_compute_time
        )
        main_cache_resource_longest = max(
            main_cache_resource_longest,
            stats.cache.cache_resource.longest_compute_time,
        )
        main_query_longest = max(main_query_longest, stats.query.longest_time)
    usage.main_cache_data_longest_compute_time = to_microseconds(
        main_cache_data_longest
    )
    usage.main_cache_resource_longest_compute_time = to_microseconds(
        main_cache_resource_longest
    )
    usage.main_longest_query_time = to_microseconds(main_query_longest)


def _fill_cpu_times(
    page_profile: PageProfile,
    ctx: ScriptRunContext,
    cpu_start: CpuClocks,
    cpu_end: CpuClocks | None,
) -> None:
    """Set the run's CPU fields from ``cpu_start`` to ``cpu_end``.

    Must run on the script thread, because it reads that thread's command
    stats. ``command_cpu_time`` counts only commands on the script thread and
    in parallel fragment runs, because only those threads' CPU time is in
    ``script_cpu_time`` or ``parallel_fragment_cpu_time``. Leaves the fields all
    unset if any CPU time they add up is missing, because a clock read failed
    or a parallel fragment run hadn't finished.
    """
    runs = ctx.shared.parallel_fragments.runs
    command_cpu_time = _sum_if_all_set(
        [
            ctx.shared.stats.current_thread_stats().command_cpu_time,
            *(run.stats.command_cpu_time for run in runs),
        ]
    )
    parallel_fragment_cpu_time = _sum_if_all_set(run.cpu_time for run in runs)
    if (
        cpu_end is None
        or command_cpu_time is None
        or parallel_fragment_cpu_time is None
    ):
        return
    page_profile.script_cpu_time = to_microseconds(cpu_end.thread - cpu_start.thread)
    page_profile.command_cpu_time = to_microseconds(command_cpu_time)
    page_profile.parallel_fragment_cpu_time = to_microseconds(
        parallel_fragment_cpu_time
    )
    page_profile.process_cpu_time = to_microseconds(cpu_end.process - cpu_start.process)


def create_page_profile_message(
    commands: Sequence[Command],
    exec_time: int,
    prep_time: int,
    uncaught_exception: str | None = None,
    *,
    server_uptime_seconds: int | None = None,
    run_start: float | None = None,
    cpu_start: CpuClocks | None = None,
    cpu_end: CpuClocks | None = None,
) -> ForwardMsg:
    """Create and return the full PageProfile ForwardMsg.

    ``run_start`` is the ``time.perf_counter()`` value when the script run
    started. Without it, the profile has no ``parallel_fragment_usage``.
    ``cpu_start`` and ``cpu_end`` hold the CPU clocks read on the script thread
    when prep ended and when ``exec_time`` was measured. Without ``cpu_start``,
    the profile has no CPU times. With it, this must run on the script thread.
    """
    msg = ForwardMsg()
    page_profile = msg.page_profile

    page_profile.commands.extend(commands)
    page_profile.exec_time = exec_time
    page_profile.prep_time = prep_time

    page_profile.headless = config.get_option("server.headless")

    # Include the server mode for metrics tracking
    if config._server_mode:
        page_profile.server_mode = config._server_mode

    agent_usage.fill_page_profile(page_profile)

    # Collect all config options that have been manually set
    config_options: set[str] = set()
    if config._config_options:
        for option_name in config._config_options:
            if not config.is_manually_set(option_name):
                # We only care about manually defined options
                continue

            config_option = config._config_options[option_name]
            config_options.add(
                f"{option_name}:default" if config_option.is_default else option_name
            )

    page_profile.config.extend(config_options)

    # Check the predefined set of modules for attribution
    attributions: set[str] = {
        attribution
        for attribution in _ATTRIBUTIONS_TO_CHECK
        if attribution in sys.modules
    }

    page_profile.os = str(sys.platform)
    page_profile.timezone = str(time.tzname)
    page_profile.attributions.extend(attributions)

    if uncaught_exception:
        page_profile.uncaught_exception = uncaught_exception

    app_dir: str | None = None
    if ctx := get_script_run_ctx():
        page_profile.is_fragment_run = bool(ctx.fragment_ids_this_run)
        if ctx.main_script_path:
            app_dir = os.path.dirname(ctx.main_script_path)

    if server_uptime_seconds is not None:
        page_profile.server_uptime_seconds = server_uptime_seconds
    if ctx is not None:
        now = time.perf_counter()
        page_profile.arrow_bytes = sum(
            stats.arrow_bytes for stats in ctx.shared.stats.all_thread_stats()
        )
        _fill_cache_usage(page_profile, ctx, now)
        _fill_query_usage(page_profile, ctx)
        _fill_snowflake_queries(page_profile, ctx)
        _fill_fragment_rerun(page_profile, ctx)
        if run_start is not None:
            _fill_parallel_fragment_usage(page_profile, ctx, run_start, now)
        if cpu_start is not None:
            _fill_cpu_times(page_profile, ctx, cpu_start, cpu_end)

    # Skill/agent detection lives in ``streamlit.web.skills`` (co-located with
    # the installer it must stay aligned with); imported lazily to avoid a
    # module-load dependency from runtime onto web.
    from streamlit.web import skills

    page_profile.installed_skills.extend(skills.detect_installed_skills(app_dir))
    page_profile.installed_agents.extend(skills.detect_installed_agents())

    return msg
