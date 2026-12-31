# 가상 아바타(VRM) 코드 중심 파이프라인과 TTS 립싱크 — `avatar-vrm-tts`

`korean-tts-kit`(로컬 TTS, `127.0.0.1:9880`)의 오디오와 연동하는 가상 아바타를 **웹 개발처럼 선언적 코드·패키지·빌드 파이프라인**으로 다루는 로드맵 플레이북이다. 3D 모델을 새로 학습시키지 않고, 베이스 메쉬는 VRoid Studio로 한 번 뽑고 에셋 가공은 Blender 헤드리스 Python으로 자동화한 뒤, 런타임은 Three.js + `@pixiv/three-vrm`의 수치 API로 제어한다.

> **상태: 설계 기준(미실측).** 2026-12-29 로드맵 등록 시점이며 아바타 코드·`.vrm`·스타터는 아직 작성 전이다. 이 문서에서 **확인한 것**은 ① `korean-tts-kit` 소스·README의 기존 HTTP 계약, ② npm registry의 `@pixiv/three-vrm`·`@pixiv/three-vrm-animation` 최신 버전(`3.7.0`), ③ VRM 1.0 `VRMC_vrm.meta` 스펙의 라이선스 필드·허용값, ④ Blender Foundation FAQ의 GPL·산출물 해석뿐이다. VRoid 내보내기, Blender 헤드리스 빌드, VRM 메타데이터 자동 주입·빌드 게이트, Three.js 립싱크, ARKit 52 주입, WebGPU 렌더링, 상업 배포 토폴로지는 모두 **설계 기준**이며 실행 결과가 아니다.

> **비밀값 0건 규칙**: 이 문서에는 토큰·계정 ID·실제 도메인·개인 PC 경로를 적지 않는다. 주소는 `127.0.0.1:9880`, `<TTS_CONTROLLER_TOKEN>`, `<TTS_GATEWAY_TOKEN>` 같은 루프백·변수명만 쓴다.

## 한눈에 보기

```mermaid
flowchart LR
    subgraph ASSET["① 에셋 파이프라인 (오프라인, $0)"]
        V["VRoid Studio<br/>.vrm 베이스 1회 추출<br/>delete transparent meshes 해제"] --> B["Blender headless<br/>blender -b input.blend -P tools/blender/build.py<br/>bpy.data 위주"]
        B --> OUT["output.vrm · .vrma<br/>· 텍스처 PNG"]
    end
    subgraph RUNTIME["② 런타임 (브라우저, $0)"]
        T["Three.js + @pixiv/three-vrm 3.7.0<br/>VRMLoaderPlugin · expressionManager"]
        A["WebAudio AnalyserNode<br/>5모음 (aa/ih/ou/ee/oh)"]
        T <--> A
    end
    subgraph TTS["③ korean-tts-kit (별도 레포, 127.0.0.1:9880)"]
        API["GET /healthz · GET /api/engines<br/>POST /v1/synthesize → audio/wav"]
    end
    OUT --> T
    API -->|"HTTP 계약만 (import 금지)"| A
```

```text
Phase 0  베이스 .vrm 1장 + 기본 5모음 립싱크 관통        ← 먼저 끝낸다
   │
   ▼  (색상·의상·텍스처를 사람 손 대신 스크립트로 바꿀 때)
Phase 1  Blender headless(bpy.data) 에셋 빌드 파이프라인
   │
   ▼  (5모음·기본 감정으로 부족할 때만)
Phase 2  Unity + UniVRM + HANA Tool v5 ARKit 52 + 감정/Audio-to-Blendshape 연결
```

<a id="stack"></a>
## 선언적 코드 중심 스택

| 계층 | 웹 개발 비유 | 추천 도구 | 버전·라이선스 | 역할 | 확인 상태 |
| --- | --- | --- | --- | --- | --- |
| 베이스 스캐폴딩 | 프로젝트 템플릿 생성기 | VRoid Studio | 무료 (약관 확인 필요) | 인체 토폴로지·본·물리(SpringBone)가 잡힌 `.vrm` 생성 | 설계 기준(미실측) |
| 에셋 빌드 파이프라인 | Vite / Webpack 번들러 | Blender Python (`bpy`) CLI | 무료 (GPLv3+ 앱 · 산출물 비전염) | GUI 없이 쉐이프 키·머티리얼·텍스처를 스크립트로 일괄 가공 | 설계 기준(미실측) |
| 런타임 프레임워크 | React + 상태 관리 | Three.js + `@pixiv/three-vrm` | `3.7.0` · MIT (`peer three >=0.137`) | 타입스크립트에서 표정·본·물리를 수치 API로 제어 | npm registry에서 `3.7.0` 확인(2026-12-29) |
| 모션 에셋 로더 | 아이콘·애니메이션 패키지 | `@pixiv/three-vrm-animation` | `3.7.0` · MIT | `.vrma` 모션 파일 로드·본 애니메이션 재생 | npm registry에서 `3.7.0` 확인(2026-12-29) |

- 베이스는 **VRoid Studio에서 한 번만** 뽑는다. 런타임은 그 `.vrm`을 읽고, 가공은 Blender 스크립트가 맡는다. 3D 모델을 학습하지 않으므로 노트북급 GPU(RTX 40 시리즈 8GB)에서도 로컬 렌더링·립싱크가 돈다(설계 기준).
- 별도 경량 저장소(예: `ooMia/avatar-kit`)를 권장한다. `korean-tts-kit` 안에 넣지 않고 **HTTP 계약으로만** 연결한다([경계](#tts-boundary)).

**라이선스 경계 — Blender `bpy` GPL과 산출물**

- Blender 본체는 GPLv3+지만, Blender로 만든 산출물(`.vrm`·`.glb`·텍스처 `.png`·`.blend`)은 Blender Foundation FAQ 기준 **program output**이라 사용자 소유이며 GPL이 전염되지 않는다. 내보낸 모델·이미지를 상업 서비스에 써도 된다.
- 보수적 상업 기준: `bpy`를 import해 Blender 프로세스 안에서 실행되는 빌드 스크립트(`build.py`)는 **GPL 계열 스크립트로 취급**한다. FAQ는 Blender Python API만 호출하는 스크립트를 데이터로 보지만, 외부 라이브러리·바인딩을 부르면 GPL이 적용된다고 적는다.
- 그래서 아바타 저장소(예: `ooMia/avatar-kit`)는 런타임(`src/`)과 빌드 스크립트(`tools/blender/`)를 디렉터리로 분리하고, `tools/blender/build.py`는 `blender -b … -P tools/blender/build.py`로만 실행한다. **프런트엔드 번들·npm 패키지에 Blender 관련 코드·의존성을 넣지 않는다**(import 금지, CI 검사 후보 — 설계 기준, 미실측).
- 확인 상태: FAQ 해석 확인(2026-12-29) · 디렉터리 분리·CI 검사는 설계 기준(미실측).

<a id="roadmap"></a>
## MVP 로드맵 — Phase 0 → 1 → 2

<a id="phase0"></a>
### Phase 0 · 베이스 1장 + 최소 립싱크 관통 (먼저 끝내기)

목표는 **문장 하나를 합성해 입모양이 따라 움직이는 화면**을 가장 짧은 경로로 보는 것이다. ARKit 52개·감정·고급 모션은 여기서 하지 않는다.

1. **VRoid Studio에서 `.vrm` 내보내기** — 내보내기 옵션의 `delete transparent meshes`(투명 메쉬 삭제)를 **해제**한다. 투명 메쉬를 지우지 않아야 원본과 버텍스 수가 일치해 이후 블렌드쉐입 복사·자동화가 깨지지 않는다([함정 1](#traps)).
2. **런타임 껍데기** — 별도 레포에 Three.js + TypeScript(Vite). `GLTFLoader`에 `VRMLoaderPlugin`을 등록해 `.vrm`을 불러온다. 모델이 아직 없으면 샘플 `.vrm`으로 관통 테스트부터 한다.
3. **표정 바인딩** — 렌더 루프에서 `expressionManager.setValue('aa', v)` 형태로 값을 넣고 `expressionManager.update()`를 호출한다. 기본으로 `aa`/`ih`/`ou`/`ee`/`oh` 5모음 + `blink`/`happy`만 쓴다.
4. **TTS 오디오 실시간 립싱크** — `POST /v1/synthesize`가 돌려준 `audio/wav` 바이트를 WebAudio `decodeAudioData`로 디코드하고 `AnalyserNode`로 주파수·진폭을 읽어 5모음 가중치로 매핑한다. **추가 모델 0개, 추가 GPU 학습 0.** (`korean-tts-kit`의 응답은 WAV 오디오와 `X-TTS-Engine` 헤더뿐이므로 립싱크 신호는 아바타 쪽에서 만든다.)
5. **관통 완료 정의(제안)** — 로컬에서 `curl` 또는 앱 버튼으로 짧은 문장을 합성했을 때, 오디오가 재생되는 동안 입이 벌어지고 문장이 끝나면 `aa/ih/ou/ee/oh` 값이 0으로 돌아온다. 이 확인 전에는 Phase 1·2로 넘어가지 않는다.

<a id="phase1"></a>
### Phase 1 · 코드 기반 에셋 빌드 파이프라인 (Blender headless)

목표는 의상 색상 교체·텍스처 합성·메쉬 정리를 **GUI 없이 Git PR로** 관리하는 것이다.

```bash
# 실행 형태 (설계 기준, 미실측) — 경로는 저장소 상대경로 플레이스홀더
blender -b input.blend -P tools/blender/build.py -- output.vrm
```

- 스크립트는 **`bpy.data` 직접 조작 위주**로 쓴다. `bpy.ops.*`는 헤드리스에서 활성 오브젝트·뷰포트 컨텍스트 오류를 자주 일으킨다([함정 2](#traps)).
- 빌드 스크립트는 `tools/blender/`에 격리하고 런타임(`src/`)·프런트엔드 번들에서 import하지 않는다([라이선스 경계](#stack)).
- **에셋 SBOM 빌드 게이트(설계 기준, 미실측)**: `tools/blender/build.py`가 `output.vrm`을 내보낼 때 `assets/licenses.manifest.json`의 `commercial_use != "allow"` 파츠가 하나라도 있거나 크레딧 필드가 [크레딧 분기](control-core.md#cc-by)를 어기면 빌드를 실패시키고, `vrm_meta_fields`를 VRM 1.0 `VRMC_vrm.meta`에 주입한다([에셋 SBOM](#license-sbom)).
- 색상·의상·텍스처 파라미터는 코드(JSON/TS 상수)로 두고, 결과 `.vrm`·텍스처 PNG를 빌드 산출물로 커밋한다.
- 사람이 손으로 하는 일은 VRoid 베이스 1회 추출과 최초 리깅뿐이다.

<a id="phase2"></a>
### Phase 2 · ARKit 52 + 감정 연동 (선택 확장)

**Phase 0의 5모음·기본 표정으로 부족할 때만** 연다.

- **ARKit 52개 블렌드쉐입(Perfect Sync)**: VRoid 기본 표정 외의 규격은 **Unity + UniVRM + HANA Tool v5**로 한 번 거쳐 커스텀 익스프레션으로 심는다. **HANA Tool v5는 VRM 1.0을 지원하고 v4는 지원하지 않는다**([함정 3](#traps)). 키 이름(`JawOpen`, `MouthSmileLeft` 등)이 표준화돼 매핑 디버깅이 단순해진다.
- **감정 연동**: 텍스트 감정 태그 → 표정 프리셋 매핑, 이어서 경량 Audio-to-Blendshape ONNX(음성 → 52개 가중치)를 붙인다. 이 모델의 파인튜닝이 필요할 때만 클라우드 GPU를 단기 대여한다([함정 5](#traps)).

<a id="tts-boundary"></a>
## `korean-tts-kit` 경계 — HTTP/WS 계약만

아바타는 **별도 저장소**(예: `ooMia/avatar-kit`)에 두고, `korean-tts-kit` 내부 모듈·폴더를 import하거나 파일을 직접 읽지 않는다. 두 저장소 사이에는 아래 HTTP 계약만 둔다. (WS는 현재 `korean-tts-kit`에 없으므로 필요하면 아바타 레포 내부나 얇은 브리지에서 만든다.)

| 항목 | 계약 | 인증 | 확인 상태 |
| --- | --- | --- | --- |
| `GET /healthz` | 서비스·엔진 상태 JSON. 토큰 없이 본다 | 없음 | 소스(`controller/app.py`) 확인 |
| `GET /api/engines` | 등록 엔진의 capabilities + `options_schema` | `Authorization: Bearer <TTS_CONTROLLER_TOKEN>`(설정 시) | 소스 확인 |
| `GET /api/engines/health` | 엔진별 헬스 + 게이트웨이 상태 | 위와 같음 | 소스 확인 |
| `POST /v1/synthesize` | 본문 `{"text","style","engine","options"}` → `audio/wav` 바이트, 응답 헤더 `X-TTS-Engine` | 위와 같음 | 소스 확인 |
| `POST /tts` · `POST /v1/audio/speech` · `POST /jobs` | `9880` 게이트웨이의 기존 합성 경로(OpenAI 형식은 `input`, `response_format`, `speed`만 사용) | `TTS_GATEWAY_TOKEN`(게이트웨이) | `scripts/tts_gateway.py` 문서 확인 |

- **경계 규칙 1 — 소유권**: 아바타는 "오디오 바이트 → 입모양"만 책임진다. 음성 합성·엔진 선택·모델 승격은 TTS 저장소가 소유한다. TTS 쪽에서도 아바타를 모른다(코어 1개 + 워커 N개 원칙).
- **경계 규칙 2 — 오디오만 받는다**: 아바타는 `/v1/synthesize`의 `audio/wav` 응답만 소비한다. TTS 내부 파일(`models/`, `data/refs/` 등)을 직접 읽지 않는다.
- **경계 규칙 3 — CORS와 배포 토폴로지**: 컨트롤러의 허용 origin은 `localhost`/`127.0.0.1`로만 제한된다(`LOCAL_ORIGIN_RE`). 개발 서버도 `localhost`·`127.0.0.1`에서 띄운다. **로컬 개발은 루프백 직결, 상업 배포는 브라우저가 컨트롤러를 직접 부르지 않고 서버 측 BFF/게이트웨이가 `<TTS_CONTROLLER_TOKEN>`을 붙여 중계**한다(상업 도메인 origin은 CORS에서 막히므로 이 경로 없이는 성립하지 않는다 — 설계 기준, 미실측).
- **경계 규칙 4 — 인증 토큰**: `TTS_CONTROLLER_TOKEN`·`TTS_GATEWAY_TOKEN`은 환경변수·vault에만 두고 프런트엔드 번들·저장소·PR 본문에 넣지 않는다. 로컬 루프백 개발에서는 토큰 없이 켜는 경로가 있으나(컨트롤러가 루프백 바인딩에서만 허용), 공개 노출 시에는 필수이며 상업 배포에서는 BFF/게이트웨이만 토큰을 보유한다(규칙 3).
- **경계 규칙 5 — 오류**: 컨트롤러 오류는 `{"error":{"code","message","details"}}` JSON이다(`400` 요청 오류, `401` 토큰, `404` 모르는 엔진·경로, `413` 본문 초과, `502` 엔진 장애). 아바타는 `502`면 텍스트 없이 입을 닫고 상태를 표시한다.
- **경계 규칙 6 — 상업 엔진·보이스 허용 목록**: 아바타는 `POST /v1/synthesize` 응답의 `X-TTS-Engine` 헤더를 받으므로, 상업 모드에서는 `GET /api/engines` 응답 또는 저장소의 허용 목록(allowlist)으로 상업 이용이 허가된 TTS 엔진·레퍼런스 보이스만 호출한다. 허용 목록 밖 엔진이 응답하면 아바타는 재생하지 않고 오류를 표시한다(설계 기준, 미실측).

<a id="license-sbom"></a>
## 에셋 라이선스 SBOM — `assets/licenses.manifest.json`

상업 전환에서 사고가 나는 지점은 **베이스 모델(VRoid Studio) + BOOTH 의상·헤어·텍스처 + `.vrma` 모션 + HANA Tool v5 약관**이 섞일 때다. 아바타 저장소 루트에 `assets/licenses.manifest.json`을 두고, 에셋을 추가·교체할 때마다 이 파일을 갱신하도록 PR 체크로 강제한다(설계 기준, 미실측).

```json
[
  {
    "asset_id": "avatar-base-v1",
    "file": "<MODEL_FILE>.vrm",
    "sha256": "<FILE_SHA256>",
    "source_tool": "VRoid Studio",
    "vrm_spec": "1.0",
    "commercial_use": "allow",
    "modification": "allow",
    "redistribution": "disallow",
    "modifications": [],
    "credit_required": false,
    "license_evidence_ref": "<PRIVATE_TERMS_CHECK_ID>",
    "vrm_meta_fields": {
      "name": "<MODEL_NAME>",
      "authors": ["<OWNER>"],
      "licenseUrl": "https://vrm.dev/licenses/1.0/",
      "avatarPermission": "everyone",
      "commercialUsage": "corporation",
      "creditNotation": "unnecessary",
      "allowRedistribution": false,
      "modification": "allowModification"
    },
    "third_party_parts": [
      {
        "name": "<PART_NAME>",
        "source_url": "<STORE_URL>",
        "commercial_use": "allow",
        "modification": "allow",
        "redistribution": "disallow",
        "modifications": [],
        "credit_required": false,
        "license_evidence_ref": "<PRIVATE_RECEIPT_ID>",
        "r18_or_violent_use": "disallow"
      }
    ]
  }
]
```

- **형식의 기준은 아바타 저장소의 검사기다.** 칸별 뜻은 [`avatar-kit`의 README](https://github.com/ooMia/avatar-kit/blob/3a1b54b4dfed4e46ab5cc53e4108adcb5f24fdcc/README.md#에셋을-추가하는-방법)에, 판정은 [`manifest.ts`](https://github.com/ooMia/avatar-kit/blob/3a1b54b4dfed4e46ab5cc53e4108adcb5f24fdcc/src/licenses/manifest.ts)와 [`vrm.ts`](https://github.com/ooMia/avatar-kit/blob/3a1b54b4dfed4e46ab5cc53e4108adcb5f24fdcc/src/licenses/vrm.ts)에 있다. 위 예시는 이 검사기로 확인했다(2026-12-30). 매니페스트는 에셋 하나가 아니라 **목록**이고, `modifications`는 `credit` 안이 아니라 에셋과 부품마다 바로 아래에 적는다. 바꾸지 않았으면 `[]`다. `vrm_spec`·`vrm_meta_fields`·`r18_or_violent_use`는 검사기가 읽지 않는다. 앞으로 만들 Phase 1 주입에 쓸 설계다.
- **별도 약관이 있는 모델**: 모델 안에 `otherLicenseUrl`이 있으면 에셋에 `other_license`(`url`·`checked_on`·`restrictions`)를 더한다. `url`은 모델에 적힌 주소와 같아야 하고, `restrictions`에는 약관이 금지한 일을 문장으로 적는다.
- **매니페스트 필드와 VRM 1.0 메타는 다른 스펙이다.** 매니페스트의 `commercial_use`는 빌드 게이트용 2값(`allow`/`disallow`), `modification`·`redistribution`도 `allow`/`disallow`다. 반면 VRM 1.0 `VRMC_vrm.meta.commercialUsage`는 3값 enum `personalNonProfit`(기본값) / `personalProfit` / `corporation`이고 법인 사용자는 `corporation`이어야 한다. `meta.modification`도 `prohibited`(기본값) / `allowModification` / `allowModificationRedistribution` 3값이며, `allowRedistribution` 기본값은 `false`, `creditNotation`은 `required`(기본값) / `unnecessary`, `licenseUrl`은 `https://vrm.dev/licenses/1.0/` 필수다(VRM 1.0 스펙 `VRMC_vrm-1.0/meta.md` 확인, 2026-12-29).
- **크레딧 분기**: 에셋 본체와 `third_party_parts[]` 항목마다 `credit_required`를 불리언으로 적는다. `false`면 약관을 확인한 기록을 가리키는 `license_evidence_ref`가, `true`면 `credit` 객체가 필수이고, 값이 없으면 빌드를 실패시킨다. 위 JSON의 `false`는 예시값이며 약관에서 표기가 필요 없다고 확인하기 전에는 쓰지 않는다. `credit` 서식과 앱용 크레딧 산출물은 [Control Core 7절](control-core.md#cc-by)이 기준이다(설계 기준, 미실측).
- **매핑**: 상업 서비스 빌드는 `commercial_use: "allow"` → `vrm_meta_fields.commercialUsage: "corporation"`으로 기록한다. `r18_or_violent_use`는 VRM meta의 `allowExcessivelySexualUsage`·`allowExcessivelyViolentUsage`(둘 다 기본값 `false`)에 대응한다.
- **Phase 1 빌드 게이트**: `tools/blender/build.py`가 `output.vrm`을 내보낼 때 매니페스트의 `vrm_meta_fields`를 `VRMC_vrm.meta`에 자동 주입하고, `commercial_use != "allow"`인 파츠가 하나라도 있거나 크레딧 분기를 어긴 항목이 있으면 빌드를 실패시킨다. **설계 기준(미실측)** — 실제 Blender/VRM 익스포트에서 주입·검증을 실행하기 전까지는 가설이다.
- **영수증·원본 증빙 분리**: 결제 계정·실명 영수증은 공개·공유 저장소에 올리지 않고 `license_evidence_ref`에 `<PRIVATE_RECEIPT_ID>` 참조 키만 커밋한다(비밀값 0건 규칙과 같은 이유). 영수증이 없는 에셋 본체는 제작 도구 약관을 확인한 기록을 `<PRIVATE_TERMS_CHECK_ID>`로 가리킨다.
- **Phase 2 도구 약관 체크리스트(미실측)**: 상업 프로젝트를 열기 전에 ① Unity(매출 규모별 플랜 조건) ② UniVRM ③ HANA Tool v5(유료 애드온의 상업 프로젝트 결과물 포함 조건) 약관을 확인해 같은 매니페스트에 기록한다.

<a id="traps"></a>
## 설계에서 확인한 함정 6선

| # | 함정 | 증상 | 처리 | 근거 | 확인 상태 |
| --- | --- | --- | --- | --- | --- |
| 1 | **VRoid 내보내기 `delete transparent meshes`** | 기본값으로 내보내면 투명 메쉬가 지워져 버텍스 수가 원본과 달라지고, 이후 블렌드쉐입 복사·자동화가 어긋난다 | 내보낼 때 `delete transparent meshes`를 **해제**하고 버텍스 구조를 고정한다 | r/VRoid 제작자 설명, VRoid 내보내기 옵션 | 설계 기준(미실측) |
| 2 | **Blender 헤드리스에서 `bpy.ops.*`** | 활성 오브젝트·뷰포트 컨텍스트가 없어 `context is incorrect`류 오류 | `bpy.data` 직접 조작 위주로 스크립트를 쓴다. `bpy.ops`는 정말 필요할 때만 명시적 컨텍스트와 함께 | bpy cookbook | 설계 기준(미실측) |
| 3 | **ARKit 52는 VRM 1.0 + HANA Tool v5 전용** | VRM 0.x(v4) 모델에 v5를 쓰거나 v4로 52개를 심으면 미지원·누락 | Phase 2에서만 **Unity + UniVRM + HANA Tool v5**로 주입하고, 베이스 `.vrm`을 VRM 1.0으로 내보낸다 | VMagicMirror Perfect Sync 안내, three-vrm discussion #1263 | 설계 기준(미실측) |
| 4 | **WebGPU `MToonNodeMaterial`** | WebGPU 렌더러에서 MToon 재질을 쓰면 Three.js **r174 미만**에서 `MToonNodeMaterial`을 쓸 수 없다 | WebGPU를 쓸 때는 Three.js **r174 이상**으로 고정한다(WebGL 기본 경로는 별도 제약 없음) | `@pixiv/three-vrm` 문서 | 설계 기준(미실측) |
| 5 | **RTX 40 노트북 VRAM 전략** | 로컬에서 파인튜닝·텍스처 생성까지 하면 8GB VRAM이 부족해진다 | 렌더링·5모음 립싱크·경량 Audio-to-Blendshape 추론은 **로컬 전담($0)**. 커스텀 텍스처 생성·매핑 모델 파인튜닝만 **클라우드 GPU를 단기 대여**해 결과물(ONNX·PNG)만 커밋 | 설계 기준 | 설계 기준(미실측) |
| 6 | **제3자 파츠·VRM 메타데이터·TTS 엔진 라이선스 혼재** | 개인용 무료 파츠나 비상업 TTS 엔진이 상업 빌드에 섞여 재배포·수익화 위반이 생긴다 | `assets/licenses.manifest.json`의 `commercial_use`를 Phase 1 빌드 게이트에서 검사하고 VRM 1.0 메타데이터에 자동 기록, 상업 환경에서는 허용 목록의 `X-TTS-Engine`만 호출 | [에셋 SBOM](#license-sbom) · [경계 규칙 6](#tts-boundary) | 설계 기준(미실측) |

<a id="finops"></a>
## FinOps — 로컬 MVP 상시 $0 (상업 전환 시 변동 항목 분리)

| 구분 | 항목 | 도구·플랜 | 비용 | 비고 |
| --- | --- | --- | --- | --- |
| 로컬 MVP | 베이스 모델 | VRoid Studio | **$0** | 로컬 설치, 계정 등급에 따라 이용 약관 확인(상업 전환 시 재확인) |
| 로컬 MVP | 에셋 가공 | Blender (headless) | **$0** | GPLv3+ 앱 · 내보낸 `.vrm`·`.glb`·`.png` 산출물은 비전염([라이선스 경계](#stack)) |
| 로컬 MVP | 런타임 | Three.js · `@pixiv/three-vrm` 3.7.0 · `@pixiv/three-vrm-animation` 3.7.0 | **$0** (MIT) | CDN·npm 모두 무료 |
| 로컬 MVP | 렌더링·립싱크 | 로컬 노트북 RTX 40 시리즈 | **$0** | 상시 구동, 추가 과금 없음 |
| 로컬 MVP | 음성 합성 | 기존 `korean-tts-kit` 로컬 추론(`127.0.0.1:9880`) | **$0** (기존 비용) | 아바타가 추가 비용을 만들지 않는다 |
| 로컬 MVP | (선택) 클라우드 GPU | 커스텀 텍스처 생성·Audio-to-Blendshape 파인튜닝 시 단기 대여 | 시간당 과금(사용 시에만) | 결과물만 로컬 저장소에 커밋하고 인스턴스는 바로 종료 |
| 상업 전환 · 1회성 CapEx | 상업 라이선스 파츠·모션 | BOOTH 의상·헤어·텍스처·`.vrma` 구매 | 구매 시에만(에셋별 견적) | `assets/licenses.manifest.json`에 기록([에셋 SBOM](#license-sbom)) |
| 상업 전환 · 1회성 CapEx | HANA Tool v5·유료 애드온 | Phase 2(ARKit 52) 선택 시 | 구매 시에만(약관 확인) | 유료 애드온의 상업 프로젝트 결과물 포함 조건 확인 |
| 상업 전환 · OpEx | 정적 호스팅·CDN | 아바타 앱 배포 | 사용 시에만 | 도메인·트래픽 과금 |
| 상업 전환 · OpEx | TTS 서버 GPU·BFF/게이트웨이 | 상업 배포(서버 측 중계, [경계 규칙 3](#tts-boundary)) | 상시 구동 시 과금 | 로컬 MVP에는 없다 |
| **합계 (로컬 MVP)** | | | **상시 $0** | 유료 구독·상시 GPU 없음 |
| **합계 (상업 전환)** | | | 1회성 CapEx + 상시 OpEx | 항목별 견적 후 분리 집계, 로컬 MVP $0과 섞지 않는다 |

<a id="verification"></a>
## 확인한 것 / 미실측 (2026-12-29)

**확인한 것**
- `@pixiv/three-vrm`·`@pixiv/three-vrm-animation` 최신 배포 버전 `3.7.0`, `peerDependencies: three >=0.137` — npm registry 응답.
- `korean-tts-kit` HTTP 계약(`GET /healthz`·`GET /api/engines`·`GET /api/engines/health`·`POST /v1/synthesize` → `audio/wav`, `X-TTS-Engine`)과 게이트웨이 경로(`/tts`·`/v1/audio/speech`·`/jobs`) — `controller/app.py`·`scripts/tts_gateway.py` 소스, `README.md`.
- 컨트롤러 CORS 허용 origin이 `localhost`/`127.0.0.1`로 제한됨 — `controller/app.py`의 `LOCAL_ORIGIN_RE`.
- VRM 1.0 `VRMC_vrm.meta` 라이선스 필드·허용값(`commercialUsage`: `personalNonProfit`/`personalProfit`/`corporation`, `modification`: `prohibited`/`allowModification`/`allowModificationRedistribution`, `allowRedistribution` 기본 `false`, `creditNotation` 기본 `required`, `licenseUrl` 필수 `https://vrm.dev/licenses/1.0/`) — vrm-specification `VRMC_vrm-1.0/meta.md`.
- Blender Foundation FAQ: Blender로 만든 산출물(`.vrm`·`.glb`·`.png`·`.blend`)은 program output으로 사용자 소유(GPL 비전염), Blender Python API만 쓰는 스크립트는 데이터로 보되 외부 라이브러리·바인딩 호출 시 GPL 적용 — GPL for artists FAQ.

**미실측(설계 기준)**
- VRoid Studio `.vrm` 내보내기 옵션 동작과 버텍스 수 보존.
- `blender -b … -P tools/blender/build.py` 헤드리스 빌드, `bpy.data` 방식의 재현성.
- Three.js + three-vrm 3.7.0에서 5모음 립싱크 관통(WebAudio `AnalyserNode` 매핑 품질, 문장 종료 시 표정 복귀).
- WebGPU `MToonNodeMaterial` + Three.js r174 이상 렌더링.
- Unity + UniVRM + HANA Tool v5 ARKit 52 주입, Audio-to-Blendshape ONNX.
- Phase 1 `tools/blender/build.py`의 VRM 1.0 `VRMC_vrm.meta` 자동 주입과 `commercial_use != "allow"`·크레딧 분기 빌드 실패 게이트, `tools/blender/` 디렉터리 분리 CI 검사.
- 상업 배포의 서버 측 BFF/게이트웨이 중계와 `X-TTS-Engine`·레퍼런스 보이스 허용 목록.
- Unity(매출 규모별 플랜)·HANA Tool v5(유료 애드온의 상업 결과물 포함 조건) 상업 약관.
- 로컬 RTX 40 Laptop 8GB에서의 VRAM 실사용량.

**다음 검증 순서**: Phase 0 관통(샘플 `.vrm` → TTS 오디오 1문장 → 입모양 동기)을 먼저 하고, 실측 결과를 이 문서의 "확인 상태" 열에 갱신한다.

## 공식 링크·참고

- `@pixiv/three-vrm` 저장소: <https://github.com/pixiv/three-vrm> · 릴리스: <https://github.com/pixiv/three-vrm/releases>
- VRM 1.0 익스프레션·ARKit 논의: <https://github.com/pixiv/three-vrm/discussions/1263>
- VMagicMirror Perfect Sync 안내: <https://malaybaku.github.io/VMagicMirror/en/tips/perfect_sync/>
- Blender `bpy` cookbook: <https://thetechnicalartist.com/blender/bpy-cookbook.html>
- VRM 1.0 `VRMC_vrm.meta` 스펙: <https://github.com/vrm-c/vrm-specification/blob/master/specification/VRMC_vrm-1.0/meta.md>
- Blender GPL for artists FAQ: <https://archive.blender.org/www/education-help/faq/gpl-for-artists/index.html>
- VRoid 투명 메쉬 보존 참고: <https://www.reddit.com/r/VRoid/comments/15yxxnx/i_created_a_free_alternative_to_hanatool_to_copy/>
- 작업 항목: GitHub Projects #15 `AVT-01`(비공개), 아바타 저장소는 별도 repo 예정.
