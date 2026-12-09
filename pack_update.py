
"""Build and validate the GitHub update asset from the installer payload."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib
import json
import sys
from tempfile import TemporaryDirectory

source, compiled, deliver = map(Path, sys.argv[1:4])
sys.path.insert(0, str(source / 'Ally Modes'))
import companion_update as updater

if updater.REPOSITORY != 'iveli77/AllyCompanion':
    raise SystemExit('Release updater is not pinned to the official repository.')
updater.version(updater.VERSION)
package = deliver / updater.ASSET
with TemporaryDirectory(dir=deliver) as stage:
    stage = Path(stage)
    temp_package = stage / updater.ASSET
    with ZipFile(compiled / 'payload.zip') as payload, ZipFile(
        temp_package, 'w', compression=ZIP_DEFLATED
    ) as update:
        update.writestr(updater.MANIFEST, json.dumps({'format': 1, 'version': updater.VERSION}))
        for name in sorted(payload.namelist()):
            if name == 'README.md':
                continue
            if not updater.allowed(name):
                raise SystemExit('Unexpected installer payload entry: ' + name)
            update.writestr(name, payload.read(name))
    data = temp_package.read_bytes()
    release = dict(tag='v'+updater.VERSION, size=len(data), digest=hashlib.sha256(data).hexdigest())
    updater.unpack(temp_package, stage / 'validated', release)
    temp_package.replace(package)
print(package.name)
