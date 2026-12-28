# First Codex task (copy into Codex local)

이 폴더를 신규 개인 프로젝트 Card Intelligence Platform의 기준 저장소로 삼는다. AGENTS.md, README.md, docs/PROJECT_DESIGN.md를 먼저 읽고 기존 V5 소스와 실험 ZIP은 legacy에 변경 없이 보존해라.

이번 작업은 M1(실제 CFPB 데이터 확보 및 검증)으로 한정한다. 현재 CSV loader/SQL 집계/합성 테스트만 존재한다. 다음 순서로 수행해라.
1. 기존 코드와 unittest를 실행하고 설계 및 실제 검증의 차이를 보고해라.
2. CFPB 공식 문서와 실제 CSV 헤더를 확인하고, 제품 Credit card 및 2024~2025 완결 기간의 다운로드 방법을 검증해라. 직접 다운로드가 허용되고 가능한 경우에만 수집해라. 네트워크가 차단되면 오류를 기록하고 내가 수동으로 CSV를 넣을 정확한 위치와 공식 링크를 안내해라. 데이터를 생성해 실제 데이터인 것처럼 사용하지 마라.
3. 실제 파일이 있다면 source URL, 수집시각, 필터, 해시, 스키마/결측/중복/기간별 커버리지, SQL 집계 대조, 재적재 결과를 기록하고 summary 및 월별 issue 결과를 출력해라. 불완전한 소스면 coverage_verified=false를 유지해라. 민원 서술과 비밀키는 공개하지 마라.
4. docs/DECISIONS.md와 docs/EXPERIMENTS.md에 근거, 명령어, 결과, 한계를 남겨라. 원본 V5와 신규 실제 민원 데이터를 결합하지 마라.
5. 현재 단계의 테스트 결과와 다음 단계(증분 수집/분석) 작업 계획을 보고해라. 아직 Kafka, Dash, LLM 추가 구현은 하지 마라. 임의의 통계적 결과나 성능 지표를 작성하지 마라.
