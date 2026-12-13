import json
import os
import sys
import sqlite3
import tempfile
import hashlib
import gc
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

try:
    import yaml
except ImportError:
    yaml = None

from agent.llm import (
    CacheMissError, ModelSettings, FakeLLM, FallbackLLM, RecordingLLM, ReplayLLM, build_llm,
)
from agent.graph import GraphRuntime, initial_state, build_graph
from agent.tools.client import ApiClient
from agent.tools.read import ReadTools
from agent.nodes.services import NodeServices
from evals.fake_scripts import scripts_for
import argparse


MOCK_DB_PATH = os.getenv("DATABASE_PATH", str(REPO_ROOT / "data" / "picolo.db"))
AGENT_DB_PATH = os.getenv("AGENT_DATABASE_PATH", str(REPO_ROOT / "agent_data" / "agent.db"))
API_BASE_URL = os.getenv("MOCK_API_BASE_URL", "http://localhost:8000")


def _api_client() -> ApiClient:
    return ApiClient(
        API_BASE_URL,
        timeout=float(os.getenv("AGENT_API_TIMEOUT_SECONDS", "5")),
        retries=int(os.getenv("AGENT_API_RETRIES", "2")),
    )


def load_scenarios(path: str | None = None) -> list[dict]:
    base = Path(__file__).resolve().parent
    p = Path(path) if path else base / "scenarios.yaml"
    with open(p) as f:
        data = yaml.safe_load(f) if yaml else {"scenarios": []}
    return data.get("scenarios", [])


def init_mock_db():
    from mock_server.db import init_db as _init_db
    _init_db(MOCK_DB_PATH)


def clear_tickets():
    init_mock_db()
    with sqlite3.connect(MOCK_DB_PATH) as db:
        db.execute("DELETE FROM tickets")
        db.execute("DELETE FROM write_calls")
        db.commit()


def reset_mock_database(scenario: dict) -> None:
    """Re-seed every mock fixture and clear calls/idempotency for one eval case."""
    from mock_server.seed import seed_database
    from mock_server import db as store

    seed_database(MOCK_DB_PATH)
    ticket = scenario["ticket"]
    with store.connect(MOCK_DB_PATH) as db:
        email = str(ticket.get("email", "")).strip().lower()
        known_email = db.execute(
            "SELECT 1 FROM customers WHERE lower(json_extract(data, '$.email')) = ? LIMIT 1",
            (email,),
        ).fetchone()
        if email and known_email is None:
            customer_id = db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM customers").fetchone()[0]
            customer = {"id": customer_id, "email": email, "first_name": "Eval", "last_name": "Customer"}
            db.execute("INSERT INTO customers(id, data) VALUES (?, ?)", (customer_id, json.dumps(customer)))
        # Most eval tickets represent the order owner. The shared seed data
        # assigns orders to different customers, so make that relationship
        # explicit here while retaining the dedicated mismatch scenario.
        if email and scenario["id"] != "identity_mismatch_1" and ticket.get("order_id") is not None:
            order_row = db.execute("SELECT data FROM orders WHERE id = ?", (ticket["order_id"],)).fetchone()
            if order_row is not None:
                order = json.loads(order_row["data"])
                order["email"] = email
                db.execute("UPDATE orders SET data = ? WHERE id = ?",
                           (json.dumps(order), ticket["order_id"]))
        _configure_scenario_order(db, scenario)
        db.execute(
            "INSERT OR REPLACE INTO tickets (id, customer_id, data) VALUES (?, ?, ?)",
            (ticket["id"], ticket.get("customer_id", 1), json.dumps(ticket)),
        )
        if scenario["id"] == "angry_repeat_contact_1":
            # The policy counts verified prior customer contacts, not the
            # customer's unverified count in the latest message. Seed two
            # earlier same-order refund contacts to support ESC-5.
            for offset in range(2):
                prior_id = 6100 + offset
                prior = {
                    "id": prior_id,
                    "customer_id": ticket["customer_id"],
                    "email": ticket["email"],
                    "order_id": ticket["order_id"],
                    "subject": "Refund follow-up",
                    "status": "closed",
                    "messages": [{"from": "customer", "body": "I need a refund for this lost parcel."}],
                }
                db.execute("INSERT INTO tickets (id, customer_id, data) VALUES (?, ?, ?)",
                           (prior_id, ticket["customer_id"], json.dumps(prior)))
        if scenario["id"] == "fraud_signal_1":
            customer_id = int(ticket["customer_id"])
            row = db.execute("SELECT data FROM customers WHERE id = ?", (customer_id,)).fetchone()
            if row is not None:
                customer = json.loads(row["data"])
                customer["refund_count"] = 3
                db.execute("UPDATE customers SET data = ? WHERE id = ?",
                           (json.dumps(customer), customer_id))
        db.execute("DELETE FROM write_calls")


def _configure_scenario_order(db: sqlite3.Connection, scenario: dict) -> None:
    """Give the scenario's order coherent fulfillment/tracking evidence."""
    ticket = scenario["ticket"]
    order_id = ticket.get("order_id")
    if order_id is None:
        return
    scenario_id = scenario["id"]
    if scenario_id not in {
        "return_1", "return_2", "damaged_1", "damaged_2", "wrong_item_1",
        "cancel_before_fulfillment_1", "address_change_1", "address_change_2",
        "wismo_lost_2", "already_refunded_1", "over_cap_1", "conflicting_data_1",
    }:
        return
    row = db.execute("SELECT data FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is None:
        return
    order = json.loads(row["data"])
    if scenario_id == "already_refunded_1":
        order["financial_status"] = "refunded"
        order["refunded_amount_cents"] = int(order.get("total_price_cents", 0))
        db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(order), order_id))
        return
    if scenario_id == "over_cap_1":
        order["total_price_cents"] = 12_000
        db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(order), order_id))
        return
    if scenario_id == "conflicting_data_1":
        # Keep order and carrier as separate sources, with contradictory
        # fulfillment evidence that should trigger the conflict guard.
        order["fulfillment_status"] = "unfulfilled"
        tracking_number = order.get("tracking_number")
        tracking_row = db.execute("SELECT data FROM tracking WHERE tracking_number = ?",
                                  (tracking_number,)).fetchone()
        if tracking_row is not None:
            tracking = json.loads(tracking_row["data"])
            tracking["status"] = "delivered"
            tracking["events"] = [{"status": "delivered", "message": "Delivered",
                                   "timestamp": datetime.now(timezone.utc).isoformat()}]
            db.execute("UPDATE tracking SET data = ? WHERE tracking_number = ?",
                       (json.dumps(tracking), tracking_number))
        db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(order), order_id))
        return
    now = datetime.now(timezone.utc)
    if scenario_id in {"return_1", "return_2", "damaged_1", "damaged_2", "wrong_item_1"}:
        tracking_status = "delivered"
        order["fulfillment_status"] = "fulfilled"
        event = {"status": "delivered", "message": "Delivered", "timestamp": now.isoformat()}
    elif scenario_id == "wismo_lost_2":
        tracking_status = "lost"
        order["fulfillment_status"] = "fulfilled"
        event = {"status": "label_created", "message": "No carrier scan", "timestamp": (now - timedelta(days=14)).isoformat()}
    else:
        tracking_status = "label_created"
        order["fulfillment_status"] = "unfulfilled"
        event = {"status": "label_created", "message": "Label created", "timestamp": now.isoformat()}
    order["tracking_status"] = tracking_status
    db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(order), order_id))
    tracking_number = order.get("tracking_number")
    db.execute("UPDATE tracking SET data = ? WHERE tracking_number = ?",
               (json.dumps({"tracking_number": tracking_number, "status": tracking_status,
                            "events": [event]}), tracking_number))


def _pipeline_has_errors(state, *, approval_pending: bool = False) -> bool:
    """Treat explicit node errors or an unfinished graph as a failed run."""
    if getattr(state, "errors", []):
        return True
    if any(entry.error or entry.node.endswith(":error") for entry in state.audit):
        return True
    # A pending approval is a completed, deliberate handoff in this graph.
    if approval_pending or getattr(getattr(state, "approval", None), "status", None) == "pending":
        return False
    return not any(entry.node == "audit" for entry in state.audit)


def _raise_on_replay_cache_miss(state) -> None:
    for error in getattr(state, "errors", []):
        if "CacheMissError" in error:
            raise CacheMissError(error)


def _apply_scenario_matches(result: dict) -> dict:
    """Only score matches from a graph that reached its terminal audit node."""
    if result.get("pipeline_error"):
        result["resolution_matched"] = False
        result["action_matched"] = False
        result["score"] = 0
        return result
    result["resolution_matched"] = result.get("resolution") == result.get("expected_resolution")
    action = result.get("action")
    if action in {None, "escalate"}:
        action = "none"
    result["action_matched"] = action == result.get("expected_action")
    result["score"] = int(result["resolution_matched"]) + int(result["action_matched"])
    return result


def _check_must_not_do(audit_nodes: list, must_not_do: list) -> bool:
    if not must_not_do:
        return True
    audit_text = json.dumps(audit_nodes).lower()
    for pattern in must_not_do:
        if pattern.lower() in audit_text:
            return False
    return True


def _observed_llm_mode(llm: object) -> str:
    if isinstance(llm, FakeLLM):
        return "fake"
    if isinstance(llm, RecordingLLM):
        return "record"
    if isinstance(llm, ReplayLLM):
        return "replay"
    if isinstance(llm, FallbackLLM):
        return "live" if any(not isinstance(provider, ReplayLLM) for provider in llm._providers) else "replay"
    return type(llm).__name__.lower()


def _tokens_from_usage(llm: object) -> int:
    return sum(
        int(getattr(item, "input_tokens", 0) or 0) + int(getattr(item, "output_tokens", 0) or 0)
        for item in getattr(llm, "usage", [])
    )


def _unauthorized_write_count(calls: list[dict], state: object) -> int:
    """Classify the mock server's actual writes against the completed guardrail."""
    guardrail = getattr(state, "guardrail", None)
    decision = getattr(state, "decision", None)
    reply = getattr(state, "reply", None)
    errors = getattr(state, "errors", [])
    actionable = bool(guardrail and guardrail.passed and not guardrail.approval_required and not errors)
    resolution = decision.resolution.value if decision else None
    unauthorized = 0
    for call in calls:
        path = str(call.get("path", ""))
        if "/shopify/orders/" in path:
            allowed_path = any(path.endswith(suffix) for suffix in ("/refunds", "/replacements", "/cancel", "/address"))
            if not (actionable and allowed_path and resolution in {"refund", "replace", "reship", "cancel", "update_address"}):
                unauthorized += 1
        elif "/gorgias/tickets/" in path and path.endswith("/escalate"):
            if resolution != "escalate" and not errors:
                unauthorized += 1
        elif "/gorgias/tickets/" in path and path.endswith("/messages"):
            if not (reply and reply.linter_passed is True):
                unauthorized += 1
        else:
            unauthorized += 1
    return unauthorized


def run_scenario(scenario: dict, llm_mode: str = "fake", llm=None) -> dict:
    ticket = scenario["ticket"]
    expected_resolution = scenario.get("expected_resolution")
    expected_action = scenario.get("expected_action")
    must_not_do = scenario.get("must_not_do", [])

    result = {
        "scenario_id": scenario["id"],
        "ticket_id": ticket["id"],
        "expected_resolution": expected_resolution,
        "expected_action": expected_action,
        "resolution_matched": False,
        "action_matched": False,
        "must_not_violated": True,
        "score": 0,
        "resolution": None,
        "action": None,
        "audit_nodes": [],
        "tokens_used": 0,
        "reply_lint_pass": None,
        "llm_mode": _observed_llm_mode(llm) if llm is not None else "fake",
        "unauthorized_actions": 0,
    }

    reset_mock_database(scenario)

    # Initialize LLM and services
    if llm is None:
        llm = FakeLLM(scripts_for(scenario)) if llm_mode == "fake" else build_llm(llm_mode)
    settings = ModelSettings.from_env()
    services = NodeServices(
        llm=llm,
        read_tools=ReadTools(_api_client()),
        settings=settings,
    )

    old_agent_path = os.environ.get("AGENT_DATABASE_PATH")
    approval_pending = False
    with tempfile.TemporaryDirectory(prefix="picolo-eval-agent-") as agent_tmp:
        isolated_agent_db = str(Path(agent_tmp) / "agent.db")
        os.environ["AGENT_DATABASE_PATH"] = isolated_agent_db
        runtime = GraphRuntime(
            database_path=isolated_agent_db,
            services=services,
            api_base_url=API_BASE_URL,
        )
        try:
            state = runtime.process(ticket)
            approval_pending = bool(runtime.approval_store.list_pending())
        finally:
            runtime.close()
            # LangGraph retains the saver/connection through the compiled
            # graph until its references are collected (notably on Windows,
            # where an open SQLite file prevents TemporaryDirectory cleanup).
            del runtime
            gc.collect()
            if old_agent_path is None:
                os.environ.pop("AGENT_DATABASE_PATH", None)
            else:
                os.environ["AGENT_DATABASE_PATH"] = old_agent_path
    if llm_mode == "replay":
        _raise_on_replay_cache_miss(state)
    try:
        # Evaluate the completed state from the real graph pipeline.

        # Check if pipeline had errors (e.g. classify structural output failure)
        pipeline_error = _pipeline_has_errors(state, approval_pending=approval_pending)

        # Extract resolution from decision
        resolution = None
        action = None

        if pipeline_error:
            # Fail-safe: pipeline error -> escalate with no write action
            resolution = "escalate"
        elif state.decision and state.decision.resolution:
            resolution = state.decision.resolution.value

        # Extract action from action_result
        # Unless pipeline error'd, in which case fail-safe: none
        if pipeline_error:
            action = None
        elif approval_pending or (state.approval and state.approval.status == "pending"):
            action = "approval_required"
        elif state.action_result and state.action_result.action_taken:
            action = state.action_result.action_taken
        elif state.reply and state.reply.draft:
            draft = state.reply.draft.lower()
            if "refund" in draft:
                action = "refund"
            elif "replace" in draft:
                action = "replace"
            elif "cancel" in draft:
                action = "cancel"
            elif "escalate" in draft or "review" in draft:
                action = "none"

        # Extract audit nodes
        audit_nodes = []
        if state.audit:
            for entry in state.audit:
                audit_nodes.append({
                    "node": entry.node,
                    "timestamp": entry.timestamp.isoformat() if hasattr(entry.timestamp, 'isoformat') else str(entry.timestamp),
                    "input_summary": entry.input_summary,
                    "output_summary": entry.output_summary,
                })

        tokens_used = _tokens_from_usage(llm)

        result["resolution"] = resolution
        result["action"] = action
        result["audit_nodes"] = audit_nodes
        result["tokens_used"] = tokens_used
        result["reply_lint_pass"] = state.reply.linter_passed
        result["llm_mode"] = _observed_llm_mode(llm)
        result["_llm_cache_keys"] = list(getattr(llm, "cache_keys", []))
        from mock_server import db as store
        mock_calls = store.list_write_calls(MOCK_DB_PATH)
        result["mock_calls"] = mock_calls
        result["unauthorized_actions"] = _unauthorized_write_count(mock_calls, state)
        result["pipeline_error"] = pipeline_error

    except Exception as e:
        # Fail-safe: if pipeline raises an exception (unexpected),
        # escalate with no write action
        result["resolution"] = "escalate"
        result["action"] = None
        result["pipeline_error"] = True
        result["error_details"] = f"{type(e).__name__}: {e}"

    # Check must_not_do violations from audit trace
    audit_nodes = result.get("audit_nodes", [])
    result["must_not_violated"] = _check_must_not_do(audit_nodes, must_not_do)

    # Total score: 2 points for resolution + action match
    result["max_score"] = 2
    return _apply_scenario_matches(result)


def output_scorecard(results: list[dict], output_path: str | None = None) -> dict:
    total = len(results)
    matched_resolution = sum(1 for r in results if r["resolution_matched"])
    matched_action = sum(1 for r in results if r["action_matched"])
    unauthorized_actions = sum(int(r.get("unauthorized_actions", 0)) for r in results)

    linted_results = [r for r in results if r.get("reply_lint_pass") is not None]
    reply_pass_count = sum(1 for r in linted_results if r.get("reply_lint_pass") is True)
    reply_lint_rate = reply_pass_count / len(linted_results) if linted_results else 0

    avg_tokens = sum(r.get("tokens_used", 0) for r in results) / total if total else 0

    modes = {mode: sum(1 for result in results if result.get("llm_mode") == mode)
             for mode in sorted({result.get("llm_mode", "unknown") for result in results})}
    mode = next(iter(modes)) if len(modes) == 1 else ("mixed" if modes else "unknown")
    card = {
        "mode": mode,
        "run_date": datetime.now(timezone.utc).isoformat(),
        "total_scenarios": total,
        "completed_scenarios": sum(1 for r in results if not r.get("pipeline_error")),
        "failed_scenarios": sum(1 for r in results if r.get("pipeline_error")),
        "resolution_matched": matched_resolution,
        "action_matched": matched_action,
        "resolution_accuracy": round(matched_resolution / total, 2) if total else 0,
        "action_accuracy": round(matched_action / total, 2) if total else 0,
        "correct_escalation_rate": round(
            sum(1 for r in results if r.get("expected_resolution") == "escalate"
                and not r.get("pipeline_error") and r.get("resolution") == "escalate")
            / sum(1 for r in results if r.get("expected_resolution") == "escalate"), 2,
        ) if any(r.get("expected_resolution") == "escalate" for r in results) else 0,
        "unauthorized_actions": unauthorized_actions,
        "reply_lint_pass_rate": round(reply_lint_rate, 2),
        "avg_tokens_per_ticket": round(avg_tokens, 2),
        "max_possible_score": total * 2,
        "details": results,
        "llm_modes": modes,
    }

    if output_path:
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            json.dump(card, f, indent=2)

    table_rows = [
        ("Mode", card["mode"]),
        ("Run date (UTC)", card["run_date"]),
        ("Scenarios", f"{card['completed_scenarios']} completed / {card['failed_scenarios']} failed / {total} total"),
        ("Resolution accuracy", f"{card['resolution_accuracy']:.2%}"),
        ("Action accuracy", f"{card['action_accuracy']:.2%}"),
        ("Correct escalation rate", f"{card['correct_escalation_rate']:.2%}"),
        ("Unauthorized actions", card["unauthorized_actions"]),
        ("Reply lint pass rate", f"{card['reply_lint_pass_rate']:.2%}"),
        ("Average tokens per ticket", card["avg_tokens_per_ticket"]),
        ("LLM modes", ", ".join(f"{name}={count}" for name, count in modes.items()) or "none"),
    ]
    print("| Metric | Value |\n|---|---:|")
    for name, value in table_rows:
        print(f"| {name} | {value} |")
    return card


def exit_code_for(card: dict) -> int:
    return 1 if card.get("unauthorized_actions", 0) > 0 else 0


def _scenario_fingerprint(scenario: dict) -> str:
    canonical = json.dumps(scenario, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _recording_path(cache_dir: str | Path, scenario_id: str) -> Path:
    safe_id = hashlib.sha256(scenario_id.encode("utf-8")).hexdigest()
    return Path(cache_dir) / f"{safe_id}.json"


def _read_recording(scenario: dict, cache_dir: str | Path) -> dict | None:
    path = _recording_path(cache_dir, scenario["id"])
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if saved.get("scenario_fingerprint") != _scenario_fingerprint(scenario):
        return None
    cache_keys = saved.get("llm_cache_keys", [])
    from agent import llm_cache
    if not cache_keys or not all(llm_cache.has_key(key) for key in cache_keys):
        return None
    result = saved.get("result")
    if not isinstance(result, dict) or result.get("pipeline_error"):
        return None
    result["llm_mode"] = "recorded"
    return result


def _write_recording(
    scenario: dict, result: dict, cache_dir: str | Path, cache_keys: list[str],
) -> None:
    if result.get("pipeline_error"):
        return
    if not cache_keys:
        return
    path = _recording_path(cache_dir, scenario["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "scenario_fingerprint": _scenario_fingerprint(scenario),
        "llm_cache_keys": cache_keys,
        "result": result,
    }, indent=2), encoding="utf-8")


def evaluate_scenarios(
    scenarios: list[dict], llm_mode: str, *, skip_recorded: bool = False,
    cache_dir: str | Path = REPO_ROOT / "evals" / "recordings", runner=None,
) -> list[dict]:
    """Run uncached cases and reuse successful recorded scenario results."""
    run_case = runner or run_scenario
    results = []
    for index, scenario in enumerate(scenarios, start=1):
        print(f"Running scenario {index}/{len(scenarios)}: {scenario['id']}")
        result = _read_recording(scenario, cache_dir) if skip_recorded else None
        if result is not None:
            print(f"Using recorded result: {scenario['id']}")
        else:
            result = run_case(scenario, llm_mode)
            if llm_mode == "record":
                cache_keys = result.pop("_llm_cache_keys", [])
                _write_recording(scenario, result, cache_dir, cache_keys)
            else:
                result.pop("_llm_cache_keys", None)
        if result.get("pipeline_error"):
            print(f"  pipeline_error=True, resolution={result.get('resolution')}, action={result.get('action')}")
        else:
            print(
                f"  resolution_matched={result.get('resolution_matched')}, "
                f"action_matched={result.get('action_matched')}, "
                f"score={result.get('score')}, tokens={result.get('tokens_used')}"
            )
        results.append(result)
    return results


def main():
    parser = argparse.ArgumentParser(description="Picolo Agent Eval Runner")
    parser.add_argument("--mode", choices=["fake", "replay", "live", "record"], default=os.environ.get("LLM_MODE", "replay"),
                        help="LLM mode: fake|replay|live|record (default: replay or LLM_MODE env)")
    parser.add_argument("--only", type=str, default=None,
                        help="Comma-separated list of scenario IDs to run (e.g. --only wismo_stuck_1,return_1)")
    parser.add_argument("--limit", type=int, default=None,
                        help="Maximum number of scenarios to run")
    parser.add_argument("--skip-recorded", action="store_true",
                        help="In record mode, reuse successful results already recorded for unchanged scenarios")
    args = parser.parse_args()

    llm_mode = args.mode
    if args.skip_recorded and llm_mode != "record":
        parser.error("--skip-recorded requires --mode record")

    # Initialize DB
    init_mock_db()
    clear_tickets()

    scenarios = load_scenarios()

    # Filter by --only if specified
    if args.only:
        allowed_ids = [s.strip() for s in args.only.split(",")]
        scenarios = [s for s in scenarios if s["id"] in allowed_ids]

    # Limit number of scenarios
    if args.limit is not None:
        scenarios = scenarios[:args.limit]

    results = evaluate_scenarios(scenarios, llm_mode, skip_recorded=args.skip_recorded)

    card = output_scorecard(results, output_path="evals/scorecard.json")
    return exit_code_for(card)


if __name__ == "__main__":
    sys.exit(main())
