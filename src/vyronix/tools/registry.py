"""Deterministic typed tool registry with Pydantic parameter validation."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, get_type_hints

from pydantic import BaseModel, ConfigDict, Field, create_model


class RiskTier(IntEnum):
    """Risk classifications from the VYRONIX Permission Matrix."""

    LEVEL_0 = 0  # Public & informational
    LEVEL_1 = 1  # Authenticated read-only & telemetry
    LEVEL_2 = 2  # Reversible OS actions
    LEVEL_3 = 3  # Sensitive / irreversible (requires explicit approval)
    LEVEL_4 = 4  # Administrative / security critical (requires approval + PIN)


@dataclass(frozen=True)
class ToolSpec:
    """Immutable metadata and schema specification for a registered deterministic tool."""

    name: str
    description: str
    category: str
    risk_level: RiskTier
    requires_voice_auth: bool
    requires_explicit_approval: bool
    reversible: bool
    parameter_model: type[BaseModel]
    parameters_schema: dict[str, Any]
    handler: Callable[..., Any]
    is_async: bool

    def to_public_dict(self) -> dict[str, Any]:
        """Serialize tool metadata safely for UI inspection and planner schemas."""
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "risk_level": int(self.risk_level),
            "risk_label": self.risk_level.name,
            "requires_voice_auth": self.requires_voice_auth,
            "requires_explicit_approval": self.requires_explicit_approval,
            "reversible": self.reversible,
            "parameters_schema": self.parameters_schema,
        }


def _build_parameter_model(func: Callable[..., Any], tool_name: str) -> type[BaseModel]:
    """Synthesize a strict Pydantic model (extra='forbid') from function type hints."""
    sig = inspect.signature(func)
    # Keep Annotated constraints such as strict types and numeric limits.
    hints = get_type_hints(func, include_extras=True)
    fields: dict[str, Any] = {}

    for param_name, param in sig.parameters.items():
        if param_name in {"self", "cls", "context"}:
            continue
        annotation = hints.get(param_name, Any)
        if param.default is inspect.Parameter.empty:
            fields[param_name] = (annotation, Field(...))
        else:
            fields[param_name] = (annotation, Field(default=param.default))

    safe_model_name = "".join(part.capitalize() for part in tool_name.split(".")) + "Params"
    return create_model(
        safe_model_name,
        __config__=ConfigDict(extra="forbid", strict=False),
        **fields,
    )


class ToolRegistry:
    """Controlled registry of deterministic, type-validated automation handlers."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(
        self,
        func: Callable[..., Any],
        *,
        name: str,
        description: str,
        risk_level: RiskTier,
        category: str = "general",
        requires_voice_auth: bool | None = None,
        requires_explicit_approval: bool | None = None,
        reversible: bool | None = None,
    ) -> ToolSpec:
        """Register a deterministic callable into the tool catalog."""
        if not name or "." not in name:
            raise ValueError(f"Tool name '{name}' must follow '<domain>.<action>' convention.")
        if name in self._tools:
            raise ValueError(f"Tool '{name}' is already registered.")

        voice_required = (
            requires_voice_auth
            if requires_voice_auth is not None
            else risk_level >= RiskTier.LEVEL_1
        )
        approval_required = (
            requires_explicit_approval
            if requires_explicit_approval is not None
            else risk_level >= RiskTier.LEVEL_3
        )
        if risk_level >= RiskTier.LEVEL_3 and not approval_required:
            raise ValueError("Level 3 and Level 4 tools MUST require explicit user approval.")

        is_reversible = reversible if reversible is not None else risk_level <= RiskTier.LEVEL_2
        param_model = _build_parameter_model(func, name)
        schema = param_model.model_json_schema()

        spec = ToolSpec(
            name=name,
            description=description.strip(),
            category=category,
            risk_level=risk_level,
            requires_voice_auth=voice_required,
            requires_explicit_approval=approval_required,
            reversible=is_reversible,
            parameter_model=param_model,
            parameters_schema=schema,
            handler=func,
            is_async=inspect.iscoroutinefunction(func),
        )
        self._tools[name] = spec
        return spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def list_tools(self, category: str | None = None) -> list[ToolSpec]:
        tools = list(self._tools.values())
        if category:
            tools = [t for t in tools if t.category == category]
        return sorted(tools, key=lambda t: (int(t.risk_level), t.name))

    def export_schemas(self) -> list[dict[str, Any]]:
        return [spec.to_public_dict() for spec in self.list_tools()]

    def validate_parameters(self, name: str, raw_parameters: dict[str, Any] | None) -> BaseModel:
        """Validate tool inputs against strict Pydantic schema."""
        spec = self._tools.get(name)
        if spec is None:
            raise KeyError(f"Unknown tool '{name}'.")
        return spec.parameter_model.model_validate(raw_parameters or {})

    async def invoke(self, name: str, validated_params: BaseModel) -> Any:
        """Execute a validated handler (should only be called after PermissionManager check)."""
        spec = self._tools.get(name)
        if spec is None:
            raise KeyError(f"Unknown tool '{name}'.")
        kwargs = validated_params.model_dump()
        if spec.is_async:
            return await spec.handler(**kwargs)
        return spec.handler(**kwargs)


default_registry = ToolRegistry()


def deterministic_tool(
    *,
    name: str,
    description: str,
    risk_level: RiskTier,
    category: str = "general",
    requires_voice_auth: bool | None = None,
    requires_explicit_approval: bool | None = None,
    reversible: bool | None = None,
    registry: ToolRegistry | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator registering a deterministic tool into a ToolRegistry."""

    target_registry = registry or default_registry

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        spec = target_registry.register(
            func,
            name=name,
            description=description,
            risk_level=risk_level,
            category=category,
            requires_voice_auth=requires_voice_auth,
            requires_explicit_approval=requires_explicit_approval,
            reversible=reversible,
        )
        func.__tool_spec__ = spec  # type: ignore[attr-defined]
        return func

    return decorator
