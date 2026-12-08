import pytest
import httpx

from agent import llm_cache
from agent.llm import (
    CacheMissError,
    DailyBudgetExceeded,
    FallbackLLM,
    FakeLLM,
    GroqLLM,
    LLMCallError,
    RecordingLLM,
    ReplayLLM,
    StructuredOutputError,
    LLMUsage,
    build_llm,
)
from agent.state import Classification

VALID_CLASSIFICATION = (
    '{"intents": ["refund"], "order_id": 1001, '
    '"sentiment": "negative", "urgency": "high"}'
)


class _Usage:
    def __init__(self, prompt=11, completion=7):
        self.prompt_tokens = prompt
        self.completion_tokens = completion


class _Message:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content):
        self.message = _Message(content)


class _Response:
    def __init__(self, content, prompt=11, completion=7, headers=None):
        self.choices = [_Choice(content)]
        self.usage = _Usage(prompt, completion)
        self._headers = headers or {}


class _Completions:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _Chat:
    def __init__(self, responses):
        self.completions = _Completions(responses)


class _Client:
    def __init__(self, responses):
        self.chat = _Chat(responses)


def _groq(responses, **kwargs):
    llm = GroqLLM(api_key="test-key", **kwargs)
    llm._client = _Client(responses)
    return llm


def test_groq_uses_plain_openai_client_with_groq_base_url():
    llm = GroqLLM(api_key="test-key")
    assert "api.groq.com" in str(llm._client.base_url)


def test_groq_structured_selects_fast_model_and_records_tokens():
    llm = _groq([_Response(VALID_CLASSIFICATION)], model="main-model", fast_model="fast-model")
    result = llm.generate_structured("classify", "system text", {"body": "hello"},
                                     Classification, "ignored")
    assert result.order_id == 1001
    call = llm._client.chat.completions.calls[0]
    assert call["model"] == "fast-model"
    assert call["messages"][0] == {"role": "system", "content": "system text"}
    assert call["response_format"] == {"type": "json_object"}
    assert call["max_tokens"] == 150
    assert llm.usage[-1].input_tokens == 11
    assert llm.usage[-1].output_tokens == 7


def test_gpt_oss_uses_strict_schema_and_hides_reasoning():
    llm = _groq([_Response(VALID_CLASSIFICATION)], model="openai/gpt-oss-120b",
                fast_model="openai/gpt-oss-20b")
    llm.generate_structured("classify", "system text", {}, Classification, "ignored")
    call = llm._client.chat.completions.calls[0]
    assert call["model"] == "openai/gpt-oss-20b"
    assert call["response_format"]["type"] == "json_schema"
    schema = call["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"]["required"] == ["intents", "order_id", "sentiment", "urgency"]
    assert schema["schema"]["additionalProperties"] is False
    assert call["extra_body"] == {"reasoning_format": "hidden", "reasoning_effort": "low"}


def test_groq_strips_reasoning_before_validation():
    llm = _groq([_Response(" thinkingwaffle</think>" + VALID_CLASSIFICATION)])
    result = llm.generate_structured("classify", "s", {}, Classification, "m")
    assert result.order_id == 1001
    assert len(llm._client.chat.completions.calls) == 1


def test_groq_structured_retries_once_on_invalid_json():
    llm = _groq([_Response("not json"), _Response(VALID_CLASSIFICATION)])
    result = llm.generate_structured("classify", "s", {}, Classification, "m")
    assert result.order_id == 1001
    assert len(llm._client.chat.completions.calls) == 2


def test_groq_structured_raises_after_two_invalid_outputs():
    llm = _groq([_Response("nope"), _Response("still nope")])
    with pytest.raises(StructuredOutputError):
        llm.generate_structured("classify", "s", {}, Classification, "m")


def test_groq_text_strips_reasoning():
    llm = _groq([_Response(" thinkinginternal plan</think>Here is your reply.")])
    text = llm.generate_text("reply", "s", {}, "m")
    assert text == "Here is your reply."
    assert llm._client.chat.completions.calls[0]["max_tokens"] == 500


def test_groq_logs_rate_headers_and_waits_before_next_request(monkeypatch, caplog):
    import agent.llm as llm_mod

    caplog.set_level("INFO")
    slept = []
    monkeypatch.setattr(llm_mod.time, "sleep", lambda seconds: slept.append(seconds))
    llm = _groq([
        _Response(VALID_CLASSIFICATION, headers={
            "X-RateLimit-Remaining-Requests": "0",
            "X-RateLimit-Remaining-Tokens": "700",
            "X-RateLimit-Reset-Requests": "2s",
            "X-RateLimit-Reset-Tokens": "1m",
        }),
        _Response(VALID_CLASSIFICATION),
    ])
    llm.generate_structured("classify", "", {}, Classification, "m")
    llm.generate_structured("classify", "", {}, Classification, "m")
    assert slept and slept[0] > 0
    assert llm.last_rate_limit_headers["x-ratelimit-remaining-requests"] == "0"
    assert "remaining_tokens=700" in caplog.text


def test_groq_reads_headers_from_sdk_raw_response(monkeypatch):
    import types

    llm = _groq([])
    parsed = _Response(VALID_CLASSIFICATION)
    calls = []

    class RawResponse:
        headers = {
            "x-ratelimit-remaining-requests": "12",
            "x-ratelimit-remaining-tokens": "4300",
            "x-ratelimit-reset-requests": "2s",
            "retry-after": "1",
        }

        def parse(self):
            return parsed

    def create(**kwargs):
        calls.append(kwargs)
        return RawResponse()

    llm._client.chat.completions = types.SimpleNamespace(
        with_raw_response=types.SimpleNamespace(create=create),
    )
    result = llm.generate_structured("classify", "system", {}, Classification, "m")
    assert result.order_id == 1001
    assert len(calls) == 1
    assert llm.last_rate_limit_headers == RawResponse.headers


def test_groq_raw_response_and_retry_after_use_mocked_http(monkeypatch):
    import agent.llm as llm_mod

    requests = []
    reserved = []
    slept = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, json={"error": {"message": "slow down"}}, headers={
                "retry-after": "0.25",
                "x-ratelimit-remaining-requests": "0",
                "x-ratelimit-reset-requests": "250ms",
                "x-ratelimit-remaining-tokens": "700",
            })
        return httpx.Response(200, json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1,
            "model": "openai/gpt-oss-120b",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": VALID_CLASSIFICATION},
                          "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        }, headers={
            "x-ratelimit-remaining-requests": "12",
            "x-ratelimit-remaining-tokens": "4200",
            "x-ratelimit-reset-requests": "1m",
            "x-ratelimit-reset-tokens": "2m",
        })

    llm = _groq([], model="openai/gpt-oss-120b", fast_model="openai/gpt-oss-20b")
    llm._client = llm_mod.openai.OpenAI(
        api_key="test-key", base_url="https://api.groq.com/openai/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )
    llm._max_retries = 1
    monkeypatch.setattr(llm_mod.time, "sleep", lambda seconds: slept.append(seconds))
    monkeypatch.setattr(llm_mod, "reserve_daily_request", lambda: reserved.append(True) or True)

    result = llm.generate_structured("classify", "classify as JSON", {}, Classification, "ignored")

    assert result.order_id == 1001
    assert len(requests) == 2
    assert reserved == [True, True]
    assert slept == [0.25]
    assert llm.last_rate_limit_headers["x-ratelimit-remaining-requests"] == "12"
    assert llm.last_rate_limit_headers["x-ratelimit-remaining-tokens"] == "4200"
    llm._client.close()


class _RateHeaders:
    def __init__(self, value):
        self.headers = {"retry-after": value}


class _RateErr(Exception):
    def __init__(self, retry_after):
        self.response = _RateHeaders(retry_after)


class _APIErr(Exception):
    pass


def test_groq_rate_limit_uses_retry_after_then_succeeds(monkeypatch):
    import agent.llm as llm_mod

    monkeypatch.setattr(llm_mod.openai, "RateLimitError", _RateErr)
    monkeypatch.setattr(llm_mod.openai, "APIError", _APIErr)
    slept = []
    monkeypatch.setattr(llm_mod.time, "sleep", lambda seconds: slept.append(seconds))

    llm = _groq([_RateErr("1.5"), _Response(VALID_CLASSIFICATION)])
    llm._max_retries = 1
    llm._backoff_factor = 0.0
    result = llm.generate_structured("classify", "s", {}, Classification, "m")
    assert result.order_id == 1001
    assert slept == [1.5]
    assert llm.last_rate_limit_headers["retry-after"] == "1.5"
    assert len(llm._client.chat.completions.calls) == 2


def test_groq_api_error_becomes_llm_call_error(monkeypatch):
    import agent.llm as llm_mod

    monkeypatch.setattr(llm_mod.openai, "RateLimitError", _RateErr)
    monkeypatch.setattr(llm_mod.openai, "APIError", _APIErr)
    llm = _groq([_APIErr("boom")])
    with pytest.raises(LLMCallError):
        llm.generate_structured("classify", "s", {}, Classification, "m")


def test_build_llm_selects_mode(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert isinstance(build_llm("fake"), FakeLLM)
    assert isinstance(build_llm("replay"), ReplayLLM)
    assert isinstance(build_llm("record"), RecordingLLM)
    assert isinstance(build_llm("live"), FallbackLLM)
    monkeypatch.setenv("LLM_MODE", "fake")
    assert isinstance(build_llm(), FakeLLM)


def test_build_llm_requires_known_mode():
    with pytest.raises(ValueError):
        build_llm("bogus")


def test_build_llm_without_key_falls_back_to_fake(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    chain = build_llm("live")
    assert isinstance(chain, FallbackLLM)
    assert isinstance(chain._providers[0], ReplayLLM)


def test_build_llm_uses_main_fast_backup_order(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_MODEL_MAIN", "main")
    monkeypatch.setenv("GROQ_MODEL_FAST", "fast")
    monkeypatch.setenv("GROQ_MODEL_BACKUP", "backup")
    llm = build_llm("live")
    assert isinstance(llm, FallbackLLM)
    assert [p._model for p in llm._providers[:2]] == ["main", "backup"]
    assert llm._providers[0]._fast_model == "fast"


def test_default_groq_models_match_supported_gpt_oss_defaults(monkeypatch):
    for name in ("GROQ_MODEL_MAIN", "GROQ_MODEL_FAST", "GROQ_MODEL_BACKUP", "GROQ_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    llm = build_llm("live")
    assert [provider._model for provider in llm._providers[:2]] == [
        "openai/gpt-oss-120b", "openai/gpt-oss-20b",
    ]
    assert llm._providers[0]._fast_model == "openai/gpt-oss-20b"


class _BoomLLM:
    def __init__(self):
        self.usage = []
        self.calls = []

    def generate_structured(self, *args, **kwargs):
        raise LLMCallError("boom")

    def generate_text(self, *args, **kwargs):
        raise LLMCallError("boom")


class _OkLLM:
    def __init__(self):
        self.usage = []
        self.calls = []

    def generate_structured(self, *args, **kwargs):
        return Classification(intents=["refund"], order_id=7)

    def generate_text(self, *args, **kwargs):
        return "ok"


class _CountingLLM:
    def __init__(self):
        self.usage = []
        self.calls = []

    def generate_structured(self, task, system_prompt, payload, schema, model):
        self.calls.append((task, system_prompt, payload, model))
        self.usage.append(LLMUsage(task, "actual-provider-model", 23, 7, 41))
        return Classification(intents=["refund"], order_id=9, sentiment="neutral", urgency="normal")

    def generate_text(self, task, system_prompt, payload, model):
        self.calls.append((task, system_prompt, payload, model))
        self.usage.append(LLMUsage(task, "actual-provider-model", 17, 5, 30))
        return "Recorded reply"


def test_recording_llm_persists_raw_response_usage_model_and_reuses_it(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    llm_cache.set_mode("record")
    first_base = _CountingLLM()
    first = RecordingLLM(first_base)
    response = first.generate_structured("classify", "system", {"body": "hi"}, Classification, "role")
    assert response.order_id == 9
    assert len(first.cache_keys) == 1
    entry = llm_cache.load("classify", {"system_prompt": "system", "payload": {"body": "hi"}}, Classification)
    assert entry["response"]["__structured__"]["order_id"] == 9
    assert entry["usage"] == {"input_tokens": 23, "output_tokens": 7, "latency_ms": 41}
    assert entry["model"] == "actual-provider-model"

    second_base = _CountingLLM()
    second = RecordingLLM(second_base)
    replayed = second.generate_structured("classify", "system", {"body": "hi"}, Classification, "role")
    assert replayed.order_id == 9
    assert second_base.calls == []
    assert second.usage[-1].model == "actual-provider-model"
    assert second.usage[-1].input_tokens == 23


def test_fallback_tries_in_order():
    llm = FallbackLLM([_BoomLLM(), _OkLLM()])
    assert llm.generate_structured("decide", "s", {}, Classification, "m").order_id == 7


def test_fallback_raises_when_all_fail():
    with pytest.raises(LLMCallError):
        FallbackLLM([_BoomLLM(), _BoomLLM()]).generate_structured(
            "decide", "s", {}, Classification, "m")


def test_replay_llm_reads_cache_and_misses_raise(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    llm_cache.set_mode("record")
    request = {"system_prompt": "", "payload": {"body": "hi"}}
    llm_cache.record(
        "classify",
        request,
        Classification,
        {"__structured__": {"intents": ["refund"], "order_id": 5,
                            "sentiment": "x", "urgency": "low"}},
        usage={"input_tokens": 9, "output_tokens": 3, "latency_ms": 12},
        model="recorded-model",
    )
    llm_cache.set_mode("replay")
    try:
        result = ReplayLLM().generate_structured("classify", "", {"body": "hi"},
                                                 Classification, "m")
        assert result.order_id == 5
        replay_llm = ReplayLLM()
        replay_llm.generate_structured("classify", "", {"body": "hi"}, Classification, "m")
        assert replay_llm.usage[-1].model == "recorded-model"
        assert replay_llm.usage[-1].input_tokens == 9
        with pytest.raises(CacheMissError):
            ReplayLLM().generate_structured("classify", "", {"body": "different"},
                                            Classification, "m")
    finally:
        llm_cache.set_mode("live")


def test_daily_request_budget_blocks_provider_without_crashing_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("LLM_DAILY_REQUEST_BUDGET", "0")
    llm = _groq([])
    cached = Classification(intents=["refund"], order_id=5, sentiment="x", urgency="low")
    payload = {"body": "budget fallback"}
    llm_cache.set_mode("live")
    llm_cache.record("classify", {"system_prompt": "", "payload": payload}, Classification,
                     {"__structured__": cached.model_dump(mode="json")},
                     model="m")
    try:
        chain = FallbackLLM([llm, ReplayLLM()])
        result = chain.generate_structured("classify", "", payload, Classification, "m")
        assert result.order_id == 5
        assert llm._client.chat.completions.calls == []
    finally:
        llm_cache.set_mode("live")


def test_daily_request_budget_counts_live_requests(monkeypatch, tmp_path):
    import sqlite3
    import agent.llm as llm_mod

    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setenv("LLM_DAILY_REQUEST_BUDGET", "1")
    llm = _groq([_Response(VALID_CLASSIFICATION)])
    assert llm.generate_structured("classify", "", {}, Classification, "m").order_id == 1001
    with pytest.raises(DailyBudgetExceeded):
        llm.generate_structured("classify", "", {}, Classification, "m")
    with sqlite3.connect(tmp_path / "agent.db") as db:
        assert db.execute("SELECT count FROM llm_daily_requests").fetchone()[0] == 1
