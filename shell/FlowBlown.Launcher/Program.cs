using System.Diagnostics;
using System.Runtime.InteropServices;

namespace FlowBlown.Launcher;

/// <summary>Launch only the adjacent runtime. No installation, key or user text in arguments.</summary>
internal static class Program
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(nint hwnd, string text, string caption, uint type);

    private static int Main(string[] args)
    {
        bool check = args is ["--check"];
        if (args.Length != 0 && !check) return 2;
        string root = AppContext.BaseDirectory;
        string runtime = Path.Combine(root, "runtime");
        string python = Path.Combine(runtime, "python", "python.exe");
        string entry = Path.Combine(root, "portable_entry.py");
        try
        {
            if (!File.Exists(python) || !File.Exists(entry) || !File.Exists(Path.Combine(root, "HANDOFF.json")))
                throw new FileNotFoundException();
            var launch = new ProcessStartInfo
            {
                FileName = python,
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            foreach (string arg in new[] { "-I", "-B", "-X", "utf8", entry, "rc_launch.py" })
                launch.ArgumentList.Add(arg);
            if (check) launch.ArgumentList.Add("check");
            launch.ArgumentList.Add("web");
            if (!check) launch.ArgumentList.Add("--from-exe");
            launch.Environment["DOTNET_ROOT_X64"] = launch.Environment["DOTNET_ROOT"] =
                Path.Combine(runtime, "dotnet");
            using var child = Process.Start(launch) ?? throw new InvalidOperationException();
            child.WaitForExit();
            if (child.ExitCode == 0 || check || child.ExitCode == 2) return child.ExitCode;
        }
        catch (Exception e) when (e is IOException or System.ComponentModel.Win32Exception or
                                   UnauthorizedAccessException or InvalidOperationException)
        {
            // Do not expose local paths, provider data or exception text in dialogs.
        }
        if (!check)
            MessageBoxW(0, "FlowBlown 未能启动或异常退出。请保留原目录，在新的文件夹中解压完整安装包后运行 Verify.cmd。\n\n" +
                "FlowBlown stopped. Extract the complete package to a new folder and run Verify.cmd.",
                "FlowBlown 1.0", 0x10);
        return 1;
    }
}
