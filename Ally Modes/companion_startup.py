
import os
import subprocess

# The only persistent registration is a named shortcut in this user's Startup folder.
SHORTCUT = r"""
$ErrorActionPreference='Stop'
$startup=if($env:ALLY_TEST_STARTUP_DIR){$env:ALLY_TEST_STARTUP_DIR}else{[Environment]::GetFolderPath('Startup')}
if(-not $startup){throw 'Windows Startup folder is unavailable.'}
$target=$env:ALLY_START_TARGET
$link=Join-Path $startup 'Ally Companion Beta (Tray).lnk'
$shell=New-Object -ComObject WScript.Shell
if(Test-Path -LiteralPath $link){
 $current=$shell.CreateShortcut($link)
 if($current.TargetPath -ne $target -or $current.Arguments -ne '--tray'){
  if($env:ALLY_START_ACTION -eq 'check'){'off';exit 0}
  throw 'A different shortcut already uses this Startup name. It was left alone.'
 }
 if($env:ALLY_START_ACTION -eq 'off'){Remove-Item -LiteralPath $link;'off';exit 0}
 'on';exit 0
}
if($env:ALLY_START_ACTION -ne 'on'){'off';exit 0}
if(-not (Test-Path -LiteralPath $target -PathType Leaf)){throw 'Ally Companion launcher was not found.'}
$s=$shell.CreateShortcut($link)
$s.TargetPath=$target
$s.Arguments='--tray'
$s.WorkingDirectory=Split-Path -LiteralPath $target
$s.Description='Start Ally Companion quietly in the Windows tray'
$s.IconLocation=$target+',0'
$s.Save()
$r=$shell.CreateShortcut($link)
if($r.TargetPath -ne $target -or $r.Arguments -ne '--tray'){throw 'The Startup shortcut did not verify.'}
'on'
"""

def startup_setting(launcher, enabled=None, *, test_folder=None):
    env=os.environ.copy()
    env.pop('ALLY_TEST_STARTUP_DIR',None)
    env['ALLY_START_TARGET']=os.fspath(launcher)
    env['ALLY_START_ACTION']='check' if enabled is None else ('on' if enabled else 'off')
    if test_folder is not None:
        env['ALLY_TEST_STARTUP_DIR']=os.fspath(test_folder)
    result=subprocess.run(['powershell.exe','-NoLogo','-NoProfile','-NonInteractive','-Command',SHORTCUT],
                          env=env,capture_output=True,text=True,timeout=12,creationflags=0x08000000)
    if result.returncode:
        raise RuntimeError('Could not update Start with Windows. Check the Windows Startup folder.')
    state=result.stdout.strip()
    if state not in ('on','off'):
        raise RuntimeError('Windows did not confirm the Startup shortcut.')
    return state=='on'
