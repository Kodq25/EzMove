[app]
title = NavApp
package.name = navapppython
package.domain = com.example
source.dir = .
source.include_exts = py,kv,png,jpg,atlas,json
source.exclude_dirs = tests,__pycache__,.venv,bin,.buildozer,toolchain,tools
source.exclude_patterns = config.example.json
version = 1.0.0
requirements = python3,kivy==2.3.1,kivy_garden.mapview==1.0.6,plyer==2.1.0,requests,certifi,openssl,sqlite3,pyjnius,websocket-client
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,ACCESS_NETWORK_STATE,ACCESS_COARSE_LOCATION,ACCESS_FINE_LOCATION
android.api = 36
android.ndk = 29
p4a.branch = develop
# Optional local toolchain override via APP_P4A_SOURCE_DIR.
p4a.source_dir =
# Optional installed Ant override via APP_ANDROID_ANT_PATH.
android.ant_path =
android.skip_update = False
android.minapi = 24
android.archs = arm64-v8a, armeabi-v7a
android.release_artifact = apk
android.accept_sdk_license = True
android.allow_backup = False

[buildozer]
log_level = 2
warn_on_root = 1
