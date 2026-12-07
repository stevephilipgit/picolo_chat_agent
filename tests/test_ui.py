from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_ui_renders_ticket_content_without_html_sinks():
    source = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert "textContent" in source
    assert "createElement" in source
    for unsafe_sink in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert unsafe_sink not in source


def test_ui_is_connected_to_real_run_approval_and_scorecard_routes():
    source = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    for endpoint in ("/tickets", "/tickets/process", "/approvals", "/evals/scorecard", "/mock/calls"):
        assert endpoint in source
