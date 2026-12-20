import json

import httpx
import pytest

from praxis_ai.llm import ModelError, ModelSettings, OllamaModel, ScriptedModel

TOOLS = [{"type": "function", "function": {"name": "get_invoice", "parameters": {}}}]
MESSAGES = [{"role": "user", "content": "Hello"}]


def ollama(capabilities: list[str], reply: dict | None = None, status: int = 200):
    """An OllamaModel whose HTTP calls are answered here and recorded."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append((request.url.path, body))
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": capabilities})
        return httpx.Response(
            status, json=reply or {"message": {"role": "assistant", "content": "Hi"}}
        )

    # Reasoning before every tool call, so that these tests see the capability
    # being asked for. The default asks only after something went wrong.
    model = OllamaModel(
        ModelSettings(name="test-model", reasoning="always"),
        transport=httpx.MockTransport(handler),
    )
    return model, requests


def test_schema_is_sent_as_the_reply_format_without_reasoning():
    model, requests = ollama(["completion", "thinking"])

    reply = model.chat(MESSAGES, schema={"type": "object"})

    assert reply == {"role": "assistant", "content": "Hi"}
    path, body = requests[-1]
    assert path == "/api/chat"
    assert body["format"] == {"type": "object"}
    assert body["think"] is False
    assert body["options"] == {"temperature": 0, "seed": 42, "num_ctx": 8192}
    assert body["keep_alive"] == "30m"
    assert "tools" not in body


@pytest.mark.parametrize(
    "capabilities, think", [(["tools", "thinking"], True), (["tools"], False)]
)
def test_tool_calls_keep_reasoning_out_of_the_content(capabilities, think):
    model, requests = ollama(capabilities)

    model.chat(MESSAGES, tools=TOOLS)
    model.chat(MESSAGES, tools=TOOLS)

    chats = [body for path, body in requests if path == "/api/chat"]
    assert [body["think"] for body in chats] == [think, think]
    assert chats[0]["tools"] == TOOLS
    # The capability is asked for once and remembered.
    assert [path for path, _ in requests].count("/api/show") == 1


def test_http_errors_and_cut_off_replies_become_model_errors():
    failing, _ = ollama([], status=500)
    cut_off, _ = ollama([], reply={"done_reason": "length", "message": {}})

    with pytest.raises(ModelError, match="test-model"):
        failing.chat(MESSAGES)
    with pytest.raises(ModelError, match="ran out of output tokens"):
        cut_off.chat(MESSAGES)


def test_scripted_model_replays_replies_and_records_calls():
    model = ScriptedModel(["text", {"total": "1.00"}, {"role": "assistant", "x": 1}])

    assert model.chat(MESSAGES)["content"] == "text"
    assert json.loads(model.chat(MESSAGES, schema={"a": 1})["content"]) == {
        "total": "1.00"
    }
    assert model.chat(MESSAGES, tools=TOOLS) == {"role": "assistant", "x": 1}
    assert [call["schema"] for call in model.calls] == [None, {"a": 1}, None]
    with pytest.raises(ModelError, match="no replies left"):
        model.chat(MESSAGES)


def test_token_counts_and_load_time_are_returned_with_the_reply():
    model, _ = ollama(
        ["tools"],
        reply={
            "message": {"role": "assistant", "content": "Hi"},
            "prompt_eval_count": 120,
            "eval_count": 8,
            "load_duration": 1_500_000_000,
        },
    )

    assert model.chat(MESSAGES)["usage"] == {
        "prompt_tokens": 120,
        "output_tokens": 8,
        "load_seconds": 1.5,
        "reasoned": False,
    }


@pytest.mark.parametrize(
    "reasoning, expected",
    [("always", [True, True]), ("on_error", [False, True]), ("never", [False, False])],
)
def test_reasoning_can_be_kept_for_the_call_after_something_went_wrong(
    reasoning, expected
):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.url.path, json.loads(request.content)))
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["tools", "thinking"]})
        return httpx.Response(200, json={"message": {"role": "assistant"}})

    model = OllamaModel(
        ModelSettings(name="test-model", reasoning=reasoning),
        transport=httpx.MockTransport(handler),
    )
    model.chat(MESSAGES, tools=TOOLS)
    model.chat(MESSAGES, tools=TOOLS, careful=True)
    model.chat(MESSAGES, schema={"type": "object"}, careful=True)

    chats = [body for path, body in requests if path == "/api/chat"]
    # A schema-constrained reply never reasons.
    assert [body["think"] for body in chats] == [*expected, False]


def test_a_model_that_cannot_reason_is_never_asked_to():
    model, requests = ollama(["tools"])

    model.chat(MESSAGES, tools=TOOLS, careful=True)

    assert requests[-1][1]["think"] is False


def test_the_seed_is_a_setting():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"role": "assistant"}})

    model = OllamaModel(
        ModelSettings(name="test-model", seed=7), transport=httpx.MockTransport(handler)
    )
    model.chat(MESSAGES)

    assert requests[0]["options"]["seed"] == 7


def test_a_varied_reply_is_sampled_with_another_seed():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"role": "assistant"}})

    model = OllamaModel(
        ModelSettings(name="test-model", reasoning="never"),
        transport=httpx.MockTransport(handler),
    )
    model.chat(MESSAGES, tools=TOOLS)
    model.chat(MESSAGES, tools=TOOLS, vary=2)

    plain, varied = (request["options"] for request in requests)
    assert (plain["temperature"], plain["seed"]) == (0, 42)
    assert (varied["temperature"], varied["seed"]) == (0.7, 44)


def test_default_is_the_fast_model_that_reasons_only_after_an_error():
    settings = ModelSettings(_env_file=None)

    assert (settings.name, settings.reasoning) == ("qwen3.5:4b", "on_error")
