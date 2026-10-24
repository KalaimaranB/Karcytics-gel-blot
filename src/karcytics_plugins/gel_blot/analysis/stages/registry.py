"""One registry per stage family; every method declares what the UI and the report need.

A method has an ``id`` (saved in workflows), a ``label`` and one-line
``summary`` for the stage panel, the ``citations`` behind it, its
parameters (SDK ``Param``, so the panel builds its form) and a
``describe`` that writes its line of the methods paragraph.
"""

from __future__ import annotations

from typing import Any, Generic, Protocol, TypeVar

from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param, defaults


class Method(Protocol):
    id: str
    label: str
    summary: str
    citations: tuple[str, ...]

    def parameters(self) -> list[Param]: ...

    def describe(self, params: dict[str, Any]) -> MethodStep: ...


M = TypeVar("M", bound=Method)


class Registry(Generic[M]):
    """The methods of one family, in registration order; the first registered is the default."""

    def __init__(self, family: str) -> None:
        self.family = family
        self._methods: dict[str, M] = {}

    def register(self, method: M) -> M:
        if method.id in self._methods:
            raise ValueError(f"{self.family} method {method.id!r} is already registered")
        self._methods[method.id] = method
        return method

    def get(self, method_id: str | None) -> M:
        """The method `method_id`, or the default for None or an id no longer offered."""
        if method_id in self._methods:
            return self._methods[method_id]  # type: ignore[index]  # checked by `in` above
        return self.default

    @property
    def default(self) -> M:
        return next(iter(self._methods.values()))

    def methods(self) -> list[M]:
        return list(self._methods.values())

    def params(self, method_id: str | None, values: dict[str, Any] | None = None) -> dict[str, Any]:
        """The method's defaults, overridden by `values` it declares."""
        out = defaults(self.get(method_id).parameters())
        out.update({k: v for k, v in (values or {}).items() if k in out})
        return out
