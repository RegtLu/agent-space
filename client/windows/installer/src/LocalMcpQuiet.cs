using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace ANetLocalQuiet {
 static class Program {
  [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);

  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool SetInformationJobObject(IntPtr hJob, int infoType, ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION lpJobObjectInfo, uint cbJobObjectInfoLength);

  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

  [StructLayout(LayoutKind.Sequential)]
  struct JOBOBJECT_BASIC_LIMIT_INFORMATION {
   public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
   public uint LimitFlags;
   public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
   public uint ActiveProcessLimit;
   public UIntPtr Affinity;
   public uint PriorityClass, SchedulingClass;
  }

  [StructLayout(LayoutKind.Sequential)]
  struct IO_COUNTERS {
   public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount, ReadTransferCount, WriteTransferCount, OtherTransferCount;
  }

  [StructLayout(LayoutKind.Sequential)]
  struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION {
   public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
   public IO_COUNTERS IoInfo;
   public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
  }

  static string Quote(string a) {
   if (a.Length > 0 && a.IndexOfAny(new[] { ' ', '\t', '"', '\r', '\n' }) < 0) return a;
   var sb = new System.Text.StringBuilder("\"");
   int bs = 0;
   foreach (char c in a) {
    if (c == '\\') bs++;
    else if (c == '"') { sb.Append('\\', bs * 2 + 1); sb.Append('"'); bs = 0; }
    else { if (bs > 0) { sb.Append('\\', bs); bs = 0; } sb.Append(c); }
   }
   if (bs > 0) sb.Append('\\', bs * 2);
   sb.Append('"');
   return sb.ToString();
  }

  static void Pump(Stream src, Stream dst, bool closeDst) {
   try {
    byte[] buf = new byte[8192];
    int n;
    while ((n = src.Read(buf, 0, buf.Length)) > 0) {
     dst.Write(buf, 0, n);
     dst.Flush();
    }
   } catch {}
   if (closeDst) { try { dst.Close(); } catch {} }
  }

  static int Main(string[] args) {
   if (args.Length < 2 || !Path.IsPathRooted(args[0]) || !File.Exists(args[0])) {
    Console.Error.WriteLine("Usage: anet-local-quiet.exe <absolute python.exe> <args...>");
    return 2;
   }
   string joined = "";
   for (int i = 1; i < args.Length; i++) {
    if (i > 1) joined += " ";
    joined += Quote(args[i]);
   }
   IntPtr job = CreateJobObject(IntPtr.Zero, null);
   if (job != IntPtr.Zero) {
    var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
    info.BasicLimitInformation.LimitFlags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    SetInformationJobObject(job, 9, ref info, (uint)Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION)));
   }
   var psi = new ProcessStartInfo(args[0], joined) {
    UseShellExecute = false,
    CreateNoWindow = true,
    WindowStyle = ProcessWindowStyle.Hidden,
    RedirectStandardInput = true,
    RedirectStandardOutput = true,
    RedirectStandardError = true,
   };
   using (var p = Process.Start(psi)) {
    if (job != IntPtr.Zero) { try { AssignProcessToJobObject(job, p.Handle); } catch {} }
    var tIn = new Thread(() => Pump(Console.OpenStandardInput(), p.StandardInput.BaseStream, true)) { IsBackground = true };
    var tOut = new Thread(() => Pump(p.StandardOutput.BaseStream, Console.OpenStandardOutput(), false)) { IsBackground = true };
    var tErr = new Thread(() => Pump(p.StandardError.BaseStream, Console.OpenStandardError(), false)) { IsBackground = true };
    tIn.Start(); tOut.Start(); tErr.Start();
    p.WaitForExit();
    tOut.Join(1000); tErr.Join(1000);
    return p.ExitCode;
   }
  }
 }
}
