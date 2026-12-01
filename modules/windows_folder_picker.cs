using System;
using System.Runtime.InteropServices;
using System.Text;

public static class WindowsFolderPicker
{
    [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")]
    private class FileOpenDialog { }

    [ComImport, Guid("42F85136-DB7E-439C-85F1-E4075D135FC8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IFileDialog
    {
        [PreserveSig] int Show(IntPtr parent);
        void SetFileTypes(uint count, IntPtr filter);
        void SetFileTypeIndex(uint index);
        void GetFileTypeIndex(out uint index);
        void Advise(IntPtr events, out uint cookie);
        void Unadvise(uint cookie);
        void SetOptions(uint options);
        void GetOptions(out uint options);
        void SetDefaultFolder(IntPtr item);
        void SetFolder(IntPtr item);
        void GetFolder(out IntPtr item);
        void GetCurrentSelection(out IntPtr item);
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetFileName(out IntPtr name);
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
        void GetResult(out IShellItem item);
        void AddPlace(IntPtr item, int place);
        void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string extension);
        void Close(int error);
        void SetClientGuid(ref Guid guid);
        void ClearClientData();
        void SetFilter(IntPtr filter);
    }

    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IShellItem
    {
        void BindToHandler(IntPtr context, ref Guid handler, ref Guid iid, out IntPtr result);
        void GetParent(out IShellItem parent);
        void GetDisplayName(uint kind, out IntPtr name);
        void GetAttributes(uint mask, out uint attributes);
        void Compare(IShellItem other, uint hint, out int order);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT
    {
        public int Left, Top, Right, Bottom;
    }

    private delegate bool EnumThreadWndProc(IntPtr hwnd, IntPtr lParam);
    private delegate void TimerProc(IntPtr hwnd, uint uMsg, IntPtr idEvent, uint dwTime);

    [DllImport("user32.dll")]
    private static extern bool EnumThreadWindows(uint dwThreadId, EnumThreadWndProc lpfn, IntPtr lParam);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetClassNameW(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowTextW(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

    [DllImport("user32.dll")]
    private static extern bool SystemParametersInfoW(uint uiAction, uint uiParam, out RECT pvParam, uint fWinIni);

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, IntPtr lpdwProcessId);

    [DllImport("user32.dll")]
    private static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool BringWindowToTop(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);

    [DllImport("user32.dll")]
    private static extern IntPtr SetTimer(IntPtr hWnd, IntPtr nIDEvent, uint uElapse, TimerProc lpTimerFunc);

    [DllImport("user32.dll")]
    private static extern bool KillTimer(IntPtr hWnd, IntPtr uIDEvent);

    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentThreadId();

    private static void BringDialogToFront(uint threadId, string title)
    {
        IntPtr found = IntPtr.Zero;
        EnumThreadWindows(threadId, (hwnd, lp) =>
        {
            if (!IsWindowVisible(hwnd)) return true;
            var cls = new StringBuilder(64);
            GetClassNameW(hwnd, cls, cls.Capacity);
            var txt = new StringBuilder(128);
            GetWindowTextW(hwnd, txt, txt.Capacity);
            if (cls.ToString() == "#32770" || txt.ToString() == title)
            {
                found = hwnd;
                return false;
            }
            return true;
        }, IntPtr.Zero);

        if (found == IntPtr.Zero) return;

        RECT work;
        RECT dlgRect;
        uint flags = 0x0001u | 0x0040u; // SWP_NOSIZE | SWP_SHOWWINDOW
        int newX = 0;
        int newY = 0;
        if (SystemParametersInfoW(48u, 0u, out work, 0u) && GetWindowRect(found, out dlgRect))
        {
            int w = dlgRect.Right - dlgRect.Left;
            int h = dlgRect.Bottom - dlgRect.Top;
            bool offscreen = dlgRect.Right <= work.Left + 80 || dlgRect.Left >= work.Right - 80
                || dlgRect.Bottom <= work.Top + 80 || dlgRect.Top >= work.Bottom - 80;
            if (offscreen)
            {
                newX = work.Left + Math.Max(0, ((work.Right - work.Left) - w) / 2);
                newY = work.Top + Math.Max(0, ((work.Bottom - work.Top) - h) / 2);
            }
            else
            {
                flags |= 0x0002u; // SWP_NOMOVE
            }
        }
        else
        {
            flags |= 0x0002u; // SWP_NOMOVE
        }

        uint fgThread = GetWindowThreadProcessId(GetForegroundWindow(), IntPtr.Zero);
        if (fgThread != 0 && fgThread != threadId) AttachThreadInput(fgThread, threadId, true);
        SetWindowPos(found, new IntPtr(-1), newX, newY, 0, 0, flags); // HWND_TOPMOST
        SetForegroundWindow(found);
        BringWindowToTop(found);
        if (fgThread != 0 && fgThread != threadId) AttachThreadInput(fgThread, threadId, false);
    }

    public static string Choose(IntPtr parent)
    {
        const string title = "选择要扫描的文件夹";
        var dialog = (IFileDialog)new FileOpenDialog();
        uint threadId = GetCurrentThreadId();
        int ticks = 0;
        IntPtr timerId = IntPtr.Zero;
        TimerProc proc = (hwnd, msg, id, time) =>
        {
            ticks++;
            BringDialogToFront(threadId, title);
            if (ticks >= 5 && timerId != IntPtr.Zero)
            {
                KillTimer(IntPtr.Zero, timerId);
                timerId = IntPtr.Zero;
            }
        };

        try
        {
            uint options;
            dialog.GetOptions(out options);
            dialog.SetOptions(options | 0x20u | 0x40u | 0x800u);
            dialog.SetTitle(title);
            timerId = SetTimer(IntPtr.Zero, IntPtr.Zero, 60u, proc);
            int result = dialog.Show(parent);
            if (timerId != IntPtr.Zero)
            {
                KillTimer(IntPtr.Zero, timerId);
                timerId = IntPtr.Zero;
            }
            GC.KeepAlive(proc);
            if (result == unchecked((int)0x800704C7)) return null;
            Marshal.ThrowExceptionForHR(result);
            IShellItem item;
            dialog.GetResult(out item);
            try
            {
                IntPtr name;
                item.GetDisplayName(0x80058000u, out name);
                try { return Marshal.PtrToStringUni(name); }
                finally { Marshal.FreeCoTaskMem(name); }
            }
            finally { Marshal.ReleaseComObject(item); }
        }
        finally
        {
            if (timerId != IntPtr.Zero) KillTimer(IntPtr.Zero, timerId);
            Marshal.ReleaseComObject(dialog);
        }
    }
}
