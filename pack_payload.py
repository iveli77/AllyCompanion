from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import sys
source,compiled=map(Path,sys.argv[1:3])
with ZipFile(compiled/'payload.zip','w',compression=ZIP_DEFLATED) as z:
    for f in sorted((source/'Ally Modes').rglob('*')):
        if f.is_file() and f.suffix in ('.py','.ico','.png'):
            z.write(f,f.relative_to(source).as_posix())
    z.write(compiled/'Ally Companion.exe','Ally Companion.exe')
    z.write(source/'README.md','README.md')
