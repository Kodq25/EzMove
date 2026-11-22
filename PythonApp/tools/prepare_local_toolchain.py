"""Use GitHub's equivalent archive endpoint in the local p4a checkout only.

Preserves recipe filenames, tags and checksum checks. Does not alter dependencies
or disable TLS. Pass the extracted python-for-android directory as the argument.
"""
from pathlib import Path
import sys

path = Path(sys.argv[1]) / "pythonforandroid" / "recipe.py"
source = path.read_text()
marker = "        # NavApp: use the direct GitHub archive endpoint.\n"
if marker not in source:
    needle = "        info('Downloading {} from {}'.format(self.name, url))\n"
    if source.count(needle) != 1:
        raise RuntimeError("Unsupported p4a downloader; review before patching")
    patch = marker + '''        archive_url = urlparse(url)
        if archive_url.netloc == 'github.com' and '/archive/' in archive_url.path:
            repository, reference = archive_url.path.strip('/').split('/archive/', 1)
            for suffix, kind in (('.tar.gz', 'tar.gz'), ('.zip', 'zip')):
                if reference.endswith(suffix):
                    url = 'https://codeload.github.com/{}/{}/{}'.format(
                        repository, kind, reference[:-len(suffix)])
                    break

'''
    backup = path.with_suffix(".py.original")
    if not backup.exists():
        backup.write_text(source)
    path.write_text(source.replace(needle, patch + needle))
    print("Configured direct GitHub archive downloads:", path)
else:
    print("Direct GitHub archive downloads already configured")

source = path.read_text()
needle = "                    urlretrieve(url, target, report_hook)"
replacement = '''                    # NavApp: bounded transfers with IPv4/IPv6 connection fallback.
                    import subprocess
                    command = ['curl', '--fail', '--location', '--retry', '3',
                               '--connect-timeout', '15', '--max-time', '900',
                               '--user-agent', 'NavApp-Android-Build/1.0',
                               '--output', target]
                    for header, value in (self.download_headers or []):
                        command.extend(['--header', '{}: {}'.format(header, value)])
                    subprocess.run(command + [url], check=True)'''
if needle in source:
    path.write_text(source.replace(needle, replacement))
    print("Configured bounded curl transfers in local p4a downloader")

# SDL_image's recipe fetches every codec, even those disabled in Android.mk.
# Skip only the optional AVIF/JPEG-XL trees when the shipped makefile disables
# them. PNG/JPEG (stb_image) and the enabled WebP support are unchanged.
image_recipe = path.parent / "recipes" / "sdl2_image" / "__init__.py"
image_source = image_recipe.read_text()
image_marker = "                # NavApp: do not fetch disabled optional codecs.\n"
if image_marker not in image_source:
    needle = "                # Clone if needed\n"
    if image_source.count(needle) != 1:
        raise RuntimeError("Unsupported SDL_image recipe; review before patching")
    patch = image_marker + '''                import re
                optional_flag = {
                    'libjxl': 'SUPPORT_JXL',
                    'libavif': 'SUPPORT_AVIF',
                    'dav1d': 'SUPPORT_AVIF',
                }.get(os.path.basename(clone_path))
                with open(os.path.join(build_dir, 'Android.mk')) as makefile:
                    make_text = makefile.read()
                if optional_flag and re.search(
                        r'(?m)^' + optional_flag + r'\\s*\\?=\\s*false\\s*$', make_text):
                    continue

'''
    backup = image_recipe.with_suffix(".py.original")
    if not backup.exists():
        backup.write_text(image_source)
    image_recipe.write_text(image_source.replace(needle, patch + needle))
    print("SDL_image will skip codecs disabled in its Android makefile")
