# Called only after an explicit installer selection. The rule is scoped to the paired host.
param([Parameter(Mandatory=$true)][ipaddress]$Server, [Parameter(Mandatory=$true)][ipaddress]$Client)
$ErrorActionPreference = 'Stop'
foreach ($ip in @($Server,$Client)) {
    if ($ip.IPAddressToString -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)') {throw 'Private IPv4 only'}
}
$nic = Get-NetIPAddress -IPAddress $Server.IPAddressToString -AddressFamily IPv4
if ((Get-NetConnectionProfile -InterfaceIndex $nic.InterfaceIndex).NetworkCategory -ne 'Private') {
    throw 'Select a trusted private network in Windows first'
}
$name = 'Gufo-EVO-X3-HTTPS-18443'
if (Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue) {
    Set-NetFirewallRule -Name $name -Profile Private -Direction Inbound -Action Allow -Enabled True -Protocol TCP -LocalPort 18443 -LocalAddress $Server.IPAddressToString -RemoteAddress $Client.IPAddressToString
} else {
    New-NetFirewallRule -Name $name -DisplayName 'Gufo EVO-X3 HTTPS (one client)' -Profile Private -Direction Inbound -Action Allow -Protocol TCP -LocalPort 18443 -LocalAddress $Server.IPAddressToString -RemoteAddress $Client.IPAddressToString
}
