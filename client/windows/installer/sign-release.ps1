<#
.SYNOPSIS
    Signs ANet Windows executables (ANetDesktop.exe, quiet MCP launchers, and ANetSetup-*.exe)
    using Windows SDK signtool.exe (PFX, Cert Store Thumbprint, or Azure Trusted Signing dlib).

.EXAMPLE
    .\sign-release.ps1 -TargetFiles .\ANetSetup-0.3.0-preview.13.exe -Thumbprint "0123456789ABCDEF..."
    .\sign-release.ps1 -TargetFiles .\ANetSetup-0.3.0-preview.13.exe -PfxPath .\cert.pfx -PfxPassword $secPwd
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$TargetFiles,

    [string]$Thumbprint = "",
    [string]$PfxPath = "",
    [string]$PfxPassword = "",
    [string]$AzureDlibPath = "",
    [string]$AzureMetadataPath = "",
    [string]$TimestampUrl = "http://timestamp.digicert.com",
    [string]$SignToolPath = ""
)

$ErrorActionPreference = "Stop"

function Resolve-SignTool {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path -LiteralPath $Explicit)) { return (Resolve-Path $Explicit).Path }
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $kitsRoot = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
    if (Test-Path -LiteralPath $kitsRoot) {
        $found = Get-ChildItem -Path $kitsRoot -Filter "signtool.exe" -Recurse -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match "\\x64\\signtool\.exe$" } |
            Sort-Object FullName -Descending |
            Select-Object -First 1
        if ($found) { return $found.FullName }
    }
    throw "signtool.exe not found. Install Windows 10/11 SDK or pass -SignToolPath."
}

$signtool = Resolve-SignTool -Explicit $SignToolPath
Write-Host "Using SignTool: $signtool"

foreach ($file in $TargetFiles) {
    $resolved = (Resolve-Path -LiteralPath $file).Path
    $signArgs = @("sign", "/fd", "SHA256", "/td", "SHA256", "/tr", $TimestampUrl)

    if ($AzureDlibPath -and $AzureMetadataPath) {
        $signArgs += @("/dlib", $AzureDlibPath, "/dmdf", $AzureMetadataPath)
    } elseif ($PfxPath) {
        $signArgs += @("/f", $PfxPath)
        if ($PfxPassword) { $signArgs += @("/p", $PfxPassword) }
    } elseif ($Thumbprint) {
        $signArgs += @("/sha1", $Thumbprint)
    } else {
        throw "Provide one signing credential mode: -Thumbprint, -PfxPath, or -AzureDlibPath + -AzureMetadataPath."
    }

    $signArgs += $resolved
    & $signtool @signArgs
    if ($LASTEXITCODE -ne 0) {
        throw "signtool failed on $resolved with exit code $LASTEXITCODE"
    }

    $sig = Get-AuthenticodeSignature -LiteralPath $resolved
    if ($sig.Status -ne "Valid") {
        throw "Authenticode verification did not return Valid for $resolved (actual: $($sig.Status))"
    }
    $sha = (Get-FileHash -Algorithm SHA256 -LiteralPath $resolved).Hash.ToLowerInvariant()
    Write-Host "SIGNED_AND_VERIFIED: $resolved sha256=$sha subject=$($sig.SignerCertificate.Subject)"
}
