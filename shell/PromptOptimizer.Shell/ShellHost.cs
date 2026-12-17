using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Web.WebView2.Core;

namespace PromptOptimizer.Shell;

/// <summary>
/// The M4.2 native shell: one named-pipe JSON-RPC server and the multi-surface host. It never reads the
/// clipboard, never injects OS input, never activates FLOATING windows, and fails closed on bad frames.
/// </summary>
internal sealed class ShellHost
{
    private readonly AppOptions _options;
    private readonly CancellationTokenSource _lifetime = new();
    private readonly TaskCompletionSource _listening = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly HashSet<uint> _browserProcessIds = new();
    private readonly List<uint> _aliveBrowserProcessIds = new();
    private readonly object _browserLock = new();
    private readonly Stopwatch _clock = Stopwatch.StartNew();

    private PipeServer? _server;
    private PipeConnection? _connection;
    private CoreWebView2Environment? _environment;
    private SurfaceManager? _manager;
    private ProbeChannel? _probe;
    private bool _clientConnected;
    private int _shutdown;
    private int _glassLogged;

    internal ShellHost(AppOptions options) => _options = options;

    internal Task Listening => _listening.Task;

    internal SurfaceManager Manager =>
        _manager ?? throw new InvalidOperationException("the surface manager has not been created");

    internal int GlassForcedCount => Volatile.Read(ref _glassLogged);

    /// <summary>Test-only probe (M5-P): false means no timer, file or probe script exists.</summary>
    internal bool ProbeActive => _probe is not null;

    internal int ProbePolls => _probe?.Polls ?? 0;

    internal string? ProbeOutPath => _options.ProbeOut;

    internal string? ProbeInPath => _options.ProbeIn;

    internal IReadOnlyCollection<uint> BrowserProcessIds
    {
        get
        {
            lock (_browserLock) return _browserProcessIds.ToArray();
        }
    }

    internal IReadOnlyCollection<uint> AliveBrowserProcessIds
    {
        get
        {
            lock (_browserLock) return _aliveBrowserProcessIds.ToArray();
        }
    }
    private volatile bool _parentExited;


    internal async Task<int> RunAsync()
    {
        int exitCode = 1;
        try
        {
            if (_options.ParentPid is { } parentPid) StartParentWatch(parentPid);

            _server = new PipeServer(_options.PipeName ??
                throw new InvalidOperationException("no pipe name was configured"));
            _server.Start();
            _listening.TrySetResult();

            await _server.WaitForConnectionAsync(_lifetime.Token);
            _clientConnected = true;
            _connection = new PipeConnection(_server.ConnectedPipe, ownsStream: false);

            exitCode = await InitializeAsync();
            if (exitCode == 0) exitCode = await MessageLoopAsync();
        }
        catch (OperationCanceledException)
        {
            Console.Error.WriteLine("shell: exit: cancelled" + (_parentExited ? " (the owner process exited)" : ""));
            exitCode = 0;
        }
        catch (IOException exception) when (_clientConnected || _lifetime.IsCancellationRequested)
        {
            Console.Error.WriteLine("shell: exit: pipe I/O ended: " + exception.GetType().Name + ": " + exception.Message);
            exitCode = 0;
        }
        catch (ObjectDisposedException exception) when (_clientConnected || _lifetime.IsCancellationRequested)
        {
            Console.Error.WriteLine("shell: exit: disposed: " + exception.ObjectName);
            exitCode = 0;
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine("shell: fatal: " + exception.Message);
            exitCode = 1;
        }
        finally
        {
            await ShutdownAsync();
        }
        return exitCode;
    }

    private async Task<int> InitializeAsync()
    {
        // Test-only off-screen mode keeps every window outside every monitor. Chromium's native
        // occlusion calculation would then stop frame production and any capture would never finish,
        // so test mode disables it; production keeps it.
        string features = "msSmartScreenProtection,msEdgeShopping";
        string extra = "";
        if (_options.ForceOffScreen)
        {
            features += ",CalculateNativeWinOcclusion";
            extra = " --disable-backgrounding-occluded-windows --disable-renderer-backgrounding";
        }
        var options = new CoreWebView2EnvironmentOptions(
            (_options.ForceOffScreen ? "--hide-scrollbars " : "") + "--force-color-profile=srgb --no-first-run " +
            "--disable-background-networking --disable-component-update --disable-sync " +
            "--disable-domain-reliability --disable-features=" + features + extra);
        _environment = await CoreWebView2Environment.CreateAsync(null, _options.UserData, options);

        _manager = new SurfaceManager(_options.WebRoot, _options.ForceOffScreen,
            _options.ProbeOut is not null || _options.ForceOffScreen ? () => false : null);
        _manager.PageIntent += OnPageIntent;
        _manager.SurfaceClosed += (id, sourceWindow, sourceActivation) =>
            _ = SendEventAsync(Contract.ClosedEnvelope(id, sourceWindow, sourceActivation));
        _manager.FocusChanged += (id, focused, window, other, presented) =>
            _ = SendEventAsync(Contract.FocusChangedEnvelope(id, focused, window, other, presented));
        _manager.DisplayChanged += (monitor, dpi) =>
            _ = SendEventAsync(Contract.DisplayChangedEnvelope(monitor, dpi));
        await _manager.AttachAsync(_environment);

        // Test-only probe: both flags are validated together and only in pipe mode, so a production
        // launch never reaches this line.
        if (_options.ProbeOut is { } probeOut && _options.ProbeIn is { } probeIn)
        {
            _probe = new ProbeChannel(_manager, probeOut, probeIn, _clock);
        }

        string shellVersion = typeof(ShellHost).Assembly.GetName().Version?.ToString() ?? "unknown";
        if (_connection is null) throw new InvalidOperationException("the pipe client disconnected");
        await _connection.WriteLineAsync(
            Contract.ReadyEnvelope(shellVersion, _environment.BrowserVersionString), _lifetime.Token);

        // Right after shell.ready: one hidden warm floating window, page already loaded.
        _ = _manager.StartWarmPoolAsync();
        return 0;
    }

    private async Task<int> MessageLoopAsync()
    {
        if (_connection is null) return 1;
        while (true)
        {
            string? line;
            try
            {
                line = await _connection.ReadLineAsync(_lifetime.Token);
            }
            catch (FrameTooLargeException exception)
            {
                return await FailClosedAsync(null, exception.Message);
            }
            catch (DecoderFallbackException)
            {
                return await FailClosedAsync(null, "invalid UTF-8");
            }

            if (line is null)
            {
                Console.Error.WriteLine("shell: exit: the client closed the pipe");
                return 0;
            }

            string? error = Contract.Validate(line, out JsonDocument? document, out _);
            if (error is not null)
            {
                document?.Dispose();
                return await FailClosedAsync(null, error);
            }

            using (document)
            {
                try
                {
                    await DispatchAsync(line, document!.RootElement);
                }
                catch (Exception exception)
                {
                    Console.Error.WriteLine("shell: command failed: " + exception);
                    return await FailClosedAsync(null, "command failed: " + exception.GetType().Name);
                }
            }
        }
    }

    private async Task DispatchAsync(string line, JsonElement root)
    {
        string method = root.GetProperty("method").GetString()!;
        JsonElement parameters = Contract.Params(root);
        switch (method)
        {
            case "surface.show":
            {
                string id = parameters.GetProperty("id").GetString()!;
                string type = parameters.GetProperty("type").GetString()!;
                if (!SurfaceKinds.TryParse(type, out SurfaceKind kind))
                {
                    throw new InvalidOperationException("unknown surface type: " + type);
                }
                Anchor? anchor = Contract.ReadAnchor(parameters);
                string? replaces = parameters.TryGetProperty("replaces", out var old) ? old.GetString() : null;
                var viewModel = parameters.GetProperty("view_model");
                bool guardedFocus = kind == SurfaceKind.Review
                    && viewModel.TryGetProperty("continuation", out var continuation)
                    && continuation.ValueKind == JsonValueKind.Object;
                bool deferFocus = parameters.TryGetProperty("defer_focus", out var defer) && defer.GetBoolean();
                bool returnReview = parameters.TryGetProperty("return_review", out var returns) && returns.GetBoolean();
                bool appearancePage = kind == SurfaceKind.Settings && viewModel.TryGetProperty("page", out var page)
                    && page.ValueKind == JsonValueKind.String && page.GetString() == "appearance";
                bool tutorial = kind == SurfaceKind.Onboarding && viewModel.TryGetProperty("tutorial", out var guide)
                    && guide.ValueKind == JsonValueKind.Object;
                await Manager.ShowAsync(id, kind, line, anchor, replaces, guardedFocus, deferFocus, appearancePage,
                    returnReview, tutorial);
                break;
            }
            case "surface.update":
            {
                string id = parameters.GetProperty("id").GetString()!;
                var patch = parameters.GetProperty("patch");
                bool? appearancePage = patch.TryGetProperty("page", out var page)
                    ? page.ValueKind == JsonValueKind.String && page.GetString() == "appearance" : null;
                bool? returnReview = parameters.TryGetProperty("return_review", out var returns) ? returns.GetBoolean() : null;
                Manager.Update(id, line, appearancePage, returnReview);
                break;
            }
            case "surface.activate":
            {
                string id = parameters.GetProperty("id").GetString()!;
                if (parameters.TryGetProperty("activation", out var activation))
                {
                    nint source = (nint)parameters.GetProperty("source_window").GetInt64();
                    if (parameters.TryGetProperty("source_id", out var sourceId))
                    {
                        Manager.TransferWindowFocus(id, sourceId.GetString()!, source, activation.GetString()!);
                    }
                    else
                    {
                        nint target = Manager.PrepareWindowActivation(id, source);
                        if (target != 0)
                            await SendEventAsync(Contract.FocusChangedEnvelope(id, target == source,
                                target.ToInt64(), 0, false, activation.GetString()));
                    }
                }
                else
                {
                    Manager.RaiseInteractive(id);
                }
                break;
            }
            case "surface.hide":
            {
                string id = parameters.GetProperty("id").GetString()!;
                // Python already knows it hid the surface: no surface.closed event (M4.2 contract).
                await Manager.HideAsync(id, line);
                break;
            }
            case "theme.set":
            {
                if (_options.ForceOffScreen && parameters.GetProperty("transparency").GetBoolean() &&
                    Interlocked.Exchange(ref _glassLogged, 1) == 0)
                {
                    Console.Error.WriteLine("glass unavailable: transparency forced off");
                }
                Manager.Broadcast(line, theme: true);
                break;
            }
            case "locale.set":
                Manager.Broadcast(line, theme: false);
                break;
            default:
                throw new InvalidOperationException("unreachable command: " + method);
        }
    }

    private void OnPageIntent(JsonElement message)
    {
        // A click in a window surface makes this process foreground. Let the owning Python process
        // bring up what the intent opens (a confirmation, a Qt fallback window). No effect when
        // the shell is not foreground, e.g. for clicks on never-activated floating surfaces.
        if (_options.ParentPid is { } parentPid && parentPid > 0)
            Native.AllowSetForegroundWindow((uint)parentPid);
        var intent = message.GetProperty("params");
        string? action = intent.GetProperty("name").GetString();
        string id = intent.GetProperty("surface_id").GetString()!;
        bool opensReview = (action is "review" or "edit") && Manager.IsPassiveResult(id);
        bool mayConfirmModel = action is "regenerate_candidate" or "refine" or "retry";
        bool opensProviders = action == "providers" ||
            (action == "continuation_action" && intent.TryGetProperty("args", out var args) &&
             args.ValueKind == JsonValueKind.Object && args.TryGetProperty("action", out var continuation) &&
             continuation.ValueKind == JsonValueKind.String && continuation.GetString() == "providers");
        (long window, string? activation) = opensProviders || action == "dismiss"
            ? Manager.CaptureWindowHandoff(id, action == "dismiss")
            : default;
        if (activation is not null || opensProviders || opensReview || mayConfirmModel || action is "settings" or "shortcut_action" or "candidate_voice")
        {
            var envelope = JsonNode.Parse(message.GetRawText())!.AsObject();
            nint foreground = Native.GetForegroundWindow();
            if (action == "candidate_voice" && !Manager.IsPassiveResult(id) && Manager.Find(id)?.Handle != foreground)
                foreground = 0;
            envelope["source_window"] = Math.Max(0, activation is null ? foreground.ToInt64() : window);
            if (activation is not null) envelope["source_activation"] = activation;
            _ = WritePageIntentAsync(envelope.ToJsonString());
        }
        else
        {
            _ = WritePageIntentAsync(message.GetRawText());
        }
    }

    private async Task SendEventAsync(string envelope)
    {
        PipeConnection? connection = _connection;
        if (connection is null) return;
        try
        {
            await connection.WriteLineAsync(envelope, _lifetime.Token);
        }
        catch (OperationCanceledException)
        {
            // Shutting down.
        }
        catch (IOException exception)
        {
            Console.Error.WriteLine("shell: event not delivered: " + exception.Message);
        }
        catch (ObjectDisposedException)
        {
            // The pipe closed first.
        }
    }

    private async Task WritePageIntentAsync(string intent)
    {
        PipeConnection? connection = _connection;
        if (connection is null) return;
        try
        {
            await connection.WriteLineAsync(intent, _lifetime.Token);
        }
        catch (OperationCanceledException)
        {
            // Shutting down.
        }
        catch (IOException exception)
        {
            Console.Error.WriteLine("shell: page intent not delivered: " + exception.Message);
        }
        catch (ObjectDisposedException)
        {
            // The pipe closed first.
        }
    }

    private async Task<int> FailClosedAsync(JsonElement? id, string reason)
    {
        Console.Error.WriteLine("shell: failing closed: " + reason);
        PipeConnection? connection = _connection;
        _connection = null;
        if (connection is not null)
        {
            try
            {
                await connection.WriteLineAsync(
                    Contract.ErrorEnvelope(id, reason), CancellationToken.None);
                // Bounded drain: a client that stops reading must not deadlock the fail-closed path.
                Task drain = Task.Run(() =>
                {
                    try
                    {
                        connection.Drain();
                    }
                    catch (Exception)
                    {
                        // Best effort only.
                    }
                });
                await Task.WhenAny(drain, Task.Delay(TimeSpan.FromSeconds(2)));
            }
            catch (Exception exception)
            {
                Console.Error.WriteLine("shell: could not send the error envelope: " + exception.Message);
            }
            connection.Dispose();
        }
        // Close the pipe before WebView2 is disposed, as the fail-closed contract requires.
        _server?.Dispose();
        _server = null;
        return 3;
    }

    private void StartParentWatch(int parentPid)
    {
        _ = Task.Run(async () =>
        {
            try
            {
                using Process parent = Process.GetProcessById(parentPid);
                await parent.WaitForExitAsync();
            }
            catch (ArgumentException)
            {
                // Already gone: shut down like a normal parent exit.
            }
            catch (InvalidOperationException)
            {
                // Same.
            }

            if (_lifetime.IsCancellationRequested) return;
            _parentExited = true;
            _lifetime.Cancel();
            try
            {
                _server?.Dispose();
            }
            catch (Exception)
            {
                // Best effort.
            }
        });
    }

    private async Task ShutdownAsync()
    {
        if (Interlocked.Exchange(ref _shutdown, 1) != 0) return;

        try
        {
            _lifetime.Cancel();
        }
        catch (ObjectDisposedException)
        {
            // Already cancelled.
        }

        _connection?.Dispose();
        _connection = null;

        ProbeChannel? probe = _probe;
        _probe = null;
        probe?.Dispose();

        SurfaceManager? manager = _manager;
        _manager = null;
        if (manager is not null)
        {
            lock (_browserLock)
            {
                foreach (uint pid in manager.BrowserProcessIds) _browserProcessIds.Add(pid);
            }
            manager.Dispose();
        }

        _server?.Dispose();
        _server = null;
        _environment = null;

        await WaitForBrowserExitAsync();
    }

    private async Task WaitForBrowserExitAsync()
    {
        uint[] pids;
        lock (_browserLock) pids = _browserProcessIds.ToArray();
        var alive = new List<uint>();
        var clock = Stopwatch.StartNew();
        while (true)
        {
            alive.Clear();
            foreach (uint pid in pids)
            {
                if (IsProcessAlive(pid)) alive.Add(pid);
            }
            if (alive.Count == 0 || clock.Elapsed > TimeSpan.FromSeconds(12)) break;
            await Task.Delay(100);
        }
        lock (_browserLock)
        {
            _aliveBrowserProcessIds.Clear();
            _aliveBrowserProcessIds.AddRange(alive);
        }
    }

    private static bool IsProcessAlive(uint pid)
    {
        try
        {
            using Process process = Process.GetProcessById((int)pid);
            return !process.HasExited;
        }
        catch (ArgumentException)
        {
            return false;
        }
        catch (InvalidOperationException)
        {
            return false;
        }
    }
}
