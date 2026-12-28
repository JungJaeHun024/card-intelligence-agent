# Development rules

- Read README.md and docs/PROJECT_DESIGN.md before editing; preserve legacy ZIPs and their evaluation records unchanged. Do not assume access to prior ChatGPT messages.
- Work incrementally in Git. Report files changed, commands run, real test outputs, failures, and next steps. Never fabricate API responses, analysis findings, screenshots, runtime metrics or user adoption.
- Keep public CFPB aggregate/complaint analysis and synthetic Card CS transaction sandbox in separate databases and API namespaces. No cross-person join; no real compensation or approval, no exposure of raw narratives in demos. Label each UI panel with source, population, period and freshness.
- Never print, commit or request secrets in conversation. Environment variables/local secrets only. No paid service by default. Local-only unless explicit deployment approval; admin/customer separation is not authentication.
- Preserve taxonomy versions and raw issue names. No company risk rankings or market incidence rates without denominators. Unknown response is not No. Recent dates may be incomplete.
- Prioritize reproducible analysis: complete time windows, data lineage, explicit denominators, testable SQL, chronological split, uncertainty and limitations. No data leakage or lookahead. Alert thresholds are not confirmed findings. Compare with a simple baseline before complex models.
- Write tests for schema drift, missingness, idempotent ingestion, API timeout, partial fetch, duplicate IDs, changed records and SQL reconciliation. Mark simulated tests separately from real API runs. Require evidence before calling a milestone complete.
- Plotly Dash is the analyst frontend; separate customer HTML/FastAPI from V5. No Streamlit. Start SQLite locally; migrate to PostgreSQL only after the data contract is established. Kafka/Redpanda optional only after incremental collection works.
- Maintain docs/DECISIONS.md and docs/EXPERIMENTS.md: date, question, chosen alternative and reason, user contribution, AI assistance, commands and evidence. Keep analysis and evidence suitable for interview defense.
