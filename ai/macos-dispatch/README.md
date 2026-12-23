# macOS 수동 검증의 승인 SHA 확인

[이슈 #32의 결정](https://github.com/oomia-dev/TIL/issues/32#issuecomment-7900269627)과 [상위 이슈 #25](https://github.com/oomia-dev/TIL/issues/25)의 후속입니다. 이 디렉터리는 구현 후보이며 GitHub Actions에서 로드되지 않습니다.

- [패치](ai-tests-approved-sha.patch)의 기준: [main c9e95a6](https://github.com/oomia-dev/TIL/blob/c9e95a67146be6af760ab37a96f3876a786b9bf07503cf8ce98af371f7fa5b51/.github/workflows/ai-tests.yaml).
- 일반 테스트에 적용되던 수동 SHA 대조를 Bash 3.2 비교에도 적용합니다. 체크아웃과 승인 SHA 대조가 성공했다면 일반 Bash 테스트 자체가 실패하더라도 Bash 3.2 비교는 계속합니다. 일반 push의 macOS 동작은 그대로입니다.
- 실제 워크플로 반영은 `.github/workflows/` 수정 권한이 있는 리포 주인의 별도 단계입니다. 이 후보는 워크플로를 설치하거나 실행하지 않습니다. 반영 전에 현재 main에서 패치가 여전히 맞는지 확인하세요.

## 확인 기준

1. 승인 SHA 대조가 실패하거나 생략된 수동 실행에서는 두 테스트 단계 모두 시작하지 않는다.
2. 승인 SHA에 일치한 수동 실행에서 Bash 3.2 비교는 일반 테스트 실패와 독립적이다.
3. 일반 push, checkout 실패, 실행 취소, macOS 외 환경의 기존 조건은 바뀌지 않는다.

오프라인에서 기준 파일의 복사본에 패치를 적용하고 후보와 바이트 단위로 대조했습니다. 조건식 모의 평가 7건의 결과이며, GitHub Actions 실행이나 macOS 실측은 아닙니다.
