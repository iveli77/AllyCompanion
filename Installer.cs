using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Windows.Forms;
[assembly: AssemblyTitle("Ally Companion Beta 0.9.0 Setup")]
[assembly: AssemblyProduct("Ally Companion Beta")]
[assembly: AssemblyVersion("0.9.0.0")]
internal static class Installer {
 const string AppName="Ally Companion Beta";
 const string Warning="BETA: Still in testing on the original ASUS ROG Ally Z1 Extreme (RC71L). Other systems have not been tested. Use at your own risk, or modify the included source for your needs.\r\n\r\nThis public beta does not turn controllers on or off or edit emulator mappings. It installs only for your Windows account. Running Setup will not switch modes, start with Windows, or change your existing Ally Companion installation.";
 static string Stage(string parent) {return Path.Combine(parent,".ally-beta-"+Guid.NewGuid().ToString("N"));}
 static void CleanStage(string parent,string temp) {
  if(Directory.Exists(temp)&&String.Equals(Path.GetDirectoryName(Path.GetFullPath(temp)),Path.GetFullPath(parent),StringComparison.OrdinalIgnoreCase)
     && Path.GetFileName(temp).StartsWith(".ally-beta-",StringComparison.Ordinal))
   Directory.Delete(temp,true);
 }
 static void Extract(string target) {
  string prefix=Path.GetFullPath(target).TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar;
  using(var blob=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
  using(var z=new ZipArchive(blob,ZipArchiveMode.Read)) {
   foreach(var entry in z.Entries) {
    string dest=Path.GetFullPath(Path.Combine(prefix,entry.FullName.Replace('/',Path.DirectorySeparatorChar)));
    if(!dest.StartsWith(prefix,StringComparison.OrdinalIgnoreCase)||entry.Name.Length==0||
       entry.FullName.Contains(":")||entry.FullName.Contains("\\"))
     throw new InvalidDataException("Invalid installer path.");
    Directory.CreateDirectory(Path.GetDirectoryName(dest));
    using(var src=entry.Open())using(var output=new FileStream(dest,FileMode.CreateNew,FileAccess.Write))src.CopyTo(output);
   }
  }
  foreach(var f in new[]{"Ally Companion.exe",@"Ally Modes\ally_modes.py",@"Ally Modes\companion_setup.py","README.md"})
   if(!File.Exists(Path.Combine(target,f)))throw new InvalidDataException("Installer payload is incomplete.");
 }
 static void Check(string root) {
  using(var p=Process.Start(new ProcessStartInfo(Path.Combine(root,"Ally Companion.exe"),"--check"){
   WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true
  })) {
   if(!p.WaitForExit(35000)){p.Kill();throw new InvalidOperationException("The beta startup check timed out.");}
   if(p.ExitCode!=0)throw new InvalidOperationException("The beta did not pass its startup check. Nothing was installed.");
  }
 }
 static void Shortcut(string target) {
  string start=Environment.GetFolderPath(Environment.SpecialFolder.Programs);
  string path=Path.Combine(start,AppName+".lnk");
  if(File.Exists(path))throw new IOException("A Start menu shortcut already uses the beta name.");
  dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
  dynamic link=shell.CreateShortcut(path);
  link.TargetPath=Path.Combine(target,"Ally Companion.exe");
  link.WorkingDirectory=target;
  link.Description="Ally Companion Beta";
  link.Save();
 }
 [STAThread] static int Main(string[] args) {
  bool selfTest=args.Length==2&&args[0]=="--self-test";
  try {
   if(!selfTest && MessageBox.Show(Warning+"\r\n\r\nInstall Ally Companion Beta 0.9.0?",AppName,MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK)return 0;
   string python=selfTest?Path.GetFullPath(args[1]):PythonRuntime.Find();
   if(!PythonRuntime.Valid(python))throw new InvalidOperationException("The selected Python runtime does not meet the requirements.");
   string parent=selfTest?Path.GetTempPath().TrimEnd(Path.DirectorySeparatorChar):Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
   string final=Path.Combine(parent,AppName);
   if(!selfTest && Directory.Exists(final)) {
    if(File.Exists(Path.Combine(final,".ally-beta-install")) && File.Exists(Path.Combine(final,"Ally Companion.exe"))) {
     // Same version rerun: repair the runtime selection only. Keep all profiles.
     File.WriteAllText(Path.Combine(final,"Runtime.txt"),python,new UTF8Encoding(false));
     MessageBox.Show("The beta is already installed. The Python path was refreshed; your settings were kept.",AppName);
     return 0;
    }
    throw new IOException("A different folder already exists at the beta install path. It was left untouched.");
   }
   string stage=Stage(parent);Directory.CreateDirectory(stage);
   try {
    Extract(stage);
    File.WriteAllText(Path.Combine(stage,"Runtime.txt"),python,new UTF8Encoding(false));
    Check(stage);
    if(selfTest)return 0;
    File.WriteAllText(Path.Combine(stage,".ally-beta-install"),"0.9.0");
    Directory.Move(stage,final);
    string warning="";
    try{Shortcut(final);}catch(Exception e){warning="\r\n\r\nStart menu shortcut not created: "+e.Message;}
    var result=MessageBox.Show("Installed for your Windows account."+warning+"\r\n\r\nOpen Ally Companion and start first-time setup?",AppName,MessageBoxButtons.YesNo,MessageBoxIcon.Information);
    if(result==DialogResult.Yes)
     Process.Start(new ProcessStartInfo(Path.Combine(final,"Ally Companion.exe")){WorkingDirectory=final,UseShellExecute=false});
    return 0;
   } finally {CleanStage(parent,stage);}
  } catch(Exception error) {
   if(!selfTest)MessageBox.Show(error.Message,AppName,MessageBoxButtons.OK,MessageBoxIcon.Warning);
   else try{Console.Error.WriteLine(error.ToString());}catch{}
   return 1;
  }
 }
}
