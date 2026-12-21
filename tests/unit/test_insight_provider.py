import json

import httpx
import pytest

from business_analyst.insights.config import InsightSettings
from business_analyst.insights.providers import (
    GeminiProvider,
    OpenAICompatibleProvider,
    ProviderError,
    gemini,
    openai_compatible,
)


def test_provider_requests_json_response(monkeypatch) -> None:
    request_payload: dict[str, object] = {}
    real_client = httpx.Client

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{}"}}]},
        )

    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        openai_compatible.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="openai_compatible",
        base_url="https://provider.example/v1",
        api_key="test-key",
        model="test-model",
    )

    response = OpenAICompatibleProvider(settings).generate("system", "user")

    assert response == "{}"
    assert request_payload["response_format"] == {"type": "json_object"}


def test_provider_error_exposes_status_but_not_response_body(
    monkeypatch,
) -> None:
    sensitive_marker = "provider-response-detail"
    real_client = httpx.Client
    transport = httpx.MockTransport(
        lambda request: httpx.Response(401, text=sensitive_marker)
    )
    monkeypatch.setattr(
        openai_compatible.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="openai_compatible",
        base_url="https://provider.example/v1",
        api_key="test-key",
        model="test-model",
    )

    with pytest.raises(ProviderError) as error:
        OpenAICompatibleProvider(settings).generate("system", "user")

    assert error.value.status_code == 401
    assert sensitive_marker not in str(error.value)


def test_gemini_provider_reports_safe_503_error_details(monkeypatch) -> None:
    monkeypatch.setattr(gemini.time, "sleep", lambda delay: None)
    api_key = "test-key"
    user_prompt = "private business prompt"
    error_message = f"Model unavailable for {user_prompt}; key={api_key}"
    real_client = httpx.Client
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            503,
            json={"error": {"message": error_message}},
        )
    )
    monkeypatch.setattr(
        gemini.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key=api_key,
        model="gemini-flash-test",
    )

    with pytest.raises(ProviderError) as error:
        GeminiProvider(settings).generate("system prompt", user_prompt)

    message = str(error.value)
    assert error.value.status_code == 503
    assert error.value.category == "http_status"
    assert "Gemini error: Model unavailable for [redacted]; key=[redacted]" in message
    assert "Retry the request after a short delay." in message
    assert api_key not in message
    assert user_prompt not in message


def test_gemini_retries_connection_error_once(monkeypatch) -> None:
    real_client = httpx.Client
    attempts = 0

    def handle_request(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectError("temporary network failure", request=request)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
        )

    monkeypatch.setattr(gemini.time, "sleep", lambda delay: None)
    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        gemini.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="test-key",
        model="gemini-flash-test",
    )

    assert GeminiProvider(settings).generate("system", "user") == '{"ok": true}'
    assert attempts == 2


def test_gemini_connection_failure_has_safe_category(monkeypatch) -> None:
    real_client = httpx.Client
    attempts = 0

    def handle_request(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("network unavailable", request=request)

    monkeypatch.setattr(gemini.time, "sleep", lambda delay: None)
    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        gemini.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="test-key",
        model="gemini-flash-test",
    )

    with pytest.raises(ProviderError) as error:
        GeminiProvider(settings).generate("system", "user")

    assert attempts == 2
    assert error.value.category == "connection"
    assert error.value.status_code is None


def test_gemini_provider_uses_model_endpoint_and_json_generation(
    monkeypatch,
) -> None:
    request_payload: dict[str, object] = {}
    real_client = httpx.Client

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        assert request.url.path.endswith(
            "/v1beta/models/gemini-flash-test:generateContent"
        )
        assert request.headers["x-goog-api-key"] == "test-key"
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"insights": []}'}]}}]
            },
        )

    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        gemini.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/models",
        api_key="test-key",
        model="gemini-flash-test",
    )

    response = GeminiProvider(settings).generate("system", "user")

    assert response == '{"insights": []}'
    assert request_payload["systemInstruction"] == {"parts": [{"text": "system"}]}
    assert request_payload["generationConfig"] == {
        "temperature": 0.1,
        "maxOutputTokens": 2500,
        "responseMimeType": "application/json",
        "responseJsonSchema": gemini._RESPONSE_JSON_SCHEMA,
    }


def test_gemini_provider_adds_models_path_to_api_root(monkeypatch) -> None:
    real_client = httpx.Client
    expected_url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-flash-latest:generateContent"
    )

    def handle_request(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == expected_url
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
        )

    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        gemini.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="test-key",
        model="gemini-flash-latest",
    )

    assert GeminiProvider(settings).generate("system", "user") == '{"ok": true}'


def test_gemini_provider_accepts_a_full_generate_content_url(
    monkeypatch,
) -> None:
    real_client = httpx.Client
    expected_url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-flash-latest:generateContent"
    )

    def handle_request(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == expected_url
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
        )

    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        gemini.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    settings = InsightSettings(
        provider="gemini",
        base_url=expected_url,
        api_key="test-key",
        model="gemini-3.8-flash",
    )

    assert GeminiProvider(settings).generate("system", "user") == '{"ok": true}'
