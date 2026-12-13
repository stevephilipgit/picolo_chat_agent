import re

from agent.llm import LLMCallError, classify_ticket
from agent.intents import normalize_intents
from agent.nodes.common import audited
from agent.nodes.services import NodeServices
from agent.state import AgentState, Classification


def _plain_order_status_question(body: str, order_id: int | None) -> bool:
    if order_id is None:
        return False
    return bool(re.search(
        r"\b(?:status|tracking|shipped|where\s+is|where's|check\s+(?:my\s+)?order|update\s+on\s+(?:my\s+)?order)\b",
        body.casefold(),
    ))


_STATUS_RECHECK = re.compile(
    r"\b(?:check|recheck|look|refresh|update|verify)\b.{0,32}\b(?:now|again|latest|status|tracking)\b",
    re.I,
)
_ETA_FOLLOWUP = re.compile(r"\b(?:how\s+many\s+(?:business\s+)?days|how\s+long|when\s+(?:will|should)\s+it\s+arrive)\b", re.I)
_ORDER_NUMBER = re.compile(r"\b(?:order\s*)?#?\s*(\d{4,})\b", re.I)
_ORDER_LIST_REQUEST = re.compile(
    r"\b(?:my|recent|all|these)\s+orders\b|\borders\s+(?:on\s+my\s+account|i\s+placed)\b",
    re.I,
)
_DELIVERY_ETA_QUESTION = re.compile(
    r"\b(?:when\s+(?:will|should|can)\s+(?:(?:my|the)\s+)?order\s+(?:arrive|be\s+delivered)|"
    r"(?:in\s+)?how\s+many\s+(?:business\s+)?days\s+(?:until|before|to\s+receiv(?:e|ie)|will\s+(?:i|we)\s+(?:rec(?:ei|ie)ve|get))|"
    r"how\s+long\s+(?:until|before|for)\s+(?:my\s+)?(?:order|package|shipment)|"
    r"(?:estimated|expected)\s+delivery|delivery\s+(?:date|estimate)|\beta\b)",
    re.I,
)
_DELIVERY_PROBLEM_ASSERTION = re.compile(
    r"\b(?:late|overdue|lost|stuck|not\s+moving|no\s+movement|not\s+received|never\s+arrived|didn['’]?t\s+arrive)\b",
    re.I,
)
_GREETING_ONLY = re.compile(r"^(?:hi+|hey+|hello+|good\s+(?:morning|afternoon|evening)|howdy)[!. ,]*$", re.I)
_THANKS_ONLY = re.compile(r"^(?:thanks?|thank\s+you|thx|got\s+it|okay|ok|understood)[!. ,]*$", re.I)
_HUMAN_REQUEST = re.compile(r"\b(?:human|person|representative|agent)\b.{0,24}\b(?:please|support|talk|speak|connect|someone)?\b|\b(?:talk|speak|connect)\s+(?:to|with)\s+(?:a\s+)?(?:human|person|representative)\b", re.I)
_REFUND_STATUS_QUESTION = re.compile(
    r"\brefund\b.{0,40}\b(?:status|processed|issued|complete|completed|received|arrived|through)\b|"
    r"\b(?:has|was|did)\s+(?:the\s+)?refund\b",
    re.I,
)
_REFUND_ACTION_REQUEST = re.compile(
    r"\b(?:want|need|request)\s+(?:to\s+)?(?:get\s+)?(?:a\s+)?refund\b|"
    r"\b(?:issue|give|process)\b.{0,24}\brefund\b|\brefund\s+me\b",
    re.I,
)


def _is_order_list_request(body: str) -> bool:
    if _ORDER_NUMBER.search(body) or not _ORDER_LIST_REQUEST.search(body):
        return False
    return bool(re.search(r"\b(?:show|list|check|look\s+up|see|get|view)\b", body, re.I))


def _status_followup(state: AgentState, result: Classification) -> Classification | None:
    """Bind an explicit short recheck to the immediately preceding status exchange.

    Only carries a read-only status intent. Other previous intents (refund,
    exchange, cancellation) are never replayed by an ambiguous follow-up.
    """
    body = state.ticket.normalized.body
    if not (_STATUS_RECHECK.search(body) or _ETA_FOLLOWUP.search(body)) or not set(result.intents).issubset({"other", "where_is_order", "delivery_estimate"}):
        return None
    messages = state.ticket.raw.get("messages", [])
    if not isinstance(messages, list):
        return None
    latest_customer = next((index for index in range(len(messages) - 1, -1, -1)
                            if isinstance(messages[index], dict)
                            and messages[index].get("from") in {"customer", "user"}), None)
    if latest_customer is None:
        return None
    prior_support = next((index for index in range(latest_customer - 1, -1, -1)
                          if isinstance(messages[index], dict)
                          and messages[index].get("from") in {"support", "assistant"}), None)
    if prior_support is None:
        return None
    prior_customer = next((index for index in range(prior_support - 1, -1, -1)
                           if isinstance(messages[index], dict)
                           and messages[index].get("from") in {"customer", "user"}), None)
    if prior_customer is None:
        return None
    prior_text = str(messages[prior_customer].get("body") or "")
    support_text = str(messages[prior_support].get("body") or "")
    order_match = _ORDER_NUMBER.search(prior_text) or _ORDER_NUMBER.search(support_text)
    if not order_match or not _plain_order_status_question(prior_text, int(order_match.group(1))):
        return None
    intent = "delivery_estimate" if _ETA_FOLLOWUP.search(body) else "where_is_order"
    return result.model_copy(update={"intents": [intent], "order_id": int(order_match.group(1))})


def classify(state: AgentState, services: NodeServices) -> dict:
    fallback_used = False
    body = state.ticket.normalized.body.strip()
    history = state.ticket.raw.get("messages", [])
    if re.search(r"\b(?:replace|replacement)\b", body, re.I) and isinstance(history, list):
        prior_support = " ".join(
            str(message.get("body") or "").casefold()
            for message in history[:-1]
            if isinstance(message, dict) and message.get("from") in {"support", "assistant"}
        )
        if re.search(
                r"replacement request (?:is |has been )?recorded|replacement.{0,40}(?:submitted|recorded)",
                prior_support):
            result = Classification(intents=["replacement_followup"], order_id=state.ticket.raw.get("order_id"),
                                    sentiment="neutral", urgency="normal")
            return audited(state, "classify", {"classification": result},
                           f"intents=replacement_followup order_id={result.order_id} fallback=conversation_history")
    if _GREETING_ONLY.fullmatch(body):
        result = Classification(intents=["greeting"], sentiment="neutral", urgency="normal")
        return audited(state, "classify", {"classification": result}, "intents=greeting order_id=None fallback=deterministic")
    if _THANKS_ONLY.fullmatch(body):
        result = Classification(intents=["acknowledgement"], sentiment="positive", urgency="normal")
        return audited(state, "classify", {"classification": result}, "intents=acknowledgement order_id=None fallback=deterministic")
    try:
        result = classify_ticket(services.llm, state.ticket.normalized, services.settings)
    except LLMCallError:
        # Keep basic, read-only support usable through provider outages. The
        # deterministic policy and action guardrails still own all decisions.
        body = state.ticket.normalized.body.casefold()
        if any(term in body for term in ("recent orders", "order history", "show my orders", "list my orders")):
            intents = ["list_orders"]
        elif "exchange" in body:
            intents = ["exchange"]
        elif re.search(r"\b(?:replace|replacement)\b", body):
            prior_customer_text = " ".join(
                str(message.get("body") or "").casefold()
                for message in state.ticket.raw.get("messages", [])
                if isinstance(message, dict) and message.get("from") in {"customer", "user"}
                and message.get("body") != state.ticket.normalized.body
            )
            if re.search(r"\b(?:damaged|broken|defective)\b", prior_customer_text):
                intents = ["damaged_item", "replace"]
            elif re.search(r"\bwrong item\b", prior_customer_text):
                intents = ["wrong_item", "replace"]
            else:
                intents = ["replace"]
        elif any(term in body for term in ("material", "fabric", "what is", "what's", "does it")) and any(
            term in body for term in ("product", "hoodie", "mug", "tote", "daypack", "bottle", "throw")
        ):
            intents = ["product_question"]
        elif "stolen" in body or "theft" in body:
            intents = ["porch_theft"]
        elif "not received" in body or "did not arrive" in body or "never arrived" in body:
            intents = ["delivery_dispute"]
        elif "refund" in body:
            intents = ["refund"]
        elif "return" in body:
            intents = ["return"]
        elif "cancel" in body:
            intents = ["cancel"]
        elif _DELIVERY_ETA_QUESTION.search(body):
            intents = ["delivery_estimate"]
        elif any(term in body for term in ("where is", "tracking", "order status", "where's", "shipped", "status")):
            intents = ["where_is_order"]
        elif "damaged" in body or "broken" in body or "defective" in body:
            intents = ["damaged_item"]
        elif "wrong item" in body:
            intents = ["wrong_item"]
        elif "address" in body and any(term in body for term in ("change", "update", "correct")):
            intents = ["address_change"]
        elif "chargeback" in body or "bank dispute" in body:
            intents = ["chargeback"]
        elif "legal action" in body or "lawyer" in body:
            intents = ["legal_threat"]
        else:
            intents = ["other"]
        match = re.search(r"\b(?:order\s*)?#?\s*(\d{4,})\b", body)
        result = Classification(intents=intents, order_id=int(match.group(1)) if match else None,
                                sentiment="unknown", urgency="normal")
        fallback_used = True
    # Explicit plural order-history requests should always enumerate the
    # authenticated customer's orders, not silently pick the conversation's
    # default order and turn a list request into a status ticket.
    if _is_order_list_request(state.ticket.normalized.body):
        result = result.model_copy(update={"intents": ["list_orders"], "order_id": None})
    elif (_DELIVERY_ETA_QUESTION.search(state.ticket.normalized.body)
          and not _DELIVERY_PROBLEM_ASSERTION.search(state.ticket.normalized.body)
          and not set(result.intents).intersection({
              "refund", "partial_refund", "replace", "reship", "cancel", "address_change",
              "delivery_dispute", "porch_theft",
          })):
        result = result.model_copy(update={"intents": ["delivery_estimate"]})
    elif (re.search(r"\bdelivered\b", state.ticket.normalized.body, re.I)
          and re.search(r"\b(?:cannot find|can't find|can’t find|didn['’]?t get|not received|missing)\b",
                        state.ticket.normalized.body, re.I)):
        result = result.model_copy(update={"intents": ["delivery_dispute"]})
    # Lightweight status wording is often mislabeled as "other" by models
    # (for example, "1103 check this order what is the status"). Keep this
    # verified, read-only request on the automatic SHIP-10 policy path.
    if "other" in result.intents and _plain_order_status_question(
        state.ticket.normalized.body, result.order_id,
    ):
        result = result.model_copy(update={"intents": ["where_is_order"]})
    followup = _status_followup(state, result)
    if followup is not None:
        result = followup
    result = result.model_copy(update={"intents": normalize_intents(result.intents)})
    if _REFUND_STATUS_QUESTION.search(body) and not _REFUND_ACTION_REQUEST.search(body):
        result = result.model_copy(update={"intents": ["refund_status"]})
    if _HUMAN_REQUEST.search(body) and "human_request" not in result.intents:
        result = result.model_copy(update={"intents": [*result.intents[:3], "human_request"]})
    if (result.order_id is None and "list_orders" not in result.intents
            and state.ticket.raw.get("order_id") is not None):
        result = result.model_copy(update={"order_id": int(state.ticket.raw["order_id"])})
    return audited(state, "classify", {"classification": result},
                   f"intents={','.join(result.intents)} order_id={result.order_id}"
                   f" fallback={'provider_unavailable' if fallback_used else 'none'}")
