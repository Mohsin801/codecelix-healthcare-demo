import asyncio
import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from app.services import llm
from app.services.llm import Choices, GeminiProvider, Intent, LLMUnavailable

KEY = "fake-key-for-tests"
CHOICES = Choices(
    specialties={"general": "General Medicine", "dental": "Dentistry"},
    branches={"dubai": "Dubai"},
    faqs={"opening-hours": "What are your opening hours?"},
)
FORM = {
    "intent": "symptoms",
    "confidence": 0.9,
    "specialty": "dental",
    "branch": "none",
    "faq_id": "none",
}


def answer(form, finish="STOP") -> httpx.Response:
    text = form if isinstance(form, str) else json.dumps(form)
    content = {"parts": [{"text": text}]}
    return httpx.Response(200, json={"candidates": [{"content": content, "finishReason": finish}]})


@pytest.fixture
def gemini(monkeypatch):
    """Build a provider whose HTTP requests are answered from a list, without the network."""
    monkeypatch.setattr(llm, "RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(llm.random, "random", lambda: 0)
    requests = []

    def build(*responses, key=KEY):
        queue = list(responses)

        async def handle(request):
            requests.append(request)
            response = queue.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        return GeminiProvider(SecretStr(key), "test-model", client)

    build.requests = requests
    return build


async def test_reads_the_form(gemini):
    result = await gemini(answer(FORM)).understand("my tooth hurts", CHOICES)

    assert result.intent == Intent.SYMPTOMS
    assert result.confidence == 0.9
    assert result.specialty == "dental"
    assert result.branch is None and result.faq_id is None


async def test_request_has_the_schema_and_keeps_the_key_out_of_the_url(gemini):
    await gemini(answer(FORM)).understand("my tooth hurts", CHOICES)

    [request] = gemini.requests
    body = json.loads(request.content)
    schema = body["generationConfig"]["responseJsonSchema"]
    assert schema["properties"]["specialty"]["enum"] == ["general", "dental", "none"]
    assert "emergency" in schema["properties"]["intent"]["enum"]
    assert request.headers["x-goog-api-key"] == KEY
    assert KEY not in str(request.url) and KEY not in request.content.decode()


async def test_private_numbers_are_never_sent(gemini):
    message = "اسمي سالم ورقمي ٠٥٠١٢٣٤٥٦٧ and ID 784-1990-1234567-1, tooth pain, a@b.com"

    await gemini(answer(FORM)).understand(message, CHOICES)

    body = json.loads(gemini.requests[0].content)
    sent = body["contents"][0]["parts"][0]["text"]
    assert "tooth pain" in sent
    assert not any(char.isdigit() for char in sent)
    assert "a@b.com" not in sent


@pytest.mark.parametrize("status", [429, 503])
async def test_busy_answer_is_retried_once(gemini, status):
    result = await gemini(httpx.Response(status), answer(FORM)).understand("hi", CHOICES)

    assert result.specialty == "dental"
    assert len(gemini.requests) == 2


@pytest.mark.parametrize("statuses", [(429, 429), (503, 503), (429, 503), (503, 429), (503, 500)])
async def test_second_failure_gives_up(gemini, statuses):
    with pytest.raises(LLMUnavailable):
        await gemini(*map(httpx.Response, statuses)).understand("hi", CHOICES)

    assert len(gemini.requests) == 2


@pytest.mark.parametrize("status", [429, 503])
async def test_time_limit_covers_both_attempts(monkeypatch, status):
    """Each attempt alone fits in the limit. Together they do not, so the patient gets help."""
    requests = []

    async def slow(request):
        requests.append(request)
        await asyncio.sleep(0.3)
        return httpx.Response(status) if len(requests) == 1 else answer(FORM)

    monkeypatch.setattr(llm, "TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(llm, "RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(llm.random, "random", lambda: 0)
    client = httpx.AsyncClient(transport=httpx.MockTransport(slow))

    with pytest.raises(LLMUnavailable):
        await GeminiProvider(SecretStr(KEY), "test-model", client).understand("hi", CHOICES)

    assert len(requests) == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(504),
        httpx.Response(400),
        httpx.Response(403),
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("offline"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}),
        httpx.Response(200, json={"candidates": []}),
        httpx.Response(200, json={"candidates": [{"finishReason": "STOP"}]}),
        answer(FORM, finish="MAX_TOKENS"),
        answer(""),
        answer("Sure! You have a cavity."),
        answer("[]"),
        answer("null"),
        answer({}),
        answer(FORM | {"intent": "diagnose"}),
        answer(FORM | {"confidence": 1.5}),
        answer(FORM | {"confidence": None}),
        answer(FORM | {"specialty": "cardiology"}),
        answer(FORM | {"specialty": ["dental"]}),
        answer(FORM | {"faq_id": "made-up"}),
    ],
)
async def test_other_failures_are_not_retried(gemini, response):
    with pytest.raises(LLMUnavailable):
        await gemini(response).understand("hi", CHOICES)

    assert len(gemini.requests) == 1


async def test_a_hanging_request_is_stopped(monkeypatch):
    async def hang(request):
        await asyncio.sleep(60)

    monkeypatch.setattr(llm, "TIMEOUT_SECONDS", 0.1)
    client = httpx.AsyncClient(transport=httpx.MockTransport(hang))

    with pytest.raises(LLMUnavailable):
        await GeminiProvider(SecretStr(KEY), "test-model", client).understand("hi", CHOICES)


async def test_missing_key_sends_nothing(gemini):
    with pytest.raises(LLMUnavailable):
        await gemini(key="").understand("hi", CHOICES)

    assert gemini.requests == []


@pytest.mark.parametrize("form", [{"intent": "emergency"}, FORM | {"intent": "emergency"}])
async def test_emergency_counts_even_when_the_form_is_incomplete(gemini, form):
    result = await gemini(answer(form | {"confidence": -1})).understand("hi", CHOICES)

    assert result.intent == Intent.EMERGENCY


async def test_key_and_message_stay_out_of_the_logs(gemini, caplog):
    caplog.set_level(logging.DEBUG)
    provider = gemini(httpx.Response(403, text="secret-symptom"))

    with pytest.raises(LLMUnavailable):
        await provider.understand("secret-symptom", CHOICES)

    assert "403" in caplog.text
    assert KEY not in caplog.text and "secret-symptom" not in caplog.text
    assert KEY not in repr(provider.api_key)
