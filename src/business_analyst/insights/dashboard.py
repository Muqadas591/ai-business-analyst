"""Streamlit interface for AI-generated business insights."""

from __future__ import annotations

import json
import logging

import streamlit as st

from business_analyst.analysis.models import AnalysisResult
from business_analyst.insights.config import InsightSettings
from business_analyst.insights.engine import InsightEngine
from business_analyst.insights.providers import ProviderError
from business_analyst.insights.validation import InsightValidationError

logger = logging.getLogger(__name__)


def render_insight_dashboard(
    analysis: AnalysisResult | None,
    *,
    workspace_key: str = "insights",
) -> None:
    """Render AI insights based on an existing Phase 4 analysis result."""

    st.header("AI-Powered Business Insights")

    if analysis is None:
        st.info(
            "Run Phase 4 analysis first. AI insights will use its "
            "calculated KPIs, trends, grouped summaries and findings."
        )
        return

    st.warning(
        "AI-generated interpretations are suggestions, not verified "
        "business facts or automatic decisions. Review each cited item."
    )

    business_context = st.text_area(
        "Optional business context",
        placeholder=(
            "Example: Analyze regional retail performance and identify "
            "areas that deserve further investigation."
        ),
        max_chars=1500,
        key=f"{workspace_key}_business_context",
    )

    if not st.button(
        "Generate AI insights",
        type="primary",
        key=f"{workspace_key}_generate",
    ):
        # Reuse the previously generated report on Streamlit reruns.
        existing_report = st.session_state.get(f"{workspace_key}_insight_report")

        if existing_report is not None:
            st.caption(
                "A previously generated insights report is available "
                "in this session. Click Generate AI insights to replace it."
            )
        return

    try:
        settings = InsightSettings.from_env()
        settings.validate()

        report = InsightEngine(settings=settings).generate(
            analysis,
            business_context=business_context,
        )

    except (
        ValueError,
        ProviderError,
        InsightValidationError,
    ) as exc:
        status_code = exc.status_code if isinstance(exc, ProviderError) else None
        logger.warning(
            "AI insight generation failed (%s).",
            type(exc).__name__,
            extra={
                "event": "ai_insight_generation_failed",
                "status_code": status_code,
                "error_category": (
                    exc.category if isinstance(exc, ProviderError) else None
                ),
            },
        )

        if isinstance(exc, ProviderError) and status_code == 401:
            detail = (
                "The provider rejected the credentials (HTTP 401). Check that "
                "INSIGHT_API_KEY is active for the configured provider and that "
                "INSIGHT_PROVIDER and INSIGHT_BASE_URL match."
            )
        elif isinstance(exc, ProviderError) and status_code == 403:
            detail = (
                "The provider denied this request. Check account permissions "
                "and access to the configured model."
            )
        elif isinstance(exc, ProviderError) and status_code == 429:
            detail = "The provider rate limit or quota has been reached."
        elif isinstance(exc, ProviderError) and status_code == 503:
            detail = (
                "The AI provider is temporarily unavailable or overloaded "
                "(HTTP 503). Wait briefly before retrying."
            )
        elif isinstance(exc, ProviderError) and status_code is not None:
            detail = (
                f"The AI provider returned HTTP {status_code}. Check provider "
                "status and the configured model."
            )
        elif isinstance(exc, ProviderError) and exc.category == "timeout":
            detail = (
                "The provider request timed out, even after an automatic retry. "
                "Check network access and try again shortly."
            )
        elif isinstance(exc, ProviderError) and exc.category == "connection":
            detail = (
                "The app could not connect to the provider after an automatic "
                "retry. Check network access to the provider."
            )
        elif isinstance(exc, ProviderError) and exc.category == "invalid_response":
            detail = (
                "The provider responded, but its response could not be used. "
                "Check the configured model and try again."
            )
        elif isinstance(exc, ProviderError):
            detail = (
                "The AI provider could not be reached or returned an invalid "
                "response. Check the endpoint and network connection."
            )
        elif isinstance(exc, InsightValidationError):
            detail = f"The model response failed report validation: {exc}"
        else:
            detail = (
                "The AI provider configuration is invalid. Check the INSIGHT_* "
                "settings in your environment."
            )

        st.error(f"AI insights could not be generated. {detail} Please try again.")
        return

    # Save the successfully generated, validated InsightReport object.
    # Reporting dashboards can reuse this object without another LLM call.
    st.session_state[f"{workspace_key}_insight_report"] = report

    # Preserve the JSON representation for downloads and existing consumers.
    report_data = report.model_dump(mode="json")
    st.session_state[f"{workspace_key}_report"] = report_data

    st.subheader("Executive summary")
    st.write(report.executive_summary)

    st.subheader("Insights and recommendations")

    if not report.insights:
        st.info("The model did not return any validated insights.")

    for index, insight in enumerate(report.insights, start=1):
        with st.expander(
            f"{index}. {insight.title}",
            expanded=index == 1,
        ):
            st.markdown("**What the evidence shows**")
            st.write(insight.observation)

            st.markdown("**Potential business implication**")
            st.write(insight.business_implication)

            st.markdown("**Recommended next step**")
            st.write(insight.recommendation)

            st.markdown("**Evidence references**")
            st.write(", ".join(insight.evidence_refs))

            st.markdown("**Success metric**")
            st.write(insight.success_metric)

            st.caption(
                f"Priority: {insight.priority} · "
                f"Confidence: {insight.confidence} · "
                "Human review required"
            )

            if insight.validation_notes:
                st.markdown("**Validation notes**")
                for note in insight.validation_notes:
                    st.write(f"- {note}")

    if report.overall_limitations:
        st.subheader("Limitations")
        for limitation in report.overall_limitations:
            st.write(f"- {limitation}")

    st.download_button(
        "Download validated insights (JSON)",
        data=json.dumps(
            report_data,
            indent=2,
            ensure_ascii=False,
        ),
        file_name="ai_business_insights.json",
        mime="application/json",
        key=f"{workspace_key}_download",
    )
