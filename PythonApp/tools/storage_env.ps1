# Dot-source from a project terminal: . .\PythonApp\tools\storage_env.ps1
# Keep project temporary files/caches on D: without changing Windows globally.
$navStorage = 'D:\NavAppStorage'
foreach ($folder in @("$navStorage\Temp", "$navStorage\Gradle", "$navStorage\Kivy", 'D:\DevCache\pip')) {
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
}
$env:TEMP = "$navStorage\Temp"
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:\DevCache\pip'
$env:KIVY_HOME = "$navStorage\Kivy"
$env:GRADLE_USER_HOME = "$navStorage\Gradle"
$env:ANDROID_HOME = 'D:\Android\Sdk'
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
Write-Host 'Project temporary files, caches and Android SDK use D: in this terminal.'
