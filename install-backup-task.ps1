# Optional. Creates the Windows scheduled task "claude-tracker-backup": every day at 13:00 it runs
#   pythonw tracker.py backup
# which copies this machine's data into machines/<id>/ of the clone ~/.claude/tracker-backup: the session files of
# every configured profile, the WSL files, the row comments, the old Notion rows, tracker-config.json and the safe
# part of tracker-machine.json (as machine-settings.json; never a token). It puts the phone view screenshot on the
# branch phone-view-<id>, commits the files it wrote and pushes to your own private repo (one rebase and retry when
# another machine pushed first, never forced). Windows stops a run after 10 minutes.
# If the laptop is off or asleep at 13:00, it runs at the next chance.
# First time:  .\install-backup-task.ps1 -Repo https://github.com/<you>/<your-private-repo>.git
# Later runs (the clone exists): .\install-backup-task.ps1   (replaces the task)
# Results go to ~/.claude/tracker.log ("backup: ..."). Remove: Unregister-ScheduledTask -TaskName claude-tracker-backup
param([string]$Repo)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$py = (Get-Command pythonw.exe).Source
$base = Join-Path $env:USERPROFILE ".claude"   # never CLAUDE_CONFIG_DIR: a resumed work session leaves it set
$clone = Join-Path $base "tracker-backup"   # where tracker.py backup looks (backup_dir)
if (-not (Test-Path (Join-Path $clone ".git"))) {
    if (-not $Repo) { throw "No backup clone at $clone. Create an empty PRIVATE repo, then run: .\install-backup-task.ps1 -Repo <its clone URL>" }
    git clone $Repo $clone
    if ($LASTEXITCODE -ne 0) { throw "git clone failed" }
} elseif ($Repo) {
    $origin = git -C $clone remote get-url origin
    $norm = { param($u) ($u.Trim() -replace '/+$', '' -replace '\.git$', '').ToLower() }
    if ((& $norm $origin) -ne (& $norm $Repo)) { throw "$clone already backs up to $origin, not $Repo. Change it with: git -C `"$clone`" remote set-url origin $Repo" }
}
$action = New-ScheduledTaskAction -Execute $py -Argument "`"$here\tracker.py`" backup" -WorkingDirectory $here
$trigger = New-ScheduledTaskTrigger -Daily -At 13:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName claude-tracker-backup -Action $action -Trigger $trigger -Settings $settings `
    -Description "Backs up the Claude session tracker files to your private backup repo" -Force |
    Select-Object TaskName, State
# One backup now, in this window, so a missing Git identity or login shows up today, not in the log days later.
python "$here\tracker.py" backup
