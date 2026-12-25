#Requires -Version 5.1
<#
.SYNOPSIS
  Windows GCP gcloud + OpenSSH + GitHub Actions secrets bootstrap checklist.

.DESCRIPTION
  Checks the four bootstrap steps for deploying to a GCP VM from Windows:
    1. gcloud CLI present and project/region/zone configured
    2. OpenSSH .ssh permissions (Bad owner or permissions) with optional repair
    3. ed25519 deploy key present (public key path only; private key is never read or printed)
    4. gh CLI present and gh secret set commands printed

  Safe defaults:
    - Without -FixSshConfig this script never changes ACLs.
    - With -DryRun it makes no gcloud config changes and no ACL changes.
    - It never creates keys, never uploads secrets, and never prints private key contents.

  Supported OS: Windows 11 (Windows PowerShell 5.1 or PowerShell 7).
  Exit codes: 0 OK, 1 missing tools or failed checks, 3 unsupported OS (stops before any check or change).

.PARAMETER DryRun
  Show planned actions and commands only. No gcloud config changes and no takeown/icacls.

.PARAMETER ProjectId
  GCP project ID for "gcloud config set project". Leave empty to show the current value.

.PARAMETER Region
  Default Compute region, for example asia-northeast3.

.PARAMETER Zone
  Zone where the target VM actually lives, for example asia-northeast3-a.

.PARAMETER KeyPath
  Private key path. Default: $env:USERPROFILE\.ssh\id_ed25519_deploy

.PARAMETER Repo
  GitHub repository in OWNER/REPO format. Used only in printed gh commands.

.PARAMETER SshHost
  VM public IP or hostname. Used only in printed SSH commands.

.PARAMETER SshUser
  Linux username on the VM. Also used as the public key comment.

.PARAMETER FixSshConfig
  Run takeown + icacls to repair owner/ACL of the .ssh folder and key file.
  Run from an Administrator PowerShell. Ignored when -DryRun is set.

.EXAMPLE
  .\bootstrap_windows_deploy.ps1 -DryRun -ProjectId "<PROJECT_ID>" -Region "<REGION>" -Zone "<VM_ZONE>" -Repo "<OWNER>/<REPO>" -SshHost "<VM_PUBLIC_IP>" -SshUser "<SSH_USER>"
#>
[CmdletBinding()]
param(
    [switch]$DryRun,

    [ValidatePattern('^$|^[a-z][a-z0-9-]{4,28}[a-z0-9]$')]
    [string]$ProjectId = '',

    [ValidatePattern('^$|^[a-z]+-[a-z]+[0-9]+$')]
    [string]$Region = '',

    [ValidatePattern('^$|^[a-z]+-[a-z]+[0-9]+-[a-z]$')]
    [string]$Zone = '',

    [ValidateNotNullOrEmpty()]
    [ValidatePattern('^[A-Za-z]:\\|^\\\\|^/')]
    [string]$KeyPath = "$env:USERPROFILE\.ssh\id_ed25519_deploy",

    [ValidatePattern('^$|^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$')]
    [string]$Repo = '',

    [ValidatePattern('^$|^[A-Za-z0-9.-]+$')]
    [string]$SshHost = '',

    [ValidatePattern('^$|^[a-z_][a-z0-9_-]*$')]
    [string]$SshUser = '',

    [switch]$FixSshConfig
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Windows PowerShell 5.1 has no $IsWindows. Testing PSEdition first keeps StrictMode from reading it there.
if ($PSVersionTable.PSEdition -eq 'Core' -and -not $IsWindows) { [Console]::Error.WriteLine('Unsupported OS. Supported: Windows 11 with Windows PowerShell 5.1 or PowerShell 7. Run this script on the Windows PC you deploy from.'); exit 3 }

$script:FailureCount = 0

function Write-Section {
    param([Parameter(Mandatory = $true)][string]$Title)
    Write-Host ''
    Write-Host ('== ' + $Title + ' ==')
}

function Test-ToolExists {
    param([Parameter(Mandatory = $true)][string]$Name)
    $command = Get-Command -Name $Name -ErrorAction SilentlyContinue
    if ($null -eq $command) {
        Write-Host ('[MISSING] ' + $Name + ' was not found in PATH.')
        $script:FailureCount++
        return $false
    }
    Write-Host ('[OK] ' + $Name + ': ' + $command.Source)
    return $true
}

function Invoke-NativeCapture {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$NativeArgs
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $FilePath @NativeArgs 2>&1 | Out-String
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    return [pscustomobject]@{ ExitCode = $exitCode; Output = $output.Trim() }
}

function Write-PlannedStep {
    param([Parameter(Mandatory = $true)][string]$Command)
    if ($DryRun) {
        Write-Host ('[dry-run] ' + $Command)
    } else {
        Write-Host ('[run] ' + $Command)
    }
}

function Write-CommandHint {
    param([Parameter(Mandatory = $true)][string]$Command)
    Write-Host ('  $ ' + $Command)
}

function Repair-SshPermissions {
    param(
        [Parameter(Mandatory = $true)][string]$SshDir,
        [Parameter(Mandatory = $true)][string]$KeyFile
    )
    $principal = $env:USERNAME

    Write-Host ('[run] takeown /f "' + $SshDir + '" /r /d y')
    $takeownResult = Invoke-NativeCapture -FilePath 'takeown' -NativeArgs @('/f', $SshDir, '/r', '/d', 'y')
    if ($takeownResult.ExitCode -ne 0) {
        Write-Host '[WARN] takeown failed. Run PowerShell as Administrator and retry.'
        $script:FailureCount++
    }

    $folderGrant = $principal + ':(OI)(CI)F'
    Write-Host ('[run] icacls "' + $SshDir + '" /inheritance:r /grant:r "' + $folderGrant + '" /T')
    $folderResult = Invoke-NativeCapture -FilePath 'icacls' -NativeArgs @($SshDir, '/inheritance:r', '/grant:r', $folderGrant, '/T')
    if ($folderResult.ExitCode -ne 0) {
        Write-Host '[WARN] icacls on the .ssh folder failed.'
        $script:FailureCount++
    }

    if (Test-Path -LiteralPath $KeyFile) {
        $keyGrant = $principal + ':R'
        Write-Host ('[run] icacls "' + $KeyFile + '" /inheritance:r /grant:r "' + $keyGrant + '"')
        $keyResult = Invoke-NativeCapture -FilePath 'icacls' -NativeArgs @($KeyFile, '/inheritance:r', '/grant:r', $keyGrant)
        if ($keyResult.ExitCode -ne 0) {
            Write-Host '[WARN] icacls on the private key failed.'
            $script:FailureCount++
        }
    } else {
        Write-Host '[INFO] Key file not found yet; key ACL step skipped.'
    }
}

# --- Step 1: gcloud -----------------------------------------------------------
Write-Section 'Step 1: gcloud CLI, project, region, zone'
$hasGcloud = Test-ToolExists -Name 'gcloud'
if ($hasGcloud) {
    $projectResult = Invoke-NativeCapture -FilePath 'gcloud' -NativeArgs @('config', 'get-value', 'project')
    $regionResult = Invoke-NativeCapture -FilePath 'gcloud' -NativeArgs @('config', 'get-value', 'compute/region')
    $zoneResult = Invoke-NativeCapture -FilePath 'gcloud' -NativeArgs @('config', 'get-value', 'compute/zone')
    Write-Host ('Current project: ' + $projectResult.Output)
    Write-Host ('Current region:  ' + $regionResult.Output)
    Write-Host ('Current zone:    ' + $zoneResult.Output)

    if ($ProjectId) {
        Write-PlannedStep -Command ('gcloud config set project ' + $ProjectId)
        if (-not $DryRun) {
            $result = Invoke-NativeCapture -FilePath 'gcloud' -NativeArgs @('config', 'set', 'project', $ProjectId)
            if ($result.ExitCode -ne 0) {
                Write-Host ('[WARN] Could not set gcloud project: ' + $result.Output)
                $script:FailureCount++
            }
        }
    } else {
        Write-Host '[INFO] Pass -ProjectId to set the project, or run: gcloud config set project <PROJECT_ID>'
    }

    if ($Region) {
        Write-PlannedStep -Command ('gcloud config set compute/region ' + $Region)
        if (-not $DryRun) {
            $result = Invoke-NativeCapture -FilePath 'gcloud' -NativeArgs @('config', 'set', 'compute/region', $Region)
            if ($result.ExitCode -ne 0) {
                Write-Host ('[WARN] Could not set gcloud compute/region: ' + $result.Output)
                $script:FailureCount++
            }
        }
    } else {
        Write-Host '[INFO] Pass -Region to set the default region, or run: gcloud config set compute/region <REGION>'
    }

    if ($Zone) {
        Write-PlannedStep -Command ('gcloud config set compute/zone ' + $Zone)
        if (-not $DryRun) {
            $result = Invoke-NativeCapture -FilePath 'gcloud' -NativeArgs @('config', 'set', 'compute/zone', $Zone)
            if ($result.ExitCode -ne 0) {
                Write-Host ('[WARN] Could not set gcloud compute/zone: ' + $result.Output)
                $script:FailureCount++
            }
        }
    } else {
        Write-Host '[INFO] Pass -Zone to set the default zone, or run: gcloud config set compute/zone <ZONE>'
    }

    Write-Host '[CAUTION] The default zone can differ from the VM zone.'
    Write-Host '[CAUTION] Always pass --zone=<VM_ZONE> to gcloud compute commands.'
    Write-Host 'Check the VM zone and external IP with:'
    Write-CommandHint 'gcloud compute instances list --format="table(name,zone,networkInterfaces[0].accessConfigs[0].natIP,status)"'
} else {
    Write-Host '[INFO] Install the Google Cloud CLI, then open a new terminal.'
    Write-Host '  https://cloud.google.com/sdk/docs/install'
}

# --- Step 2: OpenSSH .ssh permissions ----------------------------------------
Write-Section 'Step 2: OpenSSH .ssh permissions'
$hasSsh = Test-ToolExists -Name 'ssh'
$sshDir = Join-Path $env:USERPROFILE '.ssh'
$sshConfig = Join-Path $sshDir 'config'
Write-Host ('Windows user: ' + $env:USERNAME)
Write-Host ('SSH directory: ' + $sshDir)
if (Test-Path -LiteralPath $sshConfig) {
    Write-Host '[OK] .ssh\config exists.'
} else {
    Write-Host '[INFO] .ssh\config does not exist yet. It will be created when you add a Host block.'
}
if ($FixSshConfig -and -not $DryRun) {
    Repair-SshPermissions -SshDir $sshDir -KeyFile $KeyPath
} elseif ($FixSshConfig -and $DryRun) {
    Write-Host '[dry-run] Would repair .ssh ownership and ACLs for the current user (takeown and icacls).'
} else {
    Write-Host '[INFO] If ssh reports "Bad owner or permissions" on .ssh\config, re-run with -FixSshConfig from an Administrator PowerShell.'
    Write-CommandHint 'icacls "$env:USERPROFILE\.ssh\config" /inheritance:r /grant:r "$($env:USERNAME):F"'
}

# --- Step 3: ed25519 deploy key ----------------------------------------------
Write-Section 'Step 3: ed25519 deploy key and SSH connection'
$hasKeygen = Test-ToolExists -Name 'ssh-keygen'
$pubKeyPath = $KeyPath + '.pub'
$userLabel = if ($SshUser) { $SshUser } else { '<SSH_USER>' }
$hostLabel = if ($SshHost) { $SshHost } else { '<VM_PUBLIC_IP>' }

if (Test-Path -LiteralPath $KeyPath) {
    Write-Host ('[OK] Private key exists: ' + $KeyPath + ' (contents are never displayed)')
} else {
    Write-Host '[MISSING] Private key not found. Generate it manually (press Enter twice for no passphrase):'
    Write-CommandHint ('ssh-keygen -t ed25519 -f "' + $KeyPath + '" -C ' + $userLabel)
}
if (Test-Path -LiteralPath $pubKeyPath) {
    Write-Host ('[OK] Public key path: ' + $pubKeyPath)
    Write-Host 'Register the public key with GCP. The trailing comment must match the Linux username (<SSH_USER>).'
    Write-Host 'Metadata line format: <SSH_USER>:ssh-ed25519 <PUBLIC_KEY_BLOB> <SSH_USER>'
    Write-CommandHint ('ssh-keygen -lf "' + $pubKeyPath + '"')
} else {
    Write-Host ('[INFO] Public key path (created next to the private key): ' + $pubKeyPath)
}
Write-Host 'Add a Host block to .ssh\config with IdentityFile, IdentitiesOnly yes, and StrictHostKeyChecking accept-new.'
Write-CommandHint ('ssh ' + $userLabel + '@' + $hostLabel + ' "whoami && hostname"')

# --- Step 4: GitHub Actions secrets ------------------------------------------
Write-Section 'Step 4: GitHub Actions secrets (gh secret set)'
$hasGh = Test-ToolExists -Name 'gh'
$repoLabel = if ($Repo) { $Repo } else { '<OWNER>/<REPO>' }
if ($hasGh) {
    $authResult = Invoke-NativeCapture -FilePath 'gh' -NativeArgs @('auth', 'status')
    if ($authResult.ExitCode -eq 0) {
        Write-Host '[OK] gh is authenticated.'
    } else {
        Write-Host '[WARN] gh is not authenticated. Run: gh auth login'
        $script:FailureCount++
    }
    Write-Host 'Register secrets with these commands (values are never printed by this script):'
    Write-CommandHint ('gh secret set GCP_GATEWAY_SSH_HOST --repo ' + $repoLabel + ' --body "' + $hostLabel + '"')
    Write-CommandHint ('gh secret set GCP_GATEWAY_SSH_USER --repo ' + $repoLabel + ' --body "' + $userLabel + '"')
    Write-CommandHint ('gh secret set GCP_GATEWAY_SSH_PRIVATE_KEY --repo ' + $repoLabel + '   (pipe the private key file through stdin)')
    Write-CommandHint ('gh secret list --repo ' + $repoLabel)
    Write-Host 'Fine-grained PAT (only if CI clones a private repo): restrict repository access and grant Contents: Read-only.'
} else {
    Write-Host '[INFO] Install GitHub CLI: https://cli.github.com/'
}

# --- Summary ------------------------------------------------------------------
Write-Section 'Summary'
if ($DryRun) {
    Write-Host 'Mode: dry-run. No gcloud config changes and no ACL changes were made.'
} else {
    Write-Host 'Mode: local checks. gcloud config and (with -FixSshConfig) .ssh ACLs may have been updated.'
}
Write-Host 'This script never creates keys, never uploads secrets, and never prints private key contents.'
if ($script:FailureCount -gt 0) {
    Write-Host ('Checks with missing tools or failures: ' + $script:FailureCount)
    exit 1
}
Write-Host 'Required tools found. Follow the printed commands to finish the remaining manual steps.'
exit 0
