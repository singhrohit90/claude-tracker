# Windows only. Run in PowerShell as administrator. Sets up this machine as a claude-tracker hub (README, "Hub mode"):
# the firewall rule claude-tracker-hub, inbound TCP on the page server's port, Allow, Domain and Private networks
# only (never Public). -AddMachine <label> adds a sender machine through "python tracker.py hub-serve --add-machine"
# and prints its token once. The port is -Port, else the environment variable TRACKER_PORT, else 47321.
# First time:  powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1 -AddMachine "home desktop" -Port 47321
#   (under -File, give one label per run: it passes "a","b" as the one string "a,b", which is refused;
#    only in an open PowerShell window, with &  .\install-hub.ps1 -AddMachine "a","b"  , a list adds several)
# Later runs replace the rule: there is always one claude-tracker-hub rule, never two.
# Remove the rule (machines and hub files stay): .\install-hub.ps1 -Remove
[CmdletBinding(PositionalBinding = $false)]
param([string[]]$AddMachine, [int]$Port, [switch]$Remove)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$tracker = Join-Path $here "tracker.py"
$RuleName = "claude-tracker-hub"
$bound = $PSBoundParameters
$script:HubExit = 0

function Write-HubLine([string]$Text) { Write-Output $Text }

# A convenience, not a security boundary: without administrator rights the firewall cmdlets fail with "Access is denied."
if (-not (Get-Command Test-HubAdmin -CommandType Function -ErrorAction SilentlyContinue)) {
    function Test-HubAdmin {
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        return ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    }
}

# Who runs this window, and who is signed in in this Windows session (the owner of explorer.exe in the same session,
# so it is right over Remote Desktop too, whoever is at the console): when UAC asks for another administrator account,
# the two differ and python tracker.py would read and write that account's hub file, not the signed-in user's.
if (-not (Get-Command Get-HubIdentityName -CommandType Function -ErrorAction SilentlyContinue)) {
    function Get-HubIdentityName { return [string][Security.Principal.WindowsIdentity]::GetCurrent().Name }
}
# An unknown session user (no explorer.exe in this session, the owner lookup fails) counts as the same: never refuse on a guess
if (-not (Get-Command Get-HubSessionUser -CommandType Function -ErrorAction SilentlyContinue)) {
    function Get-HubSessionUser {
        try {
            $sid = (Get-Process -Id $PID -ErrorAction Stop).SessionId
            $procs = @(Get-CimInstance -ClassName Win32_Process -Filter "Name='explorer.exe' AND SessionId=$sid" -ErrorAction Stop)
            foreach ($proc in $procs) {
                $owner = Invoke-CimMethod -InputObject $proc -MethodName GetOwner -ErrorAction Stop
                if ($owner -and $owner.ReturnValue -eq 0 -and $owner.User) { return ([string]$owner.Domain + "\" + [string]$owner.User) }
            }
        } catch { }
        return ""
    }
}

function ConvertTo-HubQuoted([string]$Text) { "'" + $Text.Replace("'", "''") + "'" }

# The command to paste into an administrator window: full script path, labels single-quoted, nothing expands.
function Get-HubRerunCommand {
    $path = ConvertTo-HubQuoted $PSCommandPath
    $labels = @()
    if ($bound.ContainsKey('AddMachine')) { $labels = [string[]]$AddMachine }
    if ($labels.Count -ge 2) {
        $cmd = "& $path -AddMachine " + (($labels | ForEach-Object { ConvertTo-HubQuoted $_ }) -join ",")
    } else {
        $cmd = "powershell -NoProfile -ExecutionPolicy Bypass -File $path"
        if ($labels.Count -eq 1) { $cmd += " -AddMachine " + (ConvertTo-HubQuoted $labels[0]) }
    }
    if ($bound.ContainsKey('Port')) { $cmd += " -Port $Port" }
    if ($Remove) { $cmd += " -Remove" }
    return $cmd
}

# A usage conflict and a bad port are refused before the admin check: they need no rights and change nothing.
if ($Remove -and $bound.ContainsKey('AddMachine')) {
    Write-HubLine "-Remove and -AddMachine cannot be used together."
    Write-HubLine "usage: install-hub.ps1 [-AddMachine <label>] [-Port <n>] | install-hub.ps1 -Remove"
    exit 1
}

# Under powershell -File, -AddMachine "a","b" arrives as the one string "a,b": refuse it before any change
if ($bound.ContainsKey('AddMachine')) {
    foreach ($l in [string[]]$AddMachine) {
        if ($l -and $l.Contains(',')) {
            Write-HubLine 'A machine label cannot hold a comma: under powershell -File, -AddMachine "a","b" arrives as the one label "a,b". Nothing was changed: the firewall rule was not touched.'
            Write-HubLine 'Under -File give one label per run, or in an open PowerShell window run: & .\install-hub.ps1 -AddMachine "a","b"'
            exit 1
        }
    }
}

# Port: -Port, else TRACKER_PORT, else 47321. -Remove finds the rule by name and ignores both.
$portNumber = 47321
$portSource = "default"
if (-not $Remove) {
    if ($bound.ContainsKey('Port')) {
        if ($Port -lt 1 -or $Port -gt 65535) {
            Write-HubLine "-Port must be a TCP port from 1 to 65535, not $Port."
            exit 1
        }
        $portNumber = $Port
        $portSource = "from -Port"
    } elseif (-not [string]::IsNullOrWhiteSpace($env:TRACKER_PORT)) {
        $fromEnv = $env:TRACKER_PORT.Trim()
        if ($fromEnv -notmatch '^[0-9]{1,5}$' -or [int]$fromEnv -lt 1 -or [int]$fromEnv -gt 65535) {
            Write-HubLine ('TRACKER_PORT is "{0}", which is not a TCP port from 1 to 65535: pass -Port <n>.' -f $env:TRACKER_PORT)
            exit 1
        }
        $portNumber = [int]$fromEnv
        $portSource = "from TRACKER_PORT"
    }
}

if (-not (Test-HubAdmin)) {
    Write-HubLine "Run this in PowerShell as administrator:"
    Write-HubLine (Get-HubRerunCommand)
    exit 1
}

$elevatedAs = ""
$consoleUser = ""
if (-not $Remove) {
    $elevatedAs = Get-HubIdentityName
    $consoleUser = Get-HubSessionUser
}
$otherAccount = ((-not [string]::IsNullOrWhiteSpace($consoleUser)) -and ($elevatedAs -ne $consoleUser))
if ($otherAccount -and $bound.ContainsKey('AddMachine')) {
    Write-HubLine "-AddMachine was not run: this window is elevated as $elevatedAs but $consoleUser is signed in, so the hub file would be written in the wrong account's folder. The firewall rule was not changed."
    Write-HubLine 'Run this script without -AddMachine, then add machines in a normal (non-administrator) window: python tracker.py hub-serve --add-machine "<label>"'
    exit 1
}

$PolicyLine = "Company policy may block local firewall rules on this machine: ask your IT team, or make another machine the hub."

# -Remove: every rule of that name, the count, nothing else; machines and hub files stay; no Python needed
if ($Remove) {
    $found = @(Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue)
    if ($found.Count -gt 0) {
        try { Remove-NetFirewallRule -DisplayName $RuleName }
        catch {
            Write-HubLine "Could not remove the firewall rule ${RuleName}: $($_.Exception.Message)"
            Write-HubLine $PolicyLine
            exit 1
        }
    }
    $noun = if ($found.Count -eq 1) { "rule" } else { "rules" }
    Write-HubLine "Removed $($found.Count) firewall $noun named $RuleName."
    exit 0
}

# Python is needed only when the script will run it: elevated as another account it runs none
$py = $null
if (-not $otherAccount) {
    $pyCmd = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $pyCmd) {
        Write-HubLine "Python not found: install Python 3 and put python.exe on PATH, then run this again."
        exit 1
    }
    $py = $pyCmd.Source
}
Write-HubLine "Port: $portNumber ($portSource)"

function Invoke-HubSteps {
    # D-07: is hub mode on now? (stdout only: a redirected stderr line would be an error under Stop)
    # Elevated as another account, the hub file is not the user's: skip every step that reads it
    $wasOff = $false
    if (-not $otherAccount) {
        $listing = @(& $py $tracker hub-serve)
        $listExit = $LASTEXITCODE
        $firstLine = ""
        if ($listing.Count -gt 0) { $firstLine = [string]$listing[0] }
        if ($listExit -ne 0 -or -not ($firstLine.StartsWith("Hub mode: on") -or $firstLine.StartsWith("Hub mode: off"))) {
            Write-HubLine "python tracker.py hub-serve failed (exit $listExit); nothing was changed:"
            foreach ($line in $listing) { Write-HubLine ([string]$line) }
            $script:HubExit = 1
            return
        }
        $wasOff = $firstLine.StartsWith("Hub mode: off")
    }

    # D-04, D-05: every older rule goes, one new rule comes; each failed step stops the script before any machine
    $old = @(Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue)
    if ($old.Count -gt 0) {
        try { Remove-NetFirewallRule -DisplayName $RuleName }
        catch {
            Write-HubLine "Could not remove the firewall rule ${RuleName}: $($_.Exception.Message)"
            Write-HubLine $PolicyLine
            $script:HubExit = 1
            return
        }
    }
    try {
        New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort $portNumber -Action Allow -Profile Domain,Private | Out-Null
    } catch {
        Write-HubLine "Could not add the firewall rule ${RuleName}: $($_.Exception.Message)"
        Write-HubLine $PolicyLine
        $script:HubExit = 1
        return
    }

    # read back the rules in force (ActiveStore): a policy can keep a stored local rule out of force
    $active = @(Get-NetFirewallRule -DisplayName $RuleName -PolicyStore ActiveStore -ErrorAction SilentlyContinue)
    if ($active.Count -eq 0) {
        Write-HubLine "Firewall rule ${RuleName}: not among the active rules after adding it."
        Write-HubLine $PolicyLine
        $script:HubExit = 1
        return
    }
    # a rule kept but not enforced (EnforcementStatus CategoryDisabled) means another product runs the firewall
    $notInForce = $false
    foreach ($r in $active) {
        if (([string]$r.PrimaryStatus) -ne 'OK' -or ([string]$r.Enabled) -ne 'True') {
            if (([string]$r.Enabled) -eq 'True' -and ([string]$r.EnforcementStatus) -eq 'CategoryDisabled') {
                $notInForce = $true
                continue
            }
            Write-HubLine "Firewall rule ${RuleName}: PrimaryStatus $($r.PrimaryStatus), Enabled $($r.Enabled) after adding it ($($r.Status))."
            Write-HubLine $PolicyLine
            $script:HubExit = 1
            return
        }
    }
    if ($notInForce) {
        $products = @()
        try {
            $products = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct -ErrorAction SilentlyContinue |
                ForEach-Object { [string]$_.displayName } | Where-Object { $_ } | Select-Object -Unique)
        } catch { $products = @() }
        $names = 'another security product'
        if ($products.Count -gt 0) { $names = $products -join ', ' }
        Write-HubLine "Windows Firewall is not the firewall in charge here ($names): the rule ${RuleName} is kept but not used. Whether other machines reach this hub depends on that product."
        Write-HubLine "Check from another machine: Test-NetConnection $env:COMPUTERNAME -Port $portNumber"
    } else {
        Write-HubLine "Firewall rule ${RuleName}: TCP $portNumber, Domain+Private, enabled"
    }

    # D-06: a Public network keeps other machines out; say how to change it, never change it
    $profiles = @()
    try { $profiles = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue) } catch { $profiles = @() }
    foreach ($p in $profiles) {
        if (([string]$p.NetworkCategory) -eq 'Public') {
            Write-HubLine ('Your network "{0}" is Public: other machines cannot reach this hub on it. Mark it Private in Windows Settings > Network > {1} > Network profile type, or as administrator: Set-NetConnectionProfile -InterfaceAlias "{1}" -NetworkCategory Private' -f $p.Name, $p.InterfaceAlias)
        }
    }

    # D-08: one add per label, in order; the token goes straight to the console, never into a variable
    $added = 0
    foreach ($label in $labels) {
        if ([string]::IsNullOrEmpty($label) -or $label.Contains('"')) {
            Write-HubLine "Machine label '$label' not added: it is empty or holds a double quote, which PowerShell cannot pass to Python."
            $script:HubExit = 1
            continue
        }
        & $py $tracker hub-serve --add-machine $label
        if ($LASTEXITCODE -ne 0) {
            Write-HubLine "Machine `"$label`" was not added (see the line above)."
            $script:HubExit = 1
        } else {
            $added++
        }
    }

    # D-09: the machine list, straight to the console
    if ($otherAccount) {
        Write-HubLine "Hub mode is not checked here (elevated as another account): check it in your own window."
        return
    }
    & $py $tracker hub-serve
    if ($LASTEXITCODE -ne 0) { $script:HubExit = 1 }
    if ($wasOff -and $added -gt 0) {
        Write-HubLine "Turn hub mode on: on the tracker page choose Settings > Server > Restart server"
    }
}

# hub-serve --add-machine prints the URL from TRACKER_PORT (tracker_web.PORT): set it for the children, restore it after
$labels = @()
if ($bound.ContainsKey('AddMachine')) { $labels = [string[]]$AddMachine }
$keptPort = $env:TRACKER_PORT
[Environment]::SetEnvironmentVariable("TRACKER_PORT", [string]$portNumber, "Process")
try {
    Invoke-HubSteps
} finally {
    [Environment]::SetEnvironmentVariable("TRACKER_PORT", $keptPort, "Process")
}
exit $script:HubExit
