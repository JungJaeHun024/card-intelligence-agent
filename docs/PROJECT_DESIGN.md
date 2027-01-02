# Card Intelligence Platform | project design v0.1

> **이 문서는 개발을 시작할 때 쓴 설계 초안이며 완성된 기능의 목록이 아니다.** 실제로 마친 단계는 M1(데이터 확보와 검증), M3(통계분석), M4(분석 화면), M6(분석 Agent와 평가)이다. M2(PostgreSQL, Docker, 자동 수집)와 M5(이벤트 재생)는 구현하지 않았다. 민원 본문 분석은 CFPB가 본문을 삭제해 제외했다. 바뀐 결정은 [DECISIONS.md](DECISIONS.md)에 있다.

## 1. Business problem
A customer experience analyst needs to know which credit-card complaint topics are growing, which have comparatively weak timely response, and which merit investigation. Build a workflow from source acquisition to reproducible prioritization and analyst-reviewed briefing. The previous Card CS Studio handles individual synthetic transaction inquiries; it is a separate service demonstration, not a source of real cardholder transactions.

## 2. Data contract
Primary source: CFPB Consumer Complaint Database (US). Start with two closed calendar years 2024–2025, product exactly `Credit card`. The 2023 taxonomy split separated credit and prepaid products; verify actual issue/subissue revisions and distributions before time comparisons. Source is generally updated daily and published with lag, not a payment feed or representative sample. The 2026 expansion is optional after taxonomy and recent completeness checks. Official pages:
- https://www.consumerfinance.gov/data-research/consumer-complaints/
- https://cfpb.github.io/api/ccdb/fields.html
- https://cfpb.github.io/ccdb5-api/
- https://github.com/cfpb/ccdb5-api/blob/main/swagger-config.yaml

Use complaint_id, date_received, product, issue/subissue, company, company response, timely response, state. No customer identifiers, no joining to payment data. Narratives are opt-in and redacted by provider but may retain sensitive details: keep locally only after review; never send full narrative to external LLM by default. Do not publish raw files. Preserve source URL, request filters, retrieval time, content hash and coverage validation. Handle deletions/revisions via periodic reconciliation. In this starter raw CSV is retained locally by user; normalized selected fields and import audit are in SQLite. No raw narrative persisted by pipeline.

## 3. Analytical questions and predefined methods
| Question | SQL/metric | Method and guardrail | Business output |
|---|---|---|---|
| What is growing? | Weekly/monthly complaint counts and issue share = issue count / all included complaints in same period | Compare absolute and relative changes on complete time windows, baseline rolling prior weeks, annotate taxonomy shifts; count changes are not customer complaint rates | Prioritize rising issues |
| Is the mix changing? | Issue x period contingency table | Chi-square, Cramer's V, adjusted residuals, BH FDR for multiple post-hoc tests; exact/Monte Carlo or merge sparse categories when assumptions fail; exploratory, not causal | Distinguish composition change from volume growth |
| Which topics have weaker responses? | Timely share = Yes/(Yes+No), unknown separately, show n | Wilson intervals, compare proportions or logistic regression controlling for period and issue if supported; association only, no company quality score | Identify process-review candidates |
| Can early signals be detected? | Weekly counts per issue with complete calendar spine and coverage flags | Baseline rolling median or count-based model; fit 2024/validate 2025 chronologically; guard minimum volume, report alert burden, review examples; if no labeled incidents, do not claim recall/precision | Alert list for analyst review |
| What do complaints describe? | Narrative availability and issue/topic counts | TF-IDF + NMF baseline, compare embedding clusters only if value demonstrated; manual label sample, inspect cluster stability, measure coverage bias; no causal claims | Themes and short review briefs |

Define denominators, handling of missing data and analysis cohort in SQL docs. Preserve absolute volume and share together. Recent data may be incomplete; mark latest collection time vs date received; use conservative lag and empirical completeness. Compare models with same frozen source snapshot and chronological data split. Never infer true consumer incidence or company quality from public complaint counts alone. Actual findings will be written after real data ingestion.

## 4. Data engineering target architecture
CFPB API (daily incremental pull, overlapping receive-date window + reconciliation; prove completeness before advancing cursor) -> raw local snapshot/hash and request log -> staging validation -> PostgreSQL fact_complaint and dimension/taxonomy mapping -> SQL marts (weekly_issue, monthly_response, issue_shift, alert_candidates, pipeline_health) -> Plotly Dash analyst console -> read-only query/report Agent. SQLite starter intentionally keeps setup minimal. Use PostgreSQL and Docker Compose after schema acceptance; incremental API is polling, not a live card transaction stream. Optional Redpanda/Kafka: replay deidentified structured historical records with source event time and replay ingestion time, demonstrate idempotent consume, checkpoint/offset commit after DB transaction, failure/retry, DLQ. Label replay as replay; do not claim real-time card feed. Evaluate necessity before adopting.

## 5. UI design
Separate V5 customer-facing service (synthetic cards) from analyst console (real public data). Dash pages: Overview (volume, mix, timely share, coverage); Issue Explorer (linked filters and trend/drilldown); Statistical Analysis (effect size, intervals, FDR, alert thresholds); Data Quality (freshness, rejected rows, duplicates, job logs); AI Evaluation (version, fixed cohort, actual API vs deterministic, error cases). Light neutral background, navy/blue accents, clear typography, accessible colors, responsive sidebar. No fake KPI, show empty/loading/error states. SQL-derived values only. No external upload by default.

## 6. AI integration
Use bounded, read-only parameterized tools (weekly_issue, response_summary, alert_detail) with server-computed facts; not unrestricted generated SQL. Cite source/time/denominator/complaint aggregate identifiers. Draft a report for human review, no automated business action. Preserve original V5 sandbox and 13 scenario regression suite. Test new agent against fixed SQL gold results, unsupported questions, missing data, malicious input, and misleading interpretation. Report tool accuracy, factual accuracy, abstention, latency and error types; compare only equivalent test conditions.

## 7. Milestones and acceptance
M0 (this package): baseline preserved; starter CSV loader and SQL summaries validated on synthetic fixtures only.
M1: actual CFPB CSV imported; source provenance and complete-period coverage independently checked, null/duplicate/schema report, replay import unchanged, aggregate count reconciles. Export `summary.json`, data quality and coverage report, `monthly_issue.csv`.
M2: PostgreSQL/Docker and incremental API: validate response and pagination against official docs, historical snapshot vs API overlap, late publication/update and retry, no incomplete run marked success, documented scheduling. Do not invent API results. Optional if local environment not ready, keep working SQLite version.
M3: descriptive EDA and statistical analysis: hypotheses pre-registered, chronological split, comparison baselines, test results, effect sizes, intervals and limitations. Export reproducible notebook/report + SQL queries. No claim of observed trends until actual results.
M4: Plotly Dash frontend from SQL marts; filters and empty states, browser screenshot and reconciliation tests. No fake data presented as real.
M5: optional event replay after M2; measured replay throughput/lag, duplicate/retry tests; no real-time card event claim.
M6: analyst AI tools, controlled report drafts, new evaluation set; keep V5 independent. Final README, data dictionary, tests, environment reproducibility and portfolio proof.

## 8. Baseline and credit
Actual supplied logs: V3 Live 11/13 automatic pass, 1265.58 seconds sum; V5 Live 13/13 automatic pass, including V3-compatible checks, 481.724 seconds sum. Same GPT-OSS-120B and Dense E5, one run each; workload implementation and rate-limiter differ. Automatic checks are not semantic accuracy, deterministic routes also used, latency difference is observed not a causal benchmark. Original education notebook work vs AI-assisted refinements must be tracked distinctly. No new performance claims until tests and analysis exist.
