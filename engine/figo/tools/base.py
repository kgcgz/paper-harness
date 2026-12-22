"""Tool declarations derived from typed Python functions and methods.

A tool is a callable plus a pydantic model of its arguments. The model is
generated from the signature, and Google-style docstrings supply the tool and
parameter descriptions, so one declaration serves every planner backend
(pi through its bridge) without duplication.
"""

from __future__ import annotations

import inspect
import json
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Annotated, Any, get_type_hints

from pydantic import BaseModel, ConfigDict, Field, create_model

#: Upper bound on the JSON text of one tool result sent to a model; images are
#: sent separately and do not count.
MAX_TOOL_TEXT_CHARS = 60_000

#: Google-style docstring section headers, and ``name (type): description``
#: entries inside ``Args``.
_SECTION = re.compile(
    r"^\s*(Args|Arguments|Returns|Raises|Yields|Examples?|Notes?|Attributes):\s*$"
)
_ARG_LINE = re.compile(r"^\s*\**(\w+)\s*(?:\(([^)]*)\))?\s*:\s*(.*)$")


@dataclass
class ToolResult:
    """Tool payload plus PNG images. Errors live under the payload's ``error`` key.

    Planners send ``data`` to the model as JSON text (:meth:`to_text`) and each
    image as a separate PNG image block.
    """

    data: dict[str, Any] = field(default_factory=dict)
    images: list[bytes] = field(default_factory=list)

    @property
    def is_error(self) -> bool:
        """Whether the payload reports an error."""
        return self.data.get("error") is not None

    def to_text(self) -> str:
        """Encode the payload as JSON text for the model, truncating very large payloads."""
        text = json.dumps(
            self.data, indent=2, ensure_ascii=False, allow_nan=False, default=str
        )
        if len(text) <= MAX_TOOL_TEXT_CHARS:
            return text
        # The cut text is no longer valid JSON; the marker tells the model so.
        suffix = "\n[truncated]"
        return text[: MAX_TOOL_TEXT_CHARS - len(suffix)] + suffix


def tool_error(code: str, message: str, **details: Any) -> ToolResult:
    """Build a structured error result with a stable code and a readable message."""
    return ToolResult(
        data={"error": {"code": code, "message": message, **details}, "success": False}
    )


@dataclass(frozen=True)
class Tool:
    """A callable tool and the argument model the toolkit validates against.

    Accessing a tool through an instance binds the handler to that instance, so
    ``@tool`` works on methods. ``readonly`` tools may run concurrently and do
    not trigger the toolkit's post-call observation; other tools run
    exclusively and are followed by an observation of the new state.
    """

    name: str
    description: str
    #: Pydantic model of the model-facing arguments (see :func:`_declare`).
    args_model: type[BaseModel]
    handler: Callable[..., ToolResult]
    readonly: bool = False
    #: Declared on a class and not yet bound to an instance. Such a tool would
    #: be called without ``self``, so ``Toolkit.add_tool`` refuses it.
    unbound_method: bool = False

    @property
    def input_schema(self) -> dict[str, Any]:
        """JSON Schema of the arguments, without pydantic's generated titles."""
        return _strip_titles(_inline_refs(self.args_model.model_json_schema()))

    def __get__(self, instance: Any, owner: type | None = None) -> Tool:
        if instance is None:
            return self
        return replace(
            self, handler=self.handler.__get__(instance, owner), unbound_method=False
        )

    def __call__(self, *args: Any, **kwargs: Any) -> ToolResult:
        return self.handler(*args, **kwargs)


def tool(
    function: Callable[..., ToolResult] | None = None,
    /,
    *,
    name: str | None = None,
    readonly: bool = False,
    exclude: tuple[str, ...] = (),
) -> Any:
    """Declare a tool from a typed function or instance method.

    Every model-facing parameter needs a type annotation; parameters without a
    default are required. ``exclude`` names parameters supplied by the caller
    (bound resources) rather than the model. Use ``Annotated[..., Field(...)]``
    for constraints such as ``ge``/``le``.

    Args:
        function: The function when used as a bare ``@tool`` decorator.
        name: Published tool name; defaults to the function name.
        readonly: Allow concurrent calls and skip post-call observation.
        exclude: Parameter names hidden from the model.

    Returns:
        A ``Tool``, or a decorator producing one.
    """
    # Capture the scope applying the decorator (a class body or a function).
    # Annotations are strings under ``from __future__ import annotations``, and
    # this namespace lets ``_declare`` resolve the ones naming local types.
    namespace = dict(sys._getframe(1).f_locals)

    def decorate(handler: Callable[..., ToolResult]) -> Tool:
        return _declare(
            handler, name=name, readonly=readonly, exclude=exclude, namespace=namespace
        )

    return decorate if function is None else decorate(function)


def iter_tools(*owners: Any) -> Iterator[Tool]:
    """Yield the tools declared on modules, classes, or instances, in definition order.

    Tools found on an instance are bound to it.
    """
    for owner in owners:
        cls = owner if isinstance(owner, type) else type(owner)
        members: dict[str, Any] = {}
        # Walk the MRO from ``object`` down to ``cls``: an override replaces the
        # inherited value but keeps its position, so base-class tools come first.
        for base in reversed(cls.__mro__):
            members.update(vars(base))
        if not isinstance(owner, type):
            members.update(getattr(owner, "__dict__", {}))
        for attribute, value in members.items():
            if isinstance(value, Tool):
                yield getattr(owner, attribute)


def _declare(
    function: Callable[..., ToolResult],
    *,
    name: str | None,
    readonly: bool,
    exclude: tuple[str, ...],
    namespace: dict[str, Any],
) -> Tool:
    parameters = list(inspect.signature(function).parameters.values())
    # A leading ``self`` marks a method; ``Tool.__get__`` binds it later.
    unbound_method = bool(parameters) and parameters[0].name == "self"
    if unbound_method:
        parameters = parameters[1:]
    parameters = [p for p in parameters if p.name not in exclude]
    for parameter in parameters:
        if parameter.kind not in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            raise TypeError(f"tool parameter {parameter.name!r} must accept a keyword")
        if parameter.annotation is inspect.Parameter.empty:
            raise TypeError(
                f"tool parameter {parameter.name!r} needs a type annotation"
            )

    # Resolve only model-facing annotations; return annotations and excluded
    # resources may reference optional imports.
    hints = get_type_hints(
        SimpleNamespace(__annotations__={p.name: p.annotation for p in parameters}),
        globalns=function.__globals__,
        localns=namespace,
        include_extras=True,
    )
    summary, arg_docs = _parse_docstring(function.__doc__)
    fields: dict[str, Any] = {}
    for parameter in parameters:
        annotation = hints[parameter.name]
        # Descriptions from ``Args`` become part of the JSON Schema planners publish.
        if description := arg_docs.get(parameter.name):
            annotation = Annotated[annotation, Field(description=description)]
        default = (
            ... if parameter.default is inspect.Parameter.empty else parameter.default
        )
        fields[parameter.name] = (annotation, default)
    # Unknown argument names are errors rather than silently dropped, and NaN and
    # infinity are rejected. ``Toolkit.execute_tool`` also validates in strict
    # mode, so strings are never coerced into numbers or booleans.
    args_model = create_model(
        f"{function.__name__}_arguments",
        __config__=ConfigDict(extra="forbid", allow_inf_nan=False),
        **fields,
    )
    return Tool(
        name=name or function.__name__,
        description=summary,
        args_model=args_model,
        handler=function,
        readonly=readonly,
        unbound_method=unbound_method,
    )


def _parse_docstring(docstring: str | None) -> tuple[str, dict[str, str]]:
    """Split a Google-style docstring into its summary and per-argument descriptions.

    The summary is everything before the first section header; it becomes the
    tool description. Inside ``Args``, a ``name: description`` line starts a new
    entry unless it is indented deeper than the previous entry; other lines
    continue the current entry.
    """
    lines = inspect.cleandoc(docstring or "").splitlines()
    summary: list[str] = []
    arguments: dict[str, str] = {}
    section: str | None = None
    current: str | None = None
    argument_indent: int | None = None
    for line in lines:
        if match := _SECTION.match(line):
            section, current, argument_indent = match.group(1), None, None
            continue
        if section is None:
            summary.append(line)
            continue
        if section not in ("Args", "Arguments") or not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        match = _ARG_LINE.match(line)
        if match and (argument_indent is None or indent <= argument_indent):
            argument_indent = indent
            current = name = match.group(1)
            arguments[name] = match.group(3).strip()
        elif current is not None:
            arguments[current] = f"{arguments[current]} {line.strip()}".strip()
    return "\n".join(summary).strip(), arguments


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace each ``$ref`` to ``$defs`` with the definition itself.

    Some relays and models do not resolve references: an agent that sees
    ``items: {"$ref": ...}`` sees no field names, types, or descriptions, and
    guesses (for example ``direction`` sent as a layout name instead of its
    number). Argument models are not recursive, so inlining ends.
    """
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if (ref := node.get("$ref", "")).startswith("#/$defs/"):
                # Keys beside the reference (a field's description) win.
                rest = {k: v for k, v in node.items() if k != "$ref"}
                return {**resolve(defs[ref.removeprefix("#/$defs/")]), **resolve(rest)}
            return {key: resolve(value) for key, value in node.items()}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(schema)


def _strip_titles(schema: Any) -> Any:
    """Drop pydantic's generated ``title`` strings; parameter names stay intact."""
    if isinstance(schema, dict):
        return {
            key: _strip_titles(value)
            for key, value in schema.items()
            if not (key == "title" and isinstance(value, str))
        }
    if isinstance(schema, list):
        return [_strip_titles(item) for item in schema]
    return schema
