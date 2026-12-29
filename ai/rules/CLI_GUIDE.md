---
title: "CLI_GUIDE — 명령 안내 규칙"
version: "v2.2"
updated: "2026-12-30"
---

# CLI_GUIDE — 명령 안내 규칙

> **역할:** 사용자에게 명령·스크립트를 안내할 때의 형식과 검증 기준이다. 단순 질의·개념 설명과 `C-02` 머지 명령은 제외한다. 셸 선택·Nushell 사전 검증·실기 검증 구분은 [local-sandbox-validation](../playbooks/local-sandbox-validation/README.md) 플레이북으로 위임한다.
> **버전:** `v2.2` (2026-12-30). 변경 이력은 [CHANGELOG.md](CHANGELOG.md).

## G-01 · G-04 · G-05 — 위임

세 규칙의 세부 절차는 [local-sandbox-validation](../playbooks/local-sandbox-validation/README.md) 플레이북이 정본이다. 규칙 ID는 참조 호환을 위해 자리만 남긴다.

- `G-01` 셸 선택 → [§2 Information-First — OS·셸 팩트](../playbooks/local-sandbox-validation/README.md#information-first) · [§3 샌드박스 접근 경계](../playbooks/local-sandbox-validation/README.md#sandbox-access)
- `G-04` Nushell 사전 검증(`--ide-check`·`nu -c`) → [§5.7 스니펫 사전 검증](../playbooks/local-sandbox-validation/README.md#nushell-trap-7)
- `G-05` 실기 검증 구분(OS·런타임 의존 항목의 "실기 검증 필요" 표기와 확인 범위) → [§9 한계·확인 안 함](../playbooks/local-sandbox-validation/README.md#limits)

## G-02 안내 형식

복사해 바로 실행할 수 있는 명령과 함께 다음을 적는다.

1. 실행 환경
2. 작업 디렉터리(`cwd`)
3. 사전 조건: 선행 pull·도구·디렉터리·권한. 확인한 것만 적고, 공용 Alias가 있으면 우선 쓴다.
4. 관련 문서 링크(`C-04`)

## G-03 처음 쓰는 명령

- 사용 이력이 없거나 알 수 없는 명령이면 단계마다 역할과 성공 확인 기준을 덧붙인다.
