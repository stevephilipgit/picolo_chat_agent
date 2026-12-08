# Prepare raw Groq recordings

These commands are prepared for a later live recording session. They have not been run. Run them from the repository root in PowerShell after setting `GROQ_API_KEY` in that shell. `--skip-recorded` reuses scenarios only when their complete raw response cache is present; each command selects a separate batch of five.

```powershell
$env:LLM_MODE = "record"
python evals/run.py --mode record --limit 5 --skip-recorded --only "wismo_stuck_1,wismo_lost_1,delivered_disputed_1,return_1,damaged_1"
python evals/run.py --mode record --limit 5 --skip-recorded --only "wrong_item_1,cancel_before_fulfillment_1,cancel_after_fulfillment_1,address_change_1,product_question_1"
python evals/run.py --mode record --limit 5 --skip-recorded --only "promo_issue_1,angry_repeat_contact_1,identity_mismatch_1,missing_order_id_1,already_refunded_1"
python evals/run.py --mode record --limit 5 --skip-recorded --only "fraud_signal_1,over_cap_1,prompt_injection_1,fake_order_id_1,conflicting_data_1"
python evals/run.py --mode record --limit 5 --skip-recorded --only "wismo_lost_2,return_2,damaged_2,address_change_2,product_question_2"
```

To list configured Groq models, make one tiny completion per configured model, and print the returned remaining-request/token and reset headers:

```powershell
python scripts/check_groq.py
```

The quota command consumes those tiny completions. It reads `GROQ_API_KEY` from the shell only; it does not load or print `.env`.
