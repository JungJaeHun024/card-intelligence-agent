# 실행 기록

## 2026-12-28 Phase 1 (Windows 11, Python 3.13.5, SQLite 3.45.3)

### E1. 기존 테스트
- 신규 파이프라인: 2/2 통과 (Python 3.13, 3.14).
- V5 오프라인: 원본 ZIP을 프로젝트 밖에 풀어 실행했다. LLM은 호출하지 않았다.
  - 그대로 실행하면 Windows에서 실패한다. 열린 SQLite 임시 파일을 지우다 `WinError 32`가 난다.
  - 임시 폴더 정리 오류만 무시하면 V4 48/48, V5 추가 11/11, 오프라인 평가 13/13이 통과한다.
  - 원본은 고치지 않았다. `legacy/` ZIP 3개의 SHA-256은 작업 전후가 같다.

### E2. CFPB API 확인 (curl)

| 확인 | 결과 |
|---|---|
| `date_received_max=2025-12-31` / `2026-01-01` | 165,967 / 166,146건 |
| 2024-01-01 하루만 조회 | 76건. **상한일이 포함된다** (공식 명세에는 `<`로 표기) |
| 2년치 CSV 내보내기 | HTTP 400 |
| 2일치 CSV | 268행, 15개 열, 서술 열 없음 |
| 전체 레코드 / 색인 시각 | 20,099,712 / 2026-12-27T12:00:00-05:00 |

릴리스 노트(https://cfpb.github.io/api/ccdb/release-notes.html): 2026-07 필터 CSV 10만 건 제한과 JSON 내보내기 종료, 2026-09 민원 서술 삭제.

### E3. 실패: 기존 로더에 실제 CSV 입력
`rows_read 268, accepted 0, invalid 268`이고 오류 없이 종료됐다. D4에서 수정했다.

### E4. 실패: 월별 자동 수집
- 2026-12-28T03:18:26Z, 첫 요청에서 HTTP 403 (Akamai `Access Denied`).
- 같은 요청이 curl 기본 User-Agent로는 200, 프로젝트 User-Agent로는 403이었다. ZIP 호스트도 프로젝트 User-Agent에 403을 반환했다.
- 수집기는 삭제했다(D1, D2). 분석에 쓴 ZIP과 API 건수는 이 차단을 확인하기 전에 curl로 받은 것이다.

### E5. 실제 데이터 추출과 적재

```powershell
.venv\Scripts\python -m src.snapshot <받은 ZIP> --api-count 165967
.venv\Scripts\python -m src.pipeline import-snapshot data\raw\20261228T031714Z
.venv\Scripts\python -m src.pipeline summarize
.venv\Scripts\python -m src.quality data\raw\20261228T031714Z
```

| 단계 | 결과 |
|---|---|
| 추출 | 20,099,712건 중 165,967건 (약 38초) |
| 첫 적재 | 추가 165,967, 무효 0, 제외 0 |
| 재적재 | 추가 0, 변경 0, 동일 165,967 |
| 정합성 점검 | 12/12 통과 |
| API CSV 268건과 필드 비교 | 15개 필드 불일치 0 |
| ZIP부터 다시 생성 | 추출본, `monthly_issue.csv`, `phase1/*.csv`가 모두 동일 |

원천 해시는 [데이터 품질 보고서](DATA_QUALITY_REPORT.md) 2절에 있다.

### E6. 합성 데이터 테스트
- 12/12 통과 (기존 2, 신규 10). 스키마 변경, 잘린 ZIP과 손상된 ZIP, 중복 ID, 기간 경계, 재적재, 수정·철회된 민원, 무효 행의 전체 취소, 파일 변조, SQL 대조를 다룬다.
- 테스트에서 발견해 고친 버그: 한 해치 데이터만 있으면 `src.quality`가 중단됐다.
- API 시간 초과 테스트는 없다. 현재 코드에 네트워크 호출이 없기 때문이며, M2에서 추가해야 한다.

## 2026-12-28 M3 통계분석

환경: Python 3.13.5, numpy 2.5.5, pandas 3.1.2, scipy 1.18.1, statsmodels 0.15.0, matplotlib 3.11.2. 시드 20261228, 부트스트랩 2,000회.

```powershell
.venv\Scripts\python -m pip install -r requirements-analysis.txt
.venv\Scripts\python -m src.analysis
.venv\Scripts\python -m src.figures
```

### E7. 실제 데이터 분석
- 계획 커밋 `66be77c` 이후에 처음 실행했다. H1 지지, H2 지지되지 않음, H3 지지, H4 보정 실패. 자세한 결과는 [M3 보고서](M3_REPORT.md)에 있다.
- SQL과 별도 계산으로 대조한 값: H1 카이제곱(612.245), 이슈별 구제 건수, H2 기업 내부 변화(0.01296), 1월 13일 주 `Fees or interest` 건수(282)와 직전 8주 평균(134.25). 모두 일치했다.

### E8. 합성 데이터 테스트 6개
- 심어 둔 효과를 찾는지, 없는 효과를 만들지 않는지 확인한다. 한 기업이 만든 증가의 기각, 기업 교란의 제거, 빈 주의 유지, 음이항 산포 추정, 경보가 과거 주만 쓰는지를 다룬다.
- 테스트에서 발견해 고친 버그: 주간 결과표를 합치는 단계의 오류.
