"""Verify a downloaded Gradle archive and seed the Linux wrapper cache."""
import argparse
import hashlib
from pathlib import Path
import shutil
import zipfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    url = "https://services.gradle.org/distributions/gradle-8.14.3-all.zip"
    expected = "ed1a8d686605fd7c23bdf62c7fc7add1c5b23b2bbc3721e661934ef4a4911d7c"
    with args.archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected:
        raise SystemExit("Gradle checksum mismatch; cache was not changed.")
    with zipfile.ZipFile(args.archive) as archive:
        if archive.testzip() is not None:
            raise SystemExit("Gradle ZIP validation failed.")
    number = int.from_bytes(hashlib.md5(url.encode(), usedforsecurity=False).digest(), "big")
    key = ""
    while number:
        number, remainder = divmod(number, 36)
        key = "0123456789abcdefghijklmnopqrstuvwxyz"[remainder] + key
    destination = Path.home() / ".gradle/wrapper/dists/gradle-8.14.3-all" / key
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / "gradle-8.14.3-all.zip"
    staging = target.with_suffix(".zip.tmp")
    shutil.copyfile(args.archive, staging)
    staging.replace(target)
    print(f"Verified Gradle archive cached: {target}")


if __name__ == "__main__":
    main()
