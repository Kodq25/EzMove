param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[a-zA-Z0-9_-]+$')]
    [string]$Recipe,

    [Parameter(Mandatory = $true)]
    [uri]$Url
)

$ErrorActionPreference = 'Stop'
if ($Url.Scheme -ne 'https') {
    throw 'Use an official HTTPS download URL.'
}
$filename = [System.IO.Path]::GetFileName($Url.AbsolutePath)
if (-not $filename -or $filename -notmatch '\.(tar\.gz|tar\.xz|tar\.bz2|zip|tgz)$') {
    throw 'The URL must end with the archive filename expected by the recipe.'
}

# Start Ubuntu before accessing its filesystem through the Windows share.
wsl -d Ubuntu -- true
if ($LASTEXITCODE -ne 0) { throw 'Could not start Ubuntu.' }

$cache = "\\wsl.localhost\Ubuntu\home\kodaq\navapp-python-build\.buildozer\android\platform\build-arm64-v8a\packages\$Recipe"
New-Item -ItemType Directory -Force -Path $cache | Out-Null
$destination = Join-Path $cache $filename
$temporary = Join-Path ([System.IO.Path]::GetTempPath()) ("navapp-" + [guid]::NewGuid().ToString('N') + '-' + $filename)

$downloadUrl = $Url.AbsoluteUri
$downloadHeaders = @()
$expectedSize = $null
$expectedDigest = $null
# Resolve the exact release asset through GitHub's API when its main host stalls.
if ($Url.Host -eq 'github.com' -and $Url.AbsolutePath -match '^/([^/]+)/([^/]+)/releases/download/([^/]+)/([^/]+)$') {
    $releaseApi = "https://api.github.com/repos/$($Matches[1])/$($Matches[2])/releases/tags/$($Matches[3])"
    $release = Invoke-RestMethod -Uri $releaseApi -TimeoutSec 30
    $asset = @($release.assets | Where-Object name -eq $filename)
    if ($asset.Count -ne 1) { throw 'Could not identify the exact GitHub release asset.' }
    $downloadUrl = $asset[0].url
    $expectedSize = $asset[0].size
    $expectedDigest = $asset[0].digest
    $downloadHeaders = @('--header', 'Accept: application/octet-stream')
    Write-Host 'Using the official GitHub release-asset API.'
}

Write-Host "Downloading $Recipe through Windows..."
try {
    curl.exe --fail --location --retry 3 --connect-timeout 15 --max-time 600 `
        @downloadHeaders $downloadUrl --output $temporary
    if ($LASTEXITCODE -ne 0) { throw "Download failed; cache was not changed. curl exit code: $LASTEXITCODE" }

    if ($null -ne $expectedSize -and (Get-Item -LiteralPath $temporary).Length -ne $expectedSize) {
        throw 'Download size does not match the official release asset.'
    }
    if ($expectedDigest -and $expectedDigest.StartsWith('sha256:')) {
        if ((Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash -ne $expectedDigest.Substring(7)) {
            throw 'Download checksum does not match the official release asset.'
        }
    }

    tar.exe -tf $temporary > $null
    if ($LASTEXITCODE -ne 0) { throw 'Archive is incomplete or invalid; cache was not changed.' }

    Copy-Item -LiteralPath $temporary -Destination $destination -Force
    New-Item -ItemType File -Force -Path (Join-Path $cache ".mark-$filename") | Out-Null
    Write-Host "Archive validated and cached: $destination"
    Write-Host 'You can now resume the build.'
}
finally {
    if (Test-Path -LiteralPath $temporary) {
        Remove-Item -LiteralPath $temporary
    }
}
