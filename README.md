# Card Intelligence Platform — Codex starter

실제 공개 금융민원 데이터의 분석과 기존 카드 CS Agent의 안전한 테스트 환경을 결합하는 개인 프로젝트. 이 저장소는 **초기 개발 인수인계용**이며 아직 완성된 플랫폼이 아니다.

## 시작하기 (Python 3.10+, 통계분석과 화면 외에는 외부 라이브러리 불필요)

1. 브라우저에서 공식 전체 파일을 받는다(약 380MB): https://files.consumerfinance.gov/ccdb/complaints.csv.zip
   필터 CSV는 10만 건으로 제한되어 2024~2025년 전체를 한 번에 받을 수 없다.
2. [CFPB 검색 화면](https://www.consumerfinance.gov/data-research/consumer-complaints/search/)에서 Credit card, 2024-01-01~2025-12-31 조건의 총 건수를 확인한다. 이 값이 추출 결과와 같아야 `coverage_verified=true`가 된다. 원천은 갱신되므로 파일과 같은 날 확인한다.
3. 프로젝트 폴더에서 순서대로 실행한다.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m unittest discover -s tests -v
.venv\Scripts\python -m src.snapshot "<내려받은 경로>\complaints.csv.zip" --api-count <2번의 건수>
.venv\Scripts\python -m src.pipeline import-snapshot data\raw\<출력된 폴더>
.venv\Scripts\python -m src.pipeline summarize
.venv\Scripts\python -m src.quality data\raw\<출력된 폴더>
```

통계분석은 라이브러리를 설치한 뒤 실행한다.

```powershell
.venv\Scripts\python -m pip install -r requirements-analysis.txt
.venv\Scripts\python -m src.analysis
.venv\Scripts\python -m src.figures
```

분석 화면은 위 단계를 모두 마친 뒤 실행하고 http://localhost:8050 을 연다. 이 컴퓨터에서만 접속된다.

```powershell
.venv\Scripts\python -m pip install -r requirements-dashboard.txt
.venv\Scripts\python -m src.dashboard.app
```

![분석 화면 개요](docs/figures/m4_overview.jpg)

결과는 `outputs/summary.json`, `outputs/monthly_issue.csv`, `outputs/phase1/*.csv`에 저장된다. 10만 건 이하의 필터 CSV는 `python -m src.pipeline --db <별도 DB> import-csv <파일>`로 적재할 수 있으며, 이 경우 항상 `coverage_verified=false`이다. 다른 기간이나 출처는 별도 `--db`를 사용한다. 원천 데이터, DB, 출력은 Git에 커밋하지 않는다.

## 폴더

- `AGENTS.md`: Codex가 준수할 프로젝트 지침
- `docs/PROJECT_DESIGN.md`: 분석 질문, 가설, KPI, 통계 검증, 파이프라인, 단계별 완료 조건
- `docs/CODEX_FIRST_TASK.md`: 첫 번째 작업용 프롬프트
- `docs/DATA_QUALITY_REPORT.md`: 실제 데이터 품질 분석 보고서
- `docs/ANALYSIS_PLAN.md`, `docs/M3_REPORT.md`: 통계분석 계획(실행 전 확정)과 결과 보고서
- `docs/DECISIONS.md`, `docs/EXPERIMENTS.md`: 결정 근거와 실행 기록
- `src/snapshot.py`: 공식 ZIP 검증 및 대상 추출, 출처·해시 기록
- `src/pipeline.py`, `sql/schema.sql`: SQLite 적재 및 기본 요약
- `src/quality.py`, `sql/phase1.sql`: 필드 프로파일, 정합성 점검, 기초 집계
- `src/analysis.py`, `src/figures.py`: 통계분석과 그래프 (`requirements-analysis.txt` 필요)
- `src/dashboard/`, `sql/dashboard.sql`: Plotly Dash 분석 화면 (`requirements-dashboard.txt` 필요)
- `src/agent/`, `eval/`: 분석 Agent용 읽기 전용 도구, 평가 문항, 규칙 기반 기준선. 실행: `.venv\Scripts\python -m src.agent.evaluate` ([평가 계획과 결과](docs/M6_EVALUATION.md), [지표와 근거](docs/AI_EVALUATION_METHOD.md)). LLM 실행 계획 보기: `.venv\Scripts\python -m src.agent.live` (호출하지 않음)
- `src/chat.py`: 이어지는 질문을 완전한 질문으로 바꿔 Agent에 넘기는 단계
- `tests/`: 합성 데이터 기반 회귀 테스트와, 실제 데이터가 있을 때만 실행되는 대조 테스트
- `legacy/`: 이전 V5 프로젝트 원본 ZIP 및 V3/V5 live 기록. 로컬 참고용이며 자동 공개 금지. V5 원본 README의 Live 미검증 설명은 이후 별도 수행한 `legacy/v5_live.zip`에 의해 갱신 대상이다.

## 현재 상태

- 기존 V5 상담 Agent: 제공된 Live 결과에서 13/13 자동 조건 통과 (모의 거래, 단회, 정확도 아님).
- Phase 1(M1) 완료: 실제 CFPB 민원 165,967건 적재, API 건수와 일치, 정합성 점검 12개 통과 (2026-12-28 기준).
- 자동 수집 미구현: CFPB CDN이 프로젝트의 Python 클라이언트를 HTTP 403으로 거부했다. 파일은 직접 내려받는다.
- 민원 서술은 2026년 9월 CFPB 공개 데이터에서 삭제되어 기존 NLP 계획의 변경이 필요하다.
- M3 통계분석 완료: 4개 가설 중 2개 지지, 1개 지지되지 않음, 경보 규칙은 보정 실패로 미채택.
- M4 분석 화면 완료: 개요, 이슈 탐색, 통계분석, 데이터 품질, AI 평가. 로컬 전용.
- M6 진행 중: 도구, 평가 문항, 규칙 기반 기준선 완료(시험 문항 22/35). LLM Agent는 연결 코드와 가짜 응답 테스트까지 끝났고, 개발 문항 실제 호출은 1차 8/12, 2차 11/12, 3차 12/12였다(개선에 쓴 문항이라 최종 성능이 아니다). 시험 문항 1회 실행은 25/35로 채택 기준(32)에 못 미쳐 **채택하지 않았다**. 거절해야 할 문항은 모두 거절했고 근거 없는 수치는 없었지만, 조건을 빠뜨린 틀린 답이 1건 있었다([결과](docs/M6_EVALUATION.md)). 이 약점을 고쳤고, 새 문항 15개로 실제 호출해 확인하는 일이 남았다.
- AI와 대화하는 화면 추가: 앞 대화를 이어받는다. 가짜 응답으로만 확인했고 실제 모델로는 아직 확인하지 않았다. `GROQ_API_KEY`를 설정하고 `.venv\Scripts\python -m src.dashboard.app --live`로 켠다(`requirements-agent.txt` 필요).
- PostgreSQL, 증분 수집, Kafka, 신규 Agent 연계: 이후 단계.

원본 V5를 변경하지 않고 신규 분석 환경을 분리한다. 공개 전 코드 및 실행 기록의 인증정보·개인정보 검토, 의존성 재검증, 저작권 및 사용권 확인을 수행한다. 원본 학습 프로젝트와 AI 협업을 통한 개발 범위를 구분하여 기록한다.
