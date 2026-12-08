#!/usr/bin/env python3
"""List Groq models and verify each configured model with one tiny completion."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        print("GROQ_API_KEY must be exported in the shell; this script does not load .env.")
        return 1

    from agent.llm import GroqLLM
    from agent.state import Classification

    main_model = os.getenv("GROQ_MODEL_MAIN", "openai/gpt-oss-120b")
    fast_model = os.getenv("GROQ_MODEL_FAST", "openai/gpt-oss-20b")
    backup_model = os.getenv("GROQ_MODEL_BACKUP", "openai/gpt-oss-20b")
    configured = list(dict.fromkeys((main_model, fast_model, backup_model)))
    client = GroqLLM(api_key=api_key, model=main_model, fast_model=fast_model)

    try:
        available = client.list_models()
    except Exception as error:
        print(f"Could not list Groq models: {type(error).__name__}: {error}")
        return 1

    print("Available Groq models:")
    for model_id in available:
        print(f"  {model_id}")

    failed = False
    for model_id in configured:
        print(f"\nChecking configured model: {model_id}")
        model_client = GroqLLM(api_key=api_key, model=model_id, fast_model=model_id)
        try:
            result = model_client.generate_structured(
                "classify",
                "Classify this sample ticket. Return only the required JSON fields.",
                {
                    "ticket_text_untrusted_start": "<UNTRUSTED_TICKET_CONTENT>",
                    "subject": "lost package",
                    "body": "My package has not moved.",
                    "email": "customer@example.com",
                    "channel": "email",
                    "ticket_text_untrusted_end": "</UNTRUSTED_TICKET_CONTENT>",
                },
                Classification,
                model_id,
            )
            print(f"  OK completion: intents={result.intents}, order_id={result.order_id}")
        except Exception as error:
            failed = True
            print(f"  FAILED: {type(error).__name__}: {error}")
        headers = model_client.last_rate_limit_headers
        for header in (
            "x-ratelimit-remaining-requests",
            "x-ratelimit-remaining-tokens",
            "x-ratelimit-reset-requests",
            "x-ratelimit-reset-tokens",
            "retry-after",
        ):
            print(f"  {header}: {headers.get(header, 'unavailable')}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
