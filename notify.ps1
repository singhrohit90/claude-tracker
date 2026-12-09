# Shows one Windows notification for the page server (tracker_web.py, notifications). Windows PowerShell 5.1 only:
# it loads the Windows Runtime toast types, which PowerShell 7 cannot. All text comes from environment variables,
# never from the command line, and is XML-escaped here:
#   CT_APP    app ID (registered by the server under HKCU\Software\Classes\AppUserModelId)
#   CT_TITLE  first line;  CT_BODY  second line;  CT_ATTR  small line under them (the folder)
#   CT_ICON   file:/// URI of the picture left of the text (optional);  CT_URL  page opened by a click
#   CT_TAG    replaces an earlier notification with the same tag (one per session)
# Prints "shown" and exits 0, or prints the error and exits 1.
# tracker_web.toast runs this text with -EncodedCommand, not -File, so a machine's script execution policy
# does not block it.
$ErrorActionPreference = 'Stop'
try {
    [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
    [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
    function X([string]$s) { [Security.SecurityElement]::Escape($s) }
    $url = X $env:CT_URL
    $img = ''
    if ($env:CT_ICON) { $img = "<image placement=`"appLogoOverride`" src=`"$(X $env:CT_ICON)`"/>" }
    # scenario="urgent": an important notification, which Windows lets through Do not disturb once the user
    # allows that for this app (Windows asks on the first one).
    $xml = "<toast scenario=`"urgent`" activationType=`"protocol`" launch=`"$url`">" +
           "<visual><binding template=`"ToastGeneric`">$img<text>$(X $env:CT_TITLE)</text><text>$(X $env:CT_BODY)</text>" +
           "<text placement=`"attribution`">$(X $env:CT_ATTR)</text>" +
           "</binding></visual><actions><action content=`"Open tracker`" activationType=`"protocol`" arguments=`"$url`"/>" +
           "</actions></toast>"
    $doc = New-Object Windows.Data.Xml.Dom.XmlDocument
    $doc.LoadXml($xml)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($doc)
    $toast.Tag = $env:CT_TAG
    $toast.Group = 'sessions'
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:CT_APP).Show($toast)
    'shown'
} catch {
    "error: $($_.Exception.Message)"
    exit 1
}
