
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Management;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;

#if !COMPANION_LAUNCHER
[assembly: AssemblyTitle("Ally Companion Beta 0.9.2 Setup")]
[assembly: AssemblyProduct("Ally Companion Beta")]
[assembly: AssemblyVersion("0.9.2.0")]
#endif
internal static class Installer {
 const string AppName="Ally Companion Beta", Ver="0.9.2", Marker=".ally-beta-install";
 const string Launcher="Ally Companion.exe", Uninstaller="Uninstall Ally Companion Beta.exe";
 const string AppData="Ally Modes", BackupName="Ally Companion Beta Settings";
 const string RegistryPath=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\AllyCompanionBeta";
 const string Warning="Beta: tested only on the original ASUS ROG Ally Z1 Extreme (RC71L). Other devices are untested. Use at your own risk.";
 static readonly string[] Preferences={"Desk layout.json","Setup.json","Screen positions.json","Auto switch.json","Companion settings.json","Optional apps.json","VR preferences.json","VR startup apps.json"};
 static string Local {get{return Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);}}
 static string TempRoot {get{return Path.GetTempPath().TrimEnd(Path.DirectorySeparatorChar);}}
 static bool Equal(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
 static string RandomChild(string parent,string prefix){return Path.Combine(parent,prefix+Guid.NewGuid().ToString("N"));}
 static string OwnedChild(string parent,string path,string prefix){
  string full=Path.GetFullPath(path), name=Path.GetFileName(full);
  Guid parsed;
  if(!Equal(Path.GetDirectoryName(full),parent)||!name.StartsWith(prefix,StringComparison.Ordinal)||
    !Guid.TryParseExact(name.Substring(prefix.Length),"N",out parsed))
   throw new IOException("Unsafe maintenance path.");
  return full;
 }
 static void NotLinked(string path){
  if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)throw new IOException("A linked item was left untouched: "+path);
 }
 static void InspectTree(string path){
  NotLinked(path);
  if(Directory.Exists(path))foreach(var child in Directory.GetFileSystemEntries(path))InspectTree(child);
 }
 static void CleanStage(string parent,string path,string prefix){
  if(!Directory.Exists(path))return;
  InspectTree(OwnedChild(parent,path,prefix));Directory.Delete(path,true);
 }
 static Version VersionAt(string install){
  NotLinked(install);
  string marker=Path.Combine(install,Marker), exe=Path.Combine(install,Launcher);
  if(!File.Exists(marker)||!File.Exists(exe))throw new IOException("A different folder already exists at the beta install path. It was left untouched.");
  NotLinked(marker);NotLinked(exe);
  Version installed;
  if(!Version.TryParse(File.ReadAllText(marker).Trim(),out installed))throw new IOException("The existing beta install marker is invalid.");
  string updater=Path.Combine(install,AppData,"companion_update.py");
  if(File.Exists(updater)){
   NotLinked(Path.GetDirectoryName(updater));NotLinked(updater);
   var m=Regex.Match(File.ReadAllText(updater),@"^VERSION[ \t]*=[ \t]*['""]([0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5})['""][ \t]*\r?$",RegexOptions.Multiline);
   Version running;
   if(m.Success&&Version.TryParse(m.Groups[1].Value,out running)&&running>installed)installed=running;
  }
  return installed;
 }
 static void RequireClosed(string install){
  // Check the command line because the launcher starts pythonw and exits.
  string script=Path.Combine(install,AppData,"ally_modes.py");
  string launcher=Path.Combine(install,Launcher);
  using(var searcher=new ManagementObjectSearcher("SELECT Name,CommandLine FROM Win32_Process WHERE Name='pythonw.exe' OR Name='python.exe' OR Name='Ally Companion.exe'"))
  using(var matches=searcher.Get())
   foreach(ManagementObject p in matches)using(p){
    var line=p["CommandLine"] as string;
    if(line!=null&&(line.IndexOf(script,StringComparison.OrdinalIgnoreCase)>=0||line.IndexOf(launcher,StringComparison.OrdinalIgnoreCase)>=0))
     throw new InvalidOperationException("Quit Ally Companion Beta from its tray icon, then try again. No changes were made.");
   }
 }
 static void Extract(string target) {
  string prefix=Path.GetFullPath(target).TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar;
  using(var blob=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
  using(var z=new ZipArchive(blob,ZipArchiveMode.Read)) {
   foreach(var entry in z.Entries) {
    string dest=Path.GetFullPath(Path.Combine(prefix,entry.FullName.Replace('/',Path.DirectorySeparatorChar)));
    if(!dest.StartsWith(prefix,StringComparison.OrdinalIgnoreCase)||entry.Name.Length==0||entry.FullName.Contains(":")||entry.FullName.Contains("\\"))
      throw new InvalidDataException("Invalid installer path.");
    Directory.CreateDirectory(Path.GetDirectoryName(dest));
    using(var src=entry.Open())using(var output=new FileStream(dest,FileMode.CreateNew,FileAccess.Write))src.CopyTo(output);
   }
  }
  foreach(var f in new[]{Launcher,@"Ally Modes\ally_modes.py",@"Ally Modes\companion_setup.py","README.md"})
   if(!File.Exists(Path.Combine(target,f)))throw new InvalidDataException("Installer payload is incomplete.");
 }
 static void Check(string root) {
  using(var p=Process.Start(new ProcessStartInfo(Path.Combine(root,Launcher),"--check"){
   WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true
  })) {
   if(!p.WaitForExit(35000)){p.Kill();throw new InvalidOperationException("The beta startup check timed out.");}
   if(p.ExitCode!=0)throw new InvalidOperationException("The beta did not pass its startup check. Nothing was installed.");
  }
 }
 static void CopyPreferences(string source,string target){
  if(!Directory.Exists(source))return;
  NotLinked(source);
  foreach(var filename in Preferences){
   string src=Path.Combine(source,filename);
   if(!File.Exists(src))continue;
   NotLinked(src);Directory.CreateDirectory(target);
   File.Copy(src,Path.Combine(target,filename),false);
  }
 }
 static bool OwnShortcut(string path,string install,string args){
  if(!File.Exists(path))return false;
  NotLinked(path);
  dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
  dynamic link=shell.CreateShortcut(path);
  string target=(string)link.TargetPath;
  return !String.IsNullOrEmpty(target)&&Equal(target,Path.Combine(install,Launcher))&&(string)link.Arguments==args;
 }
 static string StartLink {get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),AppName+".lnk");}}
 static string DesktopLink {get{
  string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
  if(String.IsNullOrEmpty(desktop))throw new IOException("Windows could not find your desktop folder.");
  return Path.Combine(desktop,AppName+".lnk");
 }}
 static string TrayLink {get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Startup),AppName+" (Tray).lnk");}}
 static void WriteShortcut(string path,string install) {
  if(File.Exists(path)){
   if(OwnShortcut(path,install,""))return;
   throw new IOException("An unrelated shortcut with the same name was left untouched.");
  }
  dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
  dynamic link=shell.CreateShortcut(path);
  link.TargetPath=Path.Combine(install,Launcher);
  link.WorkingDirectory=install;
  link.Description=AppName;
  link.Save();
 }
 static void ApplyShortcutChoice(string path,string install,bool selected){
  if(selected)WriteShortcut(path,install);
  else if(OwnShortcut(path,install,""))File.Delete(path);
 }
 static string ShortcutWarning(string location,Func<string> path,string install,bool selected){
  try{ApplyShortcutChoice(path(),install,selected);return "";}
  catch(Exception e){return "\r\n\r\n"+location+" shortcut left unchanged: "+e.Message;}
 }
 static bool DesktopDefault(string install){
  try{return OwnShortcut(DesktopLink,install,"");}catch{return false;}
 }
 static bool StartDefault(string install){
  if(!Directory.Exists(install))return true;
  try{return OwnShortcut(StartLink,install,"");}catch{return false;}
 }
 static bool GHelperRunning(){
  foreach(string name in new[]{"GHelper","G-Helper"}){
   try{
    var running=Process.GetProcessesByName(name);
    try{
     foreach(var process in running)if(process.SessionId==Process.GetCurrentProcess().SessionId)return true;
    }finally{foreach(var process in running)process.Dispose();}
   }catch(System.ComponentModel.Win32Exception){}
   catch(InvalidOperationException){}
  }
  return false;
 }
 static bool DetectGHelper(){
  string roaming=Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
  return GHelperRunning()||(!String.IsNullOrEmpty(roaming)&&File.Exists(Path.Combine(roaming,"GHelper","config.json")));
 }
 static string CommandCenterPath(string install){return PythonRuntime.Q(Path.Combine(install,Launcher));}
 static Form CommandCenterGuide(string install,string setupNote=null){
  var form=new Form{Text="Set up the Command Center button",StartPosition=FormStartPosition.CenterScreen,
   FormBorderStyle=FormBorderStyle.FixedDialog,MinimizeBox=false,MaximizeBox=false,
   AutoSize=true,AutoSizeMode=AutoSizeMode.GrowAndShrink};
  var content=new FlowLayoutPanel{FlowDirection=FlowDirection.TopDown,WrapContents=false,
   AutoSize=true,AutoSizeMode=AutoSizeMode.GrowAndShrink,Padding=new Padding(16),Dock=DockStyle.Fill};
  if(!String.IsNullOrWhiteSpace(setupNote))
   content.Controls.Add(new Label{Text=setupNote,AutoSize=true,MaximumSize=new System.Drawing.Size(480,0),Margin=new Padding(3,0,3,9)});
  content.Controls.Add(new Label{AutoSize=true,MaximumSize=new System.Drawing.Size(480,0),
   Text="1. Open G-Helper and go to Extra > Key Bindings.\r\n"+
        "2. Set the Command Center button to Custom, then paste the path below.\r\n"+
        "3. Press the button to open Ally Companion Beta.\r\n\r\n"+
        "This replaces the current Command Center action only if you save it in G-Helper. "+
        "Note down your old action first if you want to restore it later."});
  var target=new TextBox{Text=CommandCenterPath(install),ReadOnly=true,Width=480};
  content.Controls.Add(target);
  var buttons=new FlowLayoutPanel{AutoSize=true,WrapContents=false};
  var copy=new Button{Text="Copy app path",AutoSize=true};
  copy.Click+=(sender,ev)=>{
   try{Clipboard.SetText(target.Text);copy.Text="Copied";}
   catch(System.Runtime.InteropServices.ExternalException){target.Focus();target.SelectAll();}
  };
  var done=new Button{Text="Done",AutoSize=true,DialogResult=DialogResult.OK};
  buttons.Controls.Add(copy);buttons.Controls.Add(done);content.Controls.Add(buttons);
  form.Controls.Add(content);form.AcceptButton=done;form.CancelButton=done;
  return form;
 }
 static Form SetupOptions(bool startByDefault,bool desktopByDefault,bool hasGHelper,out CheckBox start,out CheckBox desktop,out ComboBox commandCenter,out CheckBox openAfter){
  var form=new Form{Text="Ally Companion "+Ver+" Beta Setup",StartPosition=FormStartPosition.CenterScreen,
   FormBorderStyle=FormBorderStyle.FixedDialog,MinimizeBox=false,MaximizeBox=false,
   ShowInTaskbar=true,AutoScaleMode=AutoScaleMode.Font,AutoSize=true,AutoSizeMode=AutoSizeMode.GrowAndShrink};
  var content=new FlowLayoutPanel{FlowDirection=FlowDirection.TopDown,WrapContents=false,
   AutoSize=true,AutoSizeMode=AutoSizeMode.GrowAndShrink,Padding=new Padding(16),Dock=DockStyle.Fill};
  content.Controls.Add(new Label{Text=Warning,AutoSize=true,MaximumSize=new System.Drawing.Size(480,0),Margin=new Padding(3,0,3,12)});
  start=new CheckBox{Text="Create a Start Menu shortcut",AutoSize=true,Checked=startByDefault};
  desktop=new CheckBox{Text="Create a desktop shortcut",AutoSize=true,Checked=desktopByDefault};
  content.Controls.Add(start);content.Controls.Add(desktop);
  openAfter=new CheckBox{Text="Open Ally Companion after setup",AutoSize=true,Checked=true};
  content.Controls.Add(openAfter);
  content.Controls.Add(new Label{Text="Command Center button launches app (via G-Helper mapping)",AutoSize=true,Margin=new Padding(3,10,3,0)});
  commandCenter=new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,Width=300,Enabled=hasGHelper};
  commandCenter.Items.AddRange(new object[]{"Leave unchanged","Set it up for me","Show me how"});
  commandCenter.SelectedIndex=0;
  content.Controls.Add(commandCenter);
  content.Controls.Add(new Label{Text="G-Helper is optional but highly recommended as a lighter Armoury Crate SE alternative.",AutoSize=true,MaximumSize=new System.Drawing.Size(496,0),Margin=new Padding(3,2,3,6)});
  if(!hasGHelper){
   content.Controls.Add(new Label{
    Text="G-Helper not detected. Run it, then reopen Setup.",
    AutoSize=true,MaximumSize=new System.Drawing.Size(480,0),Margin=new Padding(3,0,3,3)
   });
   var download=new LinkLabel{Text="Download G-Helper (official GitHub)",AutoSize=true,TabStop=true,
    Margin=new Padding(3,0,3,9)};
   download.LinkClicked+=(sender,ev)=>{
    const string url="https://github.com/seerge/g-helper/releases/latest";
    try{Process.Start(new ProcessStartInfo(url){UseShellExecute=true}).Dispose();}
    catch(Exception){MessageBox.Show(form,"Open this address in a browser:\r\n"+url,"G-Helper download");}
   };
   content.Controls.Add(download);
  }
  var consent=new Label{Text="Automatic setup backs up and replaces the current Command Center action.",
   AutoSize=true,MaximumSize=new System.Drawing.Size(496,0),Visible=false};
  content.Controls.Add(consent);
  commandCenter.SelectedIndexChanged+=(sender,ev)=>{consent.Visible=((ComboBox)sender).SelectedIndex==1;};
  var buttons=new FlowLayoutPanel{AutoSize=true,WrapContents=false};
  var install=new Button{Text="Install",DialogResult=DialogResult.OK,AutoSize=true};
  var cancel=new Button{Text="Cancel",DialogResult=DialogResult.Cancel,AutoSize=true};
  buttons.Controls.Add(install);buttons.Controls.Add(cancel);content.Controls.Add(buttons);
  form.Controls.Add(content);form.AcceptButton=install;form.CancelButton=cancel;
  return form;
 }
 static string GHelperHelper(string install,string python,string args){
  string script=Path.Combine(install,AppData,"companion_setup.py");
  using(var p=Process.Start(new ProcessStartInfo(python,"-E -s -B -X utf8 "+PythonRuntime.Q(script)+" "+args){
   UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=install,
   RedirectStandardOutput=true,StandardOutputEncoding=Encoding.UTF8
  })){
   if(!p.WaitForExit(10000)){p.Kill();throw new IOException("The G-Helper settings check timed out.");}
   string result=p.StandardOutput.ReadToEnd().Trim();
   if(p.ExitCode!=0)throw new IOException(result.Length>0?result:"G-Helper settings could not be changed.");
   return result;
  }
 }
 // Limit Restart Manager to one verified process; never request a forced shutdown.
 [StructLayout(LayoutKind.Sequential)] struct RmProcess {
  public uint Pid;
  public System.Runtime.InteropServices.ComTypes.FILETIME Started;
 }
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct RmProcessInfo {
  public RmProcess Process;
  [MarshalAs(UnmanagedType.ByValTStr, SizeConst=256)] public string AppName;
  [MarshalAs(UnmanagedType.ByValTStr, SizeConst=64)] public string ServiceName;
  public uint AppType,AppStatus,SessionId;
  [MarshalAs(UnmanagedType.Bool)] public bool Restartable;
 }
 [DllImport("rstrtmgr.dll",CharSet=CharSet.Unicode)] static extern uint RmStartSession(out uint session,uint flags,StringBuilder key);
 [DllImport("rstrtmgr.dll",CharSet=CharSet.Unicode)] static extern uint RmRegisterResources(uint session,uint count,IntPtr files,uint appCount,[In] RmProcess[] apps,uint serviceCount,IntPtr services);
 [DllImport("rstrtmgr.dll")] static extern uint RmGetList(uint session,out uint needed,ref uint count,[In,Out] RmProcessInfo[] list,ref uint rebootReason);
 [DllImport("rstrtmgr.dll")] static extern uint RmShutdown(uint session,uint flags,IntPtr callback);
 [DllImport("rstrtmgr.dll")] static extern uint RmEndSession(uint session);

 static Process FindGHelper(){
  Process result=null;
  var candidates=new System.Collections.Generic.List<Process>();
  try{
   int session;
   using(var self=Process.GetCurrentProcess())session=self.SessionId;
   foreach(string name in new[]{"GHelper","G-Helper"})candidates.AddRange(Process.GetProcessesByName(name));
   foreach(var found in candidates){
    if(found.HasExited||found.SessionId!=session)continue;
    if(result!=null)throw new IOException("More than one G-Helper process is running. Use the manual guide.");
    result=found;
   }
   return result;
  }catch{result=null;throw;}
  finally{foreach(var p in candidates)if(p!=result)p.Dispose();}
 }

 // G-Helper uses this event for graceful quit in its own build tooling.
 // It is global: only signal it if this is the sole G-Helper process across sessions.
 static bool SoleGHelperProcess(Process target){
  int live=0;
  bool matched=false;
  foreach(string name in new[]{"GHelper","G-Helper"}){
   var processes=Process.GetProcessesByName(name);
   try{
    foreach(var p in processes)
     if(!p.HasExited){
      live++;
      if(p.Id==target.Id&&p.StartTime==target.StartTime)matched=true;
     }
   }finally{foreach(var p in processes)p.Dispose();}
  }
  return live==1&&matched;
 }
 static bool TrySignalQuit(string eventName){
  try{
   using(var signal=System.Threading.EventWaitHandle.OpenExisting(eventName,
     System.Security.AccessControl.EventWaitHandleRights.Modify)){
    return signal.Set();
   }
  }catch(System.Threading.WaitHandleCannotBeOpenedException){return false;}
  catch(UnauthorizedAccessException){return false;}
 }
 static void WaitForGHelperExit(Process process){
  if(!process.WaitForExit(15000))
   throw new IOException("G-Helper did not finish closing. Quit it from the tray to finish setup manually.");
 }
 static void GracefulClose(Process process){
  if(process.HasExited)return;
  if(!SoleGHelperProcess(process)){
   if(process.HasExited)return;
   throw new IOException("More than one G-Helper instance was detected. Use the manual guide.");
  }
  if(!process.HasExited&&TrySignalQuit(@"Global\GHelperApp-Exit")){
   WaitForGHelperExit(process);
   return;
  }
  RestartManagerClose(process);
 }
 static void RestartManagerClose(Process process){
  if(process.HasExited)return;
  long started=process.StartTime.ToFileTimeUtc();
  var target=new RmProcess{Pid=(uint)process.Id,Started=new System.Runtime.InteropServices.ComTypes.FILETIME{
   dwLowDateTime=unchecked((int)started),dwHighDateTime=(int)(started>>32)}};
  uint rm;
  if(RmStartSession(out rm,0,new StringBuilder(33))!=0)throw new IOException("Windows Restart Manager could not start.");
  try{
   if(RmRegisterResources(rm,0,IntPtr.Zero,1,new[]{target},0,IntPtr.Zero)!=0)
    throw new IOException("Windows could not identify the app to close.");
   var listed=new RmProcessInfo[1];
   uint needed,count=1,reboot=0;
   var rc=RmGetList(rm,out needed,ref count,listed,ref reboot);
   if(process.HasExited)return;
   if(rc!=0||reboot!=0||count!=1||listed[0].Process.Pid!=target.Pid||
      listed[0].Process.Started.dwLowDateTime!=target.Started.dwLowDateTime||
      listed[0].Process.Started.dwHighDateTime!=target.Started.dwHighDateTime)
    throw new IOException("Windows could not safely close just the requested app.");
   RmShutdown(rm,0,IntPtr.Zero);
   // A failure status is not proof the app stayed open; wait on the original process.
   WaitForGHelperExit(process);
  }finally{RmEndSession(rm);}
 }
 static string GHelperExecutable(Process process){
  string exe=process.MainModule.FileName;
  if(!Path.IsPathRooted(exe)||exe.StartsWith(@"\\",StringComparison.Ordinal)||!File.Exists(exe))
   throw new IOException("Could not verify the running G-Helper executable.");
  string name=Path.GetFileName(exe);
  if(!String.Equals(name,"GHelper.exe",StringComparison.OrdinalIgnoreCase)&&
     !String.Equals(name,"G-Helper.exe",StringComparison.OrdinalIgnoreCase))
   throw new IOException("G-Helper was not recognized. Use the manual guide.");
  NotLinked(exe);
  return exe;
 }
 static void RestartGHelper(string exe){
  NotLinked(exe);
  foreach(string name in new[]{"GHelper","G-Helper"}){
   var processes=Process.GetProcessesByName(name);
   try{
    foreach(var running in processes)
     if(!running.HasExited)
      throw new IOException("Another G-Helper instance is running. Setup did not start a duplicate.");
   }finally{foreach(var running in processes)running.Dispose();}
  }
  using(var p=Process.Start(new ProcessStartInfo(exe){
   WorkingDirectory=Path.GetDirectoryName(exe),UseShellExecute=true,WindowStyle=ProcessWindowStyle.Hidden
  })){
   if(p==null||p.WaitForExit(2000)){
    if(!GHelperRunning())throw new IOException("G-Helper did not stay open. Reopen it from its shortcut.");
   }
  }
 }
 internal static void RunSettingsGHelperSetup(string root,bool restore){
  string install=Path.Combine(Local,AppName);
  if(!Equal(root.TrimEnd(Path.DirectorySeparatorChar),install)||
     !Equal(Application.ExecutablePath,Path.Combine(install,Launcher)))
   throw new IOException("Open G-Helper setup from the installed Ally Companion app.");
  VersionAt(install);
  if(!DetectGHelper())throw new IOException("G-Helper was not detected. Run it and reopen Settings.");
  string runtime=Path.Combine(install,"Runtime.txt");
  NotLinked(runtime);
  string python=File.ReadAllText(runtime).Trim();
  if(!Path.IsPathRooted(python)||!PythonRuntime.Valid(python))
   throw new IOException("The configured Python runtime is unavailable. Run Ally Companion Setup again.");
  SetUpCommandCenter(install,python,restore?3:1);
 }
 static void SetUpCommandCenter(string install,string python,int selected){
  if(selected==2){
   using(var guide=CommandCenterGuide(install))guide.ShowDialog();
   return;
  }
  bool restore=selected==3;
  if(selected!=1&&!restore)return;
  bool bindingApplied=false;
  try {
   string probe=GHelperHelper(install,python,restore?"--ghelper-restore-probe":"--ghelper-probe");
   var m=Regex.Match(probe,@"\A(new|confirm|already|restore):([0-9a-f]{64})\z");
   if(!m.Success)throw new IOException("Could not read the current Command Center assignment.");
   string state=m.Groups[1].Value;
   if(restore!=(state=="restore"))throw new IOException("Unexpected Command Center setup status.");
   if(state=="already"){
    MessageBox.Show("The Command Center Button already opens Ally Companion Beta.","Command Center Button");
    return;
   }
   string result;
   using(var helper=FindGHelper()){
    string exe=helper==null?null:GHelperExecutable(helper);
    try{
     if(helper!=null)GracefulClose(helper);
     string token=m.Groups[2].Value;
     result=GHelperHelper(install,python,restore?"--ghelper-restore "+token:
                         "--ghelper-bind "+token+(state=="confirm"?" replace":" new"));
     bindingApplied=true;
    }finally{
     if(helper!=null&&helper.HasExited&&!GHelperRunning())RestartGHelper(exe);
    }
    if(helper!=null)result=(restore?"The previous Command Center Button assignment was restored.":
                                "The Command Center Button now opens Ally Companion Beta.")+" G-Helper was reopened.";
   }
   MessageBox.Show(restore?result:result.Replace("Command Center now","Command Center Button now"), "Command Center Button");
  }catch(Exception e){
   if(restore){
    string restoreNote=bindingApplied?"The assignment was restored, but G-Helper could not reopen.":"Could not restore the previous assignment.";
    MessageBox.Show(restoreNote+"\r\n"+e.Message,"Command Center Button",MessageBoxButtons.OK,MessageBoxIcon.Warning);
    return;
   }
   string note=bindingApplied?"The Command Center Button was configured, but G-Helper could not reopen.":"Automatic setup did not finish.";
   using(var guide=CommandCenterGuide(install,note+"\r\n"+e.Message))guide.ShowDialog();
  }
 }
 static bool HasGHelperLink(Form form){
  foreach(Control child in form.Controls[0].Controls)
   if(child is LinkLabel && child.Text=="Download G-Helper (official GitHub)")return true;
  return false;
 }
 static string UninstallCommand(string install){return PythonRuntime.Q(Path.Combine(install,Uninstaller))+" --uninstall";}
 static void CheckRegistration(string install){
  using(var key=Registry.CurrentUser.OpenSubKey(RegistryPath))
   if(key!=null&&!String.Equals(key.GetValue("UninstallString") as string,UninstallCommand(install),StringComparison.OrdinalIgnoreCase))
    throw new IOException("A different entry already uses the beta uninstall registration.");
 }
 static void Register(string install){
  CheckRegistration(install);
  using(var key=Registry.CurrentUser.CreateSubKey(RegistryPath)){
   key.SetValue("UninstallString",UninstallCommand(install));
   key.SetValue("InstallLocation",install);
   key.SetValue("DisplayName",AppName);
   key.SetValue("DisplayIcon",PythonRuntime.Q(Path.Combine(install,Launcher))+",0");
   key.SetValue("DisplayVersion",Ver);
   key.SetValue("NoModify",1,RegistryValueKind.DWord);
   key.SetValue("NoRepair",1,RegistryValueKind.DWord);
  }
 }
 static void Install(string parent,string python,bool needsLiveRegistration){
  string install=Path.Combine(parent,AppName), saved=Path.Combine(parent,BackupName);
  bool existing=Directory.Exists(install);
  if(existing){
   Version version=VersionAt(install);
   if(version>new Version(Ver))throw new InvalidOperationException("A newer beta is installed. It was left untouched.");
   if(needsLiveRegistration)RequireClosed(install);
   InspectTree(install);
  }
  if(needsLiveRegistration)CheckRegistration(install);
  string stage=RandomChild(parent,".ally-beta-"), old=RandomChild(parent,".ally-beta-");
  bool pend=false;
  Directory.CreateDirectory(stage);
  try {
   Extract(stage);
   File.WriteAllText(Path.Combine(stage,"Runtime.txt"),python,new UTF8Encoding(false));
   Check(stage);
   if(existing)CopyPreferences(Path.Combine(install,AppData),Path.Combine(stage,AppData));
   else if(Directory.Exists(saved)){
    NotLinked(saved);CopyPreferences(saved,Path.Combine(stage,AppData));
   }
   File.Copy(Application.ExecutablePath,Path.Combine(stage,Uninstaller));
   File.WriteAllText(Path.Combine(stage,Marker),Ver);
   if(existing){Directory.Move(install,old);pend=true;}
   try{
    Directory.Move(stage,install);
    if(needsLiveRegistration)Register(install);
   }catch{
    if(Directory.Exists(install))Directory.Move(install,stage);
    if(pend){Directory.Move(old,install);pend=false;}
    else if(needsLiveRegistration){
     try{CheckRegistration(install);Registry.CurrentUser.DeleteSubKeyTree(RegistryPath,false);}catch{}
    }
    throw;
   }
   if(pend)CleanStage(parent,old,".ally-beta-");
   if(!existing&&Directory.Exists(saved))DropSaved(saved);
  }finally{CleanStage(parent,stage,".ally-beta-");}
 }
 static void DropSaved(string saved){
  NotLinked(saved);
  foreach(string filename in Preferences){
   string file=Path.Combine(saved,filename);
   if(File.Exists(file)){NotLinked(file);File.Delete(file);}
  }
  if(Directory.GetFileSystemEntries(saved).Length==0)Directory.Delete(saved);
 }
 static void RemoveInstall(string parent,bool keep,bool live){
  string install=Path.Combine(parent,AppName),saved=Path.Combine(parent,BackupName);
  VersionAt(install);InspectTree(install);
  if(live){RequireClosed(install);CheckRegistration(install);}
  bool removeStart=live&&OwnShortcut(StartLink,install,"");
  bool removeTray=live&&OwnShortcut(TrayLink,install,"--tray");
  bool removeDesktop=live&&DesktopDefault(install);
  if(keep){
   if(Directory.Exists(saved)){
    NotLinked(saved);
    if(Directory.GetFileSystemEntries(saved).Length>0)
     throw new IOException("A previous beta settings backup already exists at "+saved+". Move it aside before uninstalling.");
   }
   CopyPreferences(Path.Combine(install,AppData),saved);
  }
  string gone=RandomChild(parent,".ally-remove-");
  Directory.Move(install,gone);
  if(removeStart)File.Delete(StartLink);
  if(removeTray)File.Delete(TrayLink);
  if(removeDesktop)File.Delete(DesktopLink);
  if(live)Registry.CurrentUser.DeleteSubKeyTree(RegistryPath,false);
  CleanStage(parent,gone,".ally-remove-");
 }
 static void UninstallFromInstalled(){
  string expected=Path.Combine(Local,AppName,Uninstaller);
  if(!Equal(Application.ExecutablePath,expected))throw new IOException("Run uninstall from Windows Settings > Installed apps.");
  VersionAt(Path.GetDirectoryName(expected));RequireClosed(Path.GetDirectoryName(expected));
  var result=MessageBox.Show("Remove Ally Companion Beta?\r\n\r\nYes: Keep my settings for next time\r\nNo: Remove my settings too\r\nCancel: Don't uninstall\r\n\r\nPython and other apps will be left alone.",AppName,MessageBoxButtons.YesNoCancel,MessageBoxIcon.Question);
  if(result==DialogResult.Cancel)return;
  string dir=RandomChild(TempRoot,".ally-worker-");Directory.CreateDirectory(dir);
  string worker=Path.Combine(dir,"Worker.exe");File.Copy(expected,worker,false);
  Process.Start(new ProcessStartInfo(worker,"--cleanup "+Process.GetCurrentProcess().Id+" "+(result==DialogResult.Yes?"keep":"remove")){UseShellExecute=false,WorkingDirectory=dir}).Dispose();
 }
 static void Worker(int parentPid,bool keep){
  string running=Application.ExecutablePath;
  string dir=OwnedChild(TempRoot,Path.GetDirectoryName(running),".ally-worker-");
  NotLinked(dir);NotLinked(running);
  if(!Equal(running,Path.Combine(dir,"Worker.exe")))throw new IOException("Unsafe uninstall worker path.");
  try{
   try{using(var p=Process.GetProcessById(parentPid))if(!p.WaitForExit(15000))throw new IOException("The uninstall launcher did not close.");}catch(ArgumentException){}
   RemoveInstall(Local,keep,true);
   MessageBox.Show("Ally Companion Beta was removed."+ (keep?"\r\nYour settings were kept.":""),AppName);
  }finally{
   // PowerShell is only used to clean this one disposable image after it exits.
   var psi=new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),@"WindowsPowerShell\v1.0\powershell.exe"),
    "-NoProfile -NonInteractive -Command \"$d=$env:ALLY_UNINSTALL_WORKER; if ((Split-Path -Parent $d) -ne $env:ALLY_UNINSTALL_TEMP -or (Split-Path -Leaf $d) -notmatch '^\\.ally-worker-[a-f0-9]{32}$') {exit 1}; $p=Get-Process -Id $env:ALLY_UNINSTALL_PID -ErrorAction SilentlyContinue; if ($p) {Wait-Process -Id $p.Id -Timeout 30 -ErrorAction Stop}; $f=Join-Path $d 'Worker.exe'; if ((Get-Item -LiteralPath $d).Attributes -band 'ReparsePoint') {exit 1}; Remove-Item -LiteralPath $f -ErrorAction SilentlyContinue; [IO.Directory]::Delete($d,$false)\""){
    UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=TempRoot
   };
   psi.EnvironmentVariables["ALLY_UNINSTALL_WORKER"]=dir;
   psi.EnvironmentVariables["ALLY_UNINSTALL_TEMP"]=TempRoot;
   psi.EnvironmentVariables["ALLY_UNINSTALL_PID"]=Process.GetCurrentProcess().Id.ToString();
   try{Process.Start(psi).Dispose();}catch{}
  }
 }
 static void SelfTest(string python){
  string fake=RandomChild(TempRoot,".ally-test-");
  Directory.CreateDirectory(fake);
  try{
   string install=Path.Combine(fake,AppName), pref=Path.Combine(install,AppData,"Setup.json");
   Install(fake,python,false);
   if(!File.Exists(Path.Combine(install,Uninstaller)))throw new IOException("Missing uninstaller.");
   CheckBox sm,desk,openAfter;
   ComboBox cc;
   using(var form=SetupOptions(true,false,true,out sm,out desk,out cc,out openAfter)){
    if(cc.Parent==null||!cc.Enabled||HasGHelperLink(form)||cc.SelectedIndex!=0||!openAfter.Checked||
       cc.Items.Count!=3||cc.Items[1].ToString()!="Set it up for me"||cc.Items[2].ToString()!="Show me how")
     throw new IOException("Setup must default to no binding and offer both G-Helper paths.");
   }
   using(var guide=CommandCenterGuide(install)){
    if(CommandCenterPath(install)!="\""+Path.Combine(install,Launcher)+"\"")
     throw new IOException("The G-Helper guide must point at the installed launcher, not Setup.");
    if(guide.AcceptButton==null)throw new IOException("G-Helper guide could not be dismissed.");
   }
   string link=Path.Combine(fake,"test.lnk");WriteShortcut(link,install);
   if(!OwnShortcut(link,install,"")||OwnShortcut(link,install,"--tray"))throw new IOException("Shortcut ownership validation failed.");
   File.Delete(link);
   string menu=Path.Combine(fake,"test-menu.lnk"), desktop=Path.Combine(fake,"test-desktop.lnk");
   for(int mask=0;mask<4;mask++){
    bool wantMenu=(mask&1)!=0,wantDesktop=(mask&2)!=0;
    CheckBox menuBox,desktopBox,launchBox;
    ComboBox ccBox;
    using(var form=SetupOptions(wantMenu,wantDesktop,false,out menuBox,out desktopBox,out ccBox,out launchBox)){
     if(menuBox.Checked!=wantMenu||desktopBox.Checked!=wantDesktop||ccBox.Parent==null||ccBox.Enabled||ccBox.SelectedIndex!=0||!HasGHelperLink(form)||form.CancelButton.DialogResult!=DialogResult.Cancel)
      throw new IOException("Shortcut form state did not match the intended defaults.");
    }
    ApplyShortcutChoice(menu,install,wantMenu);
    ApplyShortcutChoice(desktop,install,wantDesktop);
    if(OwnShortcut(menu,install,"")!=wantMenu||OwnShortcut(desktop,install,"")!=wantDesktop)
     throw new IOException("Shortcut options did not match the selected combination.");
   }
   ApplyShortcutChoice(menu,install,false);ApplyShortcutChoice(desktop,install,false);
   WriteShortcut(desktop,fake);
   byte[] foreign=File.ReadAllBytes(desktop);
   ApplyShortcutChoice(desktop,install,false);
   if(ShortcutWarning("Desktop",()=>desktop,install,true).Length==0||
       !System.Collections.StructuralComparisons.StructuralEqualityComparer.Equals(foreign,File.ReadAllBytes(desktop)))
    throw new IOException("An unrelated shortcut was changed.");
   File.Delete(desktop);
   File.WriteAllText(pref,"{\"test\":true}");
   string u=Path.Combine(install,AppData,"companion_update.py");
   string original=File.ReadAllText(u);
   File.WriteAllText(u,"VERSION = '9.0.0'\r\n");
   if(VersionAt(install)!=new Version("9.0.0"))throw new IOException("Newer in-app version was not detected.");
   File.WriteAllText(u,Regex.Replace(original,@"^VERSION[^\r\n]*","VERSION = '0.9.0'",RegexOptions.Multiline));
   File.WriteAllText(Path.Combine(install,Marker),"0.9.0");
   Install(fake,python,false);
   if(File.ReadAllText(pref)!="{\"test\":true}"||VersionAt(install)!=new Version(Ver))throw new IOException("Upgrade did not preserve settings.");
   RemoveInstall(fake,true,false);
   if(Directory.Exists(install)||!File.Exists(Path.Combine(fake,BackupName,"Setup.json")))throw new IOException("Keep-settings uninstall failed.");
   Install(fake,python,false);
   if(File.ReadAllText(pref)!="{\"test\":true}")throw new IOException("Reinstall did not restore settings.");
   RemoveInstall(fake,false,false);
   if(Directory.Exists(install)||Directory.Exists(Path.Combine(fake,BackupName)))throw new IOException("Full removal failed.");
  }finally{CleanStage(TempRoot,fake,".ally-test-");}
 }
 [STAThread] static int Main(string[] args) {
  bool test=args.Length==2&&args[0]=="--self-test";
  try {
   if(args.Length==1&&args[0]=="--uninstall"){UninstallFromInstalled();return 0;}
   int pid;
   if(args.Length==3&&args[0]=="--cleanup"&&Int32.TryParse(args[1],out pid)&&(args[2]=="keep"||args[2]=="remove")){
    Worker(pid,args[2]=="keep");return 0;
   }
   string final=Path.Combine(Local,AppName);
   bool useStart=false,useDesktop=false,openAfterInstall=false;
   int ccAction=0;
   if(!test){
    CheckBox start,desktop,openAfter;
    ComboBox cc;
    bool hasGHelper=DetectGHelper();
    using(var options=SetupOptions(StartDefault(final),DesktopDefault(final),hasGHelper,out start,out desktop,out cc,out openAfter)){
     if(options.ShowDialog()!=DialogResult.OK)return 0;
     useStart=start.Checked;useDesktop=desktop.Checked;openAfterInstall=openAfter.Checked;
     ccAction=hasGHelper?cc.SelectedIndex:0;
    }
   }
   string python=test?Path.GetFullPath(args[1]):PythonRuntime.Find();
   if(!PythonRuntime.Valid(python))throw new InvalidOperationException("The selected Python runtime does not meet the requirements.");
   if(test){SelfTest(python);return 0;}
   Install(Local,python,true);
   string warning=ShortcutWarning("Start Menu",()=>StartLink,final,useStart)+
    ShortcutWarning("Desktop",()=>DesktopLink,final,useDesktop);
   if(ccAction>0)SetUpCommandCenter(final,python,ccAction);
   if(warning.Length>0)MessageBox.Show("Ally Companion was installed."+warning,AppName,MessageBoxButtons.OK,MessageBoxIcon.Warning);
   if(openAfterInstall)
    Process.Start(new ProcessStartInfo(Path.Combine(final,Launcher)){WorkingDirectory=final,UseShellExecute=false}).Dispose();
   return 0;
  }catch(Exception error){
   if(!test)MessageBox.Show(error.Message,AppName,MessageBoxButtons.OK,MessageBoxIcon.Warning);
   else try{Console.Error.WriteLine(error.ToString());}catch{}
   return 1;
  }
 }
}

