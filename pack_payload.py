from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import sys
import re
source,compiled=map(Path,sys.argv[1:3])
# Build from source, never from a configured install or nested local backup.
private_names={'desk layout.json','setup.json','screen positions.json','auto switch.json',
               'companion settings.json','optional apps.json','vr preferences.json',
               'vr startup apps.json','launch targets.json'}
for f in source.rglob('*'):
    if not f.is_file():
        continue
    if f.name.casefold() in private_names or f.suffix.casefold() in {'.lnk','.url','.bak','.pyc'}:
        raise SystemExit('Remove local-only file before building: '+f.relative_to(source).as_posix())
    if f.resolve()!=Path(__file__).resolve() and f.suffix.casefold() in {'.py','.cs','.ps1','.md','.json'}:
        data=f.read_text(encoding='utf-8-sig',errors='replace')
        if re.search(r'(?i)[a-z]:\\+users\\+[^\\\s\x22\x27]+\\+',data) or re.search(
               r'(?i)Owly Developments|00 PCVR|PC GAMES 3|Drive-aware Big Box',data):
            raise SystemExit('Review machine-specific text before building: '+f.relative_to(source).as_posix())
with ZipFile(compiled/'payload.zip','w',compression=ZIP_DEFLATED) as z:
    for f in sorted((source/'Ally Modes').rglob('*')):
        if f.is_file() and f.suffix in ('.py','.ico','.png'):
            z.write(f,f.relative_to(source).as_posix())
    z.write(compiled/'Ally Companion.exe','Ally Companion.exe')
    z.write(source/'README.md','README.md')
