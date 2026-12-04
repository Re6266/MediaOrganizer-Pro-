using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("MediaOrganizer-Pro")]
[assembly: AssemblyDescription("MediaOrganizer-Pro Windows Desktop Client")]
[assembly: AssemblyProduct("MediaOrganizer-Pro")]
[assembly: AssemblyVersion("0.6.0.0")]
[assembly: AssemblyFileVersion("0.6.0.0")]

internal static class Program
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr CreateJobObjectW(IntPtr lpJobAttributes, string lpName);

    [DllImport("kernel32.dll")]
    private static extern bool SetInformationJobObject(IntPtr hJob, int infoType, ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION lpJobObjectInfo, uint cbJobObjectInfoLength);

    [DllImport("kernel32.dll")]
    private static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr hObject);

    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
    {
        public long PerProcessUserTimeLimit;
        public long PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize;
        public UIntPtr MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass;
        public uint SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IO_COUNTERS
    {
        public ulong ReadOperationCount;
        public ulong WriteOperationCount;
        public ulong OtherOperationCount;
        public ulong ReadTransferCount;
        public ulong WriteTransferCount;
        public ulong OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    {
        public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
        public IO_COUNTERS IoInfo;
        public UIntPtr ProcessMemoryLimit;
        public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed;
        public UIntPtr PeakJobMemoryUsed;
    }

    private static IntPtr CreateKillOnCloseJob()
    {
        IntPtr job = CreateJobObjectW(IntPtr.Zero, null);
        if (job == IntPtr.Zero) return IntPtr.Zero;
        var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
        info.BasicLimitInformation.LimitFlags = 0x00002000u; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (!SetInformationJobObject(job, 9, ref info, (uint)Marshal.SizeOf(info)))
        {
            CloseHandle(job);
            return IntPtr.Zero;
        }
        return job;
    }

    [STAThread]
    private static int Main(string[] args)
    {
        IntPtr job = IntPtr.Zero;
        try
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string pythonw = Path.Combine(baseDir, "runtime", "python", "pythonw.exe");
            string appDir = Path.Combine(baseDir, "app");
            string launcher = Path.Combine(appDir, "desktop_launcher.py");

            if (!File.Exists(pythonw))
            {
                ShowError("未找到内置 Python 运行时：\n" + pythonw + "\n\n请重新解压完整压缩包或重新安装程序。");
                return 10;
            }
            if (!File.Exists(launcher))
            {
                ShowError("未找到桌面启动脚本：\n" + launcher + "\n\n请重新解压完整压缩包或重新安装程序。");
                return 11;
            }

            var psi = new ProcessStartInfo
            {
                FileName = pythonw,
                Arguments = "\"" + launcher + "\"",
                WorkingDirectory = appDir,
                UseShellExecute = false,
                CreateNoWindow = true,
            };

            // 隔离宿主机 Python 环境变量，确保完全使用随包独立运行时
            psi.EnvironmentVariables.Remove("PYTHONPATH");
            psi.EnvironmentVariables.Remove("PYTHONHOME");
            psi.EnvironmentVariables.Remove("VIRTUAL_ENV");
            psi.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            psi.EnvironmentVariables["MEDIA_ORGANIZER_PACKAGED"] = "1";

            job = CreateKillOnCloseJob();
            using (Process proc = Process.Start(psi))
            {
                if (proc == null)
                {
                    ShowError("无法启动桌面运行时进程。");
                    return 12;
                }
                if (job != IntPtr.Zero)
                {
                    try { AssignProcessToJobObject(job, proc.Handle); } catch { }
                }
                proc.WaitForExit();
                return proc.ExitCode;
            }
        }
        catch (Exception ex)
        {
            ShowError("MediaOrganizer-Pro 启动异常：\n" + ex.Message);
            return 13;
        }
        finally
        {
            if (job != IntPtr.Zero) CloseHandle(job);
        }
    }

    private static void ShowError(string message)
    {
        MessageBoxW(IntPtr.Zero, message, "MediaOrganizer-Pro - 启动失败", 0x10u | 0x40000u);
    }
}
