"""Populate SDL_image's nested sources without Git network transfers.

Run on Windows with Python 3.12+. Uses official GitHub API/codeload endpoints,
downloads requested branches, and follows pinned gitlinks for nested submodules.
Existing nonempty source directories are preserved. No build should be running.
"""
import configparser
import json
import re
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
from urllib.parse import quote, urlparse


def get_json(url):
    result = subprocess.run([
        "curl.exe", "--fail", "--silent", "--show-error", "--location",
        "--retry", "2", "--connect-timeout", "15", "--max-time", "45",
        "--header", "Accept: application/vnd.github+json", url,
    ], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def repository(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        raise ValueError(f"Unsupported submodule source: {url}")
    name = parsed.path.strip("/").removesuffix(".git")
    if len(name.split("/")) != 2:
        raise ValueError("Invalid repository name")
    return name


def tree(repo, ref):
    url = f"https://api.github.com/repos/{repo}/git/trees/{quote(ref, safe='')}?recursive=1"
    data = get_json(url)
    if data.get("truncated"):
        raise RuntimeError("Repository tree is truncated; cannot resolve all submodules")
    return data["sha"], {item["path"]: item["sha"] for item in data["tree"] if item["type"] == "commit"}


def modules(root):
    path = root / ".gitmodules"
    if not path.exists():
        return []
    config = configparser.ConfigParser(interpolation=None)
    config.read(path, encoding="utf-8")
    return [dict(config[section]) for section in config.sections()]


def install(repo, ref, destination):
    if destination.exists() and any(destination.iterdir()):
        print(f"Preserving existing sources: {destination.name}", flush=True)
        return
    print(f"Downloading {repo} at {ref}", flush=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="navapp-source-") as temporary:
        workspace = Path(temporary)
        archive = workspace / "source.tar.gz"
        subprocess.run(["curl.exe", "--fail", "--location", "--retry", "3",
                        "--connect-timeout", "15", "--max-time", "600",
                        f"https://codeload.github.com/{repo}/tar.gz/{ref}",
                        "--output", str(archive)], check=True)
        unpack = workspace / "unpack"
        with tarfile.open(archive, "r:gz") as bundle:
            bundle.extractall(unpack, filter="data")
        roots = list(unpack.iterdir())
        if len(roots) != 1 or not roots[0].is_dir():
            raise RuntimeError("Unexpected source archive structure")
        root = roots[0]
        children = modules(root)
        gitlinks = {}
        if children:
            # Pin an archive with submodules before resolving its gitlinks, so
            # a moving branch cannot mix source trees from different commits.
            url = f"https://api.github.com/repos/{repo}/commits/{quote(ref, safe='')}"
            commit = ref if re.fullmatch(r"[0-9a-f]{40}", ref) else get_json(url)["sha"]
            if ref != commit:
                return install(repo, commit, destination)
            _, gitlinks = tree(repo, commit)
        for module in children:
            child = (root / module["path"]).resolve()
            if not child.is_relative_to(root.resolve()):
                raise RuntimeError("Unsafe submodule path")
            revision = gitlinks.get(module["path"])
            if not revision:
                raise RuntimeError(f"Missing pinned revision: {module['path']}")
            install(repository(module["url"]), revision, child)
        # Stage next to the destination, then rename; failed transfers cannot
        # leave a half-populated directory that p4a would mistake for complete.
        staged = Path(tempfile.mkdtemp(prefix=".navapp-staged-", dir=destination.parent))
        try:
            shutil.copytree(root, staged, dirs_exist_ok=True)
            (staged / ".navapp-source-revision").write_text(ref + "\n")
            if destination.exists():
                destination.rmdir()  # Only an empty destination may be replaced.
            staged.rename(destination)
        except BaseException:
            shutil.rmtree(staged)
            raise
    print(f"Ready: {destination.name}", flush=True)


def main():
    subprocess.run(["wsl", "-d", "Ubuntu", "--", "true"], check=True)
    root = Path(r"\\wsl.localhost\Ubuntu\home\kodaq\navapp-python-build")
    image = root / ".buildozer/android/platform/build-arm64-v8a/build/bootstrap_builds/sdl2/jni/SDL2_image"
    if not (image / ".gitmodules").exists():
        raise RuntimeError("SDL_image has not been unpacked by the build yet")
    for module in modules(image):
        flag = {"external/libjxl": "SUPPORT_JXL", "external/libavif": "SUPPORT_AVIF",
                "external/dav1d": "SUPPORT_AVIF"}.get(module["path"])
        if flag and re.search(r"(?m)^" + flag + r"\s*\?=\s*false\s*$", (image / "Android.mk").read_text()):
            print("Disabled in Android.mk; skipping:", module["path"], flush=True)
            continue
        destination = (image / module["path"]).resolve()
        if not destination.is_relative_to(image.resolve()):
            raise RuntimeError("Unsafe submodule destination")
        install(repository(module["url"]), module["branch"], destination)
    print("SDL_image external sources are ready. Resume the build.", flush=True)


if __name__ == "__main__":
    main()
