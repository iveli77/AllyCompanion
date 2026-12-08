using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using Microsoft.Win32;
internal static class PythonRuntime {
 internal static string Find() {
  var paths=new List<string>();
  foreach(var hive in new[]{Registry.CurrentUser,Registry.LocalMachine}) {
   try {
    using(var core=hive.OpenSubKey(@"Software\Python\PythonCore")) {
     if(core==null)continue;
     var versions=core.GetSubKeyNames();
     Array.Sort(versions,(a,b)=>StringComparer.Ordinal.Compare(b,a));
     foreach(string tag in versions) {
      using(var sub=core.OpenSubKey(tag+@"\InstallPath")) {
       if(sub!=null && sub.GetValue(null) is string)
        paths.Add(Path.Combine((string)sub.GetValue(null),"python.exe"));
      }
     }
    }
   } catch(UnauthorizedAccessException) {}
  }
  string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
  foreach(string tag in new[]{"314","313","312","311"})
   paths.Add(Path.Combine(local,@"Programs\Python\Python"+tag, "python.exe"));
  foreach(string item in (Environment.GetEnvironmentVariable("PATH")??"").Split(';')) {
   try { if(Path.IsPathRooted(item) && item.IndexOf("WindowsApps",StringComparison.OrdinalIgnoreCase)<0)
    paths.Add(Path.Combine(item,"python.exe")); } catch(ArgumentException) {}
  }
  foreach(string file in paths)
   if(Valid(file))return Path.GetFullPath(file);
  throw new InvalidOperationException("Python 3.11 or newer (64-bit, with Tcl/Tk) is required. Install Python from python.org with Tcl/Tk enabled, then run Setup again.");
 }
 internal static bool Valid(string path) {
  if(!File.Exists(path))return false;
  try {
   using(var p=Process.Start(new ProcessStartInfo(path,"-I -B -c \"import tkinter as t,sys; sys.exit(0 if sys.version_info >= (3,11) and sys.maxsize > 2**32 else 1)\""){
    UseShellExecute=false,CreateNoWindow=true
   })) {
    if(!p.WaitForExit(4500)){p.Kill();return false;}
    return p.ExitCode==0;
   }
  } catch {return false;}
 }
 internal static string Q(string path) { return "\""+path+"\""; }
}
