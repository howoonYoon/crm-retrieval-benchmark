# Salesforce Admin Assistant · 프로젝트 현황

**2026-12-14 기준** Docker Compose와 CLI 모두 **LLM 조사 계획 + Python 실행 검증**을 기본으로 사용한다. [서비스 구성도](docs/service_architecture.svg) · [실행 흐름](docs/agent_workflow.png) · [실행 방법](docs/running.md)

## 현재 아키텍처

1. FastAPI가 Redis에서 같은 세션의 마지막 완료 상태를 복원한다. 현재 턴의 근거와 과거 관찰은 구분해서 관리한다.
2. [LLM 플래너](src/agent/planner.py)가 대화 맥락을 해석하고 필요한 조회와 인자를 정한다. Python은 도구와 ID를 검사하고 여러 Case를 개별 호출로 나눈다.
3. [LangGraph](src/agent/graph.py)가 턴 ID, 도구 이름, 인자를 실제 호출 결과와 대조해 빠진 조회를 실행한다. 읽기 전용 MCP 도구 6개를 사용하며 한 턴에 최대 4회 호출한다.
4. 모델은 남은 호출 한도에서 추가 증거를 찾고 답변한다. 인용한 레코드, 로그, 문서는 [출처 검증](src/agent/citations.py)을 거쳐 표시한다.

## 평가 결과

| 지표 | [주요 평가](evaluation/agent/results/llm_planner_review/summary.json) | [추가 평가](evaluation/agent/results/llm_planner_holdout_review/summary.json) |
| --- | ---: | ---: |
| 엄격한 시나리오 통과 | **19/20** | **4/5** |
| 답변 정확도 | 41/42 | 10/12 |
| 계획과 실행 결과 일치 | [38/38](evaluation/agent/results/llm_planner_review/execution_audit.json) | [9/9](evaluation/agent/results/llm_planner_holdout_review/execution_audit.json) |
| 턴 지연 시간 p95 | 6.87초 | 8.09초 |

두 평가 모두 Salesforce 응답을 재현하고 실제 모델을 호출한 1회 실행 결과다. 검토한 문항을 다시 사용했다. 계획한 47건 중 40건은 근거를 반환했고 5건은 빈 결과였으며 2건은 의도적으로 주입한 타임아웃이었다. [평가 재현](evaluation/agent/README.md#reproduce-the-multi-turn-evaluation)

기본값 변경 후 Redis와 실제 모델 호출을 포함한 자동 테스트 **126개**가 모두 통과했다. Docker 백엔드에서도 Case 우선순위 조회와 같은 세션의 후속 질문을 확인했다. 두 요청 모두 HTTP 200을 반환했고, 후속 답변은 첫 조회 시각과 출처를 표시했다.

## 실제 장애 진단

Case 00001062의 업데이트 실패를 질문하자 첫 턴에 로그 검색과 원문 조회를 수행했다. `CaseAccountRatingTrigger`가 Account Rating을 Hot으로 변경하려 했고, Phone이 비어 있어 검증에 실패한 사실을 설명했다. 현재 저장된 값이나 트리거 소스까지 직접 확인하는 기능은 없다.

## 남은 한계

실행 검증은 계획에 포함된 조회만 확인한다. MT01에서는 반복 질문을 과거 조회 질문으로 해석해 새 오류를 놓쳤다. 최신성이 중요한 13턴 중 1턴이었다. HO02에서는 일치한 로그의 UTC 시각을 빠뜨렸고 후속 원문 요청도 계획에 넣지 않았다.

[문서 검색 성능](evaluation/retrieval/results/metrics.csv) · [이전 아키텍처 비교](evaluation/agent/results/multi_turn_full_policy_final/comparison.md)
