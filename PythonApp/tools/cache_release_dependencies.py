"""Recover the five release-lint JARs missing from this machine's Gradle cache.

Downloads only from Google's Maven host and Maven Central, verifies published
SHA-1 plus ZIP integrity, and publishes a local Maven repository. Gradle's
offline resolver also needs repository metadata, not just content-addressed JARs.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import subprocess
import shutil
import tempfile
import zipfile

ROOT = Path('D:/NavAppStorage/Gradle/caches/modules-2/files-2.1')
ARTIFACTS = [
    ('com.android.tools.lint', 'lint-checks', '31.11.0'),
    ('com.android.tools.lint', 'lint-api', '31.11.0'),
    ('com.android.tools.external.com-intellij', 'intellij-core', '31.11.0'),
    ('com.android.tools.external.com-intellij', 'kotlin-compiler', '31.11.0'),
    ('org.codehaus.groovy', 'groovy', '3.0.22'),
]


def fetch(item):
    group, artifact, version = item
    base = ('https://dl-ssl.google.com/dl/android/maven2/' if group.startswith('com.android.')
            else 'https://repo.maven.apache.org/maven2/')
    name = f'{artifact}-{version}.jar'
    url = base + group.replace('.', '/') + f'/{artifact}/{version}/{name}'
    with tempfile.TemporaryDirectory(dir='D:/NavAppStorage/Temp') as folder:
        jar, checksum = Path(folder, name), Path(folder, 'checksum')
        for remote, local in ((url + '.sha1', checksum), (url, jar)):
            subprocess.run(['curl.exe', '-fsSL', '--connect-timeout', '10', '--max-time',
                            '180', '--retry', '1', remote, '-o', str(local)], check=True)
        expected = checksum.read_text().strip().split()[0].lower()
        with jar.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha1').hexdigest()
        if expected != actual:
            raise ValueError(f'Checksum mismatch: {name}')
        with zipfile.ZipFile(jar) as archive:
            if archive.testzip() is not None:
                raise ValueError(f'Invalid ZIP: {name}')
        target = ROOT / group / artifact / version / actual / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(jar.read_bytes())
        local = Path('D:/NavAppStorage/Maven') / group.replace('.', '/') / artifact / version
        local.mkdir(parents=True, exist_ok=True)
        pom = next((ROOT / group / artifact / version).glob(f'*/{artifact}-{version}.pom'))
        shutil.copy2(pom, local / pom.name)
        shutil.copy2(target, local / name)
    print(f'Verified and cached: {name}', flush=True)


if __name__ == '__main__':
    with ThreadPoolExecutor(max_workers=3) as workers:
        list(workers.map(fetch, ARTIFACTS))
