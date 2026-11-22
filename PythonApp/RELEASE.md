# Release build and signing

Build from the existing Linux workspace with `bash build_wsl.sh release`.
The specification selects an APK. Native dependencies are reused from its cache.

## Verified Windows packaging fallback (2026-11-15)

The generated p4a project is staged at `D:\NavAppStorage\ReleaseBuild`.
Its precompiled ARM64 libraries and Python assets come from the WSL build.
For this workspace, packaging also succeeds offline with Java 21, Gradle 8.14.3,
Android SDK 36, and the SDK's AAPT2 executable:

```powershell
$env:JAVA_HOME = 'C:\Program Files\JetBrains\IntelliJ IDEA 2025.3.3\jbr'
$env:GRADLE_USER_HOME = 'D:\NavAppStorage\Gradle'
cd D:\NavAppStorage\ReleaseBuild
& D:\NavAppStorage\Gradle\wrapper\dists\gradle-8.14.3-all\10utluxaxniiv4wxiphsi49nj\gradle-8.14.3\bin\gradle.bat --console=plain --offline '-Pandroid.aapt2FromMavenOverride=D:/Android/Sdk/build-tools/36.0.0/aapt2.exe' assembleRelease
```

The staged Gradle project resolves five lint artifacts from the verified local
Maven repository at `D:\NavAppStorage\Maven`. `tools/cache_release_dependencies.py`
downloads those artifacts and checks their published checksums. The build includes
`lintVitalAnalyzeRelease`; lint is not skipped. Android Studio's Java 25 runtime
is too new for this Gradle version. Java 21 packaging passed.

After changing application code, regenerate the p4a project and refresh the staged
`src`, `libs` and build files before using this fallback. Do not ship stale assets.

## Signing

The release identity created on 2026-11-13 is stored outside the repository:

- Keystore: `D:\NavAppStorage\Signing\navapp-release.p12`
- Alias: `navapp-release`
- Password file: `D:\NavAppStorage\Signing\navapp-release.password`

The directory permits the current Windows user and SYSTEM. Back up both files
to secure storage before distributing the app. Updates must use the same key.
Do not commit these files or send the password in chat.

From `D:\Projects\NavApp`, sign a release APK with:

```powershell
$env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr'
.\PythonApp\tools\sign_release.ps1 -InputApk PATH_TO_UNSIGNED_RELEASE_APK -OutputApk .\PythonApp\bin\navapppython-1.0.0-arm64-v8a-release.apk
```

The helper rejects debuggable APKs, aligns native libraries for 16 KB pages,
signs without putting passwords on the command line, and verifies the result.

The emulator's existing debug installation uses a different signing key. A
release APK cannot update it in place. Preserve its data before intentionally
replacing it, or install the release on a separate device. Signing does not
replace real-phone validation or resolve the recorded emulator cold-start issue.
