"""Explicit opt-in updater for the published Ally Companion beta."""
import ctypes as c
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

# Release builders must pin the exact owner/repo and set the shipped version.
REPOSITORY = 'iveli77/AllyCompanion'
VERSION = '0.9.2'
ASSET = 'Ally-Companion-Windows-update.zip'
APP = 'Ally Modes'
LAUNCHER = 'Ally Companion.exe'
READY_ENV = 'ALLY_COMPANION_UPDATE_READY'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
MAX_DOWNLOAD = 48 * 1024 * 1024
MAX_EXPANDED = 96 * 1024 * 1024
MODULES = {'ally_modes.py','audio_modes.py','display_modes.py',
           'companion_apps.py','companion_auto.py','companion_startup.py',
           'companion_tray.py','companion_ui.py','companion_update.py','companion_update_ui.py','companion_setup.py'}
LAUNCHERS = {LAUNCHER}
REQUIRED = {LAUNCHER,APP+'/ally_modes.py',APP+'/companion_update.py',APP+'/companion_update_ui.py'}
MANIFEST = 'release.json'


def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'v?(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}',value):
        raise ValueError('Invalid stable release version.')
    return tuple(map(int,value.lstrip('v').split('.')))


def configured():
    return bool(REPOSITORY and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',REPOSITORY))


def github_url(url,hosts):
    parsed=urlsplit(url)
    return (parsed.scheme=='https' and parsed.hostname in hosts and
            parsed.username is None and parsed.password is None and parsed.port in (None,443))


class GitHubRedirect(HTTPRedirectHandler):
    def __init__(self,hosts): self.hosts=hosts
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not github_url(newurl,self.hosts):
            raise RuntimeError('GitHub redirected the updater outside its trusted hosts.')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def fetch(url,hosts,limit):
    if not github_url(url,hosts):raise RuntimeError('Untrusted update URL.')
    headers={'User-Agent':'Ally-Companion-Updater','Accept':'application/vnd.github+json' if 'api.github.com' in hosts else 'application/octet-stream'}
    opener=build_opener(GitHubRedirect(hosts))
    with opener.open(Request(url,headers=headers),timeout=12) as response:
        data=response.read(limit+1)
    if len(data)>limit:raise RuntimeError('Update response exceeded its size limit.')
    return data


def release_package(data,repo,installed):
    if data.get('draft') is not False:raise RuntimeError('This is not a published release.')
    tag=data.get('tag_name')
    if version(tag)<=version(installed):return None
    assets=[x for x in data.get('assets',[]) if x.get('name')==ASSET and x.get('state')=='uploaded']
    if len(assets)!=1:raise RuntimeError('The release does not have exactly one update package.')
    asset=assets[0];url=asset.get('browser_download_url','');digest=asset.get('digest') or ''
    parsed=urlsplit(url)
    if not github_url(url,{'github.com'}) or parsed.query or parsed.fragment or parsed.path!='/'+repo+'/releases/download/'+tag+'/'+ASSET:
        raise RuntimeError('The update package is not from the official release.')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}',digest):
        raise RuntimeError('GitHub did not provide a verifiable SHA-256 digest.')
    size=asset.get('size',0)
    if type(size) is not int or not 0<size<=MAX_DOWNLOAD:
        raise RuntimeError('Invalid update package size.')
    notes=data.get('body') or ''
    return dict(tag=tag,url=url,digest=digest[7:],size=size,notes=notes[:12000],prerelease=data.get('prerelease') is True)


def check_release(allow_beta=False):
    if not configured():raise RuntimeError('The official GitHub release is not configured.')
    base='https://api.github.com/repos/'+REPOSITORY+'/releases'
    hosts={'api.github.com'}
    try:
        stable=json.loads(fetch(base+'/latest',hosts,1024*1024))
        if not isinstance(stable,dict) or stable.get('prerelease') is not False:
            raise RuntimeError('GitHub did not identify a stable release.')
    except HTTPError as error:
        if error.code!=404:raise
        # Normal when the repository has published only prereleases.
        stable=None
    candidates=[stable] if stable is not None else []
    if allow_beta is True:
        beta=json.loads(fetch(base+'?per_page=30',hosts,4*1024*1024))
        if not isinstance(beta,list):raise RuntimeError('GitHub did not return a beta release list.')
        candidates.extend(x for x in beta if isinstance(x,dict) and x.get('prerelease') is True)
    eligible=[]
    for release in candidates:
        if release.get('draft') is not False:continue
        try:tag_version=version(release.get('tag_name'))
        except ValueError:continue  # Only use this project's numeric release tags.
        if tag_version>version(VERSION):
            eligible.append((tag_version,release.get('prerelease') is False,release))
    if not eligible:return None
    _,_,selected=max(eligible,key=lambda item:item[:2])
    return release_package(selected,REPOSITORY,VERSION)


def verify(data,release):
    if len(data)!=release['size'] or hashlib.sha256(data).hexdigest()!=release['digest']:
        raise RuntimeError('The downloaded update did not match GitHub’s SHA-256 digest.')


def allowed(name):
    parts=PurePosixPath(name).parts
    if not parts or '/'.join(parts)!=name:return False
    if len(parts)==1:return name in LAUNCHERS
    if len(parts)==2 and parts[0]==APP:return parts[1] in MODULES
    return (len(parts)==3 and parts[:2]==(APP,'Icons') and
            bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,95}\.(?:ico|png)',parts[2],re.I)))


def unpack(package,stage,release):
    verify(package.read_bytes(),release)
    with ZipFile(package) as archive:
        infos=archive.infolist()
        if not 1<=len(infos)<=300 or sum(x.file_size for x in infos)>MAX_EXPANDED:
            raise RuntimeError('The update archive is too large.')
        names=set(); folded=set()
        for entry in infos:
            name=entry.filename
            if entry.is_dir() or stat.S_ISLNK(entry.external_attr>>16) or (name!=MANIFEST and not allowed(name)) or name.casefold() in folded:
                raise RuntimeError('The update contains an unexpected or duplicate file.')
            names.add(name);folded.add(name.casefold())
        if not REQUIRED|{MANIFEST}<=names:
            raise RuntimeError('The update package is missing required files.')
        if archive.getinfo(MANIFEST).file_size>1024:raise RuntimeError('Invalid release manifest.')
        meta=json.loads(archive.read(MANIFEST))
        if meta.get('format')!=1 or version(meta.get('version'))!=version(release['tag']):
            raise RuntimeError('The package version does not match the selected release.')
        paths=sorted(names-{MANIFEST})
        for name in paths:
            dest=stage/name;dest.parent.mkdir(parents=True,exist_ok=True)
            with archive.open(name) as source,dest.open('xb') as out:shutil.copyfileobj(source,out)
            if dest.suffix=='.py':compile(dest.read_bytes(),str(dest),'exec')
            if dest.suffix=='.exe' and dest.read_bytes()[:2]!=b'MZ':
                raise RuntimeError('The package contains an invalid Windows launcher.')
    return paths


def prepare(root,release):
    hosts={'github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'}
    data=fetch(release['url'],hosts,release['size'])
    verify(data,release)
    update_dir=root/'Updates'
    update_dir.mkdir(exist_ok=True)
    tx=Path(tempfile.mkdtemp(prefix='update-',dir=update_dir))
    try:
        (tx/'package.zip').write_bytes(data)
        # Validate before closing the user's current instance.
        unpack(tx/'package.zip',tx/'validated',release)
        shutil.rmtree(tx/'validated')
        shutil.copyfile(__file__,tx/'updater.py')
        (tx/'requested.json').write_text(json.dumps(release),encoding='utf-8')
        return tx
    except Exception:
        shutil.rmtree(tx,ignore_errors=True)
        raise


def atomic_copy(source,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent,prefix='.ally-update-',delete=False) as out:
        temp=Path(out.name)
        try:
            with source.open('rb') as src:shutil.copyfileobj(src,out)
        except Exception:
            out.close();temp.unlink(missing_ok=True);raise
    try:os.replace(temp,dest)
    finally:temp.unlink(missing_ok=True)


def installed_path(root,name):
    path=root/name
    if not path.resolve().is_relative_to(root.resolve()):
        raise RuntimeError('An update target points outside the installation.')
    return path


def apply(root,tx,paths,health,restart):
    """Back up every affected file before replacement; never touch preferences."""
    originals=tx/'previous'
    existed=set()
    for name in paths:
        if not allowed(name):raise RuntimeError('Disallowed update target.')
        dest=installed_path(root,name)
        if dest.exists():
            atomic_copy(dest,originals/name);existed.add(name)
    (tx/'rollback.json').write_text(json.dumps({'previous':sorted(existed),'files':paths}),encoding='utf-8')
    changed=[]
    try:
        for name in paths:
            atomic_copy(tx/'stage'/name,installed_path(root,name));changed.append(name)
        health()
        restart()
    except Exception as error:
        try:
            for name in reversed(changed):
                dest=installed_path(root,name)
                if name in existed:atomic_copy(originals/name,dest)
                else:dest.unlink(missing_ok=True)
        except Exception as failed:
            raise RuntimeError(f'Update failed and automatic rollback could not finish: {failed}. Recovery copy: {originals}') from error
        raise RuntimeError(f'Update rolled back: {error}') from error


def mark_ready(root):
    raw=os.environ.pop(READY_ENV,'')
    if not raw:return
    path=Path(raw).resolve()
    if path.name=='ready' and path.parent.name.startswith('update-') and path.parent.parent==(root/'Updates').resolve():
        path.write_text('ready',encoding='utf-8')


def wait_for_exit(pid):
    # Open a handle to the existing process, rather than waiting on a reusable PID.
    from ctypes import wintypes
    k=c.WinDLL('kernel32',use_last_error=True)
    k.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD);k.OpenProcess.restype=wintypes.HANDLE
    k.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD);k.WaitForSingleObject.restype=wintypes.DWORD
    k.CloseHandle.argtypes=(wintypes.HANDLE,)
    handle=k.OpenProcess(0x00100000,False,pid)
    if not handle:
        if c.get_last_error()==87:return
        raise c.WinError(c.get_last_error())
    try:
        if k.WaitForSingleObject(handle,15000)!=0:raise RuntimeError('Ally Companion did not close in time.')
    finally:k.CloseHandle(handle)


def start_worker(tx):
    subprocess.Popen([sys.executable,'-I','-B',str(tx/'updater.py'),str(os.getpid())],
                     cwd=tx,creationflags=CREATE_NO_WINDOW,close_fds=True)


def notify(message):
    c.windll.user32.MessageBoxW(None,str(message),'Ally Companion update',0x40)


def worker(tx,pid):
    root=tx.parent.parent
    if tx.parent.name!='Updates' or not tx.name.startswith('update-'):raise RuntimeError('Invalid update staging folder.')
    wait_for_exit(pid)
    launcher=root/LAUNCHER
    live=lambda:subprocess.Popen([str(launcher)],cwd=root,creationflags=CREATE_NO_WINDOW)
    def health():
        # Run the production launcher check against the newly installed files.
        subprocess.run([str(launcher),'--check'],cwd=root,timeout=22,check=True,creationflags=CREATE_NO_WINDOW)
    def restart():
        marker=tx/'ready'
        env={**os.environ,READY_ENV:str(marker)}
        # Use the same Python runtime as the previous panel so we can supervise
        # the actual app process and terminate only it if startup stalls.
        process=subprocess.Popen([sys.executable,'-B',str(root/APP/'ally_modes.py')],cwd=root,
                                 env=env,creationflags=CREATE_NO_WINDOW)
        try:
            for _ in range(80):
                if process.poll() is not None:raise RuntimeError('The updated app exited during startup.')
                if marker.is_file():return
                time.sleep(.15)
            raise RuntimeError('The updated app did not report a successful startup.')
        except Exception:
            if process.poll() is None:process.kill();process.wait(timeout=5)
            raise
    try:
        release=json.loads((tx/'requested.json').read_text(encoding='utf-8'))
        paths=unpack(tx/'package.zip',tx/'stage',release)
        apply(root,tx,paths,health,restart)
    except Exception:
        try:live()
        except OSError:pass
        raise
    finally:(tx/'package.zip').unlink(missing_ok=True)
    (tx/'installed.txt').write_text(release['tag'],encoding='utf-8')


if __name__=='__main__':
    try:worker(Path(__file__).resolve().parent,int(sys.argv[1]))
    except Exception as ex:notify(str(ex));sys.exit(1)
