using System.Diagnostics;
using System.Globalization;

namespace PromptOptimizer.Shell;

internal sealed record AppOptions(
    string? PipeName,
    string? SelfTestOut,
    string WebRoot,
    string UserData,
    int? ParentPid,
    bool ForceOffScreen,
    string? ProbeOut = null,
    string? ProbeIn = null);

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (!TryParse(args, out AppOptions? options, out string? error) || options is null)
        {
            Console.Error.WriteLine("PromptOptimizer.Shell: " + (error ?? "invalid arguments"));
            return 2;
        }

        try
        {
            Directory.CreateDirectory(options.UserData);
            if (options.SelfTestOut is { } selfTestOut)
            {
                string? parent = Path.GetDirectoryName(selfTestOut);
                if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
            }
            if (options.ProbeOut is { } probeOut)
            {
                string? parent = Path.GetDirectoryName(probeOut);
                if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
            }
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or NotSupportedException)
        {
            Console.Error.WriteLine("PromptOptimizer.Shell: " + exception.Message);
            return 2;
        }

        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);

        // A background host must never show the WinForms exception dialog: log and keep running.
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, e) =>
            Console.Error.WriteLine("shell: UI thread exception: " + e.Exception);
        AppDomain.CurrentDomain.UnhandledException += (_, e) =>
            Console.Error.WriteLine("shell: unhandled exception (terminating: " + e.IsTerminating + "): " + e.ExceptionObject);
        TaskScheduler.UnobservedTaskException += (_, e) =>
        {
            Console.Error.WriteLine("shell: unobserved task exception: " + e.Exception);
            e.SetObserved();
        };

        using var context = new ShellApplicationContext(options);
        Application.Run(context);
        Console.Error.WriteLine("shell: message loop ended, exit code " + context.ExitCode);
        return context.ExitCode;
    }

    private static bool TryParse(string[] args, out AppOptions? options, out string? error)
    {
        options = null;
        error = null;

        string? pipeName = null;
        string? selfTestOut = null;
        string? webRoot = null;
        string? userData = null;
        int? parentPid = null;
        string? probeOut = null;
        string? probeIn = null;
        bool testOffscreen = false;
        var seen = new HashSet<string>(StringComparer.Ordinal);

        for (int index = 0; index < args.Length; index++)
        {
            string argument = args[index];
            string name = argument;
            string? inline = null;
            int equals = argument.IndexOf('=');
            if (argument.StartsWith("--", StringComparison.Ordinal) && equals > 2)
            {
                name = argument[..equals];
                inline = argument[(equals + 1)..];
            }

            string? TakeValue()
            {
                if (inline is not null) return inline;
                if (index + 1 >= args.Length) return null;
                return args[++index];
            }

            switch (name)
            {
                case "--pipe":
                {
                    if (!seen.Add(name)) { error = "--pipe was given twice"; return false; }
                    pipeName = TakeValue();
                    if (string.IsNullOrWhiteSpace(pipeName)) { error = "--pipe needs a pipe name"; return false; }
                    if (pipeName.Contains('\\') || pipeName.Contains('/') || pipeName.Length > 200)
                    {
                        error = "--pipe is not a valid pipe name";
                        return false;
                    }
                    break;
                }
                case "--test-offscreen":
                {
                    // Test-only: keep every surface off-screen and never activate one (pipe mode only).
                    if (!seen.Add(name)) { error = "--test-offscreen was given twice"; return false; }
                    if (inline is not null) { error = "--test-offscreen takes no value"; return false; }
                    testOffscreen = true;
                    break;
                }
                case "--self-test":
                {
                    if (!seen.Add(name)) { error = "--self-test was given twice"; return false; }
                    selfTestOut = TakeValue();
                    if (string.IsNullOrWhiteSpace(selfTestOut)) { error = "--self-test needs an output path"; return false; }
                    break;
                }
                case "--web-root":
                {
                    if (!seen.Add(name)) { error = "--web-root was given twice"; return false; }
                    webRoot = TakeValue();
                    if (string.IsNullOrWhiteSpace(webRoot)) { error = "--web-root needs a directory"; return false; }
                    break;
                }
                case "--user-data":
                {
                    if (!seen.Add(name)) { error = "--user-data was given twice"; return false; }
                    userData = TakeValue();
                    if (string.IsNullOrWhiteSpace(userData)) { error = "--user-data needs a directory"; return false; }
                    break;
                }
                case "--probe-out":
                {
                    if (!seen.Add(name)) { error = "--probe-out was given twice"; return false; }
                    probeOut = TakeValue();
                    if (string.IsNullOrWhiteSpace(probeOut)) { error = "--probe-out needs a file path"; return false; }
                    break;
                }
                case "--probe-in":
                {
                    if (!seen.Add(name)) { error = "--probe-in was given twice"; return false; }
                    probeIn = TakeValue();
                    if (string.IsNullOrWhiteSpace(probeIn)) { error = "--probe-in needs a file path"; return false; }
                    break;
                }
                case "--parent-pid":
                {
                    if (!seen.Add(name)) { error = "--parent-pid was given twice"; return false; }
                    string? value = TakeValue();
                    if (value is null ||
                        !int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int pid) ||
                        pid <= 0)
                    {
                        error = "--parent-pid needs a positive process id";
                        return false;
                    }
                    parentPid = pid;
                    break;
                }
                default:
                    error = "unknown argument: " + argument;
                    return false;
            }
        }

        bool pipeMode = pipeName is not null;
        bool selfTestMode = selfTestOut is not null;
        if (pipeMode == selfTestMode)
        {
            error = "use exactly one of --pipe <name> or --self-test <out.json>";
            return false;
        }
        if (webRoot is null)
        {
            error = "--web-root is required";
            return false;
        }
        if ((probeOut is null) != (probeIn is null))
        {
            error = "--probe-out and --probe-in must be given together";
            return false;
        }
        if (testOffscreen && !pipeMode)
        {
            error = "--test-offscreen is only valid with --pipe";
            return false;
        }
        if (probeOut is not null && !pipeMode)
        {
            error = "--probe-out/--probe-in are only valid with --pipe";
            return false;
        }

        string fullWebRoot;
        string fullUserData;
        string? fullSelfTest = null;
        string? fullProbeOut = null;
        string? fullProbeIn = null;
        try
        {
            fullWebRoot = Path.GetFullPath(webRoot);
            fullUserData = Path.GetFullPath(userData ?? DefaultUserData());
            if (selfTestOut is not null) fullSelfTest = Path.GetFullPath(selfTestOut);
            if (probeOut is not null) fullProbeOut = Path.GetFullPath(probeOut);
            if (probeIn is not null) fullProbeIn = Path.GetFullPath(probeIn);
        }
        catch (Exception exception) when (exception is ArgumentException or NotSupportedException or PathTooLongException)
        {
            error = exception.Message;
            return false;
        }

        if (!Directory.Exists(fullWebRoot))
        {
            error = "--web-root is not a directory: " + fullWebRoot;
            return false;
        }
        if (selfTestMode && parentPid is not null)
        {
            error = "--parent-pid is only valid with --pipe";
            return false;
        }
        if (parentPid is { } parent)
        {
            if (parent == Environment.ProcessId)
            {
                error = "--parent-pid cannot be the shell's own process";
                return false;
            }
            try
            {
                using Process process = Process.GetProcessById(parent);
                if (process.HasExited) throw new ArgumentException("the process has exited");
            }
            catch (Exception exception) when (exception is ArgumentException or InvalidOperationException)
            {
                error = "--parent-pid does not name a running process";
                return false;
            }
        }

        options = new AppOptions(
            pipeName, fullSelfTest, fullWebRoot, fullUserData, parentPid, ForceOffScreen: selfTestMode || testOffscreen,
            fullProbeOut, fullProbeIn);
        return true;
    }

    private static string DefaultUserData() =>
        Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "PromptOptimizer",
            "WebView2");
}

internal sealed class ShellApplicationContext : ApplicationContext
{
    private readonly AppOptions _options;

    internal ShellApplicationContext(AppOptions options)
    {
        _options = options;
        Application.Idle += Start;
    }

    internal int ExitCode { get; private set; } = 1;

    private void Start(object? sender, EventArgs e)
    {
        Application.Idle -= Start;
        _ = RunAsync();
    }

    private async Task RunAsync()
    {
        try
        {
            ExitCode = _options.SelfTestOut is not null
                ? await SelfTest.RunAsync(_options)
                : await new ShellHost(_options).RunAsync();
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine("shell: unhandled: " + exception);
            ExitCode = 1;
        }
        finally
        {
            ExitThread();
        }
    }
}
