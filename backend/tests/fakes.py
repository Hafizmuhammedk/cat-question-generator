"""Test doubles shared across the test suite."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from pydantic import BaseModel

Response = BaseModel | Callable[[str], BaseModel]


@dataclass
class FakeLLM:
    """Returns scripted structured outputs keyed by schema, and records every prompt."""

    responses: Mapping[type[BaseModel], Response]
    name: str = "fake:scripted"
    calls: list[tuple[str, str, float]] = field(default_factory=list)

    def generate(self, prompt: str, schema: type[BaseModel], *, temperature: float = 0.0):
        self.calls.append((schema.__name__, prompt, temperature))
        response = self.responses[schema]
        value = response(prompt) if callable(response) else response
        assert isinstance(value, schema), f"scripted {type(value).__name__}, wanted {schema}"
        return value

    def prompts_for(self, schema: type[BaseModel]) -> list[str]:
        return [prompt for name, prompt, _ in self.calls if name == schema.__name__]
