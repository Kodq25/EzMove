param(
    [Parameter(Mandatory=$true)][string]$InputApk,
    [Parameter(Mandatory=$true)][string]$OutputApk,
    [string]$SigningDirectory = 'D:\NavAppStorage\Signing',
    [string]$BuildTools = 'D:\Android\Sdk\build-tools\36.0.0'
)
$ErrorActionPreference = 'Stop'
$source = (Resolve-Path -LiteralPath $InputApk).Path
$destination = [IO.Path]::GetFullPath($OutputApk)
if ($source -eq $destination) { throw 'Input and output APK must differ' }
$keystore = Join-Path $SigningDirectory 'navapp-release.p12'
$passwordFile = Join-Path $SigningDirectory 'navapp-release.password'
foreach ($file in @($keystore, $passwordFile)) {
    if (-not (Test-Path -LiteralPath $file)) { throw "Missing signing file: $file" }
}
$badging = & "$BuildTools\aapt.exe" dump badging $source
if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect APK' }
if ($badging -match 'application-debuggable') { throw 'Refusing to release-sign a debuggable APK' }
$aligned = $destination + '.aligned.apk'
try {
    & "$BuildTools\zipalign.exe" -P 16 -f 4 $source $aligned
    if ($LASTEXITCODE -ne 0) { throw 'APK alignment failed' }
    & "$BuildTools\apksigner.bat" sign --ks $keystore --ks-key-alias navapp-release --ks-pass "file:$passwordFile" --out $destination $aligned
    if ($LASTEXITCODE -ne 0) { throw 'APK signing failed' }
    & "$BuildTools\apksigner.bat" verify --verbose $destination
    if ($LASTEXITCODE -ne 0) { throw 'APK signature verification failed' }
    & "$BuildTools\zipalign.exe" -c -P 16 4 $destination
    if ($LASTEXITCODE -ne 0) { throw 'Signed APK alignment verification failed' }
    Get-FileHash -LiteralPath $destination -Algorithm SHA256
} finally {
    if (Test-Path -LiteralPath $aligned) { Remove-Item -LiteralPath $aligned }
}
