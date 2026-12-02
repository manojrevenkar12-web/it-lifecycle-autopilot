<#
.SYNOPSIS
    Break-glass leaver runbook for Entra ID, M365 and Intune, for when the autopilot service is down.

.DESCRIPTION
    Does what the autopilot's leaver job does in Microsoft systems, in the same order:
    returns licences, removes group memberships, disables the account, revokes sign-in sessions,
    and retires the person's Intune devices. Every step is written to a JSON log next to the script,
    so the autopilot's nightly reconcile and the audit log can pick it up.

    Requires the Microsoft.Graph PowerShell SDK and an app registration or admin with:
    User.ReadWrite.All, Group.ReadWrite.All, Directory.ReadWrite.All, DeviceManagementManagedDevices.PrivilegedOperations.All

.EXAMPLE
    ./Invoke-LeaverRunbook.ps1 -UserPrincipalName ann.adler@northwind.example -WhatIf
#>
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[^@\s]+@[^@\s]+$')]
    [string]$UserPrincipalName,

    [string]$LogPath = (Join-Path -Path $PSScriptRoot -ChildPath 'leaver-runbook.log.jsonl'),

    [switch]$KeepGroups
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:LogFile = $LogPath

function Write-Step {
    param([string]$Step, [string]$Detail, [string]$Outcome)
    $entry = [ordered]@{
        t       = (Get-Date).ToUniversalTime().ToString('o')
        actor   = 'runbook'
        upn     = $UserPrincipalName
        step    = $Step
        detail  = $Detail
        outcome = $Outcome
    }
    ($entry | ConvertTo-Json -Compress) | Add-Content -Path $script:LogFile
    Write-Verbose -Message "$Step $Detail $Outcome"
}

function Invoke-WithRetry {
    param([scriptblock]$Action, [string]$Step, [int]$MaxAttempts = 5)
    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        try {
            return & $Action
        }
        catch {
            $status = $_.Exception.Response.StatusCode.value__
            $retryable = $status -in 429, 500, 502, 503, 504
            if (-not $retryable -or $attempt -eq $MaxAttempts) {
                Write-Step -Step $Step -Detail $_.Exception.Message -Outcome 'failed'
                throw
            }
            $wait = [math]::Min(300, [math]::Pow(3, $attempt) * 5)
            $retryAfter = $_.Exception.Response.Headers.RetryAfter.Delta
            if ($retryAfter) { $wait = $retryAfter.TotalSeconds }
            Start-Sleep -Seconds $wait
        }
    }
}

$user = Invoke-WithRetry -Step 'lookup' -Action {
    Get-MgUser -UserId $UserPrincipalName -Property 'id,accountEnabled,assignedLicenses'
}
if (-not $user) {
    Write-Step -Step 'lookup' -Detail 'not found' -Outcome 'skipped'
    return
}

$skus = @($user.AssignedLicenses | ForEach-Object { $_.SkuId })
if ($skus.Count -gt 0 -and $PSCmdlet.ShouldProcess($UserPrincipalName, "Remove $($skus.Count) licence(s)")) {
    Invoke-WithRetry -Step 'licences' -Action {
        Set-MgUserLicense -UserId $user.Id -AddLicenses @() -RemoveLicenses $skus | Out-Null
    }
    Write-Step -Step 'licences' -Detail ($skus -join ',') -Outcome 'removed'
}

if (-not $KeepGroups) {
    $groups = Invoke-WithRetry -Step 'groups' -Action { Get-MgUserMemberOf -UserId $user.Id -All }
    foreach ($group in $groups | Where-Object { $_.AdditionalProperties['@odata.type'] -eq '#microsoft.graph.group' }) {
        if ($PSCmdlet.ShouldProcess($group.Id, "Remove $UserPrincipalName from group")) {
            Invoke-WithRetry -Step 'group' -Action {
                Remove-MgGroupMemberByRef -GroupId $group.Id -DirectoryObjectId $user.Id
            }
            Write-Step -Step 'group' -Detail $group.Id -Outcome 'removed'
        }
    }
}

if ($user.AccountEnabled -and $PSCmdlet.ShouldProcess($UserPrincipalName, 'Disable account and revoke sessions')) {
    Invoke-WithRetry -Step 'disable' -Action { Update-MgUser -UserId $user.Id -AccountEnabled:$false }
    Invoke-WithRetry -Step 'revoke' -Action { Revoke-MgUserSignInSession -UserId $user.Id | Out-Null }
    Write-Step -Step 'disable' -Detail 'account disabled, sessions revoked' -Outcome 'done'
}

$devices = Invoke-WithRetry -Step 'devices' -Action {
    Get-MgDeviceManagementManagedDevice -Filter "userPrincipalName eq '$UserPrincipalName'" -All
}
foreach ($device in $devices) {
    if ($PSCmdlet.ShouldProcess($device.DeviceName, 'Retire Intune device')) {
        Invoke-WithRetry -Step 'retire' -Action { Invoke-MgRetireDeviceManagementManagedDevice -ManagedDeviceId $device.Id }
        Write-Step -Step 'retire' -Detail $device.DeviceName -Outcome 'requested'
    }
}
