# agent-bus 토큰 도구의 Nushell 얇은 UX 래퍼. 핵심 로직은 token_ctl.py(Python 3.12 stdlib)에 있다.
# OS 비밀 저장소 어댑터(DPAPI 등)는 하드코딩하지 않고 환경 변수로 주입한다:
#   BUS_TOKEN_SAVE_CMD  e.g. 'powershell -NoProfile -File <HOME>/.config/bus-token/dpapi-save.ps1'
#   BUS_TOKEN_READ_CMD  e.g. 'powershell -NoProfile -File <HOME>/.config/bus-token/dpapi-read.ps1'
#   BUS_SSH_CMD         e.g. 'gcloud compute ssh <VM_NAME> --zone <ZONE> --tunnel-through-iap --command'
#   BUS_ENV_FILE        선택: 원격 .env 정확한 경로 (생략 시 정확 일치 자동 탐색)
#   BUS_URL             e.g. 'https://bus.example.com'   /   BUS_PYTHON: 선택 (기본 'python')
# 다른 OS 예: 'pass insert -m agent-bus/<name>' / 'pass show agent-bus/<name> | head -n 1'

def _token_ctl [] { path self | path dirname | path join "token_ctl.py" }

export def "bus-token add" [
  name: string
  --scopes: string = "read,write"
  --bus-url: string = ""
  --ssh-cmd: string = ""
  --env-file: string = ""
  --save-cmd: string = ""
  --dry-run
] {
  let script = (_token_ctl)
  let py = ($env.BUS_PYTHON? | default "python")
  let u = if ($bus_url | is-not-empty) { $bus_url } else { ($env.BUS_URL? | default "") }
  let s = if ($ssh_cmd | is-not-empty) { $ssh_cmd } else { ($env.BUS_SSH_CMD? | default "") }
  let e = if ($env_file | is-not-empty) { $env_file } else { ($env.BUS_ENV_FILE? | default "") }
  let k = if ($save_cmd | is-not-empty) { $save_cmd } else { ($env.BUS_TOKEN_SAVE_CMD? | default "") }
  let r = ($env.BUS_TOKEN_READ_CMD? | default "")
  mut args = [
    $script "add" "--name" $name "--scopes" $scopes
    "--bus-url" $u "--ssh-cmd" $s "--env-file" $e
    "--save-cmd" $k "--read-cmd" $r
  ]
  if $dry_run { $args = ($args | append "--dry-run") }
  ^$py ...$args
}

export def "bus-token hash" [] {
  let script = (_token_ctl)
  let py = ($env.BUS_PYTHON? | default "python")
  let r = ($env.BUS_TOKEN_READ_CMD? | default "")
  if ($r | is-not-empty) {
    ^$py $script "hash" "--read-cmd" $r
  } else {
    ^$py $script "hash"
  }
}
