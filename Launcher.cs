using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
[assembly: System.Reflection.AssemblyTitle("Ally Companion Beta")]
[assembly: System.Reflection.AssemblyProduct("Ally Companion Beta")]
internal static class Launcher {
 [DllImport("user32.dll")]
 static extern bool AllowSetForegroundWindow(int processId);
 [STAThread] static int Main(string[] args) {
  bool test=args.Length>0&&args[0]=="--check";
  try {
   // Warm launch: signal the resident panel without starting Python again.
   if(args.Length==0) {
    try {
     using(var toggle=EventWaitHandle.OpenExisting(@"Local\AllyCompanion.Beta.MenuToggle")) {
      if(toggle.Set())return 0;
     }
    } catch(WaitHandleCannotBeOpenedException) {
    } catch(UnauthorizedAccessException) {
    }
   }
   string root=AppDomain.CurrentDomain.BaseDirectory;
   if(args.Length==1&&(args[0]=="--ghelper-setup"||args[0]=="--ghelper-restore")){
    Installer.RunSettingsGHelperSetup(root,args[0]=="--ghelper-restore");
    return 0;
   }
   bool tray=args.Length==1&&args[0]=="--tray";
   bool mode=args.Length==2&&args[0]=="--mode";
   string tail=test?" VerifyBundle":tray?" TrayStartup":"";
   if(mode) {
    if(Array.IndexOf(new[]{"Handheld","PC","Console","TV"},args[1])<0)throw new ArgumentException("Unknown mode.");
    tail=" Apply "+args[1];
   }
   string candidate=test&&args.Length==2 ? args[1] : File.ReadAllText(Path.Combine(root,"Runtime.txt")).Trim();
   if(!File.Exists(candidate))throw new InvalidOperationException("The configured Python runtime moved. Run the beta setup again.");
   string p=Path.Combine(Path.GetDirectoryName(candidate),"pythonw.exe");
   if(!File.Exists(p))p=candidate;
   string script=Path.Combine(root,@"Ally Modes\ally_modes.py");
   using(var child=Process.Start(new ProcessStartInfo(p,"-E -s -B "+PythonRuntime.Q(script)+tail){
    WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true
   })) {
    if(!test) {
     // Windows grants activation to the process started by the hotkey.
     // Pass it to the actual window owner before this launcher exits.
     if(args.Length==0) AllowSetForegroundWindow(child.Id);
     return 0;
    }
    if(!child.WaitForExit(25000)){child.Kill();return 2;}
    return child.ExitCode;
   }
  } catch(Exception error) {
   if(!test)MessageBox.Show(error.Message,"Ally Companion Beta",MessageBoxButtons.OK,MessageBoxIcon.Warning);
   return 1;
  }
 }
}
