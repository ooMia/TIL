# 02. 스토리지·인프라 무료 한도와 무손실 음성 보관 전략

[진입점 README](README.md) · [01 모듈(확정 오디오 스펙과 판정 기준)](01-audio-spec-and-criteria.md)

**목표:** 마스터 음성(24-bit WAV·FLAC)을 **추가 구독 과금 $0**으로 보관·백업하기 위해, 벤더별 공식 무료 한도와 초과 시 위험을 비교하고 로컬 우선 하이브리드 운영 절차와 재현 가능한 점검 명령을 정한다.

> 2026-12-22(KST)에 아래 링크의 공식 문서를 직접 확인해 정리했다. 무료 한도·가격·정책은 벤더가 예고 없이 바꿀 수 있으므로 실제로 쓰기 직전에 링크된 공식 문서를 다시 확인한다.

## 1. 무손실 음성 용량 기준 (Mono 1채널)

용량은 `샘플레이트(Hz) × 비트 뎁스(bit) × 채널 수 ÷ 8` 바이트/초로 계산한다. 아래 표는 Mono 1채널 기준이고, `MB`는 10^6 바이트, `MiB`는 2^20 바이트다. 외장하드 표기 용량도 제조사 기준(1TB = 10^12 바이트, 약 931 GiB)으로 계산했다.

| 보관 대상 | 초당 | 분당 | 시간당 | 100시간 | 1TB 외장하드 보관 시간 |
| --- | --- | --- | --- | --- | --- |
| 마스터 WAV 24-bit / 44.1kHz | 132.3 KB/s | 약 7.9 MB/분 (7.6 MiB) | 약 476 MB/시간 (454 MiB) | 약 47.6 GB (44.3 GiB) | 약 2,100시간 |
| 마스터 WAV 24-bit / 48kHz | 144 KB/s | 약 8.6 MB/분 (8.2 MiB) | 약 518 MB/시간 (494 MiB) | 약 51.8 GB (48.3 GiB) | 약 1,930시간 |
| 마스터 FLAC (24-bit WAV의 45–60% 잔존 가정) | — | 약 3.6–4.8 MB/분 | 약 214–286 MB/시간 (204–272 MiB) | 약 21.4–28.6 GB | 약 3,500–4,700시간 |
| 학습용 WAV 16-bit / 24kHz | 48 KB/s | 약 2.9 MB/분 (2.8 MiB) | 약 173 MB/시간 (165 MiB) | 약 17.3 GB (16.5 GiB) | 약 5,800시간 |

- 48kHz 마스터는 44.1kHz 마스터보다 약 8.9% 크다.
- FLAC 잔존 비율 45–60%는 음성·비트 뎁스·무음 비율에 따라 달라지는 가정값이다. 실제 압축 결과는 `flac -t`·`ls -l` 또는 `ffprobe` 로 확인한다.
- 100시간 분량이면 마스터 WAV(44.1kHz) 약 47.6 GB + 학습용 WAV(24kHz) 약 17.3 GB = 약 64.9 GB로, 1TB 외장하드 한 개에 들어간다. 마스터를 FLAC으로 두면 약 38.7–45.9 GB로 줄어든다.
- Cloudflare R2 무료 10GB에는 24-bit 44.1kHz FLAC 마스터가 약 35–47시간 분량 들어간다(메타·체크섬 제외).

## 2. 벤더별 공식 정책·한도·위험 비교

| 저장소 | 공식 무료 한도 (2026-12-22 확인) | 초과 시 과금·동작 | 적합성·위험 | 공식 문서 |
| --- | --- | --- | --- | --- |
| 로컬 1TB 외장하드 | 벤더 구독 한도 없음. 표기 1TB(약 931 GiB), 추가 월 과금 $0(드라이브 구매비 별도) | 용량이 차면 드라이브 추가 구매 | 무손실 전체 보관의 **주 마스터**로 최적. 단일 물리 고장·분실·랜섬웨어 위험이 있어 2차 오프사이트 백업이 필수 | (로컬 자산, 벤더 클라우드 아님) |
| Cloudflare R2 Free (Standard) | 저장 10 GB-month/월, Class A 100만/월, Class B 1,000만/월, **egress $0**. 무료 티어는 Standard에만 적용되고 Infrequent Access에는 적용되지 않음 | Standard 저장 `$0.0185/GB-month`(2027-01-01 이후 새 구독 기준, 2027-01-01 전 기존 구독은 2027-03-15까지 `$0.015`), Class A `$4.50/100만`, Class B `$0.36/100만`, egress는 계속 $0. 사용량은 다음 과금 단위로 올림 | 2차 오프사이트 백업·다운로드 비용 부담 없음. 10GB를 넘으면 저장 과금이 생기므로 과금 알림·예산 상한을 먼저 설정 | [R2 pricing](https://developers.cloudflare.com/r2/pricing/) |
| GCP Cloud Storage Always Free | Standard 5 GB-months/월, Class A 5,000/월, Class B 50,000/월, 북미에서 각 목적지로 전송 100 GB/월(호주·중국 제외). `us-west1`·`us-central1`·`us-east1` 한정, 3개 리전 사용량 합산 | Standard 저장 약 `$0.02/GiB-month`(Iowa 기준), egress `$0.12/GiB`(아시아 포함 대부분 목적지), 중국 `$0.23/GiB`, 호주 `$0.19/GiB`. Cloud Billing 계정 필요, 무료 체험 계정은 $300 크레딧 소진 후 중단 | Always Free는 변경될 수 있음(공식 문서에 명시). API 요청 상한 설정으로 과금을 막을 수 있음 | [Cloud Storage pricing](https://cloud.google.com/storage/pricing) |
| Google Drive 무료 | 15 GB (Gmail·Google Photos와 공용) | 초과 시 Drive 대부분 동작 제한(다운로드·삭제·Takeout만 가능), Google Photos 백업 중단, Gmail 수·발신 제한, 협업 문서 생성 중단. 2년 이상 초과 유지 시 계정 콘텐츠가 삭제될 수 있음(최소 3개월 전 통지) | 메일·사진과 용량을 공유해 음성 백업에 쓰면 금방 찬다. 장기 초과 시 삭제 정책 위험 | [Google storage 작동 방식](https://support.google.com/drive/answer/9312312?hl=en) |
| Microsoft OneDrive 무료 | 5 GB (Outlook.com 첨부·파일·사진 포함, 1인) | 초과 시 업로드·편집·동기화 중단(기존 파일 읽기 전용), Outlook.com 수·발신 차단, Teams 첨부 메시지 차단. 3개월 초과 시 OneDrive 계정 동결, 6개월 초과 시 OneDrive와 전체 파일 삭제 가능(복구 불가) | 마스터 44.1kHz WAV로 약 10.5시간 분량. 메일까지 영향을 받음 | [Microsoft storage quotas](https://support.microsoft.com/en-us/onedrive/microsoft-storage-quotas) |
| GitHub / Git LFS | 일반 Git: 저장소 on-disk 권장 최대 10 GB, 단일 객체 권장 1 MB·100 MB 강제 차단(50 MiB 초과 시 경고), push 2 GB 제한. Git LFS Free: 저장 10 GiB·대역폭 10 GiB/월, 단일 파일 최대 2 GB | LFS 한도 초과 시 결제 수단이 없으면 새 파일 push 불가(대역폭 초과 시 다음 달까지 Git LFS 비활성). 수정 push 때마다 새 버전 전체가 저장량에 누적되고, 월중 삭제해도 다음 달 1일 전까지 사용량이 줄지 않음 | 오디오 바이너리 보관에 부적합. **스크립트·스펙·템플릿·체크섬 전용** | [Git LFS billing](https://docs.github.com/en/billing/concepts/product-billing/git-lfs), [Repository limits](https://docs.github.com/en/repositories/creating-and-managing-repositories/repository-limits), [About large files](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) |
| YouTube | 무료 업로드 | 공식 문서에 "YouTube always re-encodes videos to optimize their playback quality"라고 명시. 권장 업로드 오디오 코덱도 AAC-LC·Opus(둘 다 손실) | 항상 재인코딩되어 무손실 원본 복원이 불가능하므로 마스터 보관에 부적합 | [Video and audio formatting specifications](https://support.google.com/youtube/answer/4603579?hl=en), [Recommended upload encoding settings](https://support.google.com/youtube/answer/1722171?hl=en) |

- 표의 "무료 한도"는 계정에 결제 수단이 연결되지 않았을 때와 요금이 부과될 때를 구분해 적었다. 벤더 콘솔에서 과금 알림·예산 상한을 먼저 설정하고 쓰는 것이 원칙이다.
- 음성 데이터는 생체 정보에 가까우므로, 클라우드로 올릴 때는 **선별 백업만** 올리고 공개 접근·공개 저장소 노출을 피한다.

## 3. 권장 과금 0원 하이브리드 운영 절차

로컬 외장하드를 주 마스터로 두고, 원격 접근과 선별 오프사이트 백업만 무료 한도 안에서 붙인다.

| 계층 | 위치 | 담는 것 | 도구·한도 |
| --- | --- | --- | --- |
| 1차 마스터 | 로컬 1TB 외장하드 | 전체 마스터(무손실 FLAC, 필요 시 24-bit WAV 복원) | `ffmpeg`·`flac`, 추가 과금 $0 |
| 원격 접근 | 사설 네트워크(tailnet) 또는 기존 터널 | 필요할 때만 1차 마스터에 접근 | Tailscale Personal(무료, 최대 6 사용자·사용자 기기 무제한, 비상업용) 또는 Cloudflare Named Tunnel + SFTP/WebDAV |
| 2차 오프사이트 | Cloudflare R2 무료 10GB 또는 Google Drive 여유분 | 선별 FLAC + `metadata.csv` + SHA-256 매니페스트 증분 백업 | `rclone`, 과금 알림·상한 먼저 설정 |
| 버전 관리 | GitHub 저장소 | 코드·스펙·빈 템플릿·체크섬 매니페스트만 | `git`, 오디오 바이너리는 `.gitignore` 로 제외 |

### 3.1 1차 마스터: 로컬 1TB 외장하드

- 마스터 WAV를 무손실 FLAC(`-compression_level 8`)으로 압축해 두고, 학습 직전에 24-bit WAV로 복원한다([01 모듈의 FLAC 장기 보관 옵션](01-audio-spec-and-criteria.md#flac-장기-보관-옵션)).
- 드라이브가 하나뿐이면 물리 고장·분실 시 전부 잃으므로 아래 3.3의 오프사이트 백업을 반드시 함께 둔다.
- 마스터를 다른 곳에 복사·이동할 때는 4절의 SHA-256 매니페스트로 복사본을 검증한다.

### 3.2 원격 접근: Tailscale 또는 Cloudflare Tunnel

- **Tailscale Personal**: 무료 플랜(최대 6 사용자, 사용자 기기 무제한, 비상업용)으로 외장하드를 붙인 기기와 접근 기기를 같은 tailnet에 두고 사설 IP로만 접속한다. 공인 포트를 열지 않는다. ([Tailscale pricing](https://tailscale.com/pricing))
- **Cloudflare Named Tunnel**: 이미 쓰는 Named Tunnel이 있으면 추가 비용 없이 `cloudflared` 아웃바운드 연결로 내부 파일 서비스(SFTP·WebDAV)를 노출할 수 있다. "outbound-only" 연결이라 인바운드 포트를 열지 않는다. 공개 인터넷에 열지 말고 Cloudflare Access 정책으로 허용 사용자·기기만 통과시킨다. ([Create a tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/))
- 원격 접근은 백업·검수 같은 필요할 때만 켜고, 상시 공개 URL을 만들지 않는다.

### 3.3 2차 오프사이트: 선별 증분 백업

1. 무엇을 올릴지 먼저 정한다: 선별한 무손실 FLAC 마스터, `metadata.csv`, `master.sha256` 매니페스트.
2. **Cloudflare R2 Free**(10 GB, egress $0)를 우선 검토한다. 10GB 안에는 24-bit 44.1kHz FLAC 마스터 약 35–47시간 분량이 들어간다. 넘으면 저장 과금이 생기므로 대시보드 과금 알림과 예산 상한을 먼저 설정한다.
3. R2 대신 Google Drive 여유분(15GB 중 Gmail·Photos 사용 후 남은 공간)을 쓸 수 있지만, 15GB는 계정 전체 공용이므로 다른 용도와 합치지 않게 주의한다. Google One 무료 한도는 없다.
4. GCP Cloud Storage Always Free는 5 GB-months로 R2보다 작고 결제 계정이 필요하므로, R2·Drive가 부족할 때만 고려하고 API 요청 상한과 예산을 먼저 설정한다.
5. 백업은 삭제를 전파하지 않는 `rclone copy` 로 한다. `sync` 는 원격에서 빠진 항목을 지우므로 기본으로 쓰지 않는다.

### 3.4 버전 관리: GitHub에는 오디오 바이너리 금지

- `.gitignore` 로 `*.wav`·`*.flac`·작업 폴더를 제외하고, `git ls-files` 로 오디오 바이너리가 0건인지 확인한 뒤 커밋한다.
- 저장소에는 코드·스펙·빈 `metadata.template.csv`·체크섬 매니페스트만 둔다. **실제 전사문이 채워진 `metadata.csv` 와 화자 음성·개인 식별 정보는 공개 저장소에 넣지 않는다**(진입점 README의 원칙과 동일).
- Git LFS에는 오디오를 올리지 않는다. 한도(Free 저장 10 GiB·전송 10 GiB/월)를 넘기거나 수정할 때마다 전체 버전이 저장량에 누적된다.

## 4. 재현 가능한 보조 체크리스트와 명령 예시

### 4.1 SHA-256 매니페스트 생성·검증

```bash
# 마스터 폴더에서 파일 이름을 정렬해 매니페스트를 만든다 (Linux)
cd master/
find . -type f -name '*.flac' -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > ../master.sha256
cd ..

# 복사·복원 뒤 무결성 검증
cd master/ && sha256sum -c ../master.sha256
```

- 매니페스트에는 `./speaker_01_master.flac` 처럼 `master/` 기준 상대 경로가 기록되므로 검증도 `master/` 안에서 한다.
- macOS처럼 `sha256sum` 이 없으면 `shasum -a 256` 을 같은 방식으로 쓰고, 검증은 `shasum -a 256 -c ../master.sha256` 로 한다.
- 오디오 바이너리를 옮긴 뒤에는 매니페스트 검증이 전부 `OK`인지 확인한다.

### 4.2 FLAC 압축·검증·복원

```bash
# 24-bit 마스터 WAV → FLAC (무손실, 최대 압축)
ffmpeg -y -i master/speaker_01_master.wav -compression_level 8 master/speaker_01_master.flac

# FLAC 무결성 검사 (디코딩 오류가 없으면 exit 0)
flac -t master/speaker_01_master.flac
# flac CLI가 없으면 ffmpeg로 디코딩만 검사한다 (오류 없이 exit 0)
ffmpeg -v error -i master/speaker_01_master.flac -f null -

# 복원: FLAC → 24-bit PCM WAV. 원본과 비교하려면 다른 경로(예: /tmp)에 둔다
ffmpeg -y -i master/speaker_01_master.flac -c:a pcm_s24le /tmp/speaker_01_master_restored.wav
```

복원 결과가 원본과 같은 오디오인지 확인할 때는 컨테이너 헤더를 뺀 PCM 해시를 비교한다.

```bash
ffmpeg -v error -i master/speaker_01_master.wav -map 0:a -f hash -hash sha256 -
ffmpeg -v error -i /tmp/speaker_01_master_restored.wav -map 0:a -f hash -hash sha256 -
```

두 명령의 출력이 같으면 무손실 복원이 확인된 것이다.

### 4.3 `.gitignore` 예시

```gitignore
# 오디오 바이너리 (저장소 금지)
*.wav
*.flac
*.mp3
*.m4a
*.aac
*.ogg
*.opus
*.wma

# 원본·파생 폴더 (바이너리는 위 확장자 규칙으로 이미 제외된다)
/raw/
/train/
/review/

# 실제 개인 전사문이 채워진 메타데이터 (공개 저장소 금지)
metadata.csv

# 체크섬 매니페스트는 추적한다
!master.sha256
```

- 리포에는 빈 템플릿(예: `metadata.template.csv`)만 두고, 실제 `metadata.csv` 는 로컬·오프사이트 백업에만 둔다.
- `master.sha256` 처럼 파일명과 해시만 담긴 매니페스트는 저장소에 둘 수 있다. 화자 ID를 익명 ID로 관리한다.
- `master/` 폴더 전체를 통째로 무시하지 않고 오디오 확장자만 제외하면, 같은 폴더 옆의 `master.sha256` 을 커밋할 수 있다.

### 4.4 rclone 증분 백업 예시

프로젝트 루트(`dataset/` 의 부모 폴더)에서 실행한다고 가정한다. `dataset/` 안에는 `master/*.flac`, `master.sha256`, `metadata.csv` 가 있다.

```bash
# 먼저 무엇이 복사될지 확인한다
rclone copy dataset/ r2:til-voice-master/ \
  --include "master/*.flac" --include "master.sha256" --include "metadata.csv" \
  --dry-run -v

# 실제 복사와 검증
rclone copy dataset/ r2:til-voice-master/ \
  --include "master/*.flac" --include "master.sha256" --include "metadata.csv" -v
rclone check dataset/ r2:til-voice-master/ \
  --include "master/*.flac" --include "master.sha256" --include "metadata.csv"
```

### 4.5 운영 전 점검 체크리스트

- [ ] 벤더 콘솔에서 과금 알림·예산 상한(Cloudflare R2), API 요청 상한(GCP), 저장 사용량(Google Drive 15GB·OneDrive 5GB)을 먼저 확인·설정했다.
- [ ] 마스터를 FLAC으로 저장하고 `flac -t`(또는 `ffmpeg ... -f null -`)가 통과하며, 복원 PCM 해시가 원본과 같다.
- [ ] `master.sha256` 매니페스트를 만들고 복사·복원 뒤 `sha256sum -c` 가 전부 `OK`다.
- [ ] 오프사이트에는 선별 FLAC만 `rclone copy` 로 올렸고, `rclone check` 가 통과한다.
- [ ] `git ls-files` 에 `*.wav`·`*.flac`·실제 `metadata.csv` 가 0건이다.
- [ ] 원격 접근은 tailnet 또는 Access 정책으로 제한되고 공개 URL·인바운드 포트가 없다.
- [ ] 월 1회 표본 복원과 매니페스트 검증을 해 본다.
