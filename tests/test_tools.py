import ast
import asyncio
import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.responses import JSONResponse

from agent.tools.client import ApiClient, ApiNotFound, ApiServerError, ApiTimeoutError
from agent.tools.read import ReadTools
from agent.tools.write import WriteTools
from mock_server.main import app


@app.middleware("http")
async def controlled_http_behaviors(request, call_next):
    if request.headers.get("x-force-error") == "always":
        return JSONResponse({"detail": "temporary"}, status_code=500)
    if request.url.path == "/shopify/customers" and getattr(app.state, "fail_customers_once", 0):
        app.state.fail_customers_once -= 1
        return JSONResponse({"detail": "temporary"}, status_code=500)
    if request.url.path == "/shopify/customers/1" and getattr(app.state, "delay_customer", False):
        await asyncio.sleep(0.2)
    return await call_next(request)


@pytest.fixture(scope="module")
def live_mock_server(tmp_path_factory):
    database = tmp_path_factory.mktemp("mock-api") / "tools.db"
    previous_database = os.environ.get("DATABASE_PATH")
    os.environ["DATABASE_PATH"] = str(database)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 8
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=2)
        raise RuntimeError("Mock server did not start")
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
    if previous_database is None:
        os.environ.pop("DATABASE_PATH", None)
    else:
        os.environ["DATABASE_PATH"] = previous_database


def test_read_wrappers_over_real_http(live_mock_server):
    with ApiClient(live_mock_server) as client:
        tools = ReadTools(client)
        customer = tools.get_customer("customer1@example.com")
        assert customer.id == 1
        repeat_refund_customer = tools.get_customer("customer4@example.com")
        assert repeat_refund_customer.refund_count == 3
        orders = tools.list_orders(customer.id)
        assert len(orders) == 4
        assert any(order.id == 1099 for order in orders)
        order = tools.get_order(1001)
        assert order.total_price.as_tuple().exponent <= -1
        assert tools.get_fulfillment(1001).tracking_number == "MOCK1001"
        assert tools.get_tracking("MOCK1001").status == "stuck"
        assert any(ticket.id == 5001 for ticket in tools.get_ticket_history(customer.id))
        chunks = tools.search_policy("refunds")
        assert any(chunk.rule_id == "REF-2" and chunk.source == "refunds.md" for chunk in chunks)


def test_write_wrappers_require_keys_and_are_idempotent(live_mock_server):
    with ApiClient(live_mock_server) as client:
        tools = WriteTools(client)
        with pytest.raises(TypeError):
            tools.issue_refund(1001)  # type: ignore[call-arg]
        with pytest.raises(ValueError):
            tools.issue_refund(1001, " ")
        first = tools.issue_refund(1001, "refund-key-1001")
        second = tools.issue_refund(1001, "refund-key-1001")
        assert first == second
        assert tools.create_replacement(1002, "replacement-key").response["status"] == "requested"
        assert tools.cancel_order(1040, "cancel-key").response["cancelled"] is True
        cancelled = ReadTools(client).get_order(1040)
        assert cancelled.status == "cancelled" and cancelled.cancelled is True
        assert tools.escalate_ticket(5001, "escalate-key", "policy review").response["status"] == "escalated"
        sent = tools.send_reply(5001, "reply-key", "We are reviewing the shipment.")
        assert sent.response["messages"][-1]["body"] == "We are reviewing the shipment."


def test_not_found_maps_to_clean_typed_error(live_mock_server):
    with ApiClient(live_mock_server, retries=0) as client:
        with pytest.raises(ApiNotFound):
            ReadTools(client).get_order(999999)


def test_retry_after_server_error_over_real_http(live_mock_server):
    app.state.fail_customers_once = 1
    with ApiClient(live_mock_server, retries=1, backoff_seconds=0) as client:
        customer = ReadTools(client).get_customer("customer1@example.com")
    assert customer.id == 1
    assert app.state.fail_customers_once == 0


def test_retries_exhausted_server_error_is_typed(live_mock_server):
    with ApiClient(live_mock_server, retries=0) as client:
        with pytest.raises(ApiServerError):
            client.request_json("GET", "/shopify/customers", headers={"x-force-error": "always"})


def test_timeout_maps_to_clean_typed_error(live_mock_server):
    app.state.delay_customer = True
    try:
        with ApiClient(live_mock_server, timeout=0.03, retries=0) as client:
            with pytest.raises(ApiTimeoutError):
                client.request_json("GET", "/shopify/customers/1")
    finally:
        app.state.delay_customer = False


def test_read_and_investigation_modules_cannot_import_write_tools():
    project = Path(__file__).parents[1]
    sources = [project / "agent" / "tools" / "read.py"]
    sources.extend((project / "agent").rglob("*investigat*.py"))
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(alias.name != "agent.tools.write" for alias in node.names), source
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "agent.tools.write", source
                assert not (node.module == "agent.tools" and any(alias.name == "write" for alias in node.names)), source
