"""Regression tests for safe AI-provider failure handling."""

from types import SimpleNamespace

import pytest

from business_analyst.insights import dashboard
from business_analyst.insights.providers import ProviderError


def test_provider_failure_does_not_expose_raw_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider details must not be copied into the UI error message."""
    sensitive_marker = "test-secret-provider-detail"

    shown_errors: list[str] = []

    fake_streamlit = SimpleNamespace(
        header=lambda *args, **kwargs: None,
        warning=lambda *args, **kwargs: None,
        text_area=lambda *args, **kwargs: "",
        button=lambda *args, **kwargs: True,
        error=lambda message: shown_errors.append(str(message)),
    )

    class FakeSettings:
        @classmethod
        def from_env(cls):
            return cls()

        def validate(self):
            return None

    class FailingInsightEngine:
        def __init__(self, *, settings):
            self.settings = settings

        def generate(self, analysis, *, business_context):
            raise ProviderError(
                f"Provider request failed: {sensitive_marker}",
                status_code=401,
            )

    monkeypatch.setattr(dashboard, "st", fake_streamlit)
    monkeypatch.setattr(dashboard, "InsightSettings", FakeSettings)
    monkeypatch.setattr(dashboard, "InsightEngine", FailingInsightEngine)

    dashboard.render_insight_dashboard(
        analysis=object(),
        workspace_key="phase_7_4_test",
    )

    assert shown_errors
    assert sensitive_marker not in " ".join(shown_errors)
    assert "HTTP 401" in " ".join(shown_errors)
    assert "INSIGHT_API_KEY" in " ".join(shown_errors)
    assert any("Please try again" in message for message in shown_errors)


@pytest.mark.parametrize(
    ("failure", "expected_detail"),
    [
        (
            ProviderError("temporary upstream failure", status_code=503),
            "temporarily unavailable or overloaded (HTTP 503)",
        ),
        (
            ProviderError(
                "provider connection failed",
                category="connection",
            ),
            "could not connect to the provider after an automatic retry",
        ),
        (
            ProviderError(
                "provider request timed out",
                category="timeout",
            ),
            "request timed out, even after an automatic retry",
        ),
        (
            ProviderError(
                "provider response was invalid",
                category="invalid_response",
            ),
            "provider responded, but its response could not be used",
        ),
        (
            dashboard.InsightValidationError(
                "Generated prose contains an unsupported numeric literal."
            ),
            "The model response failed report validation",
        ),
    ],
)
def test_generation_failures_show_actionable_user_messages(
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    expected_detail: str,
) -> None:
    shown_errors: list[str] = []
    fake_streamlit = SimpleNamespace(
        header=lambda *args, **kwargs: None,
        warning=lambda *args, **kwargs: None,
        text_area=lambda *args, **kwargs: "",
        button=lambda *args, **kwargs: True,
        error=lambda message: shown_errors.append(str(message)),
    )

    class FakeSettings:
        @classmethod
        def from_env(cls):
            return cls()

        def validate(self):
            return None

    class FailingInsightEngine:
        def __init__(self, *, settings):
            self.settings = settings

        def generate(self, analysis, *, business_context):
            raise failure

    monkeypatch.setattr(dashboard, "st", fake_streamlit)
    monkeypatch.setattr(dashboard, "InsightSettings", FakeSettings)
    monkeypatch.setattr(dashboard, "InsightEngine", FailingInsightEngine)

    dashboard.render_insight_dashboard(
        analysis=object(),
        workspace_key="phase_7_4_failure_test",
    )

    assert shown_errors
    assert expected_detail in shown_errors[0]
    assert "Please try again" in shown_errors[0]


def test_successful_generation_renders_and_stores_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shown_errors: list[str] = []
    session_state: dict[str, object] = {}
    report_data = {
        "executive_summary": "The report summarizes the supplied evidence.",
        "insights": [],
        "overall_limitations": [],
    }
    report = SimpleNamespace(
        executive_summary=report_data["executive_summary"],
        insights=[],
        overall_limitations=[],
        model_dump=lambda mode: report_data,
    )

    fake_streamlit = SimpleNamespace(
        header=lambda *args, **kwargs: None,
        warning=lambda *args, **kwargs: None,
        text_area=lambda *args, **kwargs: "",
        button=lambda *args, **kwargs: True,
        error=lambda message: shown_errors.append(str(message)),
        session_state=session_state,
        subheader=lambda *args, **kwargs: None,
        write=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
        download_button=lambda *args, **kwargs: None,
    )

    class FakeSettings:
        @classmethod
        def from_env(cls):
            return cls()

        def validate(self):
            return None

    class SuccessfulInsightEngine:
        def __init__(self, *, settings):
            self.settings = settings

        def generate(self, analysis, *, business_context):
            return report

    monkeypatch.setattr(dashboard, "st", fake_streamlit)
    monkeypatch.setattr(dashboard, "InsightSettings", FakeSettings)
    monkeypatch.setattr(dashboard, "InsightEngine", SuccessfulInsightEngine)

    dashboard.render_insight_dashboard(
        analysis=object(),
        workspace_key="phase_7_4_success_test",
    )

    assert not shown_errors
    assert session_state["phase_7_4_success_test_insight_report"] is report
    assert session_state["phase_7_4_success_test_report"] == report_data
