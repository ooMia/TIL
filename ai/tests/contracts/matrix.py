# -*- coding: utf-8 -*-
"""T4 오프라인 계약 테스트 매트릭스 선언 (설계 정본 §5·§6).

18묶음 × 공통 6계약(K-1~K-6) 인스턴스 75건과 옵션 B 적용 7묶음 × 4항목 28검사를
데이터로 고정한다. `test_matrix.py` 가 이 선언과 실제 테스트 클래스 수를 대조한다.
"""

K_CONTRACTS = {
    "K-1": "정상 경로·--help → 종료 코드 0 (경고는 허용)",
    "K-2": "사용법·입력·전제 조건 오류 → 2",
    "K-3": "비밀값 비노출 — canary 가 stdout·stderr·생성 파일에 0회",
    "K-4": "대역 주입 — 프로세스 밖 경계(인자·env·PATH shim·임시 폴더·loopback HTTP)",
    "K-5": "부작용 0 — 기본 드라이런/계획 출력에서 파일 스냅샷 동일",
    "K-6": "오류 분류 — 부정 fixture 1, 잘못된 입력 2, JSON schema",
}

OPTION_B_ITEMS = (
    "B-1 즉시 종료 — 파일 쓰기·원격 실행·하위 프로세스보다 먼저 종료",
    "B-2 고정 코드 — 종료 코드 3",
    "B-3 안내 출력 — 지원 OS 목록 + 필요한 조치 1줄 이상(stderr, 비밀값 0)",
    "B-4 부작용 0 — 파일 스냅샷 동일, 원격·명령 기록 대역 호출 0회",
)

# (id, 표시 이름, 계약 tuple, 옵션 B 상태, 문서 전용 여부)
MATRIX = (
    ("agent-bus", "agent-bus", ("K-1", "K-2", "K-3", "K-4", "K-5", "K-6"), "noncompliant", False),
    ("agent-collab-poc", "agent-collab-poc", ("K-3", "K-4"), "none", True),
    ("canvas-core-mcp", "canvas-core-mcp", ("K-3", "K-4"), "none", True),
    (
        "docker-windows-config",
        "docker-windows-config",
        ("K-1", "K-2", "K-3", "K-4", "K-5", "K-6"),
        "noncompliant",
        False,
    ),
    (
        "fde-experience-sync",
        "fde-experience-sync",
        ("K-1", "K-3", "K-4", "K-6"),
        "none",
        False,
    ),
    ("gcp-finops", "gcp-finops", ("K-1", "K-2", "K-3", "K-4", "K-6"), "noncompliant", False),
    (
        "gemini-free-router",
        "gemini-free-router",
        ("K-1", "K-3", "K-4", "K-6"),
        "none",
        False,
    ),
    ("mcp-web-stack", "mcp-web-stack", ("K-1", "K-2", "K-3", "K-4", "K-5"), "partial", False),
    ("mcp-web-ui-and-cf-tunnel", "mcp-web-ui-and-cf-tunnel", ("K-3", "K-4"), "none", True),
    (
        "one-gateway-recovery",
        "one-gateway-recovery",
        ("K-1", "K-2", "K-3", "K-4", "K-5"),
        "partial",
        False,
    ),
    (
        "openrouter-reviewer",
        "openrouter-reviewer",
        ("K-1", "K-3", "K-4", "K-5", "K-6"),
        "none",
        False,
    ),
    ("tts-edge-rollout", "tts-edge-rollout", ("K-1", "K-3", "K-4"), "none", False),
    (
        "tts-vc-pipeline",
        "tts-vc-pipeline",
        ("K-1", "K-3", "K-4", "K-6"),
        "none",
        False,
    ),
    (
        "tts-vc-recorder",
        "tts-vc-recorder",
        ("K-1", "K-3", "K-4", "K-6"),
        "none",
        False,
    ),
    (
        "tts-voice-spec",
        "tts-voice-spec",
        ("K-1", "K-2", "K-3", "K-4", "K-5", "K-6"),
        "compliant",
        False,
    ),
    (
        "verifiable-evidence",
        "verifiable-evidence",
        ("K-1", "K-3", "K-4", "K-6"),
        "none",
        False,
    ),
    (
        "web-deploy-convention",
        "web-deploy-convention",
        ("K-1", "K-3", "K-4", "K-6"),
        "none",
        False,
    ),
    (
        "windows-cloud-bootstrap",
        "windows-cloud-bootstrap",
        ("K-1", "K-2", "K-3", "K-4"),
        "noncompliant",
        False,
    ),
)

# 설계 §5 표의 계약 집계(대조용)
EXPECTED_CONTRACT_TOTAL = 75
EXPECTED_PER_CONTRACT = {"K-1": 15, "K-2": 7, "K-3": 18, "K-4": 18, "K-5": 6, "K-6": 11}
EXPECTED_OPTION_B = {"compliant": 1, "partial": 2, "noncompliant": 4, "none": 11}
EXPECTED_OPTION_B_CHECKS = 7 * 4  # 28


def option_b_bundles():
    return [row[0] for row in MATRIX if row[3] in ("compliant", "partial", "noncompliant")]


def contract_instances():
    out = []
    for bundle_id, _label, contracts, _status, _doc in MATRIX:
        for contract in contracts:
            out.append((bundle_id, contract))
    return out
