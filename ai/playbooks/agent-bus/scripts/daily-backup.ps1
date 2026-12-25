# agent-bus DB 일일 백업(Windows, PowerShell 7): VM에서 온라인 스냅샷 -> SSH로 수신 -> 해시 검증 -> 최신 Keep개만 유지
# 비밀값 없음. SSH 접속은 ~/.ssh/config 의 Host 별칭을 그대로 쓴다. 결과는 Dir 의 backup.log 에 남긴다.
# 지원 OS: Windows. 다른 OS에서는 폴더를 만들거나 SSH로 접속하기 전에 멈춘다.
# 종료 코드: 0 성공, 1 실패, 3 비지원 OS
param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]*$')][string]$SshHost,
    [Parameter(Mandatory)][string]$Dir,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]*$')][string]$Container = 'agent-bus-agent-bus-1',
    [ValidateRange(1, 3650)][int]$Keep = 14
)
# Windows PowerShell 5.1에는 $IsWindows가 없다. PSEdition을 먼저 봐서 그 변수를 읽지 않게 한다.
if ($PSVersionTable.PSEdition -eq 'Core' -and -not $IsWindows) { [Console]::Error.WriteLine('Unsupported OS. Supported: Windows 11 with PowerShell 7 or Windows PowerShell 5.1. Run this backup on the Windows PC that keeps the backups.'); exit 3 }
$ErrorActionPreference = 'Stop'
$log = Join-Path $Dir 'backup.log'
function Write-Log($m) { Add-Content -LiteralPath $log -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" -Encoding utf8 }
$remote = @"
import sqlite3,os,base64,hashlib,json
p=os.environ.get("BUS_DB_PATH","/data/bus.sqlite3")
s=sqlite3.connect("file:"+p+"?mode=ro",uri=True,timeout=10); m=sqlite3.connect(":memory:"); s.backup(m)
c=m.execute("pragma quick_check").fetchone()[0]; b=m.serialize()
n=lambda t: m.execute("select count(*) from "+t).fetchone()[0]
print(json.dumps({"check":c,"sha":hashlib.sha256(b).hexdigest(),"threads":n("threads"),"messages":n("messages")}))
print(base64.b64encode(b).decode())
"@ -replace "`r", ''
$tmp = $null
try {
    New-Item -ItemType Directory -Force $Dir | Out-Null
    # PowerShell 파이프는 줄바꿈을 CRLF로 바꿀 수 있어 코드와 데이터를 모두 base64로 옮긴다.
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($remote))
    $errFile = [IO.Path]::GetTempFileName()
    $out = @(ssh -n -o BatchMode=yes -o ConnectTimeout=40 -o StrictHostKeyChecking=yes $SshHost "echo $b64 | base64 -d | docker exec -i $Container python3 -" 2>$errFile)
    $rc = $LASTEXITCODE
    $err = "$(Get-Content -Raw $errFile)".Trim(); Remove-Item $errFile
    if ($rc -ne 0 -or $out.Count -lt 2) { throw "ssh rc=$rc $($err.Substring(0, [math]::Min(300, $err.Length)))" }
    $i = $out[0] | ConvertFrom-Json
    if ($i.check -ne 'ok') { throw "quick_check=$($i.check)" }
    $bytes = [Convert]::FromBase64String($out[1])
    $name = "bus-$(Get-Date -Format 'yyyyMMdd-HHmm').sqlite3"
    $dest = Join-Path $Dir $name
    if (Test-Path -LiteralPath $dest) { throw "already exists: $name" }
    $tmp = "$dest.partial"
    [IO.File]::WriteAllBytes($tmp, $bytes)
    if ((Get-FileHash -LiteralPath $tmp -Algorithm SHA256).Hash -ne $i.sha) { throw 'sha256 mismatch' }
    Move-Item -LiteralPath $tmp -Destination $dest
    # 새 백업이 검증된 뒤에만, 이름 형식이 정확히 맞는 오래된 백업만 삭제한다.
    $old = @(Get-ChildItem -LiteralPath $Dir -File | Where-Object Name -match '^bus-\d{8}-\d{4}\.sqlite3$' | Sort-Object Name -Descending | Select-Object -Skip $Keep)
    $old | Remove-Item -Confirm:$false
    Write-Log "OK $name bytes=$($bytes.Length) sha256=$($i.sha.Substring(0, 12)) quick_check=ok threads=$($i.threads) messages=$($i.messages) removed=$($old.Count)"
    exit 0
} catch {
    if ($tmp -and (Test-Path -LiteralPath $tmp)) { Remove-Item -LiteralPath $tmp -Confirm:$false }
    try { Write-Log "FAIL $($_.Exception.Message)" } catch {}
    exit 1
}
