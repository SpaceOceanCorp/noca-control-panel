# Repairs NOCA's relay after Windows restarts.
#
# Windows starts its IP Helper service before the WSL network exists, so the port
# rules that lead to NOCA's desktop are there but not working. This waits for that
# network, and restarts IP Helper only if a rule is really not working.
#
#   -CheckOnly   say how the relay is, and change nothing
param([switch]$CheckOnly, [int]$WaitSeconds = 180)

$RulesKey = 'HKLM:\SYSTEM\CurrentControlSet\Services\PortProxy\v4tov4\tcp'

function Get-RelayRule {
    # Rules look like "192.0.2.1/8000". Rules for every address (0.0.0.0) do not have this problem.
    $key = Get-Item $RulesKey -ErrorAction SilentlyContinue
    if ($key) {
        foreach ($name in $key.GetValueNames()) {
            $address, $port = $name -split '/'
            if ($port -and $address -notin '0.0.0.0', '*') { [pscustomobject]@{ Address = $address; Port = $port } }
        }
    }
}
function Get-LocalAddress { (Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred -ErrorAction SilentlyContinue).IPAddress }
function Get-OpenPort { Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | ForEach-Object { "$($_.LocalAddress)/$($_.LocalPort)" } }
function Restart-Relay { Restart-Service iphlpsvc -Force -ErrorAction Stop }
function Wait-Moment([int]$Seconds) { Start-Sleep -Seconds $Seconds }

function Get-RelayState {
    # none: no rules. broken: a rule should work and does not. waiting: the network is not here yet. working: all fine.
    $rules = @(Get-RelayRule)
    if (-not $rules.Count) { return 'none' }
    $here = @(Get-LocalAddress)
    $due = @($rules | Where-Object { $_.Address -in $here })
    if (-not $due.Count) { return 'waiting' }
    $open = @(Get-OpenPort)
    if (@($due | Where-Object { "$($_.Address)/$($_.Port)" -notin $open }).Count) { return 'broken' }
    if ($due.Count -lt $rules.Count) { return 'waiting' }
    'working'
}

function Repair-Relay([int]$WaitSeconds) {
    $broken = 0
    for ($spent = 0; $spent -le $WaitSeconds; $spent += 5) {
        $state = Get-RelayState
        if ($state -eq 'none') { return 0, 'There are no relay rules, so there is nothing to repair.' }
        if ($state -eq 'working') { return 0, 'The relay was already working. Nothing was changed.' }
        # Look twice, so a relay that is just coming up by itself is left alone.
        if ($state -eq 'broken') { $broken++ } else { $broken = 0 }
        if ($broken -ge 2) {
            try { Restart-Relay } catch { return 1, "Could not restart IP Helper: $($_.Exception.Message)" }
            foreach ($try in 1..10) {
                Wait-Moment 2
                if ((Get-RelayState) -in 'working', 'waiting') { return 0, 'Repaired: IP Helper was restarted and the relay works.' }
            }
            return 1, 'IP Helper was restarted, but the relay still does not work.'
        }
        Wait-Moment 5
    }
    2, 'The WSL network did not appear in time, or its address has changed. Nothing was changed.'
}

if ($MyInvocation.InvocationName -eq '.') { return }  # loaded by the tests
if ($CheckOnly) { "Relay: $(Get-RelayState)"; exit 0 }
$code, $said = Repair-Relay $WaitSeconds
$line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $said"
$line
try { Add-Content -Path (Join-Path $PSScriptRoot 'log.txt') -Value $line -Encoding ASCII } catch { }
exit $code
