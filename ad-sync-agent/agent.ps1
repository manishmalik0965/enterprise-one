# Enterprise One AD sync agent — runs on a domain-joined machine on the office
# network (the DC itself is ideal), where the domain controller IS visible.
# It reads users + groups from AD and pushes them to Enterprise One. It never
# sends or needs any password: it authenticates with a push key created in
# Enterprise One -> AD Integration -> "Create sync-agent key".
#
# Run:  powershell -ExecutionPolicy Bypass -File agent.ps1 -Portal https://enterprise.blackgrass.xyz -PushKey "PASTE_KEY_HERE"
# Schedule it (e.g. every 30 minutes) with Task Scheduler for fresh data.
param(
  [string]$Portal = "https://enterprise.blackgrass.xyz",
  [Parameter(Mandatory=$true)][string]$PushKey
)
$users = Get-ADUser -Filter * -Properties DisplayName, EmailAddress, MemberOf | ForEach-Object {
  @{ dn = $_.DistinguishedName; sam = $_.SamAccountName; display_name = $_.DisplayName;
     email = $_.EmailAddress; member_of = @($_.MemberOf) }
}
$groups = Get-ADGroup -Filter * -Properties Members | ForEach-Object {
  @{ dn = $_.DistinguishedName; sam = $_.SamAccountName; display_name = $_.Name;
     members = @($_.Members) }
}
$body = @{ users = $users; groups = $groups } | ConvertTo-Json -Depth 4
$resp = Invoke-RestMethod -Uri "$Portal/api/v1/ad/push" -Method Post -Body $body `
  -ContentType "application/json" -Headers @{ "X-AD-Push-Key" = $PushKey }
Write-Output ("Pushed {0} users, {1} groups." -f $resp.users, $resp.groups)
