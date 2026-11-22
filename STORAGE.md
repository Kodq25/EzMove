# Storage on D:

Use `D:\Projects\NavApp` as the workspace in VS Code.

| Data | Physical location |
| --- | --- |
| Source, Git, Python venv, APKs | `D:\Projects\NavApp` |
| Windows Android SDK | `D:\Android\Sdk` |
| Android emulator metadata and other AVDs | `D:\Android\UserHome` |
| Pixel 9 Pro data | `D:\Android\avd\Pixel_9_Pro.avd` |
| Ubuntu virtual disk, Linux SDK/NDK, Buildozer, Gradle and build files | `D:\WSL\Ubuntu\ext4.vhdx` |
| Windows pip cache | `D:\DevCache\pip` |
| Desktop preview database (old AppData path is a junction) | `D:\NavAppStorage\DesktopData` |
| Kivy logs/config in configured project terminals | `D:\NavAppStorage\Kivy` |
| Migration scripts and copy logs | `D:\NavAppStorage` |

The old SDK, Android user-home, pip-cache and Ubuntu registration paths use
compatibility junctions. Linux paths inside Ubuntu remain unchanged.

New VS Code terminals in the D: workspace use D: temporary/cache paths through
`.vscode/settings.json`. For external PowerShell terminals, run:

```powershell
cd D:\Projects\NavApp
. .\PythonApp\tools\storage_env.ps1
```

Sync source changes to the existing Linux build workspace using:

```powershell
wsl -d Ubuntu -- bash -lc 'cp /mnt/d/Projects/NavApp/PythonApp/main.py ~/navapp-python-build/; cp /mnt/d/Projects/NavApp/PythonApp/navapp/*.py ~/navapp-python-build/navapp/'
```

The original C: workspace was locked by open processes and is retained as a
fallback copy. It is **not** kept synchronized with D:. Do not edit both copies.
Close its editor/terminal windows before removing it in a later cleanup.
The D: workspace is outside OneDrive and does not inherit OneDrive synchronization.
Windows and installed application binaries remain on C:. Other applications'
temporary files and caches are not relocated by this project configuration.
