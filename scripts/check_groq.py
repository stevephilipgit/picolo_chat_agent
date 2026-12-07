#!/usr/bin/env python3
"""Check Groq models and do a tiny tool-call test."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LLM_MODE"] = "live"

# Load .env variables
from dotenv import load_dotenv
load_dotenv()

print("=" * 60)
print("Groq Model Check")
print("=" * 60)

# Check MAIN and FAST model IDs
main_model = os.getenv("GROQ_MODEL_MAIN")
fast_model = os.getenv("GROQ_MODEL_FAST")

print(f"\nGROQ_MODEL_MAIN: {main_model}")
print(f"GROQ_MODEL_FAST: {fast_model}")

if not main_model:
    print("XX GROQ_MODEL_MAIN not set in .env")
    sys.exit(1)
else:
    print("OK GROQ_MODEL_MAIN is set")

if not fast_model:
    print("XX GROQ_MODEL_FAST not set in .env")
    sys.exit(1)
else:
    print("OK GROQ_MODEL_FAST is set")

# Verify model names contain the expected IDs
if "gpt-oss-120b" in main_model:
    print("OK MAIN model contains gpt-oss-120b")
elif "gpt-oss-120b" not in main_model and main_model:
    print(f"! MAIN model does not contain gpt-oss-120b: {main_model}")
else:
    print("XX MAIN model not set")

if "gpt-oss-20b" in fast_model:
    print("OK FAST model contains gpt-oss-20b")
elif "gpt-oss-20b" not in fast_model and fast_model:
    print(f"! FAST model does not contain gpt-oss-20b: {fast_model}")
else:
    print("XX FAST model not set")

# List available Groq models (tiny test)
try:
    from agent.llm import GroqLLM
    llm = GroqLLM()
    models = llm.list_models()
    print(f"\nAvailable Groq models (first 10):")
    for m in models[:10]:
        print(f"  - {m}")
    if len(models) > 10:
        print(f"  ... and {len(models) - 10} more")
except Exception as e:
    print(f"XX Could not list Groq models: {e}")
    import traceback
    traceback.print_exc()

# Do a tiny tool-call test with MAIN model
print("\n" + "=" * 60)
print("Tiny tool-call test with MAIN model")
print("=" * 60)

try:
    from agent.llm import GroqLLM
    main_llm = GroqLLM(model=main_model)
    # Send a tiny structured request (classify a simple sentence)
    result = main_llm.generate_structured(
        "classify",
        "Extract intent from: Ticket is about a lost package.",
        {
            "ticket_text_untrusted_start": "<UNTRUSTED_TICKET_CONTENT>",
            "subject": "lost package",
            "body": "My package has not moved",
            "email": "customer@example.com",
            "channel": "email",
            "ticket_text_untrusted_end": "</UNTRUSTED_TICKET_CONTENT>",
        },
        "Classification",
        {},
    )
    print("OK Tiny tool-call test passed!")
    print(f"   Result: {result}")
except Exception as e:
    print(f"XX Tiny tool-call test failed: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("Check complete")
print("=" * 60)