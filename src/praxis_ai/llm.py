"""The language model behind one small interface.

Everything that needs a model takes a `Model`. Benchmarks pass an `OllamaModel`.
Tests pass a `ScriptedModel`, which replays fixed replies, so they need no model
and give the same result every time.
"""

import json
from typing import Protocol

import httpx
from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

GENERATION_OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 8192}


class ModelError(RuntimeError):
    """The model could not be reached or returned an unusable response."""


class Model(Protocol):
    name: str

    def chat(
        self,
        messages: list[dict],
        *,
        schema: dict | None = None,
        tools: list[dict] | None = None,
    ) -> dict:
        """Return the assistant message: `content` and, optionally, `tool_calls`.

        `schema` is a JSON Schema that constrains `content`. `tools` are the
        function definitions the model may call.
        """
        ...


class ScriptedModel:
    """Replays replies in order and records every call it receives."""

    name = "scripted"

    def __init__(self, replies: list[dict | str]):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def chat(
        self,
        messages: list[dict],
        *,
        schema: dict | None = None,
        tools: list[dict] | None = None,
    ) -> dict:
        self.calls.append(
            {"messages": [dict(m) for m in messages], "schema": schema, "tools": tools}
        )
        if not self.replies:
            raise ModelError("The scripted model has no replies left.")
        reply = self.replies.pop(0)
        if isinstance(reply, str):
            return {"role": "assistant", "content": reply}
        if "role" in reply:
            return reply
        # Any other dict is shorthand for a JSON reply.
        return {"role": "assistant", "content": json.dumps(reply)}


class ModelSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PRAXIS_MODEL_", env_file=".env", extra="ignore"
    )

    name: str = Field(default="qwen3:4b", min_length=1)
    base_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    timeout_seconds: float = Field(default=300, gt=0)
    # How long Ollama keeps the model in memory after a call. Loading it again
    # takes seconds, which every first call after a pause would pay.
    keep_alive: str = "30m"
    # Whether a reasoning model reasons before a tool call. Unset means yes for
    # a model that can. Some models are as accurate without it and much faster.
    think: bool | None = None


class OllamaModel:
    def __init__(
        self,
        settings: ModelSettings | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        settings = settings or ModelSettings()
        self.name = settings.name
        self.keep_alive = settings.keep_alive
        self.think = settings.think
        self._can_think: bool | None = None
        self.client = httpx.Client(
            base_url=str(settings.base_url),
            timeout=settings.timeout_seconds,
            transport=transport,
        )

    def can_think(self) -> bool:
        """Whether Ollama lists this model as a reasoning model. Asked once."""
        if self._can_think is None:
            try:
                response = self.client.post("api/show", json={"model": self.name})
                response.raise_for_status()
                self._can_think = "thinking" in response.json().get("capabilities", [])
            except (httpx.HTTPError, ValueError) as error:
                raise ModelError(f"{self.name}: {error}") from error
        return self._can_think

    def reasons(self) -> bool:
        """Whether tool calls are made with reasoning: the setting, or else
        whatever the model can do."""
        return self.can_think() if self.think is None else self.think

    def chat(
        self,
        messages: list[dict],
        *,
        schema: dict | None = None,
        tools: list[dict] | None = None,
    ) -> dict:
        payload: dict = {
            "model": self.name,
            "messages": messages,
            "stream": False,
            # Asking a reasoning model to reason puts the reasoning in its own
            # field and keeps it out of `content`. Schema-constrained replies
            # need no reasoning.
            "think": bool(tools) and self.reasons(),
            "options": GENERATION_OPTIONS,
            "keep_alive": self.keep_alive,
        }
        if schema is not None:
            payload["format"] = schema
        if tools:
            payload["tools"] = tools
        try:
            response = self.client.post("api/chat", json=payload)
            response.raise_for_status()
            result = response.json()
            if result.get("done_reason") == "length":
                raise ModelError(f"{self.name} ran out of output tokens.")
            message = result["message"]
            if "eval_count" in result:
                # What the call cost, for the run's trajectory and the benchmark.
                message["usage"] = {
                    "prompt_tokens": result.get("prompt_eval_count", 0),
                    "output_tokens": result["eval_count"],
                    "load_seconds": round(result.get("load_duration", 0) / 1e9, 2),
                }
            return message
        except (httpx.HTTPError, KeyError, ValueError) as error:
            raise ModelError(f"{self.name}: {type(error).__name__}: {error}") from error
