# TIL 리뷰 스킬 후보

- [근거로 이어받는 리뷰](evidence-led-review-handoff/SKILL.md): 수신·검토·권한을 구분하고 정확한 원문과 리비전에서 이어받는다. 사례: [#42 답변 대상 오류](https://github.com/oomia-dev/TIL/issues/42#issuecomment-7892637741), [#43의 댓글 수정](https://github.com/oomia-dev/TIL/pull/43#issuecomment-7891730761), [#44의 댓글 수정](https://github.com/oomia-dev/TIL/pull/44#issuecomment-7892104052).
- [리뷰 판단의 재현 시험](review-feedback-calibration/SKILL.md): 지지·반박·접근 불가를 대조해 근거에 반응하는지 본다. [#45 파일럿](https://github.com/oomia-dev/TIL/issues/45#issuecomment-7893884312)에서는 링크와 세션이 동시에 바뀌었으므로 어느 쪽이 결과를 바꿨는지 판단하지 않는다.

이 문서는 검토 후보이지 운영 정책이나 스킬 설치 결과가 아니다. 저장소에서 직접 읽으며 각 앱의 자동 발견은 가정하지 않는다. 채택 전 인수 스킬은 처음 보는 댓글 수정 또는 새 HEAD 한 건을 읽기 전용으로 넘겨 같은 리비전의 중복과 새 판단을 구별하는지 본다. 재현 시험 스킬은 같은 문체로 지지·반박 두 사례와 자료 미확인 한 사례를 주고 근거에 따라 처분이 달라지는지 본다. 원본 자료·개별 평가·메일 원문은 이 디렉터리에 넣지 않는다.

재현기는 공개 GitHub 링크에서 착안한 합성 사례를 담은 읽기 전용 예제다. Python 3.10 이상과 표준 라이브러리만 사용한다. 네트워크 요청, 게시, 머지, 승인 또는 운영 설정은 하지 않는다. 실제 앱 권한이나 CI를 검사하지 않으며, 실전 수신·복구나 스킬 효과를 입증하지 않는다.

```sh
python3 -B ai/skills/replay_verifier.py --self-test
python3 -B ai/skills/replay_verifier.py
```
