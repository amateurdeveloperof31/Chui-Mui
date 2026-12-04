"""Tools: the small, named actions Chui-Mui can take.

A module offers tools through ``ChuiModule.tools()``; the registry keeps them
by name. Every tool says how risky it is, and the permission layer decides
from that whether it may run on its own, must ask first, or must ask every time.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field

from app.core.errors import ChuiError


class ToolError(ChuiError):
    """A tool could not do what was asked. The message goes back to the model."""


class Risk(str, enum.Enum):
    READ = "read"            # looks, changes nothing: may run on its own
    CHANGE = "change"        # creates or edits something: asks first
    DANGEROUS = "dangerous"  # deletes, runs commands, sends data out: asks every time


@dataclass(frozen=True)
class Param:
    type: str                # "string" | "integer" | "boolean"
    description: str
    required: bool = True


_PY_TYPES = {"string": str, "integer": int, "boolean": bool}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    risk: Risk
    run: Callable[[dict], str]
    params: dict[str, Param] = field(default_factory=dict)
    # A plain sentence for the approval prompt, e.g. "Delete report.txt".
    summarise: Callable[[dict], str] | None = None
    # Which kind of job this is ("open", "print", "office", "media"...). The
    # person can switch asking off per kind; dangerous tools always ask.
    job: str = ""
    # Seconds this tool may take (None = the agent's default).
    timeout: float | None = None
    # A tool that is usually a CHANGE can be DANGEROUS for particular
    # arguments (replacing a file that already exists). Always asks then.
    risk_for: Callable[[dict], "Risk"] | None = None
    # Runs before anyone is asked: raise ToolError if the call can't work
    # (missing file, bad page number...). The person is never asked to approve
    # something that was going to fail.
    check: Callable[[dict], None] | None = None

    def risk_of(self, args: dict) -> "Risk":
        if self.risk_for is not None:
            try:
                return self.risk_for(args)
            except Exception:  # noqa: BLE001 - when unsure, be careful
                return Risk.DANGEROUS
        return self.risk

    def schema(self) -> dict:
        """The shape Ollama expects for a tool."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {k: {"type": p.type, "description": p.description} for k, p in self.params.items()},
                    "required": [k for k, p in self.params.items() if p.required],
                },
            },
        }

    def check_args(self, args: object) -> dict:
        """Validate what the model sent. Raises ToolError with a message it can act on."""
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ToolError("The arguments must be an object.")
        clean: dict = {}
        for key, param in self.params.items():
            if key not in args or args[key] in (None, ""):
                if param.required:
                    raise ToolError(f"Missing argument '{key}': {param.description}")
                continue
            value = args[key]
            expected = _PY_TYPES.get(param.type, str)
            if param.type == "integer" and isinstance(value, str) and value.strip().lstrip("-").isdigit():
                value = int(value)
            if isinstance(value, bool) != (param.type == "boolean") or not isinstance(value, expected):
                raise ToolError(f"Argument '{key}' must be a {param.type}.")
            clean[key] = value
        return clean

    def describe(self, args: dict) -> str:
        if self.summarise is not None:
            try:
                return self.summarise(args)
            except Exception:  # noqa: BLE001 - a bad summary must not block the prompt
                pass
        detail = ", ".join(f"{k}={str(v)[:80]}" for k, v in args.items())
        return f"{self.name}({detail})"


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if not tool.name or not tool.name.replace("_", "").isalnum():
            raise ToolError(f"'{tool.name}' is not a valid tool name.")
        if tool.name in self._tools:
            raise ToolError(f"A tool named '{tool.name}' is already registered.")
        self._tools[tool.name] = tool

    def register_all(self, tools) -> None:
        for tool in tools:
            if tool.name not in self._tools:
                self.register(tool)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self._tools.values()]

    def __len__(self) -> int:
        return len(self._tools)
