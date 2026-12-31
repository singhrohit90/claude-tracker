"""Tests for install-hub.ps1 (plan 04-01: HUB-02, HUB-13, HUB-17).
Run: python -m unittest discover -s tests -p "test_install_hub.py"

The real install-hub.ps1 runs in Windows PowerShell with every firewall and network cmdlet and the admin check
replaced by stub functions and module autoloading switched off, so no real firewall or network cmdlet can run.
Each test has its own temp TRACKER_HOME, temp stub state and temp working folder; the child python's host name is
patched to office-laptop; no server is started. The classes skip off Windows, without powershell.exe and in an
elevated window.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "install-hub.ps1")
TRACKER = os.path.join(ROOT, "tracker.py")
POWERSHELL = shutil.which("powershell.exe") if os.name == "nt" else None   # WSL finds it through interop
ELEVATED = False
if os.name == "nt":
    import ctypes
    ELEVATED = bool(ctypes.windll.shell32.IsUserAnAdmin())

PORT = 47998
OTHER_PORT = 47997
RULE = "claude-tracker-hub"

ADMIN_LINE = "Run this in PowerShell as administrator:"
RESTART_LINE = "Turn hub mode on: on the tracker page choose Settings > Server > Restart server"
POLICY_LINE = ("Company policy may block local firewall rules on this machine: ask your IT team, or make another "
               "machine the hub.")
NO_PYTHON_LINE = "Python not found: install Python 3 and put python.exe on PATH, then run this again."
CONFLICT_LINE = "-Remove and -AddMachine cannot be used together."
USAGE_LINE = "usage: install-hub.ps1 [-AddMachine <label>] [-Port <n>] | install-hub.ps1 -Remove"
COMMA_LINE = ("A machine label cannot hold a comma: under powershell -File, -AddMachine \"a\",\"b\" arrives as the "
              'one label "a,b". Nothing was changed: the firewall rule was not touched.')
COMMA_HOW = ('Under -File give one label per run, or in an open PowerShell window run: '
             '& .\\install-hub.ps1 -AddMachine "a","b"')
HUB_OFF_LIST = "Hub mode: off (no machine added). Add one with: python tracker.py hub-serve --add-machine <label>"
SENDER = re.compile(r"^python tracker\.py hub --add http://office-laptop:(\d+) --token (\S+)$", re.M)
MUTATING = {"New-NetFirewallRule", "Remove-NetFirewallRule", "Set-NetFirewallRule", "Enable-NetFirewallRule",
            "Disable-NetFirewallRule", "Set-NetConnectionProfile"}
STUBBED = ["Test-HubAdmin", "Get-NetFirewallRule", "New-NetFirewallRule", "Remove-NetFirewallRule",
           "Set-NetFirewallRule", "Enable-NetFirewallRule", "Disable-NetFirewallRule", "Get-NetConnectionProfile",
           "Set-NetConnectionProfile", "Get-HubIdentityName", "Get-HubSessionUser", "Get-CimInstance", "Get-Process",
           "Invoke-CimMethod"]


def SUCCESS(port):
    return f"Firewall rule claude-tracker-hub: TCP {port}, Domain+Private, enabled"


def PORT_LINE(port, source):
    return f"Port: {port} ({source})"


def PUBLIC(name, alias):
    return (f'Your network "{name}" is Public: other machines cannot reach this hub on it. Mark it Private in '
            f'Windows Settings > Network > {alias} > Network profile type, or as administrator: '
            f'Set-NetConnectionProfile -InterfaceAlias "{alias}" -NetworkCategory Private')


def REFUSED(label):
    return (f"Machine label '{label}' not added: it is empty or holds a double quote, which PowerShell cannot pass "
            "to Python.")


def NOT_ADDED(label):
    return f'Machine "{label}" was not added (see the line above).'


def REMOVED(n):
    return f"Removed {n} firewall rule{'' if n == 1 else 's'} named claude-tracker-hub."


# sitecustomize.py for the child python: no output holds this machine's real name
HOOK = "import socket\nsocket.gethostname = lambda: 'office-laptop'\n"

# The harness (ASCII only: Windows PowerShell 5.1 reads a -File script without a BOM as ANSI).
HARNESS = r"""
$ErrorActionPreference = 'Stop'
Import-Module Microsoft.PowerShell.Management, Microsoft.PowerShell.Utility
$global:PSModuleAutoLoadingPreference = 'None'
$global:HTDir = $env:HUBTEST_DIR
$global:HTUtf8 = New-Object System.Text.UTF8Encoding($false)

function global:HT-Read([string]$Name) {
    [IO.File]::ReadAllText((Join-Path $global:HTDir $Name), $global:HTUtf8)
}
function global:HT-Write([string]$Name, [string]$Text) {
    [IO.File]::WriteAllText((Join-Path $global:HTDir $Name), $Text, $global:HTUtf8)
}
function global:HT-State { ConvertFrom-Json (HT-Read 'fw.json') }
function global:HT-Save($State) { HT-Write 'fw.json' (ConvertTo-Json -Depth 6 -InputObject $State) }
function global:HT-Log([string]$Cmd, $Bound) {
    $h = [ordered]@{}
    if ($Bound) {
        foreach ($k in $Bound.Keys) { $h[[string]$k] = (@($Bound[$k]) | ForEach-Object { [string]$_ }) -join ',' }
    }
    $line = ConvertTo-Json -Compress -InputObject ([ordered]@{ cmd = $Cmd; args = $h })
    [IO.File]::AppendAllText((Join-Path $global:HTDir 'calls.jsonl'), $line + "`n", $global:HTUtf8)
}
function global:HT-NotFound([string]$Name) {
    Write-Error -Message ("No MSFT_NetFirewallRule objects found with property 'DisplayName' equal to '" + $Name + "'.  Verify the value of the property and retry.") -Category ObjectNotFound -TargetObject $Name
}

function global:Test-HubAdmin {
    HT-Log 'Test-HubAdmin' $null
    [bool](HT-State).admin
}
function global:Get-HubIdentityName {
    HT-Log 'Get-HubIdentityName' $null
    [string](HT-State).identity
}
function global:Get-Process {
    [CmdletBinding()]
    param([int]$Id)
    HT-Log 'Get-Process' $PSBoundParameters
    $s = HT-State
    if ($s.process_throw) { throw 'Get-Process stub failure' }
    [pscustomobject]@{ Id = $Id; SessionId = [int]$s.my_session }
}
function global:Get-CimInstance {
    [CmdletBinding()]
    param([string]$Namespace, [string]$ClassName, [string]$Filter)
    HT-Log 'Get-CimInstance' $PSBoundParameters
    $s = HT-State
    if ($ClassName -eq 'FirewallProduct') {
        if ($s.products_throw) { throw 'Get-CimInstance FirewallProduct stub failure' }
        foreach ($n in @($s.products)) { [pscustomobject]@{ displayName = $n } }
        return
    }
    if ($s.cim_throw) { throw 'Get-CimInstance stub failure' }
    if ($ClassName -eq 'Win32_Process') {
        if ($s.explorer_none) { return }
        return [pscustomobject]@{ ProcessId = 4321; Filter = $Filter }
    }
    [pscustomobject]@{ UserName = $s.console_user }
}
function global:Invoke-CimMethod {
    [CmdletBinding()]
    param($InputObject, [string]$MethodName)
    HT-Log 'Invoke-CimMethod' $PSBoundParameters
    $s = HT-State
    if ($s.owner_throw) { throw 'Invoke-CimMethod stub failure' }
    [pscustomobject]@{ ReturnValue = [int]$s.owner_code; Domain = $s.owner_domain; User = $s.owner_user }
}
if (-not (HT-State).real_helper) {
    function global:Get-HubSessionUser {
        HT-Log 'Get-HubSessionUser' $null
        [string](HT-State).session_user
    }
}
function global:Get-NetFirewallRule {
    [CmdletBinding()]
    param([string[]]$DisplayName, [string]$PolicyStore)
    HT-Log 'Get-NetFirewallRule' $PSBoundParameters
    $s = HT-State
    $rules = @($s.rules)
    if ($PolicyStore -eq 'ActiveStore') {
        $rules = @($rules | Where-Object { -not ($_.PSObject.Properties['Active'] -and ([string]$_.Active) -eq 'False') })
    }
    if (-not $DisplayName) { return $rules }
    foreach ($n in $DisplayName) {
        $m = @($rules | Where-Object { $_.DisplayName -eq $n })
        if ($m.Count -eq 0) { HT-NotFound $n } else { $m }
    }
}
function global:New-NetFirewallRule {
    [CmdletBinding()]
    param([string]$DisplayName, [string]$Direction, [string]$Protocol, [string[]]$LocalPort, [string]$Action,
          [string[]]$Profile)
    HT-Log 'New-NetFirewallRule' $PSBoundParameters
    $s = HT-State
    $mode = [string]$s.new_mode
    if ($mode.StartsWith('throw:')) { throw $mode.Substring(6) }
    if ($mode -eq 'vanish') { return }
    $n = @($s.rules).Count + 1
    $r = [ordered]@{
        Name = "stub-$n"; DisplayName = $DisplayName; Direction = $Direction; Protocol = $Protocol
        LocalPort = ($LocalPort -join ','); Action = $Action; Profile = ($Profile -join ',')
        Enabled = 'True'; PrimaryStatus = 'OK'; Status = 'The rule was parsed successfully from the store. (65536)'
    }
    if ($mode -eq 'degraded') { $r['PrimaryStatus'] = 'Degraded'; $r['Status'] = 'The rule was parsed with errors.' }
    if ($mode -eq 'disabled') { $r['Enabled'] = 'False' }
    if ($mode -eq 'inactive') { $r['Active'] = 'False' }
    if ($mode -eq 'category_disabled') { $r['PrimaryStatus'] = 'Inactive'; $r['EnforcementStatus'] = 'CategoryDisabled' }
    if ($mode -eq 'inactive_other') { $r['PrimaryStatus'] = 'Inactive'; $r['EnforcementStatus'] = 'OtherReason' }
    $o = [pscustomobject]$r
    $s.rules = @($s.rules) + $o
    HT-Save $s
    $o
}
function global:Remove-NetFirewallRule {
    [CmdletBinding()]
    param([string[]]$DisplayName)
    HT-Log 'Remove-NetFirewallRule' $PSBoundParameters
    $s = HT-State
    if (([string]$s.remove_throws) -ne '') { throw ([string]$s.remove_throws) }
    foreach ($n in $DisplayName) {
        $keep = @(@($s.rules) | Where-Object { $_.DisplayName -ne $n })
        if ($keep.Count -eq @($s.rules).Count) { HT-NotFound $n }
        $s.rules = $keep
    }
    HT-Save $s
}
function global:Get-NetConnectionProfile {
    [CmdletBinding()]
    param()
    HT-Log 'Get-NetConnectionProfile' $PSBoundParameters
    $s = HT-State
    if ($s.profiles_throw) { throw 'Get-NetConnectionProfile stub failure' }
    @($s.profiles)
}
function global:Set-NetConnectionProfile {
    [CmdletBinding()] param([Parameter(ValueFromRemainingArguments = $true)]$Rest)
    HT-Log 'Set-NetConnectionProfile' $PSBoundParameters
}
function global:Set-NetFirewallRule {
    [CmdletBinding()] param([Parameter(ValueFromRemainingArguments = $true)]$Rest)
    HT-Log 'Set-NetFirewallRule' $PSBoundParameters
}
function global:Enable-NetFirewallRule {
    [CmdletBinding()] param([Parameter(ValueFromRemainingArguments = $true)]$Rest)
    HT-Log 'Enable-NetFirewallRule' $PSBoundParameters
}
function global:Disable-NetFirewallRule {
    [CmdletBinding()] param([Parameter(ValueFromRemainingArguments = $true)]$Rest)
    HT-Log 'Disable-NetFirewallRule' $PSBoundParameters
}

if ($env:HUBTEST_PROBE -eq '1') {
    foreach ($n in @('Test-HubAdmin', 'Get-NetFirewallRule', 'New-NetFirewallRule', 'Remove-NetFirewallRule',
                     'Set-NetFirewallRule', 'Enable-NetFirewallRule', 'Disable-NetFirewallRule',
                     'Get-NetConnectionProfile', 'Set-NetConnectionProfile', 'Get-HubIdentityName',
                     'Get-CimInstance', 'Get-HubSessionUser', 'Get-Process', 'Invoke-CimMethod')) {
        $c = Get-Command $n -ErrorAction SilentlyContinue
        Write-Output ("STUB {0} {1}" -f $n, $c.CommandType)
    }
    try { Get-NetFirewallProfile -ErrorAction Stop | Out-Null; Write-Output 'REAL CMDLET RAN' }
    catch { Write-Output ("BLOCKED " + $_.FullyQualifiedErrorId) }
    exit 0
}

$a = ConvertFrom-Json (HT-Read 'args.json')
$params = @{}
foreach ($p in $a.PSObject.Properties) {
    if ($p.Name -eq 'AddMachine') { $params['AddMachine'] = [string[]]@($p.Value) }
    elseif ($p.Name -eq 'Remove') { $params['Remove'] = [bool]$p.Value }
    else { $params[$p.Name] = $p.Value }
}
$code = 0
try { & $env:HUBTEST_SCRIPT @params; $code = $LASTEXITCODE }
catch { [Console]::Error.WriteLine("HARNESS: " + $_.Exception.Message); $code = 99 }
HT-Write 'after.json' (ConvertTo-Json -Compress -InputObject @{ TRACKER_PORT = $env:TRACKER_PORT })
exit $code
"""

DEFAULT_STATE = {
    "admin": True,
    "identity": "TESTPC\\worker",
    "session_user": "TESTPC\\worker",
    "console_user": "TESTPC\\someone-else",
    "real_helper": False,
    "my_session": 2,
    "owner_domain": "TESTPC",
    "owner_user": "worker",
    "owner_code": 0,
    "explorer_none": False,
    "owner_throw": False,
    "process_throw": False,
    "cim_throw": False,
    "products": [],
    "products_throw": False,
    "rules": [],
    "profiles": [{"Name": "HomeNet", "InterfaceAlias": "Ethernet", "NetworkCategory": "Private"}],
    "new_mode": "ok",
    "remove_throws": "",
    "profiles_throw": False,
}


def rule(name, port, profile="Any", keyname="old-1"):
    """A fixture rule as the stub holds it."""
    return {"Name": keyname, "DisplayName": name, "Direction": "Inbound", "Protocol": "TCP",
            "LocalPort": str(port), "Action": "Allow", "Profile": profile, "Enabled": "True",
            "PrimaryStatus": "OK", "Status": "The rule was parsed successfully from the store. (65536)"}


def sha(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


@unittest.skipUnless(POWERSHELL, "install-hub.ps1 runs in Windows PowerShell: needs Windows and powershell.exe")
@unittest.skipIf(ELEVATED, "run these tests from a window that is not elevated: a missed stub must not be able to "
                           "change the real firewall")
class HubScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        self.stub = os.path.join(self.root, "stub")
        self.elsewhere = os.path.join(self.root, "elsewhere")
        self.hook = os.path.join(self.root, "pyhook")
        self.nopython = os.path.join(self.root, "nopython")
        for d in (self.home, self.stub, self.elsewhere, self.hook, self.nopython):
            os.makedirs(d)
            root = os.path.normcase(os.path.abspath(self.root))
            self.assertEqual(os.path.commonpath([os.path.normcase(os.path.abspath(d)), root]), root, d)
        with open(os.path.join(self.hook, "sitecustomize.py"), "w", encoding="utf-8", newline="") as f:
            f.write(HOOK)
        self.hub_file = os.path.join(self.home, "tracker-hub.json")

    def env_for(self, path=None, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP", "TRACKER_PORT", "PYTHONPATH")}
        env["TRACKER_HOME"] = self.home
        env["HOME"] = env["USERPROFILE"] = self.root
        env["PATH"] = path if path is not None else os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = self.hook
        env["HUBTEST_DIR"] = self.stub
        env["HUBTEST_SCRIPT"] = SCRIPT
        env.update(extra)
        return env

    def write_stub(self, name, text):
        with open(os.path.join(self.stub, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def run_ps(self, args=None, state=None, path=None, probe=False, **extra_env):
        fw = os.path.join(self.stub, "fw.json")
        if state is not None or not os.path.exists(fw):
            merged = dict(DEFAULT_STATE)
            merged.update(state or {})
            self.write_stub("fw.json", json.dumps(merged))
        for name in ("calls.jsonl", "after.json"):
            p = os.path.join(self.stub, name)
            if os.path.exists(p):
                os.remove(p)
        self.write_stub("args.json", json.dumps(args or {}, ensure_ascii=False))
        harness = os.path.join(self.stub, "harness.ps1")
        self.write_stub("harness.ps1", HARNESS)
        env = self.env_for(path=path, **extra_env)
        if probe:
            env["HUBTEST_PROBE"] = "1"
        p = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            harness], cwd=self.elsewhere, env=env, capture_output=True, encoding="utf-8",
                           errors="replace", timeout=120)
        if ("running scripts is disabled" in p.stdout + p.stderr
                or "is not digitally signed" in p.stdout + p.stderr):
            self.skipTest("Group Policy sets an execution policy that blocks .ps1 files")
        state_now = self.read_json_file("fw.json")
        for key in ("rules", "profiles"):
            v = state_now.get(key)
            state_now[key] = [] if v is None else [v] if isinstance(v, dict) else list(v)
        calls = []
        cp = os.path.join(self.stub, "calls.jsonl")
        if os.path.exists(cp):
            with open(cp, encoding="utf-8-sig") as f:
                calls = [json.loads(line) for line in f if line.strip()]
        return types.SimpleNamespace(
            code=p.returncode, out=p.stdout, err=p.stderr,
            lines=[ln.strip() for ln in p.stdout.splitlines() if ln.strip()],
            state=state_now, calls=calls, cmds=[c["cmd"] for c in calls],
            after=self.read_json_file("after.json", default={}))

    def read_json_file(self, name, default=None):
        p = os.path.join(self.stub, name)
        if not os.path.exists(p):
            return default
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)

    def fw_bytes(self):
        return read_bytes(os.path.join(self.stub, "fw.json"))

    def entries(self):
        if not os.path.exists(self.hub_file):
            return []
        with open(self.hub_file, encoding="utf-8") as f:
            return json.load(f)["machines"]

    def labels(self):
        return [e["label"] for e in self.entries()]

    @staticmethod
    def ours(state):
        return [r for r in state["rules"] if r["DisplayName"] == RULE]

    @staticmethod
    def profiles_of(r):
        return {p.strip() for p in str(r["Profile"]).split(",")}

    @staticmethod
    def q(s):
        return s.replace("'", "''")

    def add_directly(self, label):
        p = subprocess.run([sys.executable, TRACKER, "hub-serve", "--add-machine", label], env=self.env_for(),
                           capture_output=True, encoding="utf-8", errors="replace", cwd=self.elsewhere)
        self.assertEqual(p.returncode, 0)


class Tracer(HubScript):
    def test_fresh_run_adds_one_rule(self):
        r = self.run_ps({"Port": PORT})
        self.assertEqual(r.code, 0)
        self.assertNotIn("HARNESS:", r.err)
        self.assertEqual(r.err.strip(), "")
        ours = self.ours(r.state)
        self.assertEqual(len(ours), 1)
        got = ours[0]
        self.assertEqual((got["Direction"], got["Protocol"], got["LocalPort"], got["Action"], got["Enabled"]),
                         ("Inbound", "TCP", str(PORT), "Allow", "True"))
        self.assertEqual(self.profiles_of(got), {"Domain", "Private"})
        self.assertEqual(r.cmds.count("New-NetFirewallRule"), 1)
        self.assertEqual(sorted(set(r.cmds) & MUTATING), ["New-NetFirewallRule"])
        self.assertIn(PORT_LINE(PORT, "from -Port"), r.lines)
        self.assertIn(SUCCESS(PORT), r.lines)
        self.assertIn(HUB_OFF_LIST, r.lines)
        self.assertNotIn(RESTART_LINE, r.lines)
        self.assertFalse([ln for ln in r.lines if "is Public" in ln])
        self.assertFalse(os.path.exists(self.hub_file))
        self.assertIsNone(r.after.get("TRACKER_PORT"))

    def test_not_elevated_changes_nothing(self):
        self.run_ps({"Port": PORT}, state={"admin": False, "rules": [rule(RULE, 47990)]})
        before = self.fw_bytes()
        script = self.q(SCRIPT).lower()
        head = "powershell -NoProfile -ExecutionPolicy Bypass -File '" + self.q(SCRIPT) + "'"
        cases = [
            ({"AddMachine": ["bob's pc"], "Port": PORT},
             head + " -AddMachine 'bob''s pc' -Port 47998"),
            ({"Remove": True, "Port": 5}, head + " -Port 5 -Remove"),
            ({"AddMachine": ["a", "b"]}, "& '" + self.q(SCRIPT) + "' -AddMachine 'a','b'"),
        ]
        for args, second in cases:
            r = self.run_ps(args)
            self.assertEqual(r.code, 1)
            self.assertEqual([ln.lower() for ln in r.lines], [ADMIN_LINE.lower(), second.lower()])
            self.assertEqual(r.cmds, ["Test-HubAdmin"])
            self.assertEqual(self.fw_bytes(), before)
            self.assertFalse(os.path.exists(self.hub_file))
        self.assertIn(script, second.lower())

    def test_harness_reaches_no_real_cmdlet(self):
        r = self.run_ps(probe=True)
        self.assertEqual(r.code, 0)
        for name in STUBBED:
            self.assertIn(f"STUB {name} Function", r.lines)
        self.assertTrue([ln for ln in r.lines if ln.startswith("BLOCKED ") and "CommandNotFoundException" in ln])
        self.assertNotIn("REAL CMDLET RAN", r.lines)


class AddMachines(HubScript):
    def test_two_machines(self):
        r = self.run_ps({"AddMachine": ["office laptop", "home desktop"], "Port": PORT}, TRACKER_PORT=str(OTHER_PORT))
        self.assertEqual(r.code, 0)
        found = SENDER.findall(r.out)
        self.assertEqual(len(found), 2)
        self.assertEqual([p for p, _ in found], [str(PORT), str(PORT)])
        tokens = [t for _, t in found]
        self.assertNotEqual(tokens[0], tokens[1])
        for t in tokens:
            self.assertEqual(r.out.count(t), 1)
        self.assertEqual(self.labels(), ["office laptop", "home desktop"])
        self.assertEqual([e["sha256"] for e in self.entries()], [sha(t) for t in tokens])
        self.assertIn("Hub mode: on (2 machines)", r.lines)
        self.assertEqual(r.lines.count(RESTART_LINE), 1)
        self.assertEqual(r.lines[-1], RESTART_LINE)
        ours = self.ours(r.state)
        self.assertEqual(len(ours), 1)
        self.assertEqual(ours[0]["LocalPort"], str(PORT))
        self.assertEqual(r.after["TRACKER_PORT"], str(OTHER_PORT))

    def test_duplicate_goes_on(self):
        self.add_directly("office laptop")
        r = self.run_ps({"AddMachine": ["Office Laptop", "home desktop"], "Port": PORT})
        self.assertEqual(r.code, 1)
        self.assertIn(NOT_ADDED("Office Laptop"), r.lines)
        self.assertEqual(len(SENDER.findall(r.out)), 1)
        self.assertEqual(self.labels(), ["office laptop", "home desktop"])
        self.assertNotIn(RESTART_LINE, r.lines)

    def test_same_label_twice(self):
        r = self.run_ps({"AddMachine": ["pc", "PC"]})
        self.assertEqual(r.code, 1)
        self.assertEqual(len(SENDER.findall(r.out)), 1)
        self.assertEqual(self.labels(), ["pc"])
        self.assertIn(NOT_ADDED("PC"), r.lines)
        self.assertEqual(r.lines.count(RESTART_LINE), 1)

    def test_labels_powershell_cannot_pass(self):
        r = self.run_ps({"AddMachine": ["", 'say "hi"']})
        self.assertEqual(r.code, 1)
        self.assertIn(REFUSED(""), r.lines)
        self.assertIn(REFUSED('say "hi"'), r.lines)
        self.assertEqual(SENDER.findall(r.out), [])
        self.assertEqual(self.labels(), [])
        self.assertNotIn(RESTART_LINE, r.lines)
        r = self.run_ps({"AddMachine": ['say "hi"', "büro pc"]})
        self.assertEqual(r.code, 1)
        self.assertIn(REFUSED('say "hi"'), r.lines)
        self.assertEqual(len(SENDER.findall(r.out)), 1)
        self.assertEqual(self.labels(), ["büro pc"])
        self.assertEqual(r.lines.count(RESTART_LINE), 1)


class Rerun(HubScript):
    def test_rerun_leaves_one_rule(self):
        state = {"rules": [rule(RULE, 47990, keyname="old-1"), rule(RULE, 47991, keyname="old-2"),
                           rule("claude-tracker-hub-old", 47992, keyname="keep-1")]}
        r = self.run_ps({"Port": PORT}, state=state)
        self.assertEqual(r.code, 0)
        ours = self.ours(r.state)
        self.assertEqual(len(ours), 1)
        self.assertEqual(ours[0]["LocalPort"], str(PORT))
        self.assertEqual(self.profiles_of(ours[0]), {"Domain", "Private"})
        self.assertIn("keep-1", [x["Name"] for x in r.state["rules"]])
        self.assertIn("Remove-NetFirewallRule", r.cmds)
        r = self.run_ps({"Port": PORT, "AddMachine": ["home desktop"]})
        self.assertEqual(r.code, 0)
        self.assertEqual(len(self.ours(r.state)), 1)
        self.assertIn("keep-1", [x["Name"] for x in r.state["rules"]])
        self.assertEqual(self.labels(), ["home desktop"])


class PortChoice(HubScript):
    def test_port_sources(self):
        r = self.run_ps({"AddMachine": ["office laptop"]}, TRACKER_PORT=str(OTHER_PORT))
        self.assertEqual(r.code, 0)
        self.assertEqual(self.ours(r.state)[0]["LocalPort"], str(OTHER_PORT))
        self.assertIn(PORT_LINE(OTHER_PORT, "from TRACKER_PORT"), r.lines)
        self.assertEqual(SENDER.findall(r.out)[0][0], str(OTHER_PORT))
        r = self.run_ps({}, state={})
        self.assertEqual(r.code, 0)
        self.assertEqual(self.ours(r.state)[0]["LocalPort"], "47321")
        self.assertIn(PORT_LINE(47321, "default"), r.lines)


class NetworkWarning(HubScript):
    def test_public_network_warns(self):
        cafe = {"Name": "CafeNet", "InterfaceAlias": "Wi-Fi", "NetworkCategory": "Public"}
        home = {"Name": "HomeNet", "InterfaceAlias": "Ethernet", "NetworkCategory": "Private"}
        r = self.run_ps({"Port": PORT}, state={"profiles": [cafe, home]})
        self.assertEqual(r.code, 0)
        self.assertNotIn("Set-NetConnectionProfile", r.cmds)
        self.assertEqual([ln for ln in r.lines if "is Public" in ln], [PUBLIC("CafeNet", "Wi-Fi")])
        self.assertEqual(r.state["profiles"], [cafe, home])
        office = {"Name": "Office", "InterfaceAlias": "Ethernet", "NetworkCategory": "DomainAuthenticated"}
        r = self.run_ps({"Port": PORT}, state={"profiles": [office]})
        self.assertEqual(r.code, 0)
        self.assertNotIn("Set-NetConnectionProfile", r.cmds)
        self.assertFalse([ln for ln in r.lines if "is Public" in ln])
        r = self.run_ps({"Port": PORT}, state={"profiles": []})
        self.assertEqual(r.code, 0)
        self.assertNotIn("Set-NetConnectionProfile", r.cmds)
        self.assertFalse([ln for ln in r.lines if "is Public" in ln])
        self.assertIn(SUCCESS(PORT), r.lines)
        r = self.run_ps({"Port": PORT}, state={"profiles_throw": True})
        self.assertEqual(r.code, 0)
        self.assertNotIn("Set-NetConnectionProfile", r.cmds)
        self.assertFalse([ln for ln in r.lines if "is Public" in ln])
        self.assertIn(SUCCESS(PORT), r.lines)


OTHER_ID = {"identity": "TESTPC\\boss", "session_user": "TESTPC\\worker"}


def OTHER_ACCOUNT(who, console):
    return (f"-AddMachine was not run: this window is elevated as {who} but {console} is signed in, so the hub file "
            "would be written in the wrong account's folder. The firewall rule was not changed.")


OTHER_HOW = ('Run this script without -AddMachine, then add machines in a normal (non-administrator) window: '
             'python tracker.py hub-serve --add-machine "<label>"')
OTHER_SKIP = "Hub mode is not checked here (elevated as another account): check it in your own window."


class OtherAccount(HubScript):
    def test_add_machine_refused(self):
        self.run_ps({}, state=OTHER_ID)
        before = self.fw_bytes()
        r = self.run_ps({"AddMachine": ["pc"], "Port": PORT})
        self.assertEqual(r.code, 1)
        self.assertEqual(r.lines, [OTHER_ACCOUNT("TESTPC\\boss", "TESTPC\\worker"), OTHER_HOW])
        self.assertFalse(set(r.cmds) & MUTATING)
        self.assertNotIn("Get-NetFirewallRule", r.cmds)
        self.assertEqual(self.fw_bytes(), before)
        self.assertFalse(os.path.exists(self.hub_file))

    def test_rule_only_skips_hub_file(self):
        r = self.run_ps({"Port": PORT}, state=OTHER_ID)
        self.assertEqual(r.code, 0)
        self.assertEqual(len(self.ours(r.state)), 1)
        self.assertIn(SUCCESS(PORT), r.lines)
        self.assertIn(OTHER_SKIP, r.lines)
        self.assertEqual(r.lines.count(OTHER_SKIP), 1)
        self.assertFalse([ln for ln in r.lines if ln.startswith("Hub mode:")])
        self.assertNotIn(RESTART_LINE, r.lines)
        self.assertFalse(os.path.exists(self.hub_file))

    def test_same_or_unknown_console_user_goes_on(self):
        cases = [{"identity": "testpc\\WORKER"},
                 {"session_user": None}, {"session_user": ""},
                 {"real_helper": True, "cim_throw": True}, {"real_helper": True, "process_throw": True},
                 {"real_helper": True, "owner_throw": True}, {"real_helper": True, "explorer_none": True},
                 {"real_helper": True, "owner_code": 2}]
        for change in cases:
            state = dict(OTHER_ID)
            state.update({"identity": "TESTPC\\worker"})
            state.update(change)
            with self.subTest(change=change):
                r = self.run_ps({"AddMachine": ["pc"], "Port": PORT}, state=state)
                self.assertEqual(r.code, 0, r.out)
                self.assertEqual(len(SENDER.findall(r.out)), 1)
                self.assertNotIn(OTHER_SKIP, r.lines)
                os.remove(self.hub_file)

    def test_session_user_not_console_user(self):
        # RDP: someone else is at the console; this session's user elevates as themselves -> not refused
        state = {"identity": "TESTPC\\worker", "session_user": "TESTPC\\worker", "console_user": "TESTPC\\boss"}
        r = self.run_ps({"AddMachine": ["pc"], "Port": PORT}, state=state)
        self.assertEqual(r.code, 0, r.out)
        self.assertEqual(len(SENDER.findall(r.out)), 1)
        self.assertNotIn(OTHER_SKIP, r.lines)
        self.assertFalse([c for c in r.calls if c["args"].get("ClassName") == "Win32_ComputerSystem"])

    def test_session_user_differs_from_elevated(self):
        state = {"identity": "TESTPC\\boss", "session_user": "TESTPC\\worker", "console_user": "TESTPC\\boss"}
        r = self.run_ps({"AddMachine": ["pc"], "Port": PORT}, state=state)
        self.assertEqual(r.code, 1)
        self.assertEqual(r.lines, [OTHER_ACCOUNT("TESTPC\\boss", "TESTPC\\worker"), OTHER_HOW])
        self.assertFalse(set(r.cmds) & MUTATING)

    def test_real_helper_asks_current_session(self):
        # the real helper, with Get-Process / Get-CimInstance / Invoke-CimMethod stubbed
        state = {"identity": "TESTPC\\boss", "real_helper": True, "my_session": 7, "owner_user": "worker",
                 "console_user": "TESTPC\\boss"}
        r = self.run_ps({"Port": PORT}, state=state)
        self.assertEqual(r.code, 0, r.out)
        self.assertIn(OTHER_SKIP, r.lines)
        cim = [c for c in r.calls if c["cmd"] == "Get-CimInstance"]
        self.assertEqual(len(cim), 1)
        self.assertEqual(cim[0]["args"]["ClassName"], "Win32_Process")
        self.assertEqual(cim[0]["args"]["Filter"], "Name='explorer.exe' AND SessionId=7")
        self.assertIn("Invoke-CimMethod", r.cmds)
        self.assertNotIn("Get-HubSessionUser", r.cmds)

    def test_other_account_without_python_still_adds_rule(self):
        self.assertIsNone(shutil.which("python.exe", path=self.nopython))
        r = self.run_ps({"Port": PORT}, state=OTHER_ID, path=self.nopython)
        self.assertEqual(r.code, 0, r.out)
        self.assertNotIn(NO_PYTHON_LINE, r.lines)
        self.assertEqual(len(self.ours(r.state)), 1)
        self.assertIn(SUCCESS(PORT), r.lines)
        self.assertIn(OTHER_SKIP, r.lines)

    def test_remove_ignores_account(self):
        r = self.run_ps({"Remove": True}, state=dict(OTHER_ID, rules=[rule(RULE, 47990)]))
        self.assertEqual(r.code, 0)
        self.assertEqual(r.lines, [REMOVED(1)])
        self.assertNotIn("Get-CimInstance", r.cmds)


class Refusals(HubScript):
    def test_comma_label_refused(self):
        self.run_ps({}, state={"admin": False})
        before = self.fw_bytes()
        for labels in (["a,b"], ["good", "x,y"]):
            r = self.run_ps({"AddMachine": labels, "Port": PORT})
            self.assertEqual(r.code, 1, labels)
            self.assertEqual(r.lines, [COMMA_LINE, COMMA_HOW])
            self.assertEqual(r.cmds, [])
            self.assertEqual(self.fw_bytes(), before)
            self.assertFalse(os.path.exists(self.hub_file))

    def test_remove_with_add_machine_refused(self):
        self.run_ps({}, state={"admin": False})
        before = self.fw_bytes()
        r = self.run_ps({"Remove": True, "AddMachine": ["x"]})
        self.assertEqual(r.code, 1)
        self.assertEqual(r.lines, [CONFLICT_LINE, USAGE_LINE])
        self.assertEqual(r.cmds, [])
        self.assertEqual(self.fw_bytes(), before)
        self.assertFalse(os.path.exists(self.hub_file))

    def test_bad_ports(self):
        self.run_ps({})
        before = self.fw_bytes()
        cases = [({"Port": 0}, {}, "-Port must be a TCP port from 1 to 65535, not 0."),
                 ({"Port": 70000}, {}, "-Port must be a TCP port from 1 to 65535, not 70000."),
                 ({}, {"TRACKER_PORT": "abc"},
                  'TRACKER_PORT is "abc", which is not a TCP port from 1 to 65535: pass -Port <n>.')]
        for args, env, line in cases:
            r = self.run_ps(args, **env)
            self.assertEqual(r.code, 1)
            self.assertEqual(r.lines, [line])
            self.assertEqual(r.cmds, [])
            self.assertEqual(self.fw_bytes(), before)
            self.assertFalse(os.path.exists(self.hub_file))

    def test_no_python(self):
        self.assertIsNone(shutil.which("python.exe", path=self.nopython))
        self.run_ps({})
        before = self.fw_bytes()
        r = self.run_ps({"AddMachine": ["office laptop"], "Port": PORT}, path=self.nopython)
        self.assertEqual(r.code, 1)
        self.assertIn(NO_PYTHON_LINE, r.lines)
        self.assertFalse(set(r.cmds) & MUTATING)
        self.assertEqual(self.fw_bytes(), before)
        self.assertFalse(os.path.exists(self.hub_file))

    def test_broken_hub_file(self):
        with open(self.hub_file, "w", encoding="utf-8", newline="") as f:
            f.write("{")
        before = read_bytes(self.hub_file)
        r = self.run_ps({"AddMachine": ["office laptop"], "Port": PORT})
        self.assertEqual(r.code, 1)
        self.assertIn("python tracker.py hub-serve failed (exit 1); nothing was changed:", r.lines)
        self.assertTrue([ln for ln in r.lines if ln.startswith("tracker-hub.json cannot be read")])
        self.assertFalse(set(r.cmds) & MUTATING)
        self.assertEqual(read_bytes(self.hub_file), before)


class PolicyFailure(HubScript):
    def check_failed(self, r, state_note=""):
        self.assertEqual(r.code, 1, state_note)
        self.assertNotIn("HARNESS:", r.err)
        self.assertIn(POLICY_LINE, r.lines)
        self.assertNotIn(SUCCESS(PORT), r.lines)
        self.assertEqual(SENDER.findall(r.out), [])
        self.assertEqual(self.labels(), [])
        self.assertEqual(r.after["TRACKER_PORT"], str(OTHER_PORT))

    def run_failing(self, state):
        return self.run_ps({"AddMachine": ["office laptop"], "Port": PORT}, state=state,
                           TRACKER_PORT=str(OTHER_PORT))

    def test_read_back_not_ok(self):
        r = self.run_failing({"new_mode": "degraded"})
        self.check_failed(r)
        self.assertTrue([ln for ln in r.lines if ln.startswith(
            "Firewall rule claude-tracker-hub: PrimaryStatus Degraded, Enabled True after adding it (")])
        r = self.run_failing({"new_mode": "disabled"})
        self.check_failed(r)
        self.assertTrue([ln for ln in r.lines if ln.startswith(
            "Firewall rule claude-tracker-hub: PrimaryStatus OK, Enabled False after adding it (")])

    def test_rule_missing_after_add(self):
        missing = "Firewall rule claude-tracker-hub: not among the active rules after adding it."
        r = self.run_failing({"new_mode": "vanish"})
        self.check_failed(r)
        self.assertIn(missing, r.lines)
        r = self.run_failing({"new_mode": "inactive"})
        self.check_failed(r)
        self.assertIn(missing, r.lines)
        self.assertEqual(len(self.ours(r.state)), 1)   # stored, not in force: the read-back asked ActiveStore

    def test_new_rule_throws(self):
        r = self.run_failing({"new_mode": "throw:Access is denied."})
        self.check_failed(r)
        self.assertIn("Could not add the firewall rule claude-tracker-hub: Access is denied.", r.lines)

    def test_old_rule_cannot_be_removed(self):
        r = self.run_failing({"rules": [rule(RULE, 47990)], "remove_throws": "Access is denied."})
        self.check_failed(r)
        self.assertIn("Could not remove the firewall rule claude-tracker-hub: Access is denied.", r.lines)
        self.assertNotIn("New-NetFirewallRule", r.cmds)
        self.assertEqual([x["Name"] for x in self.ours(r.state)], ["old-1"])


class OtherFirewallProduct(HubScript):
    NOTE = ("Windows Firewall is not the firewall in charge here ({}): the rule claude-tracker-hub is kept but not "
            "used. Whether other machines reach this hub depends on that product.")

    def run_it(self, state):
        return self.run_ps({"AddMachine": ["office laptop"], "Port": PORT}, state=state)

    def check_goes_on(self, r, names):
        self.assertEqual(r.code, 0)
        self.assertNotIn("HARNESS:", r.err)
        self.assertNotIn(POLICY_LINE, r.lines)
        self.assertNotIn(SUCCESS(PORT), r.lines)
        self.assertIn(self.NOTE.format(names), r.lines)
        self.assertEqual(len([ln for ln in r.lines if "not the firewall in charge" in ln]), 1)
        self.assertIn(f"Check from another machine: Test-NetConnection {os.environ['COMPUTERNAME']} -Port {PORT}",
                      r.lines)
        self.assertEqual(self.labels(), ["office laptop"])
        self.assertEqual(len(SENDER.findall(r.out)), 1)

    def test_names_the_product_once(self):
        r = self.run_it({"new_mode": "category_disabled", "products": ["Other Product", "Other Product"]})
        self.check_goes_on(r, "Other Product")
        fp = [c for c in r.calls if c["cmd"] == "Get-CimInstance" and c["args"].get("ClassName") == "FirewallProduct"]
        self.assertEqual(len(fp), 1)
        self.assertEqual(fp[0]["args"]["Namespace"], "root/SecurityCenter2")

    def test_query_fails(self):
        r = self.run_it({"new_mode": "category_disabled", "products_throw": True})
        self.check_goes_on(r, "another security product")

    def test_query_empty(self):
        r = self.run_it({"new_mode": "category_disabled"})
        self.check_goes_on(r, "another security product")

    def test_other_inactive_still_fails(self):
        r = self.run_it({"new_mode": "inactive_other", "products": ["Other Product"]})
        self.assertEqual(r.code, 1)
        self.assertIn(POLICY_LINE, r.lines)
        self.assertEqual([ln for ln in r.lines if "not the firewall in charge" in ln], [])
        self.assertEqual(self.labels(), [])


class RemoveRule(HubScript):
    def test_remove_counts(self):
        self.add_directly("office laptop")
        hub_before = read_bytes(self.hub_file)
        state = {"rules": [rule(RULE, 47990, keyname="old-1"), rule(RULE, 47991, keyname="old-2"),
                           rule("claude-tracker-hub-old", 47992, keyname="keep-1")]}
        self.assertIsNone(shutil.which("python.exe", path=self.nopython))
        r = self.run_ps({"Remove": True, "Port": 0}, state=state, path=self.nopython)
        self.assertEqual(r.code, 0)
        self.assertEqual(r.lines, [REMOVED(2)])
        self.assertEqual([x["Name"] for x in r.state["rules"]], ["keep-1"])
        self.assertNotIn("New-NetFirewallRule", r.cmds)
        self.assertEqual(read_bytes(self.hub_file), hub_before)
        r = self.run_ps({"Remove": True, "Port": 0}, path=self.nopython)
        self.assertEqual(r.code, 0)
        self.assertEqual(r.lines, [REMOVED(0)])
        self.assertEqual(r.err.strip(), "")
        r = self.run_ps({"Remove": True}, state={"rules": [rule(RULE, 47990, keyname="old-3")]}, path=self.nopython)
        self.assertEqual(r.code, 0)
        self.assertEqual(r.lines, [REMOVED(1)])
        self.assertEqual(self.ours(r.state), [])
        self.assertEqual(read_bytes(self.hub_file), hub_before)


if __name__ == "__main__":
    unittest.main()
