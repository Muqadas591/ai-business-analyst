from types import SimpleNamespace

import business_analyst.analysis.dashboard as analysis_dashboard


def test_empty_trend_rows_do_not_create_a_plotly_chart(monkeypatch) -> None:
    shown_info: list[str] = []
    fake_streamlit = SimpleNamespace(
        subheader=lambda *args, **kwargs: None,
        info=lambda message: shown_info.append(str(message)),
        dataframe=lambda *args, **kwargs: None,
        plotly_chart=lambda *args, **kwargs: None,
    )

    def fail_if_chart_created(*args, **kwargs):
        raise AssertionError("An empty trend must not be plotted.")

    monkeypatch.setattr(analysis_dashboard, "st", fake_streamlit)
    monkeypatch.setattr(analysis_dashboard.px, "line", fail_if_chart_created)

    analysis_dashboard._render_trends({"revenue_by_date": []})

    assert shown_info == ["No valid date and metric pairs were found for this trend."]
