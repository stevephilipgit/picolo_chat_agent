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
    for endpoint in ("/sandbox/reset",):
        assert endpoint in source
    assert "operatorToken" not in source
    assert "approvalToken" not in source


def test_ui_has_distinct_truthful_run_states_and_safety_panels():
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    source = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    for label in ("Evidence", "Guardrail", "Decision and reply", "Action and mock call log"):
        assert label in html
    assert "operatorToken" not in html and "approvalToken" not in html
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
    for content in ("chatLauncher", "chatOrderContext", "product-grid", "guestForm", "chatForm"):
        assert content in html
    assert "data-demo" not in html and "startDemo" not in storefront
    assert (root / "operator.html").is_file()


def test_operator_ui_has_live_escalation_queue_and_human_reply_controls():
    root = ROOT / "ui"
    html = (root / "operator.html").read_text(encoding="utf-8")
    source = (root / "operator.js").read_text(encoding="utf-8")
    assert "Escalation queue" in html
    assert "id=\"escalationRows\"" in html
    assert "Take over conversation" in html
    assert "id=\"humanReplyForm\"" in html
    assert "id=\"operatorToken\"" not in html
    assert "id=\"approvalToken\"" not in html
    assert 'id="resetSandbox"' in html
    assert "Reset sandbox" in html
    assert "setInterval" not in source
    assert "$('#connect').addEventListener('click', connect)" in source
    for filter_name in ("all", "open", "escalated", "human_owned", "resolved"):
        assert f'data-inbox-filter="{filter_name}"' in html
    assert 'id="conversationSearch"' in html and 'id="customerPanel"' in html
    assert "operatorIdentity" not in html
    assert "SUPPORT CONSOLE" not in html
    assert 'id="connectionStatus"' in html
    assert "human_owned" in source and "last_message" in source
    assert "'/operator/session'" in source
    assert "Clear all local conversations" in source
    for endpoint in ("/takeover", "/messages"):
        assert endpoint in source


def test_storefront_supports_order_checkout_and_freeform_live_chat():
    html = (ROOT / "ui" / "storefront.html").read_text(encoding="utf-8")
    source = (ROOT / "ui" / "storefront.js").read_text(encoding="utf-8")
    assert 'id="bagButton"' in html and 'id="checkoutForm"' in html
    assert 'id="askAboutOrder"' in html
    assert 'id="checkoutAuthPrompt"' in html and 'id="checkoutSignIn"' in html
    assert 'id="checkoutAccount"' in html
    assert "checkoutAuthPrompt').classList.toggle('hidden', signedIn)" in source
    assert "placeOrder').classList.toggle('hidden', !signedIn)" in source
    assert "Log in or create an account before placing your order." in source
    assert "state.checkoutAuthPending = true" in source
    assert "state.account.email" in source
    assert "requestId !== state.accountLoadSeq" in source
    assert 'id="newChat"' in html and "$('#newChat').addEventListener('click', startNewChat)" in source
    assert "$('#newChat').classList.remove('hidden')" in source
    assert "localStorage.removeItem('picolo_active_conversation')" in source
    assert "Your sign-in session expired. Log in again" in source
    assert "'/checkout'" in source
    assert "state.accountToken ? { order_id: order.id } : { email: order.email, order_id: order.id }" in source
    assert "data-demo" not in html and "startDemo" not in source


def test_customer_account_and_agent_order_status_controls_are_present():
    storefront = (ROOT / "ui" / "storefront.html").read_text(encoding="utf-8")
    customer_js = (ROOT / "ui" / "storefront.js").read_text(encoding="utf-8")
    operator_html = (ROOT / "ui" / "operator.html").read_text(encoding="utf-8")
    operator_js = (ROOT / "ui" / "operator.js").read_text(encoding="utf-8")
    assert 'id="accountLoginForm"' in storefront and 'id="accountRegisterForm"' in storefront
    assert 'id="authModeSwitch"' in storefront and 'id="showLoginAccount"' in storefront
    assert 'id="showRegisterAccount"' in storefront and 'id="accountRegisterForm" class="hidden"' in storefront
    assert "function setAuthMode(mode)" in customer_js
    assert "targetEmail.value = sourceEmail.value" in customer_js
    assert "'/account/orders'" in customer_js and "`/account/${mode}`" in customer_js
    assert "account-orders-table" in customer_js and "Order ID" in customer_js
    assert "renderTranscript(result.conversation.messages || [])" in customer_js
    sandbox_html = (ROOT / "ui" / "sandbox.html").read_text(encoding="utf-8")
    sandbox_js = (ROOT / "ui" / "sandbox.js").read_text(encoding="utf-8")
    assert 'id="orderRows"' in sandbox_html
    assert 'id="orderSearch"' in sandbox_html and 'id="ordersNext"' in sandbox_html
    assert "'/operator/orders'" not in operator_js
    assert "/operator/orders/" in sandbox_js and "method: 'PATCH'" in sandbox_js
    assert "method: 'DELETE'" in sandbox_js and "window.confirm" in sandbox_js
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert unsafe not in sandbox_js
    assert 'href="/sandbox"' in operator_html and 'href="/sandbox"' in sandbox_html


def test_product_modules_share_one_cross_page_navigation():
    storefront = (ROOT / "ui" / "storefront.html").read_text(encoding="utf-8")
    operator = (ROOT / "ui" / "operator.html").read_text(encoding="utf-8")
    workbench = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    for page in (storefront, operator, workbench):
        assert 'href="/"' in page and 'href="/operator"' in page and 'href="/ui/"' in page


def test_ui_pipeline_uses_architecture_order_and_combines_identity_checks():
    source = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert "['ingest', 'classify', 'identity', 'investigate', 'policy', 'decide'" in source
    assert "'guardrail', 'approval', 'act', 'reply', 'audit', 'error'" in source
    assert "name.startsWith('identity_check')" in source
    assert "entry.input_summary" in source and "entry.output_summary" in source
    assert "entry.latency_ms" in source and "entry.branch_taken" in source
    assert "entry.rule_fired" in source and "entry.tokens" in source
    for stage in ("Request understanding", "Investigation", "Evidence collection", "Policy evaluation",
                  "Guardrail validation", "Decision and response", "Action execution and verification"):
        assert stage in source
    for state in ("complete", "skipped", "failed", "blocked", "waiting"):
        assert f"'{state}'" in source
