# ai/RECORDS — 해 온 작업의 기록이 어디에 있는지 찾는 색인

> **역할:** 작업 이름을 대충만 알아도, 그 작업의 코드·글·결정·PDF·대화 같은 기록이 있는 곳을 모두 찾는다. 절차는 [`INDEX.md`](INDEX.md)에서, 낯선 용어는 [`GLOSSARY.md`](GLOSSARY.md)에서 찾는다.
> **찾는 법:** 작업 하나가 한 줄이다. 옛 이름이나 별칭으로 이 파일을 한 번 검색하면 그 줄에 모든 위치가 나온다. 예: `grep -i "업사이드" ai/RECORDS.md`
> **더하는 법:** 새 작업을 시작하거나 기록을 새로운 곳에 남기면, 그 작업의 PR이나 바로 뒤의 TIL PR에서 한 줄을 더하거나 고친다. 큰 작업에 딸린 작은 작업은 줄을 나누지 않고 그 id를 큰 작업의 "다른 이름"에 넣는다. 이름이 바뀌면 옛 이름을 지우지 않고 "다른 이름"으로 옮긴다. 직접 열어 본 것만 적고, 못 열었으면 `(확인 안 함)`을 붙인다.
> **싣지 않는 것:** 내용 요약, 비공개 위치의 링크와 경로. 비공개 기록은 여기에 곳의 이름만 적고, 정확한 위치는 비공개 저장소 `oomia.github.io.docs`의 `docs/work-records.md`에 같은 id로 적는다.

형식은 [`check-records.py`](scripts/check-records.py)가 검사한다. 기록 칸은 `종류: 위치`를 `<br>`로 잇고, 한 종류의 위치가 여럿이면 ` · `로 잇는다. 공개된 곳은 링크로, 비공개인 곳은 아래 표의 이름으로 적는다.

**종류:** 코드, 글, 결정, 절차, 경험 초안, 근거 카드, PDF, 측정, 타임라인, 대화, 화면, 인계 노트

## 기록이 있는 곳

| 곳 | 담긴 기록 | 여는 사람 | 위치 | 확인 |
| --- | --- | --- | --- | --- |
| `TIL` | 절차, 결정(이슈·PR), 스킬, 저장소 측정 | 공개 | [플레이북](playbooks/README.md), [스킬](skills/README.md), [이슈와 PR](https://github.com/ooMia/TIL/issues) | 2026-12-31 |
| `이전 TIL` | 2026-12-23 이전의 이슈·PR 원문. 살아남은 문서는 `TIL`로 옮겼다 | 닫힘 | 계정 정지로 열리지 않는다 | 확인 안 함 2026-12-31 |
| `공개 사이트` | 발행한 글, 연말 보고서, 포트폴리오 | 공개 | [글 목록](https://oomia.github.io/) | 2026-12-31 |
| `공개 코드 저장소` | 개인 프로젝트의 코드와 그 저장소의 결정·측정 문서 | 공개 | [ooMia](https://github.com/ooMia) | 2026-12-31 |
| `인싸이더 팀` | 팀 프로젝트의 코드와 화면 | 공개 | [Inssiders](https://github.com/Inssiders) | 2026-12-31 |
| `Blog-chain 팀` | 팀 프로젝트의 코드와 용어 글 | 공개 | [Blog-chain](https://github.com/Blog-chain) | 2026-12-31 |
| `oomia.github.io.docs` | 글 원고, 근거 카드, 경험 타임라인과 PDF(2026-12-31에는 병합 전 PR에 있다), 비공개 위치 목록 | 비공개 | 비공개 위치 목록이 이 저장소에 있다 | 2026-12-31 |
| `canvas-core-mcp` | 보고서·포트폴리오 화면의 원본과 보관본, 캔버스 서버 코드 | 비공개 | 비공개 위치 목록 | 2026-12-31 |
| `ops-infra` | 서버 배치, 구성도 원본, 운영 결정 | 비공개 | 비공개 위치 목록 | 2026-12-31 |
| `FDE-ready` | 경험 초안과 질문·답변, 이전 포트폴리오 시안 | 비공개 | 비공개 위치 목록 | 2026-12-31 |
| `local-dev-mcp` | 첫 로컬 도구의 코드와 설계 결정 | 비공개 | 비공개 위치 목록 | 2026-12-31 |
| `LoDev` | 두 번째 로컬 도구의 설계 기준선 | 비공개 | 비공개 위치 목록 | 2026-12-31 |
| `그 밖의 비공개 저장소` | 이 표에 이름이 없는 코드 | 비공개 | 비공개 위치 목록 | 확인 안 함 2026-12-31 |
| `Notion` | 지난 대화를 옮긴 보관함, 경험 인터뷰, 문제 해결 기록 | 비공개 | 비공개 위치 목록 | 2026-12-31 |
| `작업 폴더` | 에이전트끼리 나누는 인계 노트, 조사 중간 자료 | 비공개 | 비공개 위치 목록 | 2026-12-31 |

## 작업

### 에이전트와 인프라

| 작업 | id | 다른 이름 | 기록 | 확인 |
| --- | --- | --- | --- | --- |
| TIL 저장소 운영 | `til-rules` | TIL v2, 에이전트 협업 규칙, 저장소 개편 | 결정: [아키텍처 전환 기준](https://github.com/ooMia/TIL/issues/26) · [저장소 정비 계획](https://github.com/ooMia/TIL/issues/44) · [최상위 원칙](CHARTER.md) · `이전 TIL` (확인 안 함)<br>측정: [파일 변경 빈도](analytics/churn-baseline/README.md) · [PR 협업 지표](analytics/til-stats/README.md) | 2026-12-31 |
| 에이전트 작업 환경 | `agent-environment` | agent-stop-conditions, 샌드박스, sbx, 멀티 LLM 분업, 멈춤 조건 | 글: [분업 구조](https://oomia.github.io/articles/tech/log/agent-environment-orchestration/) · [멈춰야 하는 때](https://oomia.github.io/articles/tech/log/agent-stop-conditions/)<br>절차: [로컬 샌드박스 검증](playbooks/local-sandbox-validation/README.md)<br>근거 카드: `oomia.github.io.docs`<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 에이전트 메시지 버스 | `bus-connection` | agent-bus, bus, bus-mcp, 핸드오프 허브, 요청 밀반입 | 코드: [서버와 클라이언트](playbooks/agent-bus/README.md) · `ops-infra`<br>글: [섞인 HTTP 요청](https://oomia.github.io/articles/tech/log/agent-bus-request-smuggling/)<br>결정: [요청 밀반입 수정 PR](https://github.com/ooMia/TIL/pull/7)<br>측정: [실측 기록](playbooks/agent-bus/MEASUREMENTS.md) | 2026-12-31 |
| 로컬 MCP 도구 | `local-mcp` | LOCAL-DEV-MCP, LoDev, Utility-MCP, 로컬 개발 도구, ChatGPT로 개발하기, HMR 실험 | 코드: [Utility-MCP](https://github.com/ooMia/utility-mcp) · `local-dev-mcp` · `LoDev`<br>글: [1편 첫 도구](https://oomia.github.io/articles/tech/log/developing-from-chatgpt-chat/) · [2편 작은 도구로](https://oomia.github.io/articles/tech/log/local-mcp-lineage-lodev-to-utility/) · [3편 접은 이유](https://oomia.github.io/articles/tech/log/chatgpt-policy-shift-and-local-mcp-retro/)<br>결정: `local-dev-mcp` · `LoDev`<br>측정: [Utility-MCP](https://github.com/ooMia/utility-mcp) · `작업 폴더`<br>경험 초안: `FDE-ready`<br>근거 카드: `oomia.github.io.docs`<br>타임라인: `oomia.github.io.docs`<br>대화: `Notion` | 2026-12-31 |
| Codex 대화 기록 검색 | `codex-history` | codex-history-sql, 대화 기록 검색 | 코드: `그 밖의 비공개 저장소` (확인 안 함)<br>글: [원본을 두고 찾아보기](https://oomia.github.io/articles/tech/log/codex-history-sql-mcp/)<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 서버 입구 하나로 모으기 | `one-gateway` | 1-Gateway, mcp-web-stack, 게이트웨이 VM, 검색·크롤링 MCP | 코드: `ops-infra` · `그 밖의 비공개 저장소` (확인 안 함)<br>글: [작은 서버 한 대에 모으기](https://oomia.github.io/articles/tech/log/mcp-web-stack-and-one-gateway/)<br>절차: [서버 복구](playbooks/one-gateway-recovery/README.md) · [배포](playbooks/mcp-web-stack/README.md) · [비용 점검](playbooks/gcp-finops/README.md)<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 비밀값 이전 | `secret-migration` | Security Plane, 보안 평면, OpenBao, 금고 이관, .osec | 코드: `ops-infra`<br>글: [화면에 띄우지 않고 옮기기](https://oomia.github.io/articles/tech/log/security-plane-secret-migration/)<br>절차: [설치와 이관](playbooks/security-plane/README.md)<br>근거 카드: `oomia.github.io.docs`<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 시스템 구성도 | `system-map` | system-architecture, 아키텍처 지도, 전체 구조 그림 | 글: [전체 구조](https://oomia.github.io/articles/tech/log/system-architecture-security-plane-map/)<br>화면: `oomia.github.io.docs`<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 홈 네트워크 기준선 | `home-network` | home-network-baseline, OpenWrt, 공유기, 테더링, 네트워크 복구 | 코드: `그 밖의 비공개 저장소` (확인 안 함)<br>글: [정상 상태 남기기](https://oomia.github.io/articles/tech/log/openwrt-home-network-docs/) · [테더링 없이 데이터 공유](https://oomia.github.io/articles/tech/log/share-mobile-date-without-tethering/)<br>경험 초안: `FDE-ready`<br>타임라인: `oomia.github.io.docs`<br>대화: `Notion` | 2026-12-31 |

### 글, 발행, 화면

| 작업 | id | 다른 이름 | 기록 | 확인 |
| --- | --- | --- | --- | --- |
| 블로그 플랫폼 | `publishing-platform` | oomia.github.io, Publishing Platform, Engine, Knowledge, Docs, Site | 코드: [사이트](https://github.com/ooMia/oomia.github.io) · `oomia.github.io.docs` · `그 밖의 비공개 저장소` (확인 안 함)<br>글: [플랫폼을 만든 이유](https://oomia.github.io/articles/tech/log/publishing-platform-1/)<br>결정: [공통 정책](https://github.com/ooMia/oomia.github.io.knowledge)<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 링크 요약 라우터 | `link-summary-router` | gemini-free-router, 무료 모델 체인, Readray, LilysAI | 코드: [라우터](playbooks/gemini-free-router/README.md)<br>글: [한 서비스에 묶지 않기](https://oomia.github.io/articles/tech/log/publishing-platform-gemini-router/) | 2026-12-31 |
| Dependabot 알림 정리 | `dependency-audit` | dependabot, 의존성 취약점 정리 | 글: [고위험 두 건을 남긴 이유](https://oomia.github.io/articles/tech/log/dependabot-two-waves/) | 2026-12-31 |
| 도식에서 발표 자료까지 | `canvas-board` | canvas-board-to-slides, 캔버스 MCP, canvas, Excalidraw, 슬라이드 | 코드: `canvas-core-mcp`<br>글: [보드 하나로 이어 쓰기](https://oomia.github.io/articles/tech/log/canvas-core-mcp-board-to-slides/)<br>결정: `canvas-core-mcp`<br>절차: [캔버스 플레이북](playbooks/canvas-core-mcp/README.md)<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 연말 보고서와 포트폴리오 | `report-publishing` | year-end-report, 크리스마스 에디션, christmas-edition, 포트폴리오, 2026 보고서 | 화면: [보고서](https://oomia.github.io/reports/2026/) · [포트폴리오](https://oomia.github.io/portfolio/) · `canvas-core-mcp` · `FDE-ready`<br>글: [틀린 그래프 정정](https://oomia.github.io/articles/tech/log/verified-report-publishing/)<br>근거 카드: `oomia.github.io.docs`<br>타임라인: `oomia.github.io.docs`<br>대화: `Notion`<br>인계 노트: `작업 폴더` | 2026-12-31 |
| 경험 타임라인 | `experience-timeline` | 타임라인 페이지 | 화면: `canvas-core-mcp`<br>타임라인: `oomia.github.io.docs`<br>인계 노트: `작업 폴더` | 2026-12-31 |
| UI/UX 진단 기준 | `ui-ux-standard` | UI/UX 스킬, 디자인 가이드 비교 | 글: [스킬 없는 시안의 한계](https://oomia.github.io/articles/tech/log/ui-ux-skill-part1-limits-without-skill/)<br>절차: [진단 스킬](skills/ui-ux-architecture/SKILL.md)<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |

### 음성과 아바타

| 작업 | id | 다른 이름 | 기록 | 확인 |
| --- | --- | --- | --- | --- |
| 한국어 음성 합성 | `korean-tts` | TTS, korean-tts-kit, stt-lab, 받아쓰기, 보이스 클로닝, 내 목소리, GPT-SoVITS | 코드: [korean-tts-kit](https://github.com/ooMia/korean-tts-kit) · `그 밖의 비공개 저장소` (확인 안 함)<br>글: [만들며 고친 판단](https://oomia.github.io/articles/tech/log/stt-lab-to-korean-tts-kit/)<br>절차: [데이터와 평가](playbooks/tts-vc-pipeline/README.md) · [녹음 화면](playbooks/tts-vc-recorder/README.md) · [공개 단계](playbooks/tts-edge-rollout/README.md)<br>측정: [korean-tts-kit](https://github.com/ooMia/korean-tts-kit)<br>타임라인: `oomia.github.io.docs` | 2026-12-31 |
| 가상 아바타 | `avatar-kit` | VRM, 립싱크, 버추얼 캐릭터, Control Core | 코드: [avatar-kit](https://github.com/ooMia/avatar-kit)<br>절차: [제작 순서](playbooks/avatar-vrm-tts/README.md) | 2026-12-31 |
| 공개 음원 모음 | `media-library` | BGM, 배경 음악, media | 코드: [media](https://github.com/ooMia/media) | 2026-12-31 |

### Web3

| 작업 | id | 다른 이름 | 기록 | 확인 |
| --- | --- | --- | --- | --- |
| 업사이드 아카데미 | `upside-academy` | token-exchange, contract-gas, cookie-land, merkle-root, Upside Academy, 업사이드, Solidity 과제, Web3 과제, Cookie Land, 쿠키랜드, DEX·Lending 과제, 암호학 과제 | 코드: [Cookie Land](https://github.com/ooMia/Upside_Cookie_Land) · [DEX](https://github.com/ooMia/Upside_DEX_solidity) · [Lending](https://github.com/ooMia/Upside_Lending_solidity) · [사고 재현 틀](https://github.com/ooMia/Upside_Template_Project) · [암호학](https://github.com/ooMia/crypto_assignments) · [Uniswap V2](https://github.com/ooMia/Upside_Practice_UniswapV2) · [ERC20](https://github.com/ooMia/Upside_Practice_ERC20) · [Lottery](https://github.com/ooMia/Upside_Practice_Lottery) · [QuizGame](https://github.com/ooMia/Upside_Practice_QuizGame) · `그 밖의 비공개 저장소` (확인 안 함)<br>PDF: `oomia.github.io.docs`<br>타임라인: `oomia.github.io.docs`<br>대화: `Notion` | 2026-12-31 |
| Uniswap v4 훅 분석 | `hook-analyzer` | hook-permission-detector, Uniswap v4 hook, 유니스왑 훅, Uniswap 훅 분석, hook 정적 분석, gamza-static, gamza-core, Slither | 코드: [분석 도구](https://github.com/ooMia/gamza-static) · [Slither 연습](https://github.com/ooMia/slither-detector) · [훅 템플릿](https://github.com/ooMia/v4-template)<br>대화: `Notion` | 2026-12-31 |
| Blog-chain | `blockchain-glossary` | 블로그체인, 블록체인 용어 정리, blogc | 코드: [첫 버전](https://github.com/Blog-chain/v1) · [둘째 버전](https://github.com/Blog-chain/v2) · [용어 사이트](https://github.com/Blog-chain/blogc) | 2026-12-31 |

### Java와 학습

| 작업 | id | 다른 이름 | 기록 | 확인 |
| --- | --- | --- | --- | --- |
| 우아한테크코스 프리코스 | `woowa-precourse` | string-calculator, scenario-first, 우테코, 문자열 계산기, 자동차 경주, 로또 | 코드: [계산기](https://github.com/ooMia/java-calculator-8) · [자동차 경주](https://github.com/ooMia/java-racingcar-8) · [로또](https://github.com/ooMia/java-lotto-8) · [기출 풀이](https://github.com/ooMia/java-woowa-practice)<br>글: [프로젝트 초기화](https://oomia.github.io/articles/tech/log/woowa-precourse-init-project/) · [유틸리티 클래스](https://oomia.github.io/articles/tech/log/woowa-precourse-utility/) · [파서 테스트](https://oomia.github.io/articles/tech/log/woowa-precourse-parameterized-test/)<br>타임라인: `oomia.github.io.docs`<br>대화: `Notion` | 2026-12-31 |
| Java 강화학습 환경 | `java-pong` | java-rl-sandbox, Pong, 퐁, 강화학습 | 코드: [java-rl-sandbox](https://github.com/ooMia/java-rl-sandbox)<br>글: [Pong 환경 다시 만들기](https://oomia.github.io/articles/tech/log/pure-java-rl-sandbox/)<br>타임라인: `oomia.github.io.docs`<br>대화: `Notion` | 2026-12-31 |
| 알고리즘 문제 풀이 | `algorithm-practice` | 백준, BOJ, 코딩 테스트 | 코드: [BOJ](https://github.com/ooMia/BOJ) · [Java 풀이](https://github.com/ooMia/algo-ps-java) | 2026-12-31 |
| 책과 강의 실습 | `book-practice` | java-mistakes, spring-stages, react-study, dapp-guide, 100 Java Mistakes, 스프링 부트 온보딩 가이드, 리액트 책, DApp 연재 | 코드: [Java 실수 100](https://github.com/ooMia/100_java_mistakes) · [Spring](https://github.com/ooMia/spring-template) · [React](https://github.com/ooMia/fluent-react) · [DApp](https://github.com/ooMia/hands-on-dapp)<br>대화: `Notion` | 2026-12-31 |
| 서버 없이 보는 API 응답 | `static-api-viewer` | astro-template, Astro 틀 | 코드: [astro-template](https://github.com/ooMia/astro-template) | 2026-12-31 |
| 개발 환경과 Java 글 | `dev-notes` | junit-discovery, wsl-terminal, java-map-order, 트러블슈팅, VS Code, WSL, IntelliJ, JUnit, TDD | 글: [JUnit이 안 보일 때](https://oomia.github.io/articles/tech/troubleshoot/vscode-junit-test-discovery/) · [WSL 배포판 오류](https://oomia.github.io/articles/tech/troubleshoot/vscode-invalid-wsl-distribution/) · [컨테이너 개발 환경](https://oomia.github.io/articles/tech/troubleshoot/intellij-spring-container/) · [TDD 흐름](https://oomia.github.io/articles/tech/log/tdd-dev-flow/) · [SortedMap](https://oomia.github.io/articles/tech/java/map/) · [Pattern](https://oomia.github.io/articles/tech/java/pattern/) · [ParameterizedTest](https://oomia.github.io/articles/tech/java/parameterized-test/)<br>대화: `Notion` | 2026-12-31 |

### 팀과 학교 프로젝트

| 작업 | id | 다른 이름 | 기록 | 확인 |
| --- | --- | --- | --- | --- |
| 인싸이더 | `inssider` | inssider-backend, inssider-scraper, Inssider, Inssiders, 밈 서비스, 인사이더 | 코드: [백엔드](https://github.com/Inssiders/BE-main) · [이전 백엔드](https://github.com/Inssiders/BE-main-archive-1) · [이전 프론트엔드](https://github.com/Inssiders/FE-main-archive-1) · [수집기](https://github.com/ooMia/inssider-scraper) · [Spring 틀](https://github.com/ooMia/inssider-spring-template)<br>화면: [팀 소개와 화면](https://github.com/Inssiders/.github)<br>대화: `Notion` | 2026-12-31 |
| WearOS 내비게이션 | `wearos-navi` | 캡스톤디자인, 졸업 작품, 워치 내비 | 코드: [안내와 팀 저장소 주소](https://github.com/ooMia/WearOS-Navi) | 2026-12-31 |
| DreamBank | `dreambank` | 드림뱅크, Minikube, Kubernetes 실습 | 대화: `Notion` | 2026-12-31 |
| 모두의 AI 시뮬레이션 | `fde-clients` | 에이닷올, 이음큐브, 톡톡박사, MODUAI | 절차: [서비스와 의뢰인 초안](fde-clients/README.md) | 2026-12-31 |
