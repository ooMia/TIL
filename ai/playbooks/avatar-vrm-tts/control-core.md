# 아바타 Control Core — `AvatarControlFrame` 계약과 CPU 스프링-댐퍼

`avatar-vrm-tts` 로드맵(`README.md`, PR #65)의 청사진 중에서 **가장 먼저 집중할 대상**으로 고른 계층이다. 3D 모델·립싱크·감정 모델은 나중에 붙이더라도, **입력 소스가 무엇이든 같은 제어 프레임을 내고, 그 프레임이 결정론적 CPU 물리 계층을 거쳐 VRM 1.0 본에 닿는 경로**가 먼저 고정돼야 나머지가 그 계약 위에 얹힌다. "가장 어려운 부분부터" — 화면·TTS·AI보다 이 코어를 먼저 Mock 신호로 검증한다.

> **상태: 설계 기준(미실측).** 이 문서는 2026-12-29 작성 시점에 코드·테스트·런타임 실행 결과가 아니다. **확인한 것**은 ① Pickle 공개 글 "How we make Critter act in real time"(2026-07-18)의 공개 주장, ② Blender Studio Critter 페이지의 라이선스 표기, ③ Creative Commons의 권장 표기(TASL), ④ VRM 1.0 `VRMC_vrm` humanoid 본 이름·프리셋 표정 목록, ⑤ `@pixiv/three-vrm`의 SpringBone 패키지 구성, ⑥ 회전 규약·표정·라이선스 분기의 근거로 읽은 스펙과 소스([9절](#verification))뿐이다. TypeScript 인터페이스·물리 파라미터·단위 테스트 기준선·라이선스 매니페스트 확장은 모두 **설계 기준**이다.

> **비밀값 0건 규칙**: 토큰·계정 ID·실제 도메인·개인 PC 경로를 적지 않는다. `<WORK_TITLE>`·`<SOURCE_URL>` 같은 플레이스홀더만 쓴다.

## 파이프라인 한 줄

```text
Mock / WebAudio / ONNX / LLM Tag → AvatarControlFrame → CPU Spring-Damper + Joint Clamp → VRM 1.0 Humanoid + SpringBone + Expressions
```

<a id="why-first"></a>
## 1. 왜 Control Core가 첫 번째 수직 절단인가

Pickle의 공개 글은 실시간 아바타를 **학습 모델 2개 + 설계한 합성 계층 1개**로 나눈다. 두 모델(립싱크·6채널 머리 포즈)이 GPU에서 값을 내고, **CPU의 순수 연산(학습 가중치 0)인 합성 계층**이 머리 포즈 6개 숫자를 몸 전체의 움직임으로 파생시킨다. 우리 humanoid VRM에서는 이 합성 계층이 가장 작고(≈100줄 TS), 다른 무엇과도 독립적으로 테스트할 수 있으며, 잘못 잡으면 나중에 TTS·ONNX·LLM을 다 붙인 뒤에 전부 다시 손봐야 하는 부분이다.

| Pickle 공개 글에서 **확인한 주장** (2026-07-18) | 우리 humanoid VRM **적응 설계** (설계 기준, 미실측) |
| --- | --- |
| 얼굴·포즈 학습 모델 2개 + CPU 합성 계층 1개. 프레임당 제어값 257개, 학습 계층은 GPU·합성 계층은 CPU 산술 | **Phase 0은 학습 모델 0개.** Mock 프레임으로 코어를 완성하고, WebAudio 5모음 립싱크와 (선택) 경량 ONNX만 차례로 붙인다. 합성 계층은 순수 TS CPU 연산 |
| 전신 co-speech 제스처 모델은 학습하지 않는다. 머리 포즈의 리듬·감정을 몸이 **지연·관성·무게**로 따라가게 파생시킨다 | `head → neck → upperChest` 사슬만 2차 스프링-댐퍼로 지연 추종한다. 팔·손 제스처를 6채널 머리 포즈에서 억지로 뽑아내지 않는다 |
| 사람 영상으로 학습한 머리 포즈 모델의 최대 회전이 6.5–8°라 정적이다. 회전을 **3.5배 증폭**하고, 가슴이 먼저·꼬리가 마지막으로 관성을 타고 따라온다 | 증폭 `gain = 3.5`, 사슬 가중치 `head 0.70 / neck 0.22 / upperChest 0.08`, 강성 `260 / 90 / 45`. **모두 설계 기준(미실측) 파라미터** |
| 영화 속 머리 동작 약 100개에서 **attack ≈ 0.2초**, 중간 두 프레임이 이동 거리의 절반을 담는다. 자동 검사 + 사람이 눈으로 고르는 루프로 조정 | `attackSec = 0.2` 목표 slew. 자동 타이밍 단언(정착·오버슈트·한계)을 먼저 통과하고, 최종 취향은 사람이 고른다 |
| 대화 응답 예산 **500ms**, 사용자가 말을 계속하면 미리 만든 초안·모션은 버리고 다시 듣는다. 종료→첫 반응: 자체 리그 +400ms vs 디퓨전 +800ms. 비용은 60fps 스트림당 L40S 1/10, AWS 정가 기준 분당 약 $0.003 | **Phase 2 선택 설계.** 500ms 예산·선점 추론은 서버 GPU OpEx가 붙으므로 Phase 0·1에서는 도입하지 않는다(아래 FinOps) |
| 한계로 공개: 몸은 자기 목소리만 듣고, 말의 뜻을 모른다. 다음 단계가 사용자 스트림 입력과 LLM의 도구 호출 지시다 | **처음부터 채널을 분리**한다. 오디오 립싱크 채널과 `emotionTag` 의미 채널을 별도 필드로 두어, "말의 뜻을 모른다"는 한계를 구조로 먼저 막는다 |

**humanoid VRM이라서 유리한 점.** 픽셀을 생성하는 디퓨전·NeRF 계열과 달리 리그는 모양이 에셋에 있고(드리프트 없음), 렌더는 기기에서 고정 규칙으로 한다. 게다가 humanoid VRM에는 이미 ① `.vrma` 아이들 모션(선택), ② hair·clothes용 `@pixiv/three-vrm` **SpringBone**(수동적 2차 물리), ③ `expressionManager` 5모음·프리셋 표정이 있다. 그래서 우리가 직접 만드는 스프링-댐퍼는 **머리·목·상체의 호흡과 지연**에만 쓴다. 머리카락·옷·소품 물리를 새로 구현하지 않는다.

<a id="layers"></a>
## 2. 스켈레톤 · 물리 · 스킨 분리 — VRM 1.0 표준이 인터페이스 계약

| 계층 | 계약(표준) | 구현 | 교체 시 Control Core 변경 |
| --- | --- | --- | --- |
| **스켈레톤** | VRM 1.0 humanoid 본 이름: `hips`·`spine`·`chest`·`upperChest`·`neck`·`head` (`hips`·`spine`·`head`는 필수, `chest`·`neck`은 선택, `upperChest`는 `chest`가 있을 때만) | `@pixiv/three-vrm` `VRMHumanoid`에 이름으로 접근 | `.vrm`을 바꿔도 **0줄**. 축 부호가 다른 리그만 모델별 부호 매핑으로 흡수 |
| **물리** | 수동적 2차 물리 | `@pixiv/three-vrm` SpringBone(별도 패키지 `@pixiv/three-vrm-springbone`의 `VRMSpringBoneManager`·`VRMSpringBoneJoint`·collider) — 머리카락·옷 | 0줄. 베이스 `.vrm`의 SpringBone 설정을 그대로 쓴다 |
| **물리(능동)** | 우리 계약 | 순수 CPU 2차 스프링-댐퍼 + 관절 한계(`head → neck → upperChest`) | 파라미터만 조정 |
| **스킨** | VRM 1.0 `.vrm` 파일 | VRoid Studio 베이스 1회 추출 · Blender headless 가공(PR #65 에셋 파이프라인) | 0줄 |

- **Rapier·Ammo 같은 강체 물리 엔진은 소품 충돌이 실제로 필요해질 때까지 넣지 않는다.** 머리카락·옷은 VRM SpringBone이 이미 담당하고, 우리 능동 계층은 스프링-댐퍼 방정식 2개(k·c)면 충분하다.
- `.vrma` 아이들 모션은 **선택**이다. 재생 중이면 본 로컬 회전에 우리 회전을 쿼터니언으로 합성한다는 전제만 계약에 남기고, Phase 0에서는 정지 자세 + Control Core만으로 시작한다.

<a id="llm-boundary"></a>
## 3. Claude / LLM 3D 모델링 경계 — 어디까지 맡겨도 되는가

| 맡겨도 되는 일 (성공 확률 높음) | 맡기지 않는 일 (품질·시간 위험) |
| --- | --- |
| 절차적 단순 소품(상자·원통·표지판) 생성과 배치 | 얼굴 토폴로지·루프 설계 |
| Blender `bpy.data` 위주 스크립트(색상·머티리얼·텍스처 교체) | 관절 웨이트 페인팅(피부가 관절에서 찢어지는 문제) |
| 스프링-댐퍼 수학·단위 테스트·Mock 신호 생성기 | 52개 ARKit 블렌드쉐입을 코드로 처음부터 생성 |
| `AvatarControlFrame` Mock JSON, 타입 검사, 문서 | 베이스 메쉬·리깅 자체(VRoid/Blender 사람 손 1회) |

- 52개 ARKit 블렌드쉐입이 필요해지면 PR #65의 Phase 2 경로(**Unity + UniVRM + HANA Tool v5**, VRM 1.0 전용)를 따른다. LLM은 매핑표·검증 스크립트를 쓰는 쪽이지, 형태를 만드는 쪽이 아니다.

<a id="frame"></a>
## 4. 표준 제어 프레임 — `AvatarControlFrame`

**모든 입력 소스(Mock·WebAudio·ONNX·LLM Tag)가 정확히 같은 프레임을 내고, 소비자(렌더러·물리)는 `source`를 보지 않는다.** 소스를 바꿔도 하류 코드는 그대로다 — Mock 신호 게이트가 가능한 이유다.

```ts
/** 입력 소스 구분자 — Mock / WebAudio / ONNX / LLM Tag 모두 같은 프레임을 낸다. */
export type ControlSource = 'mock' | 'webaudio' | 'onnx' | 'llm-tag';

/** VRM 1.0 프리셋 표정 중 의미(감정) 채널이 쓰는 값. */
export type EmotionTag = 'neutral' | 'happy' | 'angry' | 'sad' | 'relaxed' | 'surprised';

/** 6채널 머리 포즈: 회전 3축(rad) + 이동 3축(m). 증폭·스프링 전 원시값. 축·부호·순서는 5절 회전 규약. */
export interface HeadPose6 {
  pitch: number; yaw: number; roll: number; // rad
  x: number; y: number; z: number;           // m
}

/** 5모음 립싱크 가중치(0..1) — 오디오 채널이 소유한다. */
export interface VowelWeights {
  aa: number; ih: number; ou: number; ee: number; oh: number;
}

export interface ExpressionWeights {
  vowels: VowelWeights;
  blink: number;                                // 0..1
  emotion: Partial<Record<EmotionTag, number>>; // VRM 1.0 프리셋 표정 가중치 0..1
}

/** 모든 입력 소스가 내는 표준 제어 프레임. */
export interface AvatarControlFrame {
  timestampMs: number;     // 단조 증가(performance.now() 또는 AudioContext 시계)
  headPose: HeadPose6;     // 6채널
  expressions: ExpressionWeights;
  emotionTag?: EmotionTag; // 의미 채널(LLM 태그) — 입 모양을 직접 건드리지 않는다
  source: ControlSource;
}
```

| 필드 | 계약 | 소유 채널 |
| --- | --- | --- |
| `timestampMs` | 단조 증가. 감소하면 그 프레임을 버린다(같은 프레임 재적용 금지) | 공통 |
| `headPose` | 회전 rad·이동 m. 축·부호·회전 순서는 [회전 규약](#rotation-order)을 따른다. 정규화·증폭·클램프는 **하류** Control Core가 한다 | 포즈(6ch) |
| `expressions.vowels` | 5모음 0..1. **오디오에서만** 온다. 입 모양 채널. `1e-4` 이하는 출력 직전에 0으로 스냅 | 오디오 립싱크 |
| `expressions.blink`·`emotion` | 0..1. `emotion` 키는 VRM 1.0 프리셋 표정 이름 | 표정 |
| `emotionTag?` | 의미 채널. 렌더러가 `expressions.emotion` 프리셋 가중치로 옮긴다. `vowels`를 덮어쓰지 않는다 | LLM 태그 |
| `source` | 진단·로깅용. 하류 분기 금지 | 메타 |

- **채널 분리 규칙**: 오디오 립싱크(`vowels`)와 의미 태그(`emotionTag`)는 처음부터 다른 필드다. "말과 어울리는 고개 끄덕임·청취 반응"은 `emotionTag` + Mock 포즈가 만들고, 입 모양은 오디오만 따른다. 두 채널이 같은 필드를 두고 다투지 않는다.
- **무음 0-스냅(설계 기준, 미실측)**: 오디오 평활화 값은 지수적으로 줄어 발화가 끝나도 0에 닿지 않을 수 있다. 프레임과 `expressionManager` 사이의 표정 통과 함수(렌더러가 소유하는 순수 함수, `emotionTag` 매핑도 여기서 한다)가 `vowels`의 각 값이 `1e-4` 이하이면 정확히 `0`으로 내보낸다. 출력값에만 적용하고 소스의 평활화 상태와 `blink`·`emotion`은 건드리지 않는다. 스프링-댐퍼 축에도 쓰지 않는다. `value`만 0으로 만들면 `velocity`가 남아 0을 지날 때마다 움직임이 끊긴다.

<a id="spring-damper"></a>
## 5. CPU 2차 스프링-댐퍼 + 관절 한계 계약

- **적분**: dt 상한을 먼저 자른 **세미-임플리싯 오일러**. `v ← v + a·dt`, `θ ← θ + v·dt`. dt가 크면(탭 전환·프레임 드롭) 발산하므로 `dt`를 `maxDtSec`로 자른 뒤 적분한다.
- **고정 서브스텝(선택, 설계 기준·미실측)**: 강성 `k`를 시작값보다 크게 올릴 때는 `maxDtSec`로 자른 dt를 누적기에 더해 `fixedDt = 1/120`초씩 적분하고, 프레임당 최대 4회(`maxDtSec / fixedDt`)로 묶으며, 남은 시간은 `ControlState`에 담아 다음 프레임으로 넘긴다.
- **파라미터**: `gain`(증폭) · `attackSec`(목표 slew) · `stiffness`(k) · `damping`(c) · 관절 한계(`neck`·`upperChest` rad).
- **순수 함수**: 입력 상태를 변형하지 않고 새 상태를 돌려준다. GPU·외부 의존·난수 0.
- **유한성**: 모든 입력에 `Number.isFinite` 가드를 둔다. `NaN`·`Infinity`는 0으로 접는다.
- **관절 한계**: 적분 **뒤에** `±limitRad`로 자르고 바깥으로 향하는 속도를 0으로 만든다. 어떤 dt에서도 한계를 넘지 않는다.

<a id="rotation-order"></a>
**회전 규약 — `YXZ` 고정, 본에 쓰기 직전에 쿼터니언으로 변환 (설계 기준, 미실측)**

- **축과 부호**: VRM 1.0 T-포즈의 축(오른손 좌표계, +Y 위 · +Z 정면 · +X 모델의 왼쪽)을 쓴다. `pitch`는 X축(+는 고개 숙임), `yaw`는 Y축(+는 모델의 왼쪽으로 돌림), `roll`은 Z축(+는 모델의 오른쪽으로 기울임)이다. 다른 순서나 부호로 값을 내는 소스는 프레임을 만들기 전에 이 규약으로 바꾼다.
- **순서**: 세 각은 항상 `YXZ`(로컬 축 기준 yaw → pitch → roll)로 합성한다. 같은 세 숫자도 순서가 다르면 다른 자세가 되므로 본·소스마다 순서를 바꾸지 않는다.
- **변환**: 스프링과 클램프는 축별 각도로 끝내고, 렌더러가 VRM 1.0 본에 쓰기 직전에 `new THREE.Euler(pitch, yaw, roll, EULER_ORDER)`를 `Quaternion.setFromEuler`로 변환한다. 쿼터니언을 오일러 각으로 되읽어 상태로 쓰지 않는다. `pitch`가 ±π/2에 가까우면 yaw와 roll을 구분할 수 없다(짐벌 락).
- **축별 한계는 총 회전각 한계가 아니다**: 세 축을 따로 자르므로 대각선 자세의 합성 각도는 `limitRad`보다 커진다. `neck`은 pitch·yaw가 모두 `0.26 rad`이면 합성 각도가 약 `0.367 rad`(≈21°)이다. 한계값은 대각선 자세까지 보고 고르고, 총 회전각을 제한해야 하는 리그는 변환한 쿼터니언의 회전각을 한 번 더 자른다.

| 파라미터 | 시작값 | 뜻 | 상태 |
| --- | --- | --- | --- |
| `gain` | `3.5` | 6채널 머리 회전 증폭. Pickle 공개 글 3.5x에서 착안 | 설계 기준(미실측) |
| `attackSec` | `0.2` | 목표값 상승 slew 창(±π 전 구간 기준). Pickle 공개 글 attack ≈0.2초에서 착안 | 설계 기준(미실측) |
| `maxDtSec` | `1/30` (≈0.033s) | dt 상한 — 프레임 드롭·탭 전환 발산 방지 | 설계 기준(미실측) |
| `head` | weight `0.70` · k `260` · c `26` · limit `π` | 주 구동축 | 설계 기준(미실측) |
| `neck` | weight `0.22` · k `90` · c `14` · limit `0.26 rad`(≈15°) | 지연 추종 1 | 설계 기준(미실측) |
| `upperChest` | weight `0.08` · k `45` · c `10` · limit `0.16 rad`(≈9°) | 지연 추종 2(가장 느림) | 설계 기준(미실측) |

- 파생값: 고유진동수 `ωn = √k`, 감쇠비 `ζ = c / (2√k)`. 위 시작값이면 head 16.1 rad/s·0.81, neck 9.5 rad/s·0.74, upperChest 6.7 rad/s·0.75라 **head → neck → upperChest 순서로 지연이 커진다**. 이 수치도 설계 기준이며 Mock 게이트로 확인한다.
- 사슬 가중치 합은 1.0이다(`0.70 + 0.22 + 0.08`). 사슬별로 원시 목표를 나눠 갖고 각자 다른 강성으로 따라가 지연 차이를 만든다. 한 축만 움직이고 어느 본도 한계에 닿지 않았다면, 정착했을 때 세 본의 누적 회전은 `gain × 원시 회전`과 같아진다.
- 아래 스켈레톤은 앞 절의 `AvatarControlFrame` 타입을 같은 모듈에서 쓴다고 가정한다.

```ts
// control-core.ts — 순수 TS CPU 계층. 외부 의존·GPU·학습 가중치 0. 설계 기준(미실측).
export type ChainBone = 'head' | 'neck' | 'upperChest';

export interface ControlCoreParams {
  gain: number;        // 진폭 증폭 (시작값 3.5)
  attackSec: number;   // ±π 전 구간 상승에 쓰는 창 (시작값 0.2s)
  maxDtSec: number;    // dt 상한 (시작값 1/30)
  bones: Record<ChainBone, { weight: number; stiffness: number; damping: number; limitRad: number }>;
}

export const DEFAULT_PARAMS: ControlCoreParams = {
  gain: 3.5, attackSec: 0.2, maxDtSec: 1 / 30,
  bones: {
    head:       { weight: 0.70, stiffness: 260, damping: 26, limitRad: Math.PI },
    neck:       { weight: 0.22, stiffness:  90, damping: 14, limitRad: 0.26 },
    upperChest: { weight: 0.08, stiffness:  45, damping: 10, limitRad: 0.16 },
  },
};

export interface AxisState { target: number; value: number; velocity: number; }
export type Trio = [AxisState, AxisState, AxisState]; // [pitch, yaw, roll]
export interface ControlState { axes: Record<ChainBone, Trio>; lastTimestampMs: number | null; }

/** rotation[bone] = [pitch(X), yaw(Y), roll(Z)] 의 합성 순서. 렌더러는 이 상수로만 쿼터니언을 만든다. */
export const EULER_ORDER = 'YXZ' as const;

const AXIS = () => ({ target: 0, value: 0, velocity: 0 });
const finite = (v: number) => (Number.isFinite(v) ? v : 0);
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const BONES: ChainBone[] = ['head', 'neck', 'upperChest'];

export function createState(): ControlState {
  return { axes: { head: [AXIS(), AXIS(), AXIS()], neck: [AXIS(), AXIS(), AXIS()], upperChest: [AXIS(), AXIS(), AXIS()] }, lastTimestampMs: null };
}

/** 순수 한 스텝: 이전 상태를 바꾸지 않고 새 상태와 본 회전(rad)·이동(m)을 돌려준다. */
export function stepControlCore(
  prev: ControlState, frame: AvatarControlFrame, dtRawSec: number, p: ControlCoreParams = DEFAULT_PARAMS,
): { state: ControlState; rotation: Record<ChainBone, [number, number, number]>; translation: [number, number, number] } {
  const dt = clamp(finite(dtRawSec), 0, p.maxDtSec);                    // 프레임 드롭 가드
  const raw = [frame.headPose.pitch, frame.headPose.yaw, frame.headPose.roll].map(finite);
  const state: ControlState = structuredClone(prev);                    // 입력 불변
  const rotation: Record<ChainBone, [number, number, number]> = { head: [0, 0, 0], neck: [0, 0, 0], upperChest: [0, 0, 0] };

  for (let i = 0; i < 3; i++) {
    for (const bone of BONES) {
      const cfg = p.bones[bone], s = state.axes[bone][i];
      const goal = clamp(raw[i] * p.gain * cfg.weight, -cfg.limitRad, cfg.limitRad);
      const slew = ((2 * Math.PI) / Math.max(p.attackSec, 1e-3)) * dt;  // attack: 목표 이동 속도 상한
      s.target += clamp(goal - s.target, -slew, slew);
      const accel = cfg.stiffness * (s.target - s.value) - cfg.damping * s.velocity; // 2차 스프링-댐퍼
      s.velocity += accel * dt;                                         // 세미-임플리싯 오일러
      s.value = clamp(s.value + s.velocity * dt, -cfg.limitRad, cfg.limitRad);
      if (Math.abs(s.value) >= cfg.limitRad) s.velocity = 0;            // 한계에서 바깥 속도 흡수
      rotation[bone][i] = s.value;
    }
  }
  state.lastTimestampMs = frame.timestampMs;
  const t = [frame.headPose.x, frame.headPose.y, frame.headPose.z].map((v) => clamp(finite(v), -0.10, 0.10));
  return { state, rotation, translation: [t[0], t[1], t[2]] };
}
```

- 렌더 루프에서는 `rotation.head`를 `head` 노드, `rotation.neck`을 `neck` 노드, `rotation.upperChest`를 `upperChest` 노드의 **로컬 회전에 쿼터니언으로 합성한다**(기존 `.vrma` 회전·`hips` 이동은 유지). 노드는 `getNormalizedBoneNode`로 얻는 정규화 본이며, 매 프레임 `q = q_vrma · q_control`로 새로 계산한다(`.vrma`가 없으면 `q_vrma`는 단위 쿼터니언, 이전 프레임 결과에 누적하지 않는다). `translation`은 `head` 노드 이동(±0.10m 클램프)에 쓴다. 다만 `@pixiv/three-vrm`의 정규화 본은 `hips`의 이동만 원본 본에 전달하므로 `head` 이동은 원본 본에 따로 결선한다. 이 결선 코드는 렌더러가 소유하며 Control Core는 VRM 객체를 모른다.

<a id="mock-gate"></a>
## 6. Headless Unit Test Plan — Mock 신호 게이트 (TTS·AI 연결 전)

**원칙: TTS·WebAudio·ONNX·LLM을 붙이기 전에, Mock 프레임만 넣는 headless 테스트(Node, DOM·WebGL·GPU 불필요)로 Control Core의 신호 계약을 먼저 통과시킨다.** 테스트 파일·러너는 아직 작성 전이며(설계 기준, 미실측) 아래는 통과시켜야 할 단언의 기준선이다.

| # | 사례 | 입력 | 단언 (설계 기준 수치, 미실측) | 막는 문제 |
| --- | --- | --- | --- | --- |
| T1 | **스텝 — 끄덕임** | `pitch 0 → +0.10 rad` 계단, dt=1/60로 2초 | 오버슈트 ≤ 10%, 정착(오차 < 2%) head ≤ 0.3s · neck ≤ 0.6s · upperChest ≤ 1.0s, 모든 표본에서 `Math.abs(neck) ≤ 0.26`, `Math.abs(upperChest) ≤ 0.16` | 발산·한계 초과·과도한 튐 |
| T2 | **스텝 — 급회전** | `yaw 0 → +0.35 rad` 계단(neck이 한계 0.26 rad에 닿는 입력), dt를 1/120·1/60·1/30로 각각 | T1과 같은 오버슈트, 한계는 절대 초과하지 않음, t=1.0s 결과가 세 dt에서 서로 0.001 rad 이내 | dt 의존성·한계 초과 |
| T3 | **입 벌림·닫힘 + 감정 태그 비간섭** | ① `vowels.aa 0→1→0` 프레임 통과 ② `emotionTag='happy'`를 켠 채 `vowels` 전체를 `1→0` ③ `vowels = 1e-4`와 `2e-4` | ① `expressions`는 스프링 없이 **원값 그대로** 전달(프레임 지연 0, `1e-4` 이하만 0-스냅) ② 5모음 출력이 모두 정확히 `0`이고 `emotion.happy`는 `vowels`가 1일 때와 같은 값 ③ `1e-4`는 `0`, `2e-4`는 원값 | 립싱크 채널 지연·감정 태그가 입을 벌려 둠·무음 잔류값 |
| T4 | **사인파** | `yaw = 0.08·sin(2π·0.5·t)`, 10초 | head→neck→upperChest 순서로 위상 지연 존재(상호상관 피크 이동 > 0), 진폭은 한계 이내·증폭 목표 이하 | 지연 없음·진폭 폭주 |
| T5 | **프레임 드롭** | `dt = 0.5s`(그리고 `1e9`, 음수, `NaN`) 한 스텝 | dt가 `maxDtSec`로 잘림, 모든 출력 `Number.isFinite`, 한계 이내, 고착 없음 | 탭 전환 후 발산·`NaN` 폭발 |
| T6 | **순수성·결정론** | 같은 `(state, frame, dt)` 두 번 | 결과 deep-equal, 입력 `state` 불변 | 숨은 변이·비결정성 |

- **Mock 신호 게이트 통과 조건**: T1–T6 전부 green. 그 뒤에야 Phase 0 관통(WebAudio 5모음 → `expressions.vowels`)과 (선택) ONNX·LLM 태그를 차례로 연결한다. 이 게이트가 적색인 상태에서 TTS를 붙이면 발산 원인이 물리인지 오디오 매핑인지 구분할 수 없다.
- **T3이 보장하는 범위**: headless T3은 립싱크 채널이 완전히 닫히는지(5모음 `0`)까지 확인한다. 화면에서 입이 닫히는지는 모델에도 달려 있다. `happy` 표정 자체에 입을 벌리는 모프가 있으면 5모음이 0이어도 입이 벌어져 있고, `happy`의 `overrideMouth`가 `block`·`blend`면 말하는 동안 립싱크가 막히거나 약해진다. Phase 0에서 `.vrm`을 붙일 때 `happy = 1`·5모음 `0`인 화면으로 입 닫힘을 확인하고, 말하면서 쓰는 감정 표정은 입 모프 없이 `overrideMouth: none`으로 둔다.
- 타이밍 수치(오버슈트 10%, 정착 0.3/0.6/1.0s, 위상 순서)는 Pickle 공개 글의 "자동 검사 후 사람이 눈으로 고른다"는 조정 루프를 우리 쪽에서 최소 형태로 옮긴 것이다. 자동 단언을 통과한 뒤 사람이 미적 선호로 파라미터를 고른다.

<a id="cc-by"></a>
## 7. CC BY 4.0 상업 표기 템플릿 확장 — `assets/licenses.manifest.json`

매니페스트 전체 예시는 로드맵의 [에셋 라이선스 SBOM 절](README.md#license-sbom)에 있다. 이 절은 `assets/licenses.manifest.json`의 `credit_required` 값에 따른 필수 필드, 빌드 게이트, 앱에 싣는 크레딧 산출물을 정한다. 실제 판정은 아바타 저장소의 [검사기](https://github.com/ooMia/avatar-kit/blob/3a1b54b4dfed4e46ab5cc53e4108adcb5f24fdcc/src/licenses/manifest.ts)가 하고, 아래 두 예시는 그 검사기로 확인했다(2026-12-30).

| `credit_required` | 해당하는 에셋 | 필수 필드 | 공개 크레딧 산출물 |
| --- | --- | --- | --- |
| `true` | CC BY 4.0처럼 공개 크레딧을 요구하는 에셋 | `credit` 객체 | 넣는다 |
| `false` | 약관에서 크레딧 표기가 필요 없다고 확인한 에셋(BOOTH 유료 파츠 등) | 내부 증빙 참조 `license_evidence_ref`(`credit`은 없어도 된다) | 넣지 않는다 |
| 누락·`null`·불리언이 아닌 값 | 약관을 확인하지 않은 에셋 | 해당 없음 | **빌드 실패.** `false`로 간주하지 않는다 |

- **판정 단위**: 에셋 본체와 `third_party_parts[]`의 항목마다 따로 적는다. 본체 값을 파츠가 물려받지 않는다.
- **`false`의 뜻**: 크레딧 표기 의무만 없다는 뜻이다. 상업 이용·개변·재배포 같은 나머지 조건은 그대로 지키고 PR #65의 `commercial_use` 게이트도 똑같이 받는다. 유료로 샀다는 사실은 `false`의 근거가 아니다. 파츠별 약관을 확인한 기록을 `license_evidence_ref`로 가리킨다.

```json
{
  "name": "<PART_NAME>",
  "source_url": "<STORE_URL>",
  "commercial_use": "allow",
  "modification": "allow",
  "redistribution": "disallow",
  "modifications": [],
  "credit_required": false,
  "license_evidence_ref": "<PRIVATE_RECEIPT_ID>"
}
```

아래는 `credit_required: true`일 때 쓰는 `credit` 객체의 근거와 서식이다.

**실제 선례 — Pickle 공개 글 각주 (2026-12-29 원문 확인).** Pickle은 Blender Studio의 Critter(CC BY 4.0)를 실시간 아바타로 쓸 때 본문 끝에 이렇게 적는다:

> Critter character and rig © Blender Studio / Blender Foundation, from the open movie Singularity (studio.blender.org/characters/critter), licensed under CC BY 4.0 (creativecommons.org/licenses/by/4.0). Changes were made. This project is not affiliated with or endorsed by Blender Studio.

- **TASL 대응**: Title(작품명·영화명) · Author(© Blender Studio / Blender Foundation) · Source(원본 URL) · License(CC BY 4.0 + 라이선스 링크). Creative Commons 권장 표기(TASL)와 일치한다. Critter 캐릭터 페이지도 `License: CC-BY`로 CC BY 4.0 딜을 가리킨다.
- **변경 표시**: CC BY 4.0은 변경 여부·내용을 밝히도록 요구하므로 "Changes were made."와 `modifications` 목록을 함께 남긴다. `modifications`는 `credit` 밖에 두고 저작자 표시가 필요 없는 에셋에도 적는다. 수정이나 수정본 재배포가 금지된 에셋을 바꿨는지 확인하는 데도 쓰기 때문이다.
- **원저작자의 고지**: 원저작자가 준 저작권 고지와 면책 고지를 `copyright_notice`·`disclaimer_notice`에 옮긴다. 주지 않았으면 칸을 빼지 말고 `null`로 적어 "없음"과 "빠뜨림"을 구분한다.
- **비제휴 문구**: "not affiliated with or endorsed by …"는 CC BY 4.0의 법적 조항이 아니라 상표·보증 오인을 막는 관행이다. 선례를 따라 `non_affiliation: true`로 명시한다.

```json
{
  "name": "<PART_NAME>",
  "source_url": "<SOURCE_URL>",
  "commercial_use": "allow",
  "modification": "allow",
  "redistribution": "allow",
  "modifications": ["<WHAT_CHANGED>"],
  "credit_required": true,
  "credit": {
    "title": "<WORK_TITLE>",
    "author": "<COPYRIGHT_HOLDER>",
    "source_url": "<SOURCE_URL>",
    "license": "CC-BY-4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution_text": "<WORK_TITLE> © <COPYRIGHT_HOLDER>, from <SOURCE_URL>, licensed under CC BY 4.0 (<LICENSE_URL>). Changes were made. Not affiliated with or endorsed by <COPYRIGHT_HOLDER>.",
    "copyright_notice": "<COPYRIGHT_NOTICE>",
    "disclaimer_notice": null,
    "non_affiliation": true
  }
}
```

- **채움 예 (Critter 선례)**: `title` `Critter` · `author` `Blender Studio / Blender Foundation` · `source_url` `https://studio.blender.org/characters/critter/` · `license` `CC-BY-4.0` · `license_url` `https://creativecommons.org/licenses/by/4.0/` · `modifications`(우리 리깅 변형을 사실대로) · `non_affiliation` `true`. Critter 모델 자체를 재배포하는 것이 아니라 표기 서식만 선례로 쓴다.
- **빌드 게이트**: 다음 중 하나라도 해당하면 빌드를 실패시킨다. ① `credit_required`가 불리언이 아니거나 없다. ② `true`인데 `credit.title`·`author`·`source_url`·`license`·`license_url`·`attribution_text` 중 하나라도 비었거나, `copyright_notice`·`disclaimer_notice`·`non_affiliation`을 적지 않았다. ③ `false`인데 `license_evidence_ref`가 비었다. ④ `modification`·`redistribution`이 `allow`나 `disallow`가 아니거나, `modifications`가 목록이 아니다.
- **출력 산출물 경로**: 게이트를 통과하면 같은 빌드가 `credit_required === true`인 항목만 추려 아바타 저장소에 두 파일을 자동 생성한다. 앱은 이 파일을 함께 배포하고, 크레딧 화면은 `credits.json`만 읽는다. README에도 같은 `attribution_text`를 그대로 싣는다.

| 산출물 | 내용 |
| --- | --- |
| `public/licenses/NOTICE.txt` | 항목별 `attribution_text`와 저작자·원본·라이선스·변경 내역을 매니페스트 순서대로 이어 붙인 배포용 고지문 |
| `public/licenses/credits.json` | 항목별 `credit`의 칸에 `modifications`를 합친 객체의 배열(매니페스트 순서). 앱 크레딧 화면의 입력 |

- **산출물 규칙**: 두 파일은 손으로 고치지 않고 매니페스트에서 다시 만든다. `true` 항목이 0개여도 빈 `NOTICE.txt`와 `[]`를 만들어 "표기할 것 없음"과 "생성 누락"을 구분한다. `false` 항목과 `license_evidence_ref`는 두 파일에 넣지 않는다.
- 이 확장은 PR #65의 기존 필드 뜻을 바꾸지 않는다. `credit` 객체를 더하고, `credit_required`를 `third_party_parts[]` 항목에도, `license_evidence_ref`를 에셋 본체에도 두게 한다. 로드맵의 [예시 매니페스트](README.md#license-sbom)는 이 계약에 맞춰져 있다.

<a id="finops"></a>
## 8. FinOps — Control Core 상시 $0

| 항목 | 도구·플랜 | 비용 | 비고 |
| --- | --- | --- | --- |
| Control Core | 순수 TypeScript CPU, 외부 의존 0 | **$0** | GPU·학습 가중치 없음 |
| Mock 신호 게이트 | headless Node 테스트 | **$0** | 브라우저·WebGL 불필요 |
| Phase 0 립싱크·렌더 | 로컬 브라우저(로컬 노트북 GPU) | **$0** (기존) | TTS는 기존 `korean-tts-kit` 로컬 추론 |
| Phase 2 선택 ONNX | 로컬 추론 | **$0** | 파인튜닝 때만 클라우드 GPU 단기 대여 |
| Phase 2 선택 선점 추론(500ms) | 서버 GPU 상시 구동 | **상시 OpEx** | Phase 0·1에서는 도입하지 않음(설계만 보류) |
| **합계 (Phase 0·1)** | | **상시 $0** | 유료 구독·상시 GPU 없음 |

<a id="verification"></a>
## 9. 확인한 것 / 설계 기준(미실측)

**확인한 것 (2026-12-29)**
- Pickle 공개 글 "How we make Critter act in real time"(2026-07-18): 학습 모델 2개 + CPU 합성 계층 1개, Audio2Face-3D 68 블렌드쉐입@60fps, 6채널 머리 포즈, 프레임당 제어값 257개, 머리 회전 최대 6.5–8°→3.5x 증폭, attack ≈0.2초(영화 머리 동작 약 100개), 500ms 예산·선점 추론, +400ms vs +800ms, 60fps 스트림당 L40S 1/10·분당 약 $0.003, "몸은 자기 목소리만 듣고 말의 뜻을 모른다"는 한계, 각주 CC BY 4.0 표기 문구.
- Blender Studio Critter 캐릭터 페이지: `License: CC-BY`(CC BY 4.0 딜 링크).
- Creative Commons "Recommended practices for attribution": TASL(Title·Author·Source·License) 권장.
- VRM 1.0 `VRMC_vrm.humanoid` 스펙: `hips`·`spine`·`chest`·`upperChest`·`neck`·`head` 이름과 부모 관계, 필수/선택 조건.
- VRM 1.0 `VRMC_vrm.expressions` 스펙: 프리셋 표정 `aa`·`ih`·`ou`·`ee`·`oh`·`blink`·`blinkLeft`·`blinkRight`·`happy`·`angry`·`sad`·`relaxed`·`surprised`·`neutral`·`lookUp/Down/Left/Right`.
- VRM 1.0 `VRMC_vrm.expressions` 스펙의 `overrideMouth`: `none`·`block`·`blend`로 `aa`·`ih`·`ou`·`ee`·`oh` 가중치만 조절한다. 감정 표정 자체의 모프는 막지 않는다.
- VRM 1.0 T-포즈 스펙: 모델은 +Z를 향하고 왼손은 +X 쪽이다.
- `@pixiv/three-vrm` 소스: 정규화 본의 회전은 모든 본에, 이동은 `hips`에만 원본 본으로 전달된다. three.js `Euler`·`Quaternion` 소스: `YXZ` 순서와 `setFromEuler` 변환을 지원한다.
- CC BY 4.0 3(a)(1)항: 공유할 때 저작자·고지·원본 링크 유지, 변경 여부 표시, 라이선스 표시와 링크를 요구한다(SPDX 라이선스 목록의 전문 사본으로 확인).
- `@pixiv/three-vrm` 3.7.0 MIT(PR #65 확인) 및 `@pixiv/three-vrm-springbone` 3.7.0 MIT(dev branch `package.json`)의 소스 구성(`VRMSpringBoneManager`·`VRMSpringBoneJoint`·collider).

**설계 기준(미실측)**
- `AvatarControlFrame` TS 인터페이스와 `control-core.ts` 스켈레톤, 파라미터 시작값(gain 3.5·attackSec 0.2·maxDtSec 1/30·weight/k/c/limit), 파생 ωn·ζ 수치. 같은 방정식을 오프라인 Python으로 대조했을 때 스텝 오버슈트 <3%, t=1.0s 정착(세 dt 결과 차 <0.001 rad), dt 0.5s와 1/30s의 동일 결과, 사인 위상 지연 head<neck<upperChest 순서는 확인했지만 **TS 구현·실제 테스트 러너는 미작성**이다.
- Mock 신호 게이트 T1–T6와 수치 임계(오버슈트 10%·정착 0.3/0.6/1.0s·위상 순서). 테스트 파일·러너는 아직 없음.
- 6채널 머리 포즈를 humanoid `head → neck → upperChest`에 분배하는 방식과 `.vrma` 아이들 모션과의 합성.
- `emotionTag` → `expressions.emotion` 매핑과 렌더러의 `expressionManager` 결선.
- `YXZ` 회전 규약과 쿼터니언 합성의 실제 `.vrm` 결선, 선택 옵션인 `fixedDt = 1/120` 서브스텝, `vowels`의 `1e-4` 0-스냅 임계값.
- `credit_required` 분기, `credit` 객체 스키마, `public/licenses/` 산출물 생성은 [`avatar-kit` PR](https://github.com/ooMia/avatar-kit/pull/12)에서 구현하고 시험했다(2026-12-30). Blender 빌드에서 VRM 메타를 주입하는 단계는 아직 없다.
- Phase 2 선택 설계인 500ms 선점 추론·취소/확정 상태 기계.

**다음 검증 순서**: ① `control-core.ts`와 Mock 신호 게이트 T1–T6 작성 → green ② Phase 0 `.vrm` 1장 + WebAudio 5모음 관통(PR #65 Phase 0) ③ 실측값으로 이 문서의 "설계 기준"을 "확인"으로 갱신.

## 공식 링크·참고

- Pickle — How we make Critter act in real time: <https://pickle.com/how-we-make-critter-act-in-real-time>
- Blender Studio — Critter character rig: <https://studio.blender.org/characters/critter/>
- CC BY 4.0 라이선스 딜: <https://creativecommons.org/licenses/by/4.0/>
- Creative Commons — Recommended practices for attribution (TASL): <https://wiki.creativecommons.org/wiki/Recommended_practices_for_attribution>
- VRM 1.0 humanoid 스펙: <https://github.com/vrm-c/vrm-specification/blob/master/specification/VRMC_vrm-1.0/humanoid.md>
- VRM 1.0 expressions 스펙: <https://github.com/vrm-c/vrm-specification/blob/master/specification/VRMC_vrm-1.0/expressions.md>
- VRM 1.0 T-포즈 스펙(축 방향): <https://github.com/vrm-c/vrm-specification/blob/94e82dd346fa6cf0337c4421728640e5252dd38e/specification/VRMC_vrm-1.0/tpose.md>
- VRM 1.0 `overrideMouth` 규칙: <https://github.com/vrm-c/vrm-specification/blob/94e82dd346fa6cf0337c4421728640e5252dd38e/specification/VRMC_vrm-1.0/expressions.md#procedural-override>
- `@pixiv/three-vrm` 저장소: <https://github.com/pixiv/three-vrm>
- `@pixiv/three-vrm` 정규화 리그 소스: <https://github.com/pixiv/three-vrm/blob/d381848d37a6342b9e4b0c1dc94a91e0d0b95648/packages/three-vrm-core/src/humanoid/VRMHumanoidRig.ts>
- three.js `Quaternion.setFromEuler` 소스: <https://github.com/mrdoob/three.js/blob/3f969f49cfb83811f7530f49bc1f72510d34b616/src/math/Quaternion.js>
- CC BY 4.0 전문(SPDX 사본): <https://github.com/spdx/license-list-data/blob/67703f3a37fea2bb626dd88c4ac8adb7f8113209/text/CC-BY-4.0.txt>
- 같은 플레이북 로드맵: [`README.md`](README.md) · 작업 항목: GitHub Projects #15 `AVT-01`(비공개)
