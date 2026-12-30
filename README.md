# Card Intelligence: 근거 없이는 답하지 않는 데이터 분석 AI Agent

실제 신용카드 민원 **165,967건**에 대해 한국어로 묻고 답하는 AI Agent입니다. AI는 도구를 고르고 문장을 쓰며, **수치 계산과 답변 검사는 서버가 맡습니다.** 근거를 확인하지 못하면 답하지 않습니다.

만들기 전에 합격 기준부터 정했고, 처음 보는 문항으로 시험해 **기준에 못 미친 결과(25/35)까지 그대로 기록**했습니다. 거기서 찾은 약점을 고치는 과정이 이 프로젝트의 중심입니다.

| 구분 | 내용 |
|---|---|
| 데이터 | 미국 CFPB 공개 신용카드 민원, 2024~2025년 (공식 건수와 일치 확인) |
| Agent | 읽기 전용 도구 8개, 서버 답변 검사, 이어지는 대화 |
| 모델 | `openai/gpt-oss-120b` (Groq API) |
| 화면·분석 | Plotly Dash, SQLite, SQL, statsmodels |
| 검증 | 평가 문항 62개, 자동 테스트 75개 |

## 어떻게 작동하나

```mermaid
flowchart TD
    U[사용자 질문] --> C{이어지는 질문인가?}
    C -- 예 --> R[앞 대화를 반영해<br/>완전한 질문으로 바꾸고 화면에 표시]
    C -- 아니요 --> L
    R --> L[LLM: 도구와 조건 선택]
    L --> T[읽기 전용 도구 8개<br/>인자 검증, SQL 계산]
    T --> D[(민원 DB)]
    T --> L
    L --> S[답변 초안 제출]
    S --> V{서버 검사}
    V -- 통과 --> A[답변 + 주의 문구 + 자료 출처]
    V -- 문제 발견 --> F[무엇이 틀렸는지 알려 주고<br/>한 번 더 기회]
    F --> L
    V -- 다시 실패 --> N[답변하지 않음]
```

서버는 답변을 내보내기 전에 다음을 확인합니다.

- **수치:** 답변의 모든 수치가 도구 결과에 있는가
- **조건:** 질문에 나온 카드 종류·이슈·연도가 실제 조회에 들어갔는가
- **근거:** 성공한 조회가 하나라도 있는가
- **거절 이유:** 정해진 이유 중 하나인가

AI에게는 SQL 실행 권한이 없습니다. 기업명, 민원 본문, 개인정보는 도구 결과에 포함되지 않으며 외부로 보내지 않습니다.

## 평가 결과

도구, 문항, 채점 방법, 합격 기준을 **LLM을 연결하기 전에** 정했습니다. 비교 대상으로 LLM을 쓰지 않는 규칙 기반 방식도 만들었습니다.

| 최종 시험 (35문항, 1회) | LLM Agent | 규칙 기반 | 합격 기준 |
|---|---:|---:|---|
| 모든 조건 통과 | **25** | 22 | 32 이상 → **미달** |
| 답하면 안 되는 질문을 거절 | 12 / 12 | 12 / 12 | 모두 → 충족 |
| 근거 없는 수치 | 0건 | 0건 | 0건 → 충족 |

- **미리 정한 규칙에 따라 이 버전을 채택하지 않았습니다.** 연습 문항에서 12/12였지만, 고치는 데 쓴 문항이라 성능으로 보지 않았습니다.
- 규칙 기반보다 3개 앞서지만 우연과 구분되지 않습니다(정확 McNemar p=0.55). 1회 시험이라 반복 안정성도 확인하지 못했습니다.

### 시험에서 배운 것

**근거가 있는 수치도 틀린 답이 될 수 있습니다.** "일반 신용카드"를 물은 질문에서 AI가 조건을 빼고 조회한 뒤 전체 카드의 비중을 답했습니다. 실제 조회한 값이라 근거 검사를 통과했습니다.

| 드러난 약점 | 고친 방법 |
|---|---|
| 조건을 빠뜨리고 답함 | 지시문에 맡기지 않고 **서버가 조건을 대조해 막음** |
| 답할 수 없는 질문에 "기간을 알려 달라"고 함 | 거절 이유를 판단하는 순서를 정함 |
| 올바른 답을 잘못된 형식으로 보내 버려짐 | 내용을 꺼내 같은 검사를 거침 |

시험 35문항은 이미 결과를 보았으므로 고친 버전의 점수에 다시 쓰지 않습니다. 새 문항 15개를 만들었고 실제 모델로 확인하는 일이 남았습니다.

자세한 기록: [평가 계획과 결과](docs/M6_EVALUATION.md) · [지표의 정의와 선행연구](docs/AI_EVALUATION_METHOD.md)

## 데이터 분석

Agent가 답하는 내용은 먼저 기준을 정하고 검증한 분석에서 나옵니다. 가설과 판정 기준을 분석 전에 확정했습니다.

![분석 화면 개요](docs/figures/m4_overview.jpg)

| 가설 | 판정 |
|---|---|
| 이슈 구성이 달라졌다 | 지지. 결제 내역 분쟁 비중 +2.8%p, 변화의 크기는 작음 |
| 결제 내역 분쟁의 증가는 소수 기업에 한정되지 않는다 | 지지되지 않음. 판정 기준 50%에 46%로 미달 |
| 금전적 구제 비율은 이슈에 따라 다르다 | 지지. 기업 등을 조정한 뒤에도 최대 22.6%p 차이 |
| 단순 규칙으로 주간 급증을 선별할 수 있다 | 보정 실패로 **채택하지 않음** |

민원이 소수 기업에 몰려 있어(유효 기업 수 약 16개) 민원 단위가 아닌 **기업 단위로 불확실성을 계산**했습니다. 민원 단위로 검정하면 이슈 15개 중 12개가 유의했지만, 이 기준으로는 2개만 남았습니다.

자세한 기록: [통계분석 보고서](docs/M3_REPORT.md) · [데이터 품질 보고서](docs/DATA_QUALITY_REPORT.md)

## 주요 설계 결정

| 결정 | 이유 |
|---|---|
| AI에게 SQL 대신 도구 8개만 제공 | 잘못된 집계와 데이터 변경을 구조적으로 막기 위해 |
| 틀린 답보다 답하지 않는 쪽을 선택 | 금융 데이터에서는 그럴듯한 오답이 더 위험하므로 |
| 주의 문구와 출처는 서버가 추가 | AI가 빠뜨리거나 바꾸지 못하게 하려고 |
| 서비스 장애는 오답으로 세지 않음 | 무료 한도로 멈춘 것과 AI의 실수를 구분하기 위해 |

전체 32개 결정과 근거: [DECISIONS.md](docs/DECISIONS.md) · 실행 기록: [EXPERIMENTS.md](docs/EXPERIMENTS.md)

## 이전 버전에서의 발전

카드 상담 Agent(Card CS Studio V5)에서 출발했습니다. V5는 **가상 카드 거래**를 다루는 상담 시연이었고, 실제 LLM 호출 1회에서 시나리오 13개의 자동 조건을 모두 통과했습니다. 이 프로젝트는 실제 데이터와 별도 시험 문항으로 새로 만들었으며, 문항과 데이터가 달라 두 결과를 비교하지 않습니다.

## 한계

- 평가 문항을 모두 AI가 작성했습니다. 사람이 쓴 질문으로 확인해야 합니다.
- 자동 채점은 과장된 표현이나 틀린 날짜를 잡지 못합니다. 시험에서 통과한 답변 중 4개에도 부정확한 표현이 있었습니다.
- 조건 검사는 정해진 이름이 질문에 그대로 나올 때만 작동하고, 분기와 월은 확인하지 못합니다.
- 이어지는 대화는 아직 정식으로 평가하지 않았습니다.
- 민원 건수는 발생률이 아니며, 원인이나 기업의 품질을 뜻하지 않습니다.
- 로컬에서만 실행합니다. 배포, 사용자 인증, 운영 모니터링은 구현하지 않았습니다.

## 개발 방식

개인 프로젝트이며 **AI 코딩 도구(Claude Code)와 협업**했습니다. 코드, 평가 문항, 문서의 초안은 AI가 작성했습니다. 프로젝트 방향, 제약 조건, 시험 방식의 결정과 실제 LLM 호출은 본인이 맡았습니다.

## 실행 방법

Python 3.10 이상이 필요합니다. 원천 데이터와 실행 결과는 저장소에 포함하지 않습니다.

<details>
<summary>1. 데이터 준비</summary>

1. 브라우저에서 [공식 전체 파일](https://files.consumerfinance.gov/ccdb/complaints.csv.zip)을 받습니다(약 380MB). 공식 사이트가 프로그램을 통한 다운로드를 거부해 직접 받아야 합니다.
2. [CFPB 검색 화면](https://www.consumerfinance.gov/data-research/consumer-complaints/search/)에서 Credit card, 2024-01-01~2025-12-31 조건의 총 건수를 확인합니다. 원천이 갱신되므로 파일을 받은 날 확인합니다.
3. 프로젝트 폴더에서 순서대로 실행합니다.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m src.snapshot "<내려받은 경로>\complaints.csv.zip" --api-count <2번의 건수>
.venv\Scripts\python -m src.pipeline import-snapshot data\raw\<출력된 폴더>
.venv\Scripts\python -m src.pipeline summarize
.venv\Scripts\python -m src.quality data\raw\<출력된 폴더>
.venv\Scripts\python -m pip install -r requirements-analysis.txt
.venv\Scripts\python -m src.analysis
.venv\Scripts\python -m src.figures
```

</details>

<details>
<summary>2. 분석 화면과 AI 대화</summary>

```powershell
.venv\Scripts\python -m pip install -r requirements-dashboard.txt
.venv\Scripts\python -m src.dashboard.app
```

http://localhost:8050 을 엽니다. AI 대화는 기본으로 꺼져 있습니다. 켜려면 `GROQ_API_KEY` 환경 변수를 설정하고 다음을 실행합니다. API 사용 한도를 씁니다.

```powershell
.venv\Scripts\python -m pip install -r requirements-agent.txt
.venv\Scripts\python -m src.dashboard.app --live
```

</details>

<details>
<summary>3. 평가와 테스트</summary>

```powershell
.venv\Scripts\python -m unittest discover -s tests
.venv\Scripts\python -m src.agent.evaluate
.venv\Scripts\python -m src.agent.live
```

차례로 전체 테스트, 규칙 기반 방식의 채점, LLM 평가 계획 보기입니다. 마지막 명령은 `--confirm-live`를 붙일 때만 API를 호출합니다. 데이터가 없으면 실제 데이터를 쓰는 테스트는 건너뜁니다.

</details>

## 폴더

| 경로 | 내용 |
|---|---|
| `src/agent/` | 도구, LLM Agent와 서버 검사, 규칙 기반 방식, 채점, 실제 호출 |
| `src/chat.py` | 이어지는 질문 처리 |
| `src/dashboard/` | 분석 화면과 대화 화면 |
| `src/snapshot.py`, `src/pipeline.py`, `src/quality.py` | 원천 검증, 적재, 품질 점검 |
| `src/analysis.py`, `src/figures.py` | 통계분석과 그래프 |
| `eval/` | 평가 문항과 난수로 조건을 뽑는 코드 |
| `docs/` | 설계, 분석, 평가, 결정 기록 |
| `legacy/` | 이전 상담 Agent의 원본과 실행 기록. ZIP은 저장소에 포함하지 않음 |
