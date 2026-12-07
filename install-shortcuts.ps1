# Creates two shortcuts named claude-session-tracker:
#   Startup folder : starts the sessions page server at log-in, no browser window.
#   Start menu     : opens the page (starts the server first if it is not running).
# Run again any time; it overwrites both. Remove: delete the two .lnk files it prints.
$repo = $PSScriptRoot
$py = (Get-Command pythonw.exe -ErrorAction Stop).Source
$w = New-Object -ComObject WScript.Shell
$programs = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"

$up = $w.CreateShortcut("$programs\Startup\claude-session-tracker.lnk")
$up.TargetPath = $py
$up.Arguments = "`"$repo\tracker.py`" serve --no-browser"
$up.WorkingDirectory = $repo
$up.Description = "Starts the Claude sessions page server at log-in (no browser)"
$up.Save()

$sm = $w.CreateShortcut("$programs\claude-session-tracker.lnk")
$sm.TargetPath = $py
$sm.Arguments = "`"$repo\tracker.py`" serve"
$sm.WorkingDirectory = $repo
$sm.Description = "Opens the Claude sessions page (starts the server if needed)"
$sm.Save()

Get-ChildItem $programs -Recurse -Filter claude-session-tracker.lnk | ForEach-Object FullName
