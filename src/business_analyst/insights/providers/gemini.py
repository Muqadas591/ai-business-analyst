"""HTTP adapter for Google's Gemini generateContent API."""

from __future__ import annotations

import time

import httpx

from business_analyst.insights.config import InsightSettings
from business_analyst.insights.providers.openai_compatible import ProviderError

_RESPONSE_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "executive_summary": {"type": "string"},
        "insights": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "observation": {"type": "string"},
                    "business_implication": {"type": "string"},
                    "evidence_refs": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "recommendation": {"type": "string"},
                    "priority": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                    },
                    "confidence": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                    },
                    "validation_notes": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "success_metric": {"type": "string"},
                    "human_review_required": {"type": "boolean"},
                },
                "required": [
                    "title",
                    "observation",
                    "business_implication",
                    "evidence_refs",
                    "recommendation",
                    "priority",
                    "confidence",
                    "validation_notes",
                    "success_metric",
                    "human_review_required",
                ],
            },
        },
        "overall_limitations": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["executive_summary", "insights", "overall_limitations"],
}


class GeminiProvider:
    def __init__(self, settings: InsightSettings) -> None:
        settings.validate()
        self._settings = settings

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        base_url = self._settings.base_url.rstrip("/")
        if base_url.endswith(":generateContent"):
            url = base_url
        else:
            models_url = (
                base_url if base_url.endswith("/models") else f"{base_url}/models"
            )
            url = f"{models_url}/{self._settings.model}:generateContent"
        headers = {
            "x-goog-api-key": self._settings.api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": self._settings.max_output_tokens,
                "responseMimeType": "application/json",
                "responseJsonSchema": _RESPONSE_JSON_SCHEMA,
            },
        }

        try:
            with httpx.Client(
                timeout=self._settings.timeout_seconds,
                follow_redirects=False,
            ) as client:
                attempt = 0
                while True:
                    try:
                        response = client.post(url, headers=headers, json=payload)
                        response.raise_for_status()
                        break
                    except httpx.TimeoutException:
                        if attempt >= 1:
                            raise
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code != 503 or attempt >= 1:
                            raise
                    except httpx.TransportError:
                        if attempt >= 1:
                            raise

                    attempt += 1
                    time.sleep(1)

                body = response.json()

            parts = body["candidates"][0]["content"]["parts"]
            content = "".join(
                part["text"]
                for part in parts
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
            if not content.strip():
                raise ProviderError(
                    "The provider returned an empty response.",
                    category="invalid_response",
                )

            return content

        except ProviderError:
            raise
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "The hosted insight provider timed out.",
                category="timeout",
            ) from exc
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            try:
                error_body = exc.response.json()
                error = None
                if isinstance(error_body, dict):
                    error = error_body.get("error")
                error_message = (
                    error.get("message", "") if isinstance(error, dict) else ""
                )
            except ValueError:
                error_message = ""

            if not isinstance(error_message, str):
                error_message = ""
            for sensitive_value in (
                self._settings.api_key,
                system_prompt,
                user_prompt,
            ):
                if sensitive_value:
                    error_message = error_message.replace(sensitive_value, "[redacted]")

            safe_message = f"The hosted insight provider returned HTTP {status_code}."
            if error_message:
                safe_message += f" Gemini error: {error_message[:500]}"
            if status_code == 503:
                safe_message += (
                    " Gemini is temporarily unavailable or overloaded. "
                    "Retry the request after a short delay."
                )
            raise ProviderError(
                safe_message,
                status_code=status_code,
                category="http_status",
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                "The hosted insight provider could not be reached.",
                category="connection",
            ) from exc
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                "The hosted insight provider returned an invalid response.",
                category="invalid_response",
            ) from exc
