# metrics.jq — PR 하나의 지표 행을 만드는 jq 프로그램 (til-stats.sh compute_metrics 가 --slurpfile 로 읽는다).
# 입력: analysis.json 의 PR 객체 배열, $n (PR 번호), $pr (수집기 pr-data 응답 1건을 담은 배열).
#   $pr[0] = { reviews, commits, review_comments, issue_comments }  (README "수집기 인터페이스")
def epoch: sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601;
.[] | select(.number == $n)
| . as $row
| ($pr[0]) as $data
| ([ $data.reviews[] | select(.submitted_at != null) ]) as $revs
# ①의 첫 리뷰는 생성 시각 이상·병합 시각 이하인 제출 리뷰만 본다. ②의 제출 리뷰 수($revs)는 병합 후도 포함한 전체 활동량이다.
| ([ $revs[]
     | select((.submitted_at | epoch) >= ($row.created_at | epoch))
     | select($row.merged_at == null or (.submitted_at | epoch) <= ($row.merged_at | epoch))
     | .submitted_at ] | sort) as $subs
| ($subs[0] // null) as $first
| {
    number: .number,
    title: .title,
    state: .state,
    draft: .draft,
    created_at: .created_at,
    first_review_at: $first,
    merged_at: .merged_at,
    closed_at: .closed_at,
    wait_to_first_review_sec:
      (if $first == null then null
       else (($first | epoch) - (.created_at | epoch)) end),
    wait_first_review_to_merge_sec:
      (if $first == null or .merged_at == null then null
       else ((.merged_at | epoch) - ($first | epoch)) end),
    commits_total: ($data.commits | length),
    commits_after_first_review:
      (if $first == null then null
       else ([$data.commits[] | select((.committed_at | epoch) > ($first | epoch))] | length) end),
    reviews_submitted: ($revs | length),
    review_threads: ([$data.review_comments[] | select(.in_reply_to_id == null)] | length),
    conversation_comments: ($data.issue_comments | length)
  }
