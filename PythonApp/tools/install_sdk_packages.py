"""Recover SDK downloads via Google's alternate HTTPS hostname.

Usage: python install_sdk_packages.py SDK_ROOT REPOSITORY_XML CACHE_DIR
Checks Google's published size/SHA-1 before extracting official SDK packages.
Run with sdkmanager stopped; existing complete packages are preserved.
"""
import hashlib
from pathlib import Path
import shutil
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile


def main():
    sdk, metadata, cache = map(Path, sys.argv[1:])
    cache.mkdir(parents=True, exist_ok=True)
    tree = ET.parse(metadata)
    for node in tree.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    packages = {p.attrib["path"]: p for p in tree.getroot().findall("remotePackage")}
    for name in ("platforms;android-36", "build-tools;36.0.0", "platform-tools"):
        package = packages[name]
        archive = next(a for a in package.findall("archives/archive")
                       if a.findtext("host-os") in (None, "linux"))
        record = archive.find("complete")
        filename = record.findtext("url")
        expected_size = int(record.findtext("size"))
        expected_hash = record.findtext("checksum").strip().lower()
        target = sdk.joinpath(*name.split(";"))
        if (target / "source.properties").exists():
            print("Already installed:", name, flush=True)
            continue
        local = cache / Path(filename).name
        if not local.exists() or local.stat().st_size != expected_size:
            print("Downloading:", filename, flush=True)
            with urllib.request.urlopen("https://dl-ssl.google.com/android/repository/" + filename,
                                        timeout=30) as response, local.open("wb") as output:
                shutil.copyfileobj(response, output)
        with local.open("rb") as source:
            actual = hashlib.file_digest(source, "sha1").hexdigest()
        if local.stat().st_size != expected_size or actual != expected_hash:
            raise RuntimeError("SDK checksum/size mismatch: " + filename)
        with zipfile.ZipFile(local) as bundle:
            for item in bundle.infolist():
                relative = Path(*Path(item.filename).parts[1:])
                if not relative.parts:
                    continue
                destination = (target / relative).resolve()
                if not destination.is_relative_to(target.resolve()):
                    raise RuntimeError("Unsafe archive path")
                if item.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(item) as source, destination.open("wb") as output:
                        shutil.copyfileobj(source, output)
                    permissions = (item.external_attr >> 16) & 0o777
                    if permissions:
                        destination.chmod(permissions)
        if not (target / "source.properties").exists():
            raise RuntimeError("SDK archive has an unexpected layout")
        print("Verified and installed:", name, flush=True)


if __name__ == "__main__":
    main()
