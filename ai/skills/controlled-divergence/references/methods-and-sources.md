# 방법 비교와 출처 — controlled-divergence 참고 문서

[SKILL.md](../SKILL.md)의 근거를 받친다. 확인일은 모두 **2027-01-02(Asia/Seoul)** 이고, 확인 표시는 [근거 등급·출처 고정](../../_shared/evidence-and-sources.md)의 구분을 따른다.

- **직접 확인:** 이번에 DOI 메타데이터(Crossref content negotiation), 공개 페이지, 원문 PDF를 열어 해당 문장이나 서지를 대조했다.
- **확인 안 함:** 열지 못했거나(차단·자동 요청 거부) 내용을 대조하지 않았다. 추측으로 채우지 않는다.

## 1. 14개 방법 비교 분류표

유형: **정량** = 실험계획·최적화, **구조** = 구조화·집합 기반, **휴리스틱** = 실무 판단 규칙.

| # | 방법 | 유형 | 상호작용 처리 | 비용·라운드 | 적합한 상황 | 주요 실패 모드 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Full / Fractional Factorial DOE | 정량 | Resolution IV는 주효과와 2요인 상호작용(2FI)을 분리하고 2FI끼리 교락된다. Resolution V 이상·완전 요인은 2FI까지 직접 추정한다. | 2^k 또는 2^(k−p)회, 1–2라운드 | 정량 지표가 명확하고 실행 비용이 낮거나 중간인 2–6개 축 | 불연속·범주형 아키텍처 충돌을 억지로 수치화한다 |
| 2 | Plackett-Burman / Taguchi OA | 정량 | 주효과 중심 스크리닝. Resolution III에서 주효과와 2FI가 교락된다. | N=12, 20, 24 등 4의 배수 실행, 최대 N−1개 요인. Taguchi는 L9·L18 배열 | 후보 축 5–19개 중 핵심 요인을 빠르게 추릴 때 | 교락된 상호작용을 주효과로 오인하고 확인 실험을 생략한다 |
| 3 | Definitive Screening Designs (DSD) | 정량 | 3수준 설계. 주효과가 2차 효과에 편향되지 않고, 2차 효과끼리 완전 교락되지 않는다. | 요인 m개일 때 2m+1회(요약의 `2k+1`). 6–12요인에서 임의 3요인의 완전 2차 모형으로 투영 | 연속형 또는 증강한 2수준 범주형 요인이 섞인 4–10개 축 | 취향·문체처럼 단일 수치 응답이 없는 과제에는 맞지 않는다 |
| 4 | Morphological Analysis(Zwicky box) + CCA | 구조 | 선택지 쌍의 교차일관성으로 논리적·경험적 모순을 제거한다. 구성 수는 지수, 쌍별 점검은 이차(삼각수) 규모다. | 축 정의 1회 + 쌍별 매트릭스 1회 | 범주형 축 4–7개가 얽힌 아키텍처·전략·제품 기획 | 낯선 조합을 불가능하다고 잘못 제거해 혁신 대안을 잃는다. 규범 판단을 섞는다 |
| 5 | Successive Halving / Hyperband | 정량 | 상호작용을 명시적으로 모형화하지 않는다. 다수 조합을 저예산으로 평가하고 조기 중단해 생존자에게 예산을 재배분한다. | 저충실도 다수 → 고충실도 소수. 중간 평가가 가능한 ML·TTS | 에폭·데이터·스텝별 중간 지표가 있고 평가가 비쌀 때 | 초반 성과가 낮지만 나중에 좋아지는 후보를 너무 일찍 탈락시킨다 |
| 6 | Bayesian Optimization (BO) | 정량 | 가우시안 프로세스 등 대리 모형으로 결합 효과를 공동 최적화하고, 획득 함수로 탐색·활용 균형을 맞춘다. | 초기 표본 + 순차 평가(요약은 15–50회 이상을 예로 듦) | 평가 1회가 비싼 블랙박스 수치·하이퍼파라미터 튜닝 | 고차원·범주형 혼합 공간에서 초기 표본이 부족하면 수렴이 느리다 |
| 7 | Pareto Frontier | 정량 | 여러 목적을 단일 점수로 합치지 않고 서로 지배하지 않는 대안 경계를 유지한다. | 평가 후처리, 추가 비용이 거의 없다 | 지연시간·비용·음질처럼 가중치 합의가 어려울 때 | 목적 함수가 4개 이상이면 대부분의 해가 비지배 해가 되어 구분력이 떨어진다 |
| 8 | Quality-Diversity / MAP-Elites | 정량 | 사용자가 정한 특성(행동 기술자) 차원의 각 격자 셀에 최고 성능 해를 보존한다. | 반복 변이·평가 + 아카이브. 에이전트는 대표 셀 3–4개로 줄여 보여 줄 수 있다 | 하나의 유형으로 수렴하지 않고 구조적 다양성을 보존할 때 | 특성 축을 잘못 골라 의미 없는 빈 칸만 늘린다. 빈 칸을 불가능의 증거로 오해한다 |
| 9 | Set-Based Concurrent Engineering (SBCE) | 구조 | 관점별 가능 집합을 병렬로 유지하고 교집합 밖의 실현 불가능 영역을 단계적으로 제거한다. | 2–4라운드 점진적 축소 | 요구사항·제약이 동시에 변하는 시스템·제품 설계 | 탈락 기준이 모호하면 결정이 계속 지연된다 |
| 10 | 극단·반대 앵커 표본 (Extreme/Opposite-Anchor) | 휴리스틱 | 미세 변형을 금지하고 설계 공간에서 서로 먼 원형 3개를 배치한다. | 후보 3개, 1라운드 | UI 방향, 포지셔닝, 아키텍처 패러다임의 초기 발산 | 극단만 비교하다 현실적인 중간 절충안을 놓친다 |
| 11 | 결합 우선 정렬 (Coupling-First) | 휴리스틱 | 강하게 결합된 축을 묶어 먼저 결정하고 독립적인 미세 축은 뒤로 미뤄 OFAT를 허용한다. | 사전 의존성 점검 1회 | 설계 결정 5개 이상이 섞인 작업 | 숨은 런타임·UX 결합을 독립으로 잘못 판단한다 |
| 12 | 2×2 긴장 매트릭스 (Tension Matrix) | 휴리스틱 | 충돌이 가장 큰 핵심 축 2개를 골라 각 사분면에 프로토타입 1개를 만든다. | 후보 4개, 1라운드 | 이해관계자의 취향·전략적 절충을 논의할 때 | 강력한 세 번째 축이 있으면 2차원 표현이 왜곡된다 |
| 13 | 반증 가능한 탈락 기준 + LRM | 휴리스틱 | 탈락 임계치를 미리 정하고, 되돌리기 어려운 결정은 마지막 책임 시점(LRM)까지 미룬다. | 라운드마다 한 줄 게이트 | 비용·위험이 비대칭인 결정 | 임계치를 사후에 바꿔 결정을 합리화한다 |
| 14 | 계층적 결정 트리 (Hierarchical Decision Tree) | 휴리스틱 | 거칠고 되돌리기 어려운 구조부터 확정하고 마지막 단계에서 미세 OFAT를 한다. | 2–3단계 트리 | 인프라·데이터 모델처럼 변경 비용 위계가 뚜렷한 과제 | 상위 분기 가정이 틀렸을 때 되돌아가는 규칙이 없으면 잘못 고착한다 |

표의 상호작용 처리·비용·실패 모드 서술은 Readray 요약 `12683116`(§3)이 정리한 AI 검색 답변을 바탕으로 하되, 1차 문헌에서 확인한 사실(방법 1–6, 8, 9번의 핵심 성질)은 아래 §2와 대조해 고쳤다. 확인하지 못한 수치·범위는 §4에 따로 표시했다.

## 2. 검증된 참고문헌 — 1차 문헌 11편

| # | 저자·연도 | 제목·게재 | DOI·정본 URL | 2027-01-02 확인 결과 |
| --- | --- | --- | --- | --- |
| 1 | Plackett & Burman (1946) | The Design of Optimum Multifactorial Experiments. *Biometrika* 33(4):305–325 | [10.1093/biomet/33.4.305](https://doi.org/10.1093/biomet/33.4.305) | **직접 확인.** Crossref 메타데이터 200, 제목·저자·권·호·쪽 일치 |
| 2 | Jones & Nachtsheim (2011) | A Class of Three-Level Designs for Definitive Screening in the Presence of Second-Order Effects. *Journal of Quality Technology* 43(1):1–15 | [10.1080/00224065.2011.11917841](https://doi.org/10.1080/00224065.2011.11917841) | **직접 확인.** Crossref 200. [JMP 저자 PDF](https://www.jmp.com/content/dam/jmp/documents/en/white-papers/definitive-screening.pdf) 200(본문 대조). T&F 초록 페이지는 403 |
| 3 | Jones & Nachtsheim (2013) | Definitive Screening Designs with Added Two-Level Categorical Factors. *Journal of Quality Technology* 45(2):121–129 | [10.1080/00224065.2013.11917921](https://doi.org/10.1080/00224065.2013.11917921) | **직접 확인.** Crossref 200. [JMP 저자 PDF](https://www.jmp.com/content/dam/jmp/documents/en/white-papers/dsd-with-added-two-level-categorical-factors.pdf) 200(본문 대조). T&F 페이지는 403 |
| 4 | Li, Jamieson, DeSalvo, Rostamizadeh & Talwalkar (2018; arXiv 초고 2016) | Hyperband: A Novel Bandit-Based Approach to Hyperparameter Optimization. *JMLR* 18(185):1–52 | [arXiv:1603.06560](https://arxiv.org/abs/1603.06560) · [10.48550/arXiv.1603.06560](https://doi.org/10.48550/arXiv.1603.06560) · [JMLR 페이지](https://jmlr.org/papers/v18/16-558.html) | **직접 확인.** JMLR 페이지 200: `18(185):1−52, 2018` 확인. arXiv 페이지 200: 조기 중단·자원 재배분, "over an order-of-magnitude speedup", 주석 "Updated to JMLR version" |
| 5 | Shahriari, Swersky, Wang, Adams & de Freitas (2016) | Taking the Human Out of the Loop: A Review of Bayesian Optimization. *Proceedings of the IEEE* 104(1):148–175 | [10.1109/JPROC.2015.2494218](https://doi.org/10.1109/JPROC.2015.2494218) · [Oxford 저자 PDF](http://www.cs.ox.ac.uk/people/nando.defreitas/publications/BayesOptLoop.pdf) | **직접 확인.** Crossref 200(온라인 게재 2015-12-10, 2016년 1월 호). PDF 200: 논문 내 DOI·획득 함수의 탐색·활용 절충 본문 확인. [IEEE Xplore](https://ieeexplore.ieee.org/document/7352306)는 자동 요청에 202 |
| 6 | Mouret & Clune (2015) | Illuminating search spaces by mapping elites. arXiv:1504.04909 | [arXiv:1504.04909](https://arxiv.org/abs/1504.04909) · [10.48550/arXiv.1504.04909](https://doi.org/10.48550/arXiv.1504.04909) | **직접 확인.** arXiv 200: 2015-04-20 제출, Comments `Early draft`. DOI 200. [map_elites_tutorial](https://github.com/jbmouret/map_elites_tutorial) 페이지 200(내용 미대조) |
| 7 | Ritchey, T. (2002, rev. 2013) | General Morphological Analysis: A general method for non-quantified modelling. Swedish Morphological Society | [swemorph.com/pdf/gma.pdf](https://www.swemorph.com/pdf/gma.pdf) · [swemorph.com/ma.html](https://swemorph.com/ma.html) | **직접 확인.** PDF 200(10쪽): `© Swedish Morphological Society 2002 (revised 2013)`, Zwicky box·CCA·세 불일치 유형·규범 판단 분리·쌍별 점검의 이차 증가 본문 확인. 16차 Euro Conference on Operational Analysis(Brussels, 1998)에서 적응 |
| 8 | Sobek, Ward & Liker (1999) | Toyota's Principles of Set-Based Concurrent Engineering. *MIT Sloan Management Review* 40(2):67–83 (Winter 1999; 온라인 1999-01-15) | [sloanreview.mit.edu/.../toyotas-principles-of-setbased-concurrent-engineering](https://sloanreview.mit.edu/article/toyotas-principles-of-setbased-concurrent-engineering/) | **직접 확인.** 기사 페이지 200: 세 원칙(Map the design space / Integrate by intersection / Establish feasibility before commitment) 본문 확인. `set-based` 하이픈 URL은 404. 권·호·쪽은 2차 인용 기준 |
| 9 | Iyengar & Lepper (2000) | When choice is demotivating: Can one desire too much of a good thing? *Journal of Personality and Social Psychology* 79(6):995–1006 | [10.1037/0022-3514.79.6.995](https://doi.org/10.1037/0022-3514.79.6.995) · [UW 강의 PDF](https://faculty.washington.edu/jdb/345/345%20Articles/Iyengar%20&%20Lepper%20%282000%29.pdf) | **직접 확인.** Crossref 200. PDF 200(12쪽): 잼 24 대 6종 구매 3% 대 약 30%, 에세이 주제 6 대 30개 확인. Readray가 인용한 APA PsycNet 레코드는 열지 못함(요약도 "접근 실패"로 기록) |
| 10 | Scheibehenne, Greifeneder & Todd (2010) | Can There Ever Be Too Many Options? A Meta-Analytic Review of Choice Overload. *Journal of Consumer Research* 37(3):409–425 | [10.1086/651235](https://doi.org/10.1086/651235) · [저자 PDF](https://www.scheibehenne.com/ScheibehenneGreifenederTodd2010.pdf) | **직접 확인.** Crossref 200. PDF 200(17쪽): 63개 조건·50개 실험·N=5,036, 평균 효과 D=0.02(95% CI −0.09에서 0.12), 연구 간 분산 τ²=0.12 확인 |
| 11 | Chernev, Böckenholt & Goodman (2015) | Choice overload: A conceptual review and meta-analysis. *Journal of Consumer Psychology* 25(2):333–358 | [10.1016/j.jcps.2014.08.002](https://doi.org/10.1016/j.jcps.2014.08.002) · [저자 PDF](http://chernev.com/wp-content/uploads/2017/02/ChoiceOverload_JCP_2015.pdf) | **직접 확인.** Crossref 200(온라인 2014-08-29, 2015년 25권 2호). PDF 200(26쪽): 99개 관측·N=7202, 네 조절 변수(choice set complexity, decision task difficulty, preference uncertainty, decision goal) 확인 |

### 2-1. 보조로 확인한 공개 문서

- **NIST/SEMATECH e-Handbook of Statistical Methods, §5.3.3.5 Plackett-Burman designs** — <https://www.itl.nist.gov/div898/handbook/pri/section3/pri335.htm> (200). 본문에서 "실행 수가 4의 배수", "12회 설계로 최대 11요인", "주효과가 일반적으로 2요인 상호작용과 심하게 교락됨"을 확인했다.
- **같은 핸드북 §5.3.3.4 Design resolution** — <https://www.itl.nist.gov/div898/handbook/pri/section3/pri3344.htm> (200). 이번에는 상태 코드만 확인하고 본문은 대조하지 않았다.
- **JMP 저자 PDF(2·3번 문헌)** — 첫 쪽 서지와 본문에서 2011년 논문의 "For m factors, there are 2m + 1 runs", "main effects are completely independent of two-factor interactions", "With 6 through (at least) 12 factors … full quadratic models involving three or fewer factors"와 2013년 논문의 2수준 질적 요인 수용(DSD-augment·ORTH-augment)을 확인했다.

## 3. 읽은 요약과 직접 확인의 구분

| 자료 | 2027-01-02 확인한 것 | 이 문서에서 쓴 범위 |
| --- | --- | --- |
| Readray 컬렉션 [184523](https://readray.ai/collections/184523?s=1) | 페이지 열림. 요약 3건(`12683116`, `12683117`, `12683118`)의 제목·날짜(2027-01-01)·링크 확인 | 목록 확인용 |
| Readray 요약 [12683116](https://readray.ai/digest/12683116) "통제된 발산·수렴 조사 원문" | 본문 전체 열람. 자료 스스로 "학술 논문이 아니라 AI 검색 답변과 후속 참고문헌 대화"라고 밝힘. Pareto 원서·일부 휴리스틱 단일 원전을 미검증으로 남김 | 문제 정의, 6단 사다리, 3문항 점검, 6단계 프로토콜, 도메인 훅, 안티패턴의 뼈대. 논문 관련 주장은 §2 1차 문헌으로 재확인 |
| Readray 요약 [12683117](https://readray.ai/digest/12683117) "DOE·스크리닝·최적화 참고문헌" | 페이지 열림. 제목과 출처 표시(`academic.oup.com + 8 more`, `itl.nist.gov`) 외에 본문 요약을 얻지 못함 | 근거로 쓰지 않음 |
| Readray 요약 [12683118](https://readray.ai/digest/12683118) "MAP-Elites·SBCE·선택 과부하 참고문헌" | 본문 열람. MAP-Elites 초안 주의(2015년 Early draft, 데이터 변동 가능), SBCE 세 원칙과 "모든 결정을 끝까지 미루는 것이 핵심은 아니다", 선택 과부하 메타분석 N=5,036·평균 효과 거의 0·큰 분산, APA 레코드 접근 실패 기록 | MAP-Elites·SBCE·선택 과부하 서술의 보조. 핵심 수치는 §2 원문 PDF로 대조 |
| Google 공유 AI 모드 [O1Dv5PmXBax32lzmM](https://share.google/aimode/O1Dv5PmXBax32lzmM) | 페이지 열림. 조사 요청 프롬프트와 일반 Google 검색 결과 목록(AI 에이전트 일반 글)이 나왔고, DOE·선택 과부하에 대한 답변 본문은 없었음 | 근거로 쓰지 않음 |

## 4. 미검증·확인 안 함

- **Pareto 원전 서지:** Pareto Frontier의 원서(단행본) 서지·판본·URL은 직접 확인하지 않아 미검증이다. 이 문서는 다목적 최적화의 "비지배 해 경계"라는 개념만 쓰고 원전을 인용하지 않는다.
- **실무 휴리스틱의 단일 원전:** 극단·반대 앵커 표본, 결합 우선 정렬, 2×2 긴장 매트릭스, 반증 가능한 탈락 기준+LRM, 계층적 결정 트리는 단일 원전 URL을 확인하지 못했다. Readray `12683116`의 AI 답변에서 온 실무 용어로 다룬다. LRM(마지막 책임 시점)은 린 소프트웨어 개발 문헌에서 흔히 인용되지만 이번에 원문을 열지 않았다.
- **Taguchi 직교배열(L9·L18):** Readray `12683116`이 언급했으나 Taguchi 원문이나 핸드북은 열지 않았다(`확인 안 함`).
- **Hyperband의 "5–30배" 배수:** 요약이 제시한 수치다. arXiv 초록에서 확인한 표현은 "over an order-of-magnitude speedup"이며, 문제별 정확한 배수는 대조하지 않았다.
- **Bayesian Optimization의 "15–50회 이상" 초기·순차 평가 횟수와 MAP-Elites의 "라운드당 대표 셀 3–4개":** 요약이 든 실무 권장값이지 원논문의 정리된 수치로 확인하지 않았다.
- **DSD의 "4–10개 축" 권장 범위:** 원논문에서 확인한 것은 요인 m개일 때 2m+1회, 6–12요인(또는 그 이상)의 3요인 투영 성질이다. "4–10개 축"은 요약의 적용 범위 제안이다.
- **차단·자동 요청 거부로 본문을 못 본 페이지:** Taylor & Francis 초록 페이지(2011·2013, HTTP 403), IEEE Xplore 레코드(HTTP 202), APA PsycNet 레코드. DOI Crossref 메타데이터와 저자·기관 PDF로 서지·내용을 대신 확인했다.
- **Readray `12683117` 본문:** 열리지 않아 내용을 확인하지 못했다.

## 5. 인용할 때 틀리기 쉬운 것

- **온라인 게재일과 호 발행 연도가 다르다.** Shahriari 외 DOI `10.1109/JPROC.2015.2494218`은 2015년 12월 10일 온라인 게재, 수록 호는 2016년 104권 1호다. Chernev 외도 온라인 2014-08-29, 수록 호는 2015년 25권 2호다. Hyperband는 arXiv 초고 2016년, JMLR 게재 2018년 `18(185):1–52`다.
- **Plackett-Burman은 최종 결론용이 아니라 스크리닝용이다.** Resolution III라 주효과가 2요인 상호작용과 교락된다. 주효과가 큰 요인도 확인 실험 없이 확정하지 않는다.
- **DSD의 실행 수 표기:** 요인 수를 m이라 할 때 `2m+1`이다. 요약의 `2k+1`은 요인 수를 k로 쓴 표기이고, `2^k` 완전 요인 설계의 k와 섞지 않는다.
- **선택 과부하 연구는 한 방향이 아니다.** Iyengar & Lepper(2000)의 잼 실험은 24종에서 진열에 더 많이 멈췄지만(60% 대 40%) 구매는 더 적었다(3% 대 약 30%). "선택지가 적을수록 항상 좋다"로 요약하지 않는다. Scheibehenne 외(2010)는 평균 효과가 0에 가깝다고, Chernev 외(2015)는 네 조절 변수를 넣으면 효과가 유의해진다고 보고한다. 두 메타분석은 범위와 모형이 다르므로 둘 다 적는다.
- **MIT Sloan 기사 URL:** 정본은 `toyotas-principles-of-setbased-concurrent-engineering`(하이픈 없음)다. `set-based`로 쓰면 404가 난다.
- **MAP-Elites 논문은 예비 초안이다.** arXiv 1504.04909는 Comments가 `Early draft`이고, 요약은 실험 데이터가 바뀔 수 있다고 기록한다. 확정된 정량 벤치마크처럼 인용하지 않는다.
- **선택 과부하 근거는 소비자 선택 연구다.** 공학적 대안 탐색에 효과가 같다고 검증된 자료가 아니다. 라운드당 3–4개는 검증된 법칙이 아니라 실용적 출발점이다.
