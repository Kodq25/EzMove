#!/usr/bin/env bash
# Run from the copied Linux build workspace. Reuses validated local toolchains.
set -euo pipefail
cd "$(dirname "$0")"
source "${NAVAPP_BUILD_VENV:-$HOME/navapp-build-env}/bin/activate"
if [[ -d "$PWD/toolchain/python-for-android-develop" ]]; then
    export APP_P4A_SOURCE_DIR="$PWD/toolchain/python-for-android-develop"
fi
if [[ -x "$PWD/toolchain/apache-ant-1.10.18/bin/ant" ]]; then
    export APP_ANDROID_ANT_PATH="$PWD/toolchain/apache-ant-1.10.18"
fi
sdk_dir="$HOME/.buildozer/android/platform/android-sdk"
if [[ -f "$sdk_dir/platforms/android-36/source.properties" &&
      -x "$sdk_dir/build-tools/36.0.0/aidl" &&
      -x "$sdk_dir/platform-tools/adb" ]]; then
    export APP_ANDROID_SKIP_UPDATE=True
fi
export PYTHONUNBUFFERED=1
if [[ -d "$PWD/toolchain/wheelhouse" ]]; then
    export PIP_FIND_LINKS="$PWD/toolchain/wheelhouse${PIP_FIND_LINKS:+ $PIP_FIND_LINKS}"
fi
build_mode="${1:-debug}"
case "$build_mode" in
    debug|release) ;;
    *) printf 'Usage: bash build_wsl.sh [debug|release]\n' >&2; exit 2 ;;
esac
exec buildozer -v android "$build_mode"
