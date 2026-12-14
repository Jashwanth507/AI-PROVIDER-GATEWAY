"""Provider registry with explicit LIVE/MOCK separation.

No module-level registry exists: instances are built by the FastAPI dependency
(one per request) so tests cannot leak registrations into each other.
"""

from collections.abc import Iterable

from app.providers.base import BaseProvider, ProviderKind


class UnknownProviderError(LookupError):
    def __init__(self, name: str) -> None:
        super().__init__(f"Unknown provider: {name}")
        self.name = name


class DuplicateProviderError(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"Provider already registered: {name}")
        self.name = name


class ProviderRegistry:
    def __init__(self, providers: Iterable[BaseProvider] = ()) -> None:
        self._providers: dict[str, BaseProvider] = {}
        for provider in providers:
            self.register(provider)

    def register(self, provider: BaseProvider, *, replace: bool = False) -> None:
        """Register an adapter. ``replace=True`` is for tests only."""
        name = provider.provider_name
        if name in self._providers and not replace:
            raise DuplicateProviderError(name)
        self._providers[name] = provider

    def get(self, name: str) -> BaseProvider:
        try:
            return self._providers[name]
        except KeyError as exc:
            raise UnknownProviderError(name) from exc

    def is_registered(self, name: str) -> bool:
        return name in self._providers

    def is_configured(self, name: str) -> bool:
        return self.is_registered(name) and self.get(name).is_configured()

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers))

    def describe(self) -> dict[str, dict[str, object]]:
        return {
            name: {
                "kind": self._providers[name].provider_kind.value,
                "configured": self._providers[name].is_configured(),
                "supports_streaming": self._providers[name].supports_streaming,
            }
            for name in self.names()
        }

    def available(self) -> tuple[str, ...]:
        return tuple(
            name for name in self.names() if self._providers[name].is_configured()
        )


__all__ = [
    "DuplicateProviderError",
    "ProviderKind",
    "ProviderRegistry",
    "UnknownProviderError",
]
