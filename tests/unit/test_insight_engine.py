import json

import pandas as pd
import pytest

import business_analyst.insights.engine as insight_engine_module
from business_analyst.analysis.engine import AnalysisEngine
from business_analyst.insights.config import InsightSettings
from business_analyst.insights.engine import InsightEngine
from business_analyst.insights.validation import InsightValidationError


class FakeProvider:
    def generate(self, system_prompt: str, user_prompt: str) -> str:
        payload = json.loads(user_prompt)
        evidence = payload["evidence"]
        assert evidence

        return json.dumps(
            {
                "executive_summary": (
                    "The report explains the supplied calculated evidence."
                ),
                "insights": [
                    {
                        "title": "Review calculated revenue",
                        "observation": (
                            "The revenue KPI is available in the supplied evidence."
                        ),
                        "business_implication": (
                            "The KPI may help prioritize a closer business review."
                        ),
                        "evidence_refs": [evidence[0]["evidence_id"]],
                        "recommendation": (
                            "Review this KPI alongside operational and business context."
                        ),
                        "priority": "medium",
                        "confidence": "medium",
                        "validation_notes": ["Interpretation requires human review."],
                        "success_metric": "Monitor the same calculated KPI.",
                        "human_review_required": True,
                    }
                ],
                "overall_limitations": [
                    "Descriptive metrics do not prove business causation."
                ],
            }
        )


def test_engine_uses_provider_and_validates_response():
    dataframe = pd.DataFrame({"revenue": [100.0, 200.0]})
    analysis = AnalysisEngine().run(
        dataframe,
        revenue_column="revenue",
    )
    settings = InsightSettings(
        provider="openai_compatible",
        base_url="https://provider.example/v1",
        api_key="test-key",
        model="test-model",
    )

    report = InsightEngine(
        provider=FakeProvider(),
        settings=settings,
    ).generate(analysis)

    assert report.insights
    assert report.insights[0].human_review_required is True


def test_engine_uses_gemini_provider_for_gemini_settings(monkeypatch):
    dataframe = pd.DataFrame({"revenue": [100.0, 200.0]})
    analysis = AnalysisEngine().run(
        dataframe,
        revenue_column="revenue",
    )
    settings = InsightSettings(
        provider="gemini",
        base_url="https://provider.example/v1beta/models",
        api_key="test-key",
        model="gemini-test",
    )

    monkeypatch.setattr(
        insight_engine_module,
        "GeminiProvider",
        lambda settings: FakeProvider(),
    )

    report = InsightEngine(settings=settings).generate(analysis)

    assert report.insights


def test_engine_retries_once_when_report_validation_fails():
    analysis = AnalysisEngine().run(
        pd.DataFrame({"revenue": [100.0, 200.0]}),
        revenue_column="revenue",
    )
    settings = InsightSettings(
        provider="openai_compatible",
        base_url="https://provider.example/v1",
        api_key="test-key",
        model="test-model",
    )
    valid_provider = FakeProvider()

    class InvalidThenValidProvider:
        def __init__(self) -> None:
            self.prompts: list[str] = []

        def generate(self, system_prompt: str, user_prompt: str) -> str:
            self.prompts.append(system_prompt)
            response = json.loads(valid_provider.generate(system_prompt, user_prompt))
            if len(self.prompts) == 1:
                response["insights"][0]["evidence_refs"] = ["ev-unknown"]
            return json.dumps(response)

    provider = InvalidThenValidProvider()

    report = InsightEngine(provider=provider, settings=settings).generate(analysis)

    assert report.insights
    assert len(provider.prompts) == 2
    assert "previous response failed validation" in provider.prompts[1]


def test_engine_does_not_retry_validation_failure_more_than_once():
    analysis = AnalysisEngine().run(
        pd.DataFrame({"revenue": [100.0, 200.0]}),
        revenue_column="revenue",
    )
    settings = InsightSettings(
        provider="openai_compatible",
        base_url="https://provider.example/v1",
        api_key="test-key",
        model="test-model",
    )

    class AlwaysInvalidProvider:
        calls = 0

        def generate(self, system_prompt: str, user_prompt: str) -> str:
            self.calls += 1
            response = json.loads(FakeProvider().generate(system_prompt, user_prompt))
            response["insights"][0]["evidence_refs"] = ["ev-unknown"]
            return json.dumps(response)

    provider = AlwaysInvalidProvider()

    with pytest.raises(InsightValidationError, match="evidence"):
        InsightEngine(provider=provider, settings=settings).generate(analysis)

    assert provider.calls == 2
