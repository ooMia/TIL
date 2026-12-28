# migrate-osec-to-openbao.nu — 평문 비노출 .osec → OpenBao KV v2 일괄 이관
#
# 실행 예 (cwd: ooMia/ops-infra 저장소 루트, Nushell 0.118.0):
#   nu <this-file> --init-json <data-root>/openbao-init.json
#
# 전제: 4-8 OIDC 연동까지 끝난 OpenBao(Sealed false) · nu_plugin_ops_secret 로드됨 ·
#       .osec 파일은 <user-home>/.config/nu-ops-secret (Windows: $env.USERPROFILE)
#
# 비노출 설계:
#   - 복호화 값은 `let val`에만 두고 print하지 않는다(결과 표는 name/ok/len/note 4열).
#   - --context 없이 복호화 실패 시 --context $name으로 재시도, 빈 값이면 쓰지 않는다.
#   - {value: <평문>} JSON을 stdin 파이프로만 bao kv put에 보낸다(argv·env에 없음).
#   - bao 출력은 complete로 흡수하고 exit_code만 남긴다.
def main [
  --init-json: path                       # 4-4에서 저장한 openbao-init.json (root_token 사용)
  --env-file: path = "deploy/security-plane/.env"
  --compose-file: path = "deploy/security-plane/compose.yaml"
  --profile: string = "tunnel"            # 4-6에서 --profile tunnel로 띄운 상태
  --osec-dir: path = ""                   # 비우면 <home>/.config/nu-ops-secret
] {
  let root = (open $init_json).root_token
  let dir = (if ($osec_dir | is-empty) {
    let home = (if "USERPROFILE" in $env { $env.USERPROFILE } else { $env.HOME })
    $home | path join ".config" "nu-ops-secret"
  } else { $osec_dir })
  let files = (ls $dir | where {|f| $f.name | str ends-with ".osec"} | sort-by name)
  let results = ($files | each {|f|
    let name = ($f.name | path parse | get stem)
    let raw = (open --raw $f.name)
    let val = (try { $raw | ops-secret decrypt --utf8 } catch { try { $raw | ops-secret decrypt --utf8 --context $name } catch { "" } })
    if ($val | is-empty) {
      {name: $name, ok: false, len: 0, note: "decrypt_failed"}
    } else {
      let payload = ({value: $val} | to json -r)
      let r = ($payload | docker compose --env-file $env_file -f $compose_file --profile $profile exec -T -e $"BAO_TOKEN=($root)" openbao bao kv put -mount=secret $"security-plane/($name)" - | complete)
      {name: $name, ok: ($r.exit_code == 0), len: ($val | str length), note: (if $r.exit_code == 0 { "ok" } else { "put_failed" })}
    }
  })
  print $"migrated=(($results | where ok).name | length)/($results | length)"
  $results | select name ok len note
}
