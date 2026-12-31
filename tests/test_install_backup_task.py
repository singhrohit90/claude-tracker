"""Tests for install-backup-task.ps1 (phase 6, OQ5): the daily backup task gets a 10-minute time limit.
Run: python -m unittest discover -s tests -p "test_install_backup_task.py"

The real install-backup-task.ps1 runs in Windows PowerShell with every ScheduledTasks command it reaches
(New-ScheduledTaskAction, New-ScheduledTaskTrigger, New-ScheduledTaskSettingsSet, Register-ScheduledTask),
Get-Command, git and python replaced by stub functions that record their arguments, and module autoloading switched
off, so the real ScheduledTasks module cannot load: no real task is registered, changed or read, and no real backup or
git command runs. USERPROFILE, HOME, CLAUDE_CONFIG_DIR and TRACKER_HOME point into a temp folder. The class skips off
Windows, without powershell.exe, in an elevated window and when Group Policy blocks .ps1 files (the conditions of
tests/test_install_hub.py), so a WSL run skips it. All names are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "install-backup-task.ps1")
POWERSHELL = shutil.which("powershell.exe") if os.name == "nt" else None   # WSL finds it through interop
ELEVATED = False
if os.name == "nt":
    import ctypes
    ELEVATED = bool(ctypes.windll.shell32.IsUserAnAdmin())

TASK = "claude-tracker-backup"
STUBBED = ["Get-Command", "git", "python", "New-ScheduledTaskAction", "New-ScheduledTaskTrigger",
           "New-ScheduledTaskSettingsSet", "Register-ScheduledTask"]

# The harness (ASCII only: Windows PowerShell 5.1 reads a -File script without a BOM as ANSI).
HARNESS = r"""
$ErrorActionPreference = 'Stop'
Import-Module Microsoft.PowerShell.Management, Microsoft.PowerShell.Utility
$global:PSModuleAutoLoadingPreference = 'None'
$global:BTDir = $env:BACKUPTEST_DIR
$global:BTUtf8 = New-Object System.Text.UTF8Encoding($false)

function global:BT-Read([string]$Name) {
    [IO.File]::ReadAllText((Join-Path $global:BTDir $Name), $global:BTUtf8)
}
function global:BT-State { ConvertFrom-Json (BT-Read 'state.json') }
function global:BT-Log([string]$Cmd, $Data) {
    $line = ConvertTo-Json -Compress -Depth 4 -InputObject ([ordered]@{ cmd = $Cmd; args = $Data })
    [IO.File]::AppendAllText((Join-Path $global:BTDir 'calls.jsonl'), $line + "`n", $global:BTUtf8)
}

function global:Get-Command {
    [CmdletBinding()]
    param([Parameter(Position = 0)][string]$Name)
    BT-Log 'Get-Command' ([ordered]@{ Name = $Name })
    [pscustomobject]@{ Name = $Name; Source = (Join-Path $global:BTDir 'pythonw.exe') }
}
function global:git {
    BT-Log 'git' ([ordered]@{ argv = @($args | ForEach-Object { [string]$_ }) })
    $global:LASTEXITCODE = 0
    if ($args -contains 'get-url') { [string](BT-State).origin }
}
function global:python {
    BT-Log 'python' ([ordered]@{ argv = @($args | ForEach-Object { [string]$_ }) })
    $global:LASTEXITCODE = 0
    'backup: stub'
}
function global:New-ScheduledTaskAction {
    [CmdletBinding()]
    param([string]$Execute, [string]$Argument, [string]$WorkingDirectory)
    BT-Log 'New-ScheduledTaskAction' ([ordered]@{ Execute = $Execute; Argument = $Argument; WorkingDirectory = $WorkingDirectory })
    [pscustomobject]@{ Execute = $Execute; Argument = $Argument; WorkingDirectory = $WorkingDirectory }
}
function global:New-ScheduledTaskTrigger {
    [CmdletBinding()]
    param([switch]$Daily, $At)
    BT-Log 'New-ScheduledTaskTrigger' ([ordered]@{ Daily = [bool]$Daily; At = [string]$At })
    [pscustomobject]@{ Daily = [bool]$Daily; At = [string]$At }
}
function global:New-ScheduledTaskSettingsSet {
    [CmdletBinding()]
    param([switch]$StartWhenAvailable, [switch]$AllowStartIfOnBatteries, [switch]$DontStopIfGoingOnBatteries,
          [TimeSpan]$ExecutionTimeLimit)
    BT-Log 'New-ScheduledTaskSettingsSet' ([ordered]@{
        StartWhenAvailable = [bool]$StartWhenAvailable; AllowStartIfOnBatteries = [bool]$AllowStartIfOnBatteries
        DontStopIfGoingOnBatteries = [bool]$DontStopIfGoingOnBatteries
        ExecutionTimeLimit = [int]$ExecutionTimeLimit.TotalSeconds })
    [pscustomobject]@{ ExecutionTimeLimit = $ExecutionTimeLimit }
}
function global:Register-ScheduledTask {
    [CmdletBinding()]
    param([string]$TaskName, $Action, $Trigger, $Settings, [string]$Description, [switch]$Force)
    BT-Log 'Register-ScheduledTask' ([ordered]@{
        TaskName = $TaskName; Force = [bool]$Force; Execute = [string]$Action.Execute
        Argument = [string]$Action.Argument; WorkingDirectory = [string]$Action.WorkingDirectory
        Daily = [bool]$Trigger.Daily; At = [string]$Trigger.At
        ExecutionTimeLimit = [int]$Settings.ExecutionTimeLimit.TotalSeconds })
    [pscustomobject]@{ TaskName = $TaskName; State = 'Ready' }
}

if ($env:BACKUPTEST_PROBE -eq '1') {
    foreach ($n in @('Get-Command', 'git', 'python', 'New-ScheduledTaskAction', 'New-ScheduledTaskTrigger',
                     'New-ScheduledTaskSettingsSet', 'Register-ScheduledTask')) {
        $c = Microsoft.PowerShell.Core\Get-Command $n -ErrorAction SilentlyContinue | Select-Object -First 1
        Write-Output ("STUB {0} {1}" -f $n, $c.CommandType)
    }
    try { Get-ScheduledTask -ErrorAction Stop | Out-Null; Write-Output 'REAL CMDLET RAN' }
    catch { Write-Output ("BLOCKED " + $_.FullyQualifiedErrorId) }
    exit 0
}

$a = ConvertFrom-Json (BT-Read 'args.json')
$params = @{}
foreach ($p in $a.PSObject.Properties) {
    if ($p.Name -eq 'Repo') { $params['Repo'] = [string]$p.Value }
}
$code = 0
try { & $env:BACKUPTEST_SCRIPT @params; $code = 0 }
catch { [Console]::Error.WriteLine("HARNESS: " + $_.Exception.Message); $code = 99 }
exit $code
"""


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


@unittest.skipUnless(POWERSHELL, "install-backup-task.ps1 runs in Windows PowerShell: needs Windows and powershell.exe")
@unittest.skipIf(ELEVATED, "run these tests from a window that is not elevated: a missed stub must not be able to "
                           "change a real scheduled task")
class TaskScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        self.stub = os.path.join(self.root, "stub")
        self.elsewhere = os.path.join(self.root, "elsewhere")
        root = os.path.normcase(os.path.abspath(self.root))
        for d in (self.home, self.stub, self.elsewhere):
            os.makedirs(d)
            self.assertEqual(os.path.commonpath([os.path.normcase(os.path.abspath(d)), root]), root, d)
        self.clone = os.path.join(self.home, "tracker-backup")

    def env(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP", "TRACKER_PORT", "PYTHONPATH")}
        env["HOME"] = env["USERPROFILE"] = self.root
        env["CLAUDE_CONFIG_DIR"] = env["TRACKER_HOME"] = self.home
        env["BACKUPTEST_DIR"] = self.stub
        env["BACKUPTEST_SCRIPT"] = SCRIPT
        return env

    def write_stub(self, name, text):
        with open(os.path.join(self.stub, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def run_ps(self, args=None, origin="", probe=False):
        self.write_stub("args.json", json.dumps(args or {}))
        self.write_stub("state.json", json.dumps({"origin": origin}))
        calls_file = os.path.join(self.stub, "calls.jsonl")
        if os.path.exists(calls_file):
            os.remove(calls_file)
        harness = os.path.join(self.stub, "harness.ps1")
        self.write_stub("harness.ps1", HARNESS)
        env = self.env()
        if probe:
            env["BACKUPTEST_PROBE"] = "1"
        p = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            harness], cwd=self.elsewhere, env=env, capture_output=True, encoding="utf-8",
                           errors="replace", timeout=120)
        if ("running scripts is disabled" in p.stdout + p.stderr
                or "is not digitally signed" in p.stdout + p.stderr):
            self.skipTest("Group Policy sets an execution policy that blocks .ps1 files")
        calls = []
        if os.path.exists(calls_file):
            with open(calls_file, encoding="utf-8-sig") as f:
                calls = [json.loads(line) for line in f if line.strip()]
        return types.SimpleNamespace(code=p.returncode, out=p.stdout, err=p.stderr, calls=calls,
                                     lines=[ln.strip() for ln in p.stdout.splitlines() if ln.strip()])

    @staticmethod
    def of(r, cmd):
        return [c["args"] for c in r.calls if c["cmd"] == cmd]

    def test_registers_the_daily_task_with_a_10_minute_limit_and_runs_one_backup(self):
        with open(SCRIPT, "rb") as f:
            f.read().decode("ascii")   # Windows PowerShell 5.1 reads a -File script without a BOM as ANSI
        os.makedirs(os.path.join(self.clone, ".git"))
        r = self.run_ps()
        self.assertEqual(r.code, 0, r.err)
        self.assertNotIn("HARNESS:", r.err)
        reg = self.of(r, "Register-ScheduledTask")
        self.assertEqual(len(reg), 1, r.calls)
        settings = self.of(r, "New-ScheduledTaskSettingsSet")
        self.assertEqual(len(settings), 1, r.calls)
        self.assertEqual(settings[0]["ExecutionTimeLimit"], 600)   # 10 minutes
        self.assertEqual(reg[0]["ExecutionTimeLimit"], 600)
        self.assertEqual(reg[0]["TaskName"], TASK)
        self.assertTrue(reg[0]["Force"])
        self.assertTrue(settings[0]["StartWhenAvailable"])
        trigger = self.of(r, "New-ScheduledTaskTrigger")
        self.assertEqual(len(trigger), 1, r.calls)
        self.assertTrue(trigger[0]["Daily"])
        self.assertEqual(trigger[0]["At"], "13:00")
        self.assertTrue(reg[0]["Daily"])
        self.assertEqual(reg[0]["At"], "13:00")
        stub_py = os.path.join(self.stub, "pythonw.exe")
        tracker_py = os.path.join(ROOT, "tracker.py")
        self.assertTrue(same(reg[0]["Execute"], stub_py), reg[0]["Execute"])
        self.assertIn(tracker_py, reg[0]["Argument"])
        self.assertTrue(reg[0]["Argument"].endswith(" backup"), reg[0]["Argument"])
        self.assertTrue(same(reg[0]["WorkingDirectory"], ROOT), reg[0]["WorkingDirectory"])
        py = self.of(r, "python")
        self.assertEqual(len(py), 1, r.calls)
        self.assertEqual(len(py[0]["argv"]), 2, py[0])
        self.assertTrue(same(py[0]["argv"][0], tracker_py), py[0])
        self.assertEqual(py[0]["argv"][1], "backup")
        self.assertEqual(self.of(r, "git"), [])
        self.assertFalse(os.path.exists(os.path.join(self.home, "tracker.log")))

    def test_harness_reaches_no_real_scheduled_task_cmdlet(self):
        r = self.run_ps(probe=True)
        self.assertEqual(r.code, 0, r.err)
        for name in STUBBED:
            self.assertIn(f"STUB {name} Function", r.lines)
        self.assertTrue([ln for ln in r.lines if ln.startswith("BLOCKED ") and "CommandNotFoundException" in ln],
                        r.lines)
        self.assertNotIn("REAL CMDLET RAN", r.lines)

    def test_no_clone_and_no_repo_registers_nothing(self):
        r = self.run_ps()
        self.assertNotEqual(r.code, 0)
        self.assertIn("No backup clone at", r.err)
        self.assertEqual(self.of(r, "Register-ScheduledTask"), [])
        self.assertEqual(self.of(r, "python"), [])

    def test_a_clone_of_another_repo_registers_nothing(self):
        os.makedirs(os.path.join(self.clone, ".git"))
        r = self.run_ps({"Repo": "https://example.invalid/b.git"}, origin="https://example.invalid/a.git")
        self.assertNotEqual(r.code, 0)
        self.assertIn("already backs up to", r.err)
        self.assertEqual(self.of(r, "Register-ScheduledTask"), [])
        self.assertEqual(self.of(r, "python"), [])


if __name__ == "__main__":
    unittest.main()
