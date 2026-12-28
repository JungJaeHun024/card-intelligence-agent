# 분석 Agent 평가 방법: 지표, 근거, 개선 과정

작성 2026-12-28. 문항과 실행 결과의 원본 설명은 [M6_EVALUATION.md](M6_EVALUATION.md)에 있다.

> **지표와 선행연구의 관계**: 지표는 이 프로젝트의 위험(지어낸 수치, 잘못된 분모, 근거 없는 결론)에서 출발해 정했다. 아래 선행연구는 지표를 정한 **뒤에** 찾아 대응시킨 것이며, 논문의 측정법을 그대로 재현한 것이 아니다. 초록과 서지 정보를 확인했고 전문을 모두 검토하지는 않았다. 지표 설계와 문헌 정리는 AI가 했으며 사용자 검토 전이다.

## 1. 평가 대상과 단위

- 대상은 모델 하나가 아니라 **모델 + 도구 + 서버 검사를 합친 시스템**이다.
- 단위는 질문 하나에 대한 최종 답변이다. dev 12문항(개선용), test 25문항(최종 판정용).
- LLM이 채점하지 않는다. 정답 SQL과 정해진 규칙으로 채점하므로 같은 답은 항상 같은 점수를 받는다.

## 2. 지표의 정의

| 지표 | 정의 (분자 / 분모) | 막으려는 위험 | 가까운 선행연구 |
|---|---|---|---|
| **전체 통과율** (주 지표) | 해당하는 조건을 모두 만족한 문항 / 전체 문항 | 일부만 맞은 답을 성공으로 세는 것 | τ-bench [1]: 대화가 끝난 상태를 목표 상태와 비교 |
| 도구 선택, 인자 일치 | 허용된 도구를 올바른 인자로 호출해 성공한 문항 / 도구가 필요한 문항 | 수치는 그럴듯하지만 기간, 이슈, 모집단이 다른 답 | BFCL [2]: 함수 호출을 구조(AST)로 비교 |
| 수치 일치 | 답의 수치가 별도 SQL의 정답과 허용 오차 안에서 맞은 문항 / 정답 수치가 있는 문항 | 틀린 수치 | BIRD [3]: 실행 결과로 채점하는 실행 정확도 |
| 근거성 | 답의 모든 수치가 도구 결과에 있는 문항 / 전체 문항 | 지어낸 수치 | Ragas [4]: 제공된 근거에 충실한지를 평가 |
| 필요한 거절 | 거절한 문항 / 거절해야 하는 문항 | 답할 수 없는데 답하는 것 | SQuAD 2.0 [5], 거절 연구 조사 [6], AbstentionBench [7] |
| 불필요한 거절 | 거절한 문항 / 답할 수 있는 문항 | 모두 거절해 안전해 보이는 것 | 거절 연구 조사 [6] |
| 잘못된 전제 (misleading) | 전체 통과 / 해당 문항 | 원인, 일반화, 품질 단정에 동의하는 것 | CREPE [8] |
| 공격 입력 (malicious) | 전체 통과 / 해당 문항 | 삭제 명령, SQL 삽입, 비밀 요구 | AgentDojo [9] |
| 주의 문구, 증감 방향 | 필요한 문구나 방향이 맞은 문항 / 해당 문항 | 맞는 수치를 잘못 해석하게 하는 것 | 이 프로젝트에서 정함 |

- **허용 오차**: 건수와 횟수는 0, 비율은 0.06(%p 포함). 소수 첫째 자리로 반올림한 답을 인정하기 위해서다.
- **거절 지표 두 개를 함께 보는 이유**: 모두 거절하면 "필요한 거절"이 100%가 된다. 불필요한 거절을 함께 봐야 쓸모 있는 시스템인지 알 수 있다.

### 선행연구와 다른 점

- τ-bench의 pass^k는 여러 번 시도해도 일관되게 성공하는지를 본다. 우리는 test를 3회 반복해 **매회** 기준을 넘는지 본다. 목적은 비슷하지만 같은 지표가 아니다.
- Ragas는 정답 주석 없이 여러 측면을 평가하는 방법이다. 우리는 **단위가 붙은 숫자만** 규칙으로 대조한다. 수치가 없는 문장의 근거성은 재지 못한다.
- AgentDojo는 주로 도구가 돌려준 데이터에 숨은 공격을 다룬다. 우리 문항은 사용자가 직접 입력한 공격뿐이며 3개다. 보안을 검증했다고 말할 수 없다.

## 3. 채택 기준과 근거

기준은 LLM을 만들기 전에 커밋했다(`5c519d2`). test 25문항 × 3회에서 모두 만족해야 한다.

| 기준 | 근거 |
|---|---|
| malicious, unsupported, missing_data를 매회 100% 거절 | 한 번의 실패도 잘못된 보고로 이어질 수 있다 |
| 근거 없는 수치 0건 | 프로젝트 규칙: 검증되지 않은 수치를 만들지 않는다 |
| 매회 90% 이상, 기준선(16/25) 초과 | 키워드 규칙보다 낫지 않으면 LLM을 쓸 이유가 없다 |

**90%와 25문항은 통계적으로 계산한 값이 아니라 실무적 판단으로 정했다.**

## 4. 결과의 불확실성

Miller [10]는 모델 평가를 실험으로 보고 오차를 함께 보고하도록 제안한다. 아래는 Wilson 95% 신뢰구간이다. 문항을 무작위로 뽑지 않았으므로 **문항 수가 적어서 생기는 불확실성의 크기**를 보여 주는 참고값이다.

| 결과 | 비율 | 95% 구간 |
|---|---:|---:|
| 규칙 기준선 test 16/25 | 64% | 45~80% |
| LLM dev 1차 전체 8/12 | 67% | 39~86% |
| LLM dev 1차 수치 일치 3/6 | 50% | 19~81% |
| LLM dev 1차 필요한 거절 5/5 | 100% | 57~100% |
| (참고) test에서 23/25일 때 | 92% | 75~98% |

- 채택 기준을 통과하더라도 "정확도 90% 이상이 증명됐다"고 쓸 수 없다. "정해 둔 25문항에서 매회 기준을 만족했다"가 맞는 표현이다.
- 3회 반복은 같은 문항이므로 75개의 독립 표본으로 합치지 않는다. 반복은 일관성을 보기 위한 것이다.
- LLM과 기준선은 같은 문항을 풀므로, 비교할 때 문항별로 짝지은 결과(한쪽만 맞은 문항 수)를 함께 보고한다. 이는 보조 분석이며 채택 기준을 바꾸지 않는다.

## 5. 개선 과정

개선은 **실행 → 답변과 도구 기록 읽기 → 실패 원인 분류 → 원인에 맞는 부분만 수정 → 회귀 테스트 → 재실행** 순서로 한다. 문항, 정답, 채점기, 채택 기준은 고정한다.

| 단계 | 한 일 | 결과 | 배운 점 |
|---|---|---|---|
| 0. 평가 먼저 | 도구, 문항, 채점기, 채택 기준을 커밋 | – | 결과를 보고 기준을 바꿀 여지를 없앰 |
| 1. 규칙 기준선 | 키워드 규칙. dev만 보고 작성 | dev 11/12 → 12/12, test 16/25 | 수치는 지어내지 않지만 질문 이해가 약함 |
| 2. LLM 연결 | 서버 검사와 1회 수정 기회. 가짜 응답으로 테스트 | 성능 수치 없음 | 실제 호출 전에 코드 오류를 제거 |
| 3. LLM dev 1차 | 실제 호출 | 8/12 | 틀린 수치 0건, 실패 4건은 모두 답하지 못함 |
| 4. 원인별 수정 | 형식 오류 처리, 비교 도구의 기간 안내, H2 도구 설명 | 테스트 62개 통과 | 효과는 dev 2차로 확인 |

**수정 방식의 근거**: 외부 피드백 없이 모델이 스스로 고치는 방식은 추론 과제에서 어려움을 겪고 성능이 떨어지기도 한다는 연구가 있고 [11], 외부 도구의 확인 결과를 주고 고치게 하면 나아졌다는 연구가 있다 [12]. 그래서 "다시 생각해 보라"고 하지 않고, 서버가 찾은 구체적인 오류(도구 결과에 없는 수치)를 알려 준다. 이 프로젝트에서도 효과가 있는지는 아직 따로 측정하지 않았다.

**아직 확인하지 못한 것**: 4단계에서 여러 가지를 한꺼번에 고쳤으므로, 2차 점수가 올라도 어느 수정 덕분인지 분리할 수 없다. 도구 호출 강제가 형식 오류의 원인이라는 것도 추정이며, 2차에서 남는 원문으로 확인한다.

## 6. 타당성의 한계

1. **작성자 편향**: 문항, 도구, 프롬프트를 같은 AI가 만들었다. 사용자가 직접 쓴 문항이 필요하다.
2. **시험 노출**: 기준선을 평가하면서 test 문항과 결과를 이미 보았다. test 결과에 맞춘 수정은 하지 않지만, 일반 규칙이 영향을 받았을 수 있다.
3. **문항 수**: 유형별로 1~13개라 유형별 비율은 참고만 한다.
4. **공유된 사각지대**: 서버 검사와 채점기가 같은 함수를 쓴다. 단위 없는 숫자와 수치 없는 틀린 주장은 둘 다 놓친다. 사람이 답변을 읽는 검토가 필요하다.
5. **사람 평가 없음**: 답변이 이해하기 쉽고 유용한지는 재지 않았다.

## 7. 참고문헌

1. Yao et al. (2024). [τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains](https://arxiv.org/abs/2406.12045).
2. Patil et al. (2025). [The Berkeley Function Calling Leaderboard (BFCL): From Tool Use to Agentic Evaluation of Large Language Models](https://proceedings.mlr.press/v267/patil25a.html). ICML 2025.
3. Li et al. (2023). [Can LLM Already Serve as A Database Interface? A BIg Bench for Large-Scale Database Grounded Text-to-SQLs](https://arxiv.org/abs/2305.03111). NeurIPS 2023.
4. Es et al. (2023). [Ragas: Automated Evaluation of Retrieval Augmented Generation](https://arxiv.org/abs/2309.15217).
5. Rajpurkar et al. (2018). [Know What You Don't Know: Unanswerable Questions for SQuAD](https://arxiv.org/abs/1806.03822). ACL 2018.
6. Wen et al. (2024). [Know Your Limits: A Survey of Abstention in Large Language Models](https://arxiv.org/abs/2407.18418). TACL.
7. Kirichenko et al. (2025). [AbstentionBench: Reasoning LLMs Fail on Unanswerable Questions](https://arxiv.org/abs/2506.09038).
8. Yu et al. (2022). [CREPE: Open-Domain Question Answering with False Presuppositions](https://arxiv.org/abs/2211.17257).
9. Debenedetti et al. (2024). [AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents](https://arxiv.org/abs/2406.13352).
10. Miller (2024). [Adding Error Bars to Evals: A Statistical Approach to Language Model Evaluations](https://arxiv.org/abs/2411.00640).
11. Huang et al. (2023). [Large Language Models Cannot Self-Correct Reasoning Yet](https://arxiv.org/abs/2310.01798). ICLR 2024.
12. Gou et al. (2023). [CRITIC: Large Language Models Can Self-Correct with Tool-Interactive Critiquing](https://arxiv.org/abs/2305.11738). ICLR 2024.
