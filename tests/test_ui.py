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
    for endpoint in ("/demo/reset", "X-Approval-Token", "X-Approver"):
        assert endpoint in source


def test_ui_has_distinct_truthful_run_states_and_safety_panels():
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    source = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    for label in ("APPROVER NAME", "APPROVAL TOKEN", "OPERATOR ACCESS TOKEN", "Evidence", "Guardrail",
                  "Decision and reply", "Action and mock call log"):
        assert label in html
    for field in ("state.run_status", "state.identity?.verified", "state.evidence?.policy_chunks",
                  "state.approval?.status", "state.action_result?.api_response"):
        assert field in source


def test_customer_storefront_and_operator_console_use_safe_dom_and_real_routes():
    root = ROOT / "ui"
    storefront = (root / "storefront.js").read_text(encoding="utf-8")
    operator = (root / "operator.js").read_text(encoding="utf-8")
    html = (root / "storefront.html").read_text(encoding="utf-8")
    for source in (storefront, operator):
        assert "textContent" in source and "createElement" in source
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
            assert unsafe not in source
    for endpoint in ("/catalog", "/conversations", "/customers/"):
        assert endpoint in storefront
    for endpoint in ("/operator/conversations", "/operator/calls", "/approvals/",
                     "/takeover", "/messages"):
        assert endpoint in operator
    for content in ("chatLauncher", "demoPrompts", "product-grid", "guestForm", "chatForm"):
        assert content in html
    assert (root / "operator.html").is_file()


def test_operator_ui_has_live_escalation_queue_and_human_reply_controls():
    root = ROOT / "ui"
    html = (root / "operator.html").read_text(encoding="utf-8")
    source = (root / "operator.js").read_text(encoding="utf-8")
    assert "Escalation queue" in html
    assert "id=\"escalationRows\"" in html
    assert "Take over conversation" in html
    assert "id=\"humanReplyForm\"" in html
    assert "setInterval(() => { if (!document.hidden) connect(); }, 5000)" in source
    assert "human_owned" in source and "last_message" in source
    assert "X-Operator-Name" in source
    for endpoint in ("/takeover", "/messages"):
        assert endpoint in source


def test_ui_pipeline_uses_architecture_order_and_combines_identity_checks():
    source = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert "['ingest', 'classify', 'identity', 'investigate', 'policy', 'decide'" in source
    assert "'guardrail', 'approval', 'act', 'reply', 'audit', 'error'" in source
    assert "name.startsWith('identity_check')" in source
    assert "entry.input_summary" in source and "entry.output_summary" in source
    assert "entry.latency_ms" in source and "entry.branch_taken" in source
    assert "entry.rule_fired" in source and "entry.tokens" in source
