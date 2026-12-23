def short_ts:
  if . == null then "—"
  else sub("^[0-9]{4}-"; "") | sub("T"; " ") | sub("Z$"; "") end;
def fmt_dur:
  if . == null then "—"
  else (round) as $s
  | ($s / 3600 | floor) as $h
  | (($s % 3600) / 60 | floor) as $m
  | ($s % 60) as $x
  | if $h > 0 then "\($h)시간 \($m)분 \($x)초"
    elif $m > 0 then "\($m)분 \($x)초"
    else "\($x)초" end
  end;
def median:
  sort
  | if length == 0 then null
    elif (length % 2) == 1 then .[((length - 1) / 2) | floor]
    else ((.[length / 2 - 1] + .[length / 2]) / 2) end;
def mean: if length == 0 then null else (add / length) end;
def num1: (.* 10 | round) / 10;
def state_ko:
  if . == "MERGED" then "머지"
  elif . == "OPEN" then "열림"
  elif . == "CLOSED_UNMERGED" then "미병합 종료"
  else . end;
def dep_lines:
  (.body // "") | split("\n")
  | map(select(test("선행\\s*의존|비차단\\s*[:：]|(^|[^가-힣A-Za-z])차단\\s*[:：]|depends on|blocked by"; "i")));
def ref_lines:
  (.body // "") | split("\n")
  | map(select(test("^\\s*[-*]?\\s*(refs?|closes?|fixes?|resolves?)\\s*[:：]\\s*#+[0-9]+"; "i")));
def body_refs:
  [ (.body // "") | scan("#([0-9]+)") | .[0] | tonumber ] | unique;
def title_refs:
  [ .title | scan("\\(#([0-9]+)[^)]*\\)") | .[0] | tonumber ] | unique;
def overlap_pairs:
  . as $op
  | [ range(0; ($op | length)) as $i
      | range($i + 1; ($op | length)) as $j
      | ($op[$i]) as $a
      | ($op[$j]) as $b
      | ([ $a.files[].filename ]) as $af
      | ([ $b.files[].filename ]) as $bf
      | { a: $a.number, b: $b.number,
          common: ([ $af[] | select(. as $f | ($bf | index($f)) != null) ] | unique) }
      | select((.common | length) > 0) ];

($exclude | split(",") | map(select(length > 0)) | map(tonumber)) as $excl
| ($prs[0]) as $all
| ($metrics[0]) as $M
| ($openprs[0]) as $OP
| ($openissues[0]) as $OI
| [ $all[] | select(.draft) ] as $drafts
| [ $all[] | select(.draft == false) | select(.number as $n | ($excl | index($n)) != null) ] as $excluded
| [ $all[]
    | select($since != "" and .created_at < $since)
    | select(.draft == false)
    | select(.number as $n | ($excl | index($n)) == null) ] as $old
| [ $M[] | select(.state == "MERGED") ] as $merged
| [ $M[] | select(.state == "OPEN") ] as $openM
| [ $M[] | select(.state == "CLOSED_UNMERGED") ] as $closedM
| [ $merged[] | select(.wait_to_first_review_sec != null) ] as $m_first
| [ $merged[] | select(.wait_first_review_to_merge_sec != null) ] as $m_merge
| [
    "# \($repo) 통계 (읽기 전용 · \($source_title))",
    "",
    "- 생성: \($generated_at) (UTC) · 도구: `til-stats.sh` (\($source_desc))",
    "- PR \($all | length)건 조회 → ①·② 분석 대상 \($M | length)건 (머지 \($merged | length) · 열림 \($openM | length) · 미병합 종료 \($closedM | length))",
    "- 분석 제외: Draft(기본 제외) \(if ($drafts | length) > 0 then ($drafts | map("#\(.number)") | join(", ")) else "없음" end) · `--exclude` \(if ($excluded | length) > 0 then ($excluded | map("#\(.number)") | join(", ")) else "없음" end) · `--since` 이전 \(if ($old | length) > 0 then ($old | map("#\(.number)") | join(", ")) else "없음" end)",
    "- 계산 규칙: `첫 제출 리뷰` = `pulls/{번호}/reviews`의 `submitted_at`이 있는 리뷰 중 PR 생성 시각 이후이면서 병합 시각 이하인 가장 이른 리뷰(상태 무관; 병합 PR에 없으면 `리뷰 없음`) · `수정 커밋` = 첫 리뷰 시각 이후의 커밋(`commit.committer.date` 기준) · `리뷰 스레드` = 줄 단위 리뷰 코멘트 중 최상위(`in_reply_to_id == null`) 수 · `제출 리뷰`(②) = `submitted_at`이 있는 전체 제출 리뷰 수(병합 후 포함)",
    "- 통계는 머지된 분석 대상 PR만 대상. 열린 PR은 `대기 중`, 미병합 종료 PR은 표에만 남기고 통계에서 제외. 시각은 UTC(연도 생략).",
    "",
    "## ① 단계별 대기 시간",
    "",
    "| PR | 상태 | 생성 | 첫 제출 리뷰 | 머지 | 생성→첫 리뷰 | 첫 리뷰→머지 |",
    "| --- | --- | --- | --- | --- | --- | --- |",
    ( $M[]
      | "| #\(.number) | \(.state | state_ko) | \(.created_at | short_ts) | \(.first_review_at | short_ts) | \(if .merged_at != null then (.merged_at | short_ts) elif .state == "CLOSED_UNMERGED" then "종료 \(.closed_at | short_ts)" else "—" end) | \(if .wait_to_first_review_sec != null then (.wait_to_first_review_sec | fmt_dur) elif .state == "MERGED" then "리뷰 없음" elif .state == "CLOSED_UNMERGED" then "—" else "대기 중(리뷰 없음)" end) | \(if .state == "MERGED" then (.wait_first_review_to_merge_sec | fmt_dur) elif .state == "OPEN" then "대기 중" elif .state == "CLOSED_UNMERGED" then "—(미병합)" else "—" end) |" ),
    "",
    (if ($m_first | length) == 0 then "- **생성 → 첫 제출 리뷰**: 머지된 분석 대상 PR 없음"
     else "- **생성 → 첫 제출 리뷰** (머지 \($m_first | length)건): 중앙값 \([$m_first[].wait_to_first_review_sec] | median | fmt_dur) · 평균 \([$m_first[].wait_to_first_review_sec] | mean | fmt_dur) · 최소 \([$m_first[].wait_to_first_review_sec] | min | fmt_dur) · 최대 \([$m_first[].wait_to_first_review_sec] | max | fmt_dur)" end),
    (if ($m_merge | length) == 0 then "- **첫 제출 리뷰 → 머지**: 머지된 분석 대상 PR 없음"
     else "- **첫 제출 리뷰 → 머지** (머지 \($m_merge | length)건): 중앙값 \([$m_merge[].wait_first_review_to_merge_sec] | median | fmt_dur) · 평균 \([$m_merge[].wait_first_review_to_merge_sec] | mean | fmt_dur) · 최소 \([$m_merge[].wait_first_review_to_merge_sec] | min | fmt_dur) · 최대 \([$m_merge[].wait_first_review_to_merge_sec] | max | fmt_dur)" end),
    "- 리뷰 없이 머지된 PR: \(([ $merged[] | select(.first_review_at == null) | "#\(.number)" ]) as $nr | if ($nr | length) > 0 then ($nr | join(", ")) else "없음" end)",
    "- 분석 대상 중 머지 대기 중인 열린 PR: \(([ $openM[] | "#\(.number)" ]) as $w | if ($w | length) > 0 then ($w | join(", ")) else "없음" end) · 미병합 종료(통계 제외): \(([ $closedM[] | "#\(.number) (생성→첫 리뷰 \(.wait_to_first_review_sec | if . == null then "—" else fmt_dur end))" ]) as $c | if ($c | length) > 0 then ($c | join(", ")) else "없음" end)",
    "",
    "## ② PR당 커밋·리뷰 왕복 횟수",
    "",
    "| PR | 상태 | 커밋 전체 | 수정 커밋(첫 리뷰 후) | 제출 리뷰 | 리뷰 스레드 | 대화 코멘트 |",
    "| --- | --- | --- | --- | --- | --- | --- |",
    ( $M[]
      | "| #\(.number) | \(.state | state_ko) | \(.commits_total) | \(if .commits_after_first_review == null then "—" else .commits_after_first_review end) | \(.reviews_submitted) | \(.review_threads) | \(.conversation_comments) |" ),
    "",
    (if ($merged | length) == 0 then "- 머지된 분석 대상 PR이 없어 커밋·리뷰 왕복 집계를 계산하지 않는다."
     else
       "- 머지 \($merged | length)건 집계",
       "  - **커밋 전체**: 중앙값 \([$merged[].commits_total] | median)건 · 평균 \([$merged[].commits_total] | mean | num1)건",
       "  - **수정 커밋(첫 리뷰 후)**: 중앙값 \(([$merged[] | select(.commits_after_first_review != null) | .commits_after_first_review] | median) // "—")건 · 평균 \((([$merged[] | select(.commits_after_first_review != null) | .commits_after_first_review] | mean) // "—") as $v | if ($v | type) == "number" then ($v | num1) else $v end)건",
       "  - **제출 리뷰**: 중앙값 \([$merged[].reviews_submitted] | median)건 · 평균 \([$merged[].reviews_submitted] | mean | num1)건",
       "  - **리뷰 스레드**: 중앙값 \([$merged[].review_threads] | median)건 · 평균 \([$merged[].review_threads] | mean | num1)건",
       "  - **대화 코멘트**: 중앙값 \([$merged[].conversation_comments] | median)건 · 평균 \([$merged[].conversation_comments] | mean | num1)건"
     end),
    "",
    "## ③ 열린 PR·이슈 수정 파일 겹침·참조 의존 관계",
    "",
    (if ($OP | length) == 0 then "- 열린 PR: 없음"
     else "- 열린 PR \($OP | length)건: \($OP | map(. as $p | "#\($p.number)\(if $p.draft then " (Draft)" else "" end)") | join(", "))" end),
    "- 열린 이슈(PR 제외) \($OI | length)건: \(if ($OI | length) > 0 then ($OI | map("#\(.number)") | join(", ")) else "없음" end)",
    "",
    "### 열린 PR별 수정 파일",
    "",
    (if ($OP | length) == 0 then "없음"
     else
       "| PR | 상태 | 수정 파일 |",
       "| --- | --- | --- |",
       ( $OP[] | "| #\(.number) | \(if .draft then "Draft" else "열림" end) | \(if (.files | length) > 0 then (.files | map("`\(.filename)` (\(.status))") | join(", ")) else "변경 파일 없음" end) |" )
     end),
    "",
    "### 열린 PR 쌍 파일 겹침",
    "",
    (($OP | length) as $n
     | if $n < 2 then "열린 PR이 \($n)건이라 비교할 PR 쌍이 없다."
       else
         ($n * ($n - 1) / 2) as $pairs
         | ($OP | overlap_pairs) as $ov
         | "비교한 열린 PR 쌍 \($pairs)개 · 파일이 겹치는 쌍 \($ov | length)개",
           "",
           (if ($ov | length) == 0 then "겹치는 쌍 없음"
            else
              "| PR A | PR B | 공통 파일 |",
              "| --- | --- | --- |",
              ($ov[] | "| #\(.a) | #\(.b) | \(.common | map("`\(.)`") | join(", ")) |")
            end)
       end),
    "",
    "### 참조·의존 관계 (열린 항목 본문·제목 기준)",
    "",
    ([ ($OP[] | {kind: "PR", number, title, body}) ] + [ ($OI[] | {kind: "이슈", number, title, body}) ]) as $items
    | ($items | map(.number)) as $open_set
    | [ $items[] | . as $it | (dep_lines) as $ds | $ds[] as $line | {number: $it.number, kind: $it.kind, line: ($line | gsub("^\\s+|\\s+$"; ""))} ] as $deps
    | [ $items[] | . as $it | (ref_lines) as $ls | $ls[] as $line | {number: $it.number, line: ($line | gsub("^\\s+|\\s+$"; ""))} ] as $refs
    | [ $items[] | . as $it | (title_refs) as $ts | $ts[] as $t | {number: $it.number, to: $t} ] as $trets
    | [ $items[] | . as $it | (body_refs) as $rs | $rs[] as $r | select($r != $it.number) | {number: $it.number, to: $r, is_open: (($open_set | index($r)) != null)} ] as $brefs
    | "- 명시적 의존 표기(`선행 의존:`·`차단:`·`비차단:`·`depends on`·`blocked by`): \($deps | length)건 \(if ($deps | length) > 0 then ($deps | map(. as $d | "#\($d.number): `\($d.line)`") | join(" / ")) else "— 아직 본문에 도입된 항목 없음" end)",
      "- 참조 표기(`Refs:`·`Closes:` 등): \($refs | length)건 \(if ($refs | length) > 0 then ($refs | map(. as $r | "#\($r.number): `\($r.line)`") | join(" / ")) else "— 없음" end)",
      "- 제목의 상위·방향 표기(`(#N 하위/방향)`): \($trets | length)건 \(if ($trets | length) > 0 then ($trets | map(. as $x | "#\($x.number) → #\($x.to) \(if ($open_set | index($x.to)) != null then "(열림)" else "(닫힘)" end)") | join(" / ")) else "— 없음" end)",
      "- 열린 항목끼리 본문 `#N` 참조: \($brefs | map(select(.is_open)) | length)쌍 \(if ($brefs | map(select(.is_open)) | length) > 0 then "— " + ($brefs | map(select(.is_open)) | group_by(.number) | map(. as $g | "#\($g[0].number) → \($g | map("#\(.to)") | join(", "))") | join(" · ")) else "" end)",
      "- 닫힌 번호 참조: \($brefs | map(select(.is_open | not)) | length)건 (참고)"
  ]
| .[]
