# Installs the relay repair as a Windows task. Run as administrator.
#   -Remove   take it off again
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$Name = 'NOCA relay repair'
$Folder = Join-Path $env:ProgramFiles 'NOCA relay repair'
$Script = Join-Path $Folder 'repair-relay.ps1'
# It runs at sign-in, and when Windows logs event 232: a virtual network connected, which is when the relay can break.
$Query = "*[System[Provider[@Name='Microsoft-Windows-Hyper-V-VmSwitch'] and EventID=232]]"
$Event = "<QueryList><Query Id=`"0`" Path=`"System`"><Select Path=`"System`">$Query</Select></Query></QueryList>"
$Task = @"
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Restarts IP Helper after a restart, if the port rules that lead to the NOCA desktop are not working.</Description></RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>
    <EventTrigger><Enabled>true</Enabled><Subscription>$([Security.SecurityElement]::Escape($Event))</Subscription></EventTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT10M</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe</Command>
    <Arguments>-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "$Script"</Arguments>
  </Exec></Actions>
</Task>
"@

if ($MyInvocation.InvocationName -eq '.') { return }  # loaded by the tests
$me = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { 'Run this as administrator.'; exit 1 }

if ($Remove) {
    Unregister-ScheduledTask -TaskName $Name -Confirm:$false -ErrorAction SilentlyContinue
    foreach ($file in 'repair-relay.ps1', 'log.txt') { Remove-Item (Join-Path $Folder $file) -ErrorAction SilentlyContinue }
    if ((Test-Path $Folder) -and -not (Get-ChildItem $Folder -Force)) { Remove-Item $Folder }
    'Removed.'
    exit 0
}

# Program Files, because only an administrator can change files there and Windows runs this with full rights.
New-Item -ItemType Directory -Force $Folder | Out-Null
Copy-Item (Join-Path $PSScriptRoot 'repair-relay.ps1') $Script -Force
Register-ScheduledTask -TaskName $Name -Xml $Task -Force | Out-Null
'Installed. Running it once to check:'
Start-ScheduledTask -TaskName $Name
foreach ($try in 1..30) { Start-Sleep 1; if ((Get-ScheduledTask -TaskName $Name).State -ne 'Running') { break } }
Get-Content (Join-Path $Folder 'log.txt') -Tail 1 -ErrorAction SilentlyContinue
"Result code: $((Get-ScheduledTaskInfo -TaskName $Name).LastTaskResult) (0 means fine)"
