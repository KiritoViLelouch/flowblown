using System.ComponentModel;
using System.Drawing;
using System.Drawing.Imaging;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;

namespace PromptOptimizer.Shell;

/// <summary>A plate measured by the injected layout script, in CSS pixels of the surface page.</summary>
internal readonly record struct Plate(double X, double Y, double Width, double Height, double Radius);

/// <summary>
/// Base of both window kinds. It owns the WebView2 page: same virtual host, same request/navigation
/// blocking, same hardened settings, the injected layout observer and the shell-internal message routing.
/// The window kind decides only how the controller is hosted and how the window is shown.
/// </summary>
internal abstract class SurfaceWindow : Form
{
    internal const string VirtualHost = "po-shell.invalid";
    internal const string WindowTitle = "FlowBlown 1.0";

    private readonly TaskCompletionSource<Plate> _pageReady =
        new(TaskCreationOptions.RunContinuationsAsynchronously);
    private TaskCompletionSource<Plate> _layoutWaiter = NewLayoutWaiter();
    private TaskCompletionSource<bool>? _handoff;
    private int _handoffNumber;
    internal bool? LastHandoffReady { get; private set; }
    private CoreWebView2? _web;
    private CoreWebView2Environment? _environment;
    private Plate _lastPlate;
    private bool _trackingMouse;
    private bool _choosingFile;
    private int _blockedNavigations;
    private int _blockedExternalRequests;
    private int _allowedRequests;
    private int _layoutMessages;

    protected SurfaceWindow(SurfaceKind kind, string webRoot, bool forceOffScreen)
    {
        Kind = kind;
        WebRoot = webRoot;
        ForceOffScreen = forceOffScreen;

        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = kind.IsWindow();
        StartPosition = FormStartPosition.Manual;
        AutoScaleMode = AutoScaleMode.None;
        BackColor = Color.Black;
        TopMost = kind.IsFloating();
        Text = WindowTitle;
        Location = new Point(-32000, -32000);
        Size = new Size(320, 160);

        // Create the hidden HWND now so extended styles and the self-test probes have a stable handle.
        _ = Handle;
    }

    [DesignerSerializationVisibility(DesignerSerializationVisibility.Hidden)]
    internal SurfaceKind Kind { get; set; }

    internal string WebRoot { get; }

    internal bool ForceOffScreen { get; }

    internal virtual bool IsExpanded => false;

    internal event Action<SurfaceWindow, JsonElement>? FrameInput;
    internal event Action<SurfaceWindow, AppearanceAction>? AppearanceActionReceived;
    internal event Action<SurfaceWindow>? DesktopAppearanceChanged;

    private bool _sized;
    private readonly DesktopMaterial _material = new();
    private string? _requestedTheme;
    private string? _sentTheme;
    private bool _hasInitialBackground;
    internal GlassStatus MaterialStatus { get; private set; } = GlassStatus.ThemeOpaque;

    // Older WebView2 runtimes may only support setting the colour on the controller
    // after creation. Keep that startup path and use an opaque plate in that case.
    protected CoreWebView2ControllerOptions? InitialBackground(CoreWebView2Environment environment)
    {
        try
        {
            var options = environment.CreateCoreWebView2ControllerOptions();
            options.DefaultBackgroundColor = ForceOffScreen ? Color.White : Color.Transparent;
            _hasInitialBackground = true;
            return options;
        }
        catch (Exception error) when (error is NotImplementedException or NotSupportedException
            or System.Runtime.InteropServices.COMException or InvalidCastException)
        {
            _hasInitialBackground = false;
            return null;
        }
    }

    internal void ApplyTheme(GlassDevice device, string envelope, GlassStatus status, bool initial = false)
    {
        _requestedTheme = envelope;
        if (status != GlassStatus.Active) _material.Dispose();
        else if (!_hasInitialBackground || !_material.Apply(device, Handle) ||
                 !_material.Resize(LastFrame.Width, LastFrame.Height, LastPlate.Radius * LastScale))
            status = GlassStatus.RenderFailed;
        PublishMaterialStatus(status, initial);
    }

    private void PublishMaterialStatus(GlassStatus status, bool initial = false)
    {
        MaterialStatus = status;
        if (_requestedTheme is null) return;
        string applied = Contract.ApplyMaterialStatus(_requestedTheme, status);
        if (!initial && applied == _sentTheme) return;
        PostToPage(applied);
        _sentTheme = applied;
    }

    internal void SetClientSizing(bool sized)
    {
        if (sized == _sized) return;
        _sized = sized;
        _ = ExecuteScriptAsync(sized ? "document.documentElement.classList.add('po-sized')"
                                     : "document.documentElement.classList.remove('po-sized')");
    }

    /// <summary>The rect Placement chose, before the test-only off-screen offset.</summary>
    internal Placement.Rect? PlacedFrame { get; private set; }

    [DesignerSerializationVisibility(DesignerSerializationVisibility.Hidden)]
    internal string? SurfaceId { get; set; }

    internal bool ShownAtLeastOnce { get; private set; }

    internal bool IsInitialized => _web is not null;

    internal Plate LastPlate => _lastPlate;

    internal Placement.Rect LastFrame { get; private set; }

    internal double LastScale { get; private set; } = 1;

    internal int LayoutMessages => Volatile.Read(ref _layoutMessages);

    internal int BlockedNavigations => Volatile.Read(ref _blockedNavigations);

    internal int BlockedExternalRequests => Volatile.Read(ref _blockedExternalRequests);

    internal int AllowedRequests => Volatile.Read(ref _allowedRequests);

    internal string? LastNavigationError { get; private set; }

    internal uint BrowserProcessId => _web?.BrowserProcessId ?? 0;

    internal string Source => _web?.Source ?? string.Empty;

    internal Task PageReady => _pageReady.Task;

    internal event Action<SurfaceWindow, Plate>? LayoutChanged;

    internal event Action<SurfaceWindow, JsonElement>? IntentReceived;

    internal event Action<SurfaceWindow>? DisplayChanged;

    internal event Action<SurfaceWindow>? CloseRequested;

    internal event Action<SurfaceWindow, bool, nint>? FocusChanged;

    /// <summary>Composition-hosted, never-activating surfaces keep M4.0's style set.</summary>
    protected abstract int BaseExtendedStyle { get; }

    protected double SurfaceScale { get; private set; } = 1;

    protected Rectangle ViewportBounds { get; private set; }

    /// <summary>Floating surfaces must never activate, even if WinForms itself shows the window.</summary>
    protected override bool ShowWithoutActivation => Kind.IsFloating();

    protected override CreateParams CreateParams
    {
        get
        {
            CreateParams parameters = base.CreateParams;
            parameters.Style = unchecked((int)0x80000000); // WS_POPUP
            parameters.ExStyle |= BaseExtendedStyle;
            return parameters;
        }
    }

    internal async Task InitializeAsync(CoreWebView2Environment environment)
    {
        _environment = environment;
        _web = await CreateWebViewAsync(environment);
        CoreWebView2 web = _web;
        CoreWebView2Settings settings = web.Settings;
        // Test-only off-screen mode pins the page target's device metrics to the reference (the probe
        // scale op); production keeps the hardened setting.
        settings.AreDevToolsEnabled = ForceOffScreen;
        settings.AreDefaultContextMenusEnabled = false;
        settings.AreBrowserAcceleratorKeysEnabled = false;
        settings.IsStatusBarEnabled = false;
        settings.IsZoomControlEnabled = false;
        settings.IsPasswordAutosaveEnabled = false;
        settings.IsGeneralAutofillEnabled = false;
        settings.IsBuiltInErrorPageEnabled = false;
        settings.IsWebMessageEnabled = true;
        settings.IsNonClientRegionSupportEnabled = Kind.IsWindow();
        ConfigureSettings(settings);

        await web.AddScriptToExecuteOnDocumentCreatedAsync(LayoutScript);
        var clickSize = SystemInformation.DoubleClickSize;
        string doubleClick = JsonSerializer.Serialize(new
        {
            time = SystemInformation.DoubleClickTime, width = clickSize.Width, height = clickSize.Height
        });
        await web.AddScriptToExecuteOnDocumentCreatedAsync($"globalThis.poDoubleClick = Object.freeze({doubleClick});");
        if (!ForceOffScreen) await web.AddScriptToExecuteOnDocumentCreatedAsync(DesktopFrame.Script);
        foreach (string script in ExtraDocumentScripts)
        {
            await web.AddScriptToExecuteOnDocumentCreatedAsync(script);
        }

        web.SetVirtualHostNameToFolderMapping(
            VirtualHost, WebRoot, CoreWebView2HostResourceAccessKind.Deny);
        web.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
        web.WebResourceRequested += OnWebResourceRequested;
        web.NavigationStarting += OnNavigationStarting;
        web.NavigationCompleted += OnNavigationCompleted;
        web.NewWindowRequested += OnNewWindowRequested;
        web.DownloadStarting += OnDownloadStarting;
        web.WebMessageReceived += OnWebMessageReceived;
        web.ProcessFailed += (_, e) => Console.Error.WriteLine(
            "shell: WebView2 process failed: " + e.ProcessFailedKind + ", reason " + e.Reason +
            ", exit code " + e.ExitCode + ", " + e.ProcessDescription);

        web.Navigate($"https://{VirtualHost}/index.html");
    }

    internal async Task WaitForPageAsync(CancellationToken cancellationToken = default)
    {
        try
        {
            await _pageReady.Task.WaitAsync(TimeSpan.FromSeconds(10), cancellationToken);
        }
        catch (TimeoutException)
        {
            Console.Error.WriteLine("shell: page did not finish loading in time");
        }
    }

    internal void PostToPage(string envelopeJson) => _web?.PostWebMessageAsJson(envelopeJson);

    internal void BeginLayoutWait() => _layoutWaiter = NewLayoutWaiter();

    internal async Task<Plate?> WaitForLayoutAsync(TimeSpan timeout)
    {
        try
        {
            return await _layoutWaiter.Task.WaitAsync(timeout);
        }
        catch (TimeoutException)
        {
            return _lastPlate.Width > 0 ? _lastPlate : null;
        }
    }

    /// <summary>Waits for the next layout report without substituting the previous plate.</summary>
    internal async Task<bool> WaitForLayoutReportAsync(TimeSpan timeout)
    {
        try
        {
            await _layoutWaiter.Task.WaitAsync(timeout);
            return true;
        }
        catch (TimeoutException)
        {
            return false;
        }
    }

    /// <summary>
    /// Applies one placement: physical window rect, WebView viewport and (floating only) window region.
    /// The WebView lays the page out at its natural size and is offset so the plate starts at (0,0).
    /// </summary>
    internal virtual void ApplyFrame(
        Placement.Rect frame,
        Plate plate,
        double scale,
        double viewportWidthDip,
        double viewportHeightDip)
    {
        PlacedFrame = frame;
        int x = frame.X;
        int y = frame.Y;
        if (ForceOffScreen)
        {
            // Self-test only: keep every surface off every monitor and out of the taskbar.
            x = -32000;
            y = -32000;
        }

        SurfaceScale = scale;
        _lastPlate = plate;
        LastFrame = new Placement.Rect(x, y, frame.Width, frame.Height);
        LastScale = scale;

        Native.SetWindowPos(
            Handle, 0, x, y, frame.Width, frame.Height, Native.SWP_NOZORDER | Native.SWP_NOACTIVATE);

        ViewportBounds = ComputeViewport(plate, scale, viewportWidthDip, viewportHeightDip, frame);
        ApplyViewport(ViewportBounds, scale);
        if (!_material.Resize(frame.Width, frame.Height, plate.Radius * scale))
            PublishMaterialStatus(GlassStatus.RenderFailed);
        if (Kind.IsFloating()) ApplyRegion(frame.Width, frame.Height, plate.Radius, scale);
    }

    internal void ShowSurface(bool selfTest, bool requestFocus = true)
    {
        if (Kind.IsFloating() || selfTest || !requestFocus)
        {
            Native.ShowWindow(Handle, Native.SW_SHOWNOACTIVATE);
            // A pooled HWND retains its position in the topmost band while hidden.
            // Raise it once on presentation. Layout and streaming updates never
            // change z-order, and the editor retains keyboard focus.
            if (Kind.IsFloating() && !selfTest)
                Native.SetWindowPos(Handle, -1 /* HWND_TOPMOST */, 0, 0, 0, 0,
                    Native.SWP_NOACTIVATE | Native.SWP_NOMOVE | Native.SWP_NOSIZE);
        }
        else
        {
            Native.ShowWindow(Handle, 9); // SW_RESTORE also clears a pooled window’s minimized state.
            Native.SetForegroundWindow(Handle);
            MoveFocusProgrammatic();
        }
        ShownAtLeastOnce = true;
        OnShown();
    }

    internal void FocusPageWhenForeground()
    {
        string? surface = SurfaceId;
        BeginInvoke(() =>
        {
            if (!Disposing && !IsDisposed && SurfaceId == surface && Native.GetForegroundWindow() == Handle)
                MoveFocusProgrammatic();
        });
    }

    // A layout report may predate native visibility. Keep the previous result
    // available while the live controller produces frames for this surface.
    // Only an internal timing acknowledgement crosses the WebView boundary.
    internal async Task WaitForHandoffAsync()
    {
        int number = ++_handoffNumber;
        var ready = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        _handoff = ready;
        LastHandoffReady = false;
        try
        {
            // Require two intervening animation frames after visibility, including
            // for a pooled HWND whose old viewport had a different size.
            string script = $$"""
                (() => {
                  const panel = document.querySelector('#surface')?.firstElementChild;
                  if (!panel?.dataset.surface) return;
                  const id = panel.dataset.surface;
                  const frame = (remaining) => requestAnimationFrame(() => {
                    const current = document.querySelector('#surface')?.firstElementChild;
                    if (!current || current.dataset.surface !== id) return;
                    if (document.hidden || !current.getClientRects().length) return;
                    if (remaining) frame(remaining - 1);
                    else chrome.webview.postMessage({po_shell:'present', number:{{number}}, id});
                  });
                  frame(2);
                })();
                """;
            await ExecuteScriptAsync(script).WaitAsync(TimeSpan.FromMilliseconds(200));
            if (await ready.Task.WaitAsync(TimeSpan.FromMilliseconds(250)))
            {
                // The browser's frame callback precedes desktop presentation.
                // Keep the outgoing HWND while DWM presents the new controller.
                int status = await Task.Run(Native.DwmFlush).WaitAsync(TimeSpan.FromMilliseconds(200));
                if (_handoff == ready) LastHandoffReady = status == 0;
            }
        }
        catch (TimeoutException)
        {
            // A minimized or obscured renderer can suspend frame callbacks.
            // A handoff must still retire the stale surface in bounded time.
        }
        finally
        {
            if (_handoff == ready) _handoff = null;
        }
    }

    internal virtual void HideSurface()
    {
        _handoff?.TrySetResult(false);
        LastHandoffReady = null;
        Native.ShowWindow(Handle, Native.SW_HIDE);
        SetClientSizing(false);
    }

    internal Task<string> ExecuteScriptAsync(string script) =>
        _web is null ? Task.FromResult("null") : _web.ExecuteScriptAsync(script);

    /// <summary>
    /// M6 probe only: fixes the surface at <paramref name="scale"/> instead of the monitor DPI and
    /// applies that rasterization scale to the controller. The caller re-applies geometry afterwards.
    /// </summary>
    internal void SetRasterizationScaleForTest(double scale)
    {
        if (!(scale > 0)) throw new ArgumentOutOfRangeException(nameof(scale));
        ApplyRasterizationScaleForTest(scale);
    }

    /// <summary>
    /// M6 probe only: pins the page target's CSS viewport and device scale exactly like the reference
    /// harness (Emulation.setDeviceMetricsOverride). At fractional Windows DPI a window-hosted WebView
    /// rounds its layout viewport to a whole physical pixel, which would shift viewport-sized surfaces.
    /// </summary>
    internal async Task ApplyEmulatedMetricsForTestAsync(double widthDip, double heightDip, double scale)
    {
        if (_web is null) return;
        string metrics = JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["width"] = (int)Math.Round(widthDip),
            ["height"] = (int)Math.Round(heightDip),
            ["screenWidth"] = (int)Math.Round(widthDip),
            ["screenHeight"] = (int)Math.Round(heightDip),
            ["deviceScaleFactor"] = scale,
            ["mobile"] = false,
        });
        await _web.CallDevToolsProtocolMethodAsync("Emulation.setDeviceMetricsOverride", metrics);
    }

    /// <summary>
    /// M6 probe only: asks the page to measure its plate again and post the normal layout report. The
    /// injected observer reports on size changes; a rasterization-scale change may not resize anything,
    /// so the probe triggers one real measurement instead of guessing.
    /// </summary>
    internal Task<string> ReportLayoutForTestAsync() =>
        ExecuteScriptAsync(LayoutReportScript);

    /// <summary>
    /// M6 probe only: captures the WebView as PNG, crops to the plate rect in device pixels
    /// (plate CSS rect × applied scale) and writes the crop. Returns the cropped size and scale.
    /// </summary>
    internal async Task<(int Width, int Height, double Scale)> CapturePlateAsync(string path)
    {
        if (_web is null) throw new InvalidOperationException("the page is not initialised");
        Plate plate = _lastPlate;
        if (!(plate.Width > 0) || !(plate.Height > 0))
        {
            throw new InvalidOperationException("the plate has not been measured");
        }

        using var captured = new MemoryStream();
        await _web.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, captured)
            .WaitAsync(TimeSpan.FromSeconds(15));
        captured.Position = 0;

        using var image = new Bitmap(captured);
        double scale = LastScale > 0 ? LastScale : 1;
        int x = (int)Math.Round(plate.X * scale, MidpointRounding.AwayFromZero);
        int y = (int)Math.Round(plate.Y * scale, MidpointRounding.AwayFromZero);
        int width = (int)Math.Round(plate.Width * scale, MidpointRounding.AwayFromZero);
        int height = (int)Math.Round(plate.Height * scale, MidpointRounding.AwayFromZero);
        if (width <= 0 || height <= 0)
        {
            throw new InvalidOperationException("the plate rect is empty at this scale");
        }
        x = Math.Clamp(x, 0, Math.Max(0, image.Width - 1));
        y = Math.Clamp(y, 0, Math.Max(0, image.Height - 1));
        width = Math.Min(width, image.Width - x);
        height = Math.Min(height, image.Height - y);
        if (width <= 0 || height <= 0)
        {
            throw new InvalidOperationException(
                "the plate rect is outside the captured image (" + image.Width + "x" + image.Height + ")");
        }

        using var crop = image.Clone(new Rectangle(x, y, width, height), PixelFormat.Format32bppArgb);
        crop.Save(path, ImageFormat.Png);
        return (width, height, scale);
    }

    internal void NavigateForTest(string uri) => _web?.Navigate(uri);

    internal static Plate DefaultPlate(SurfaceKind kind) => kind switch
    {
        SurfaceKind.Tab => new Plate(0, 0, 22, 22, 11),
        SurfaceKind.Capsule => new Plate(0, 0, 180, 40, 20),
        SurfaceKind.Confirm => new Plate(0, 0, 420, 220, 16),
        SurfaceKind.Toast or SurfaceKind.Notice or SurfaceKind.Prediction => new Plate(0, 0, 420, 120, 16),
        SurfaceKind.Result or SurfaceKind.Gate or SurfaceKind.Menu => new Plate(0, 0, 456, 160, 16),
        _ => new Plate(0, 0, 1040, 720, 12),
    };

    internal void ShutdownWebView()
    {
        _material.Dispose();
        if (_web is not null)
        {
            _web.WebMessageReceived -= OnWebMessageReceived;
            _web.WebResourceRequested -= OnWebResourceRequested;
            _web.NavigationStarting -= OnNavigationStarting;
            _web.NavigationCompleted -= OnNavigationCompleted;
            _web.NewWindowRequested -= OnNewWindowRequested;
            _web.DownloadStarting -= OnDownloadStarting;
            _web = null;
        }
        CloseController();
        _environment = null;
    }

    protected abstract Task<CoreWebView2> CreateWebViewAsync(CoreWebView2Environment environment);

    protected abstract void ApplyViewport(Rectangle boundsDip, double scale);

    /// <summary>M6 probe only: stop monitor-scale detection and pin the rasterization scale.</summary>
    protected abstract void ApplyRasterizationScaleForTest(double scale);

    protected abstract void CloseController();

    protected virtual void ApplyRegion(int width, int height, double radiusDip, double scale)
    {
    }

    protected virtual void ConfigureSettings(CoreWebView2Settings settings)
    {
    }

    protected virtual IEnumerable<string> ExtraDocumentScripts => [];

    protected virtual void ToggleSize() { }

    protected virtual void MoveFocusProgrammatic()
    {
    }

    /// <summary>
    /// A controller created while its parent HWND was still hidden may keep the page hidden after the
    /// window is shown. Test-only off-screen capture relies on a rendered page, so the shown window
    /// reasserts the WebView's visibility explicitly.
    /// </summary>
    protected virtual void OnShown()
    {
    }

    protected virtual Rectangle ComputeViewport(
        Plate plate, double scale, double viewportWidthDip, double viewportHeightDip, Placement.Rect frame)
    {
        double width = viewportWidthDip;
        double height = viewportHeightDip;
        return new Rectangle(
            (int)-Math.Floor(plate.X), (int)-Math.Floor(plate.Y),
            (int)Math.Ceiling(width), (int)Math.Ceiling(height));
    }

    /// <summary>Only the floating kind forwards pointer input; normal windows receive native input.</summary>
    protected virtual bool ForwardPointer(ref Message message) => false;

    protected override void WndProc(ref Message message)
    {
        switch (message.Msg)
        {
            case 0x001A: // WM_SETTINGCHANGE
            case 0x0218: // WM_POWERBROADCAST
            case 0x031A: // WM_THEMECHANGED
            case 0x031E: // WM_DWMCOMPOSITIONCHANGED
                DesktopAppearanceChanged?.Invoke(this);
                break;
            case Native.WM_CLOSE:
                if (Kind.IsWindow())
                {
                    if (!string.IsNullOrEmpty(SurfaceId)) CloseRequested?.Invoke(this);
                }
                else
                {
                    HideSurface();
                }
                message.Result = 0;
                return;
            case Native.WM_ACTIVATE:
            {
                int action = (int)(message.WParam.ToInt64() & 0xFFFF);
                if (Kind.IsWindow() && !string.IsNullOrEmpty(SurfaceId))
                {
                    FocusChanged?.Invoke(this, action != 0, message.LParam);
                    if (action != 0 && Kind == SurfaceKind.Settings)
                        DesktopAppearanceChanged?.Invoke(this);
                }
                break;
            }
            case Native.WM_DPICHANGED:
                // The shell re-places and re-sizes itself, so the default DPI handling is skipped.
                DisplayChanged?.Invoke(this);
                message.Result = 0;
                return;
            case Native.WM_DISPLAYCHANGE:
                DisplayChanged?.Invoke(this);
                break;
            case Native.WM_MOUSEACTIVATE when Kind.IsFloating():
                message.Result = Native.MA_NOACTIVATE;
                return;
        }

        if (Kind.IsFloating() && ForwardPointer(ref message)) return;
        base.WndProc(ref message);
    }

    protected bool TrackMouse()
    {
        if (_trackingMouse) return true;
        _trackingMouse = true;
        var track = new Native.TRACKMOUSEEVENT
        {
            cbSize = (uint)System.Runtime.InteropServices.Marshal.SizeOf<Native.TRACKMOUSEEVENT>(),
            dwFlags = 0x2, // TME_LEAVE
            hwndTrack = Handle,
        };
        return Native.TrackMouseEvent(ref track);
    }

    protected void ResetMouseTracking() => _trackingMouse = false;

    private void OnWebResourceRequested(object? sender, CoreWebView2WebResourceRequestedEventArgs args)
    {
        string uri = args.Request.Uri;
        if (Uri.TryCreate(uri, UriKind.Absolute, out Uri? parsed) &&
            parsed.Scheme == Uri.UriSchemeHttps &&
            string.Equals(parsed.Host, VirtualHost, StringComparison.OrdinalIgnoreCase))
        {
            Interlocked.Increment(ref _allowedRequests);
            return;
        }

        Interlocked.Increment(ref _blockedExternalRequests);
        if (_environment is not null)
        {
            args.Response = _environment.CreateWebResourceResponse(
                null, 403, "Blocked by FlowBlown shell", "Content-Type: text/plain");
        }
    }

    private void OnNavigationStarting(object? sender, CoreWebView2NavigationStartingEventArgs args)
    {
        if (!IsAllowedUri(args.Uri))
        {
            args.Cancel = true;
            Interlocked.Increment(ref _blockedNavigations);
        }
    }

    private void OnNavigationCompleted(object? sender, CoreWebView2NavigationCompletedEventArgs args)
    {
        if (!args.IsSuccess) LastNavigationError = args.WebErrorStatus.ToString();
        _pageReady.TrySetResult(default);
    }

    private void OnNewWindowRequested(object? sender, CoreWebView2NewWindowRequestedEventArgs args)
    {
        args.Handled = true;
        Interlocked.Increment(ref _blockedNavigations);
    }

    private void OnDownloadStarting(object? sender, CoreWebView2DownloadStartingEventArgs args)
    {
        args.Cancel = true;
    }

    private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs args)
    {
        string json = args.WebMessageAsJson;
        if (json.Length < 512 && json.Contains("\"po_shell\"", StringComparison.Ordinal) &&
            Kind is SurfaceKind.Result or SurfaceKind.Review or SurfaceKind.Settings or SurfaceKind.Memory)
        {
            using JsonDocument parsed = JsonDocument.Parse(json);
            JsonElement data = parsed.RootElement;
            if (data.ValueKind == JsonValueKind.Object && data.TryGetProperty("po_shell", out var msg) &&
                msg.ValueKind == JsonValueKind.String)
            {
                if (msg.GetString() == "appearance")
                {
                    if (Kind == SurfaceKind.Settings && args.Source == $"https://{VirtualHost}/index.html" &&
                        Contract.TryReadAppearanceAction(data, SurfaceId, out var action))
                        AppearanceActionReceived?.Invoke(this, action);
                    return;
                }
                if (msg.GetString() == "frame")
                {
                    FrameInput?.Invoke(this, data);
                    return;
                }
                if (msg.GetString() == "present")
                {
                    if (_handoff is not null && data.TryGetProperty("number", out var number) &&
                        number.ValueKind == JsonValueKind.Number && number.TryGetInt32(out int token) &&
                        token == _handoffNumber && data.TryGetProperty("id", out var id) &&
                        id.ValueKind == JsonValueKind.String && id.GetString() == SurfaceId)
                        _handoff.TrySetResult(true);
                    return;
                }
            }
        }
        if (json is "\"po.minimize\"" or "\"po.maximize\"")
        {
            if (!ForceOffScreen && Kind.IsWindow() && !string.IsNullOrEmpty(SurfaceId) &&
                Native.IsWindowVisible(Handle))
            {
                if (json == "\"po.minimize\"") Native.ShowWindow(Handle, 6); // SW_MINIMIZE
                else if (Kind is SurfaceKind.Settings or SurfaceKind.Memory) ToggleSize();
            }
            return;
        }
        if (Contract.TryReadLayout(json, out Plate plate))
        {
            if (!(plate.Width > 0) || !(plate.Height > 0)) return;
            Interlocked.Increment(ref _layoutMessages);
            _lastPlate = plate;
            _layoutWaiter.TrySetResult(plate);
            LayoutChanged?.Invoke(this, plate);
            return;
        }
        if (Contract.TryReadIntent(json, out string? intent) && intent is not null)
        {
            using JsonDocument parsed = JsonDocument.Parse(intent);
            var parameters = parsed.RootElement.GetProperty("params");
            if (!parameters.TryGetProperty("surface_id", out var target) || target.ValueKind != JsonValueKind.String ||
                target.GetString() is not { } id || id != SurfaceId ||
                !parameters.TryGetProperty("name", out var name) || name.ValueKind != JsonValueKind.String) return;
            if (name.GetString() is "voice_input" or "candidate_voice")
            {
                bool candidateVoice = name.GetString() == "candidate_voice";
                bool voiceSurface = candidateVoice
                    ? Kind is SurfaceKind.Result or SurfaceKind.Review : Kind == SurfaceKind.Settings;
                if (!voiceSurface || !parameters.TryGetProperty("args", out var voice) ||
                    voice.ValueKind != JsonValueKind.Object || voice.TryGetProperty("source", out _) ||
                    !voice.TryGetProperty("command", out var cmd) || cmd.ValueKind != JsonValueKind.String) return;
                if (cmd.GetString() == "install")
                {
                    if (_choosingFile || ForceOffScreen) return;
                    _choosingFile = true;
                    var request = voice.Clone();
                    BeginInvoke(() =>
                    {
                        try
                        {
                            if (!IsDisposed && VoiceFilePicker.Choose(this, id, request, candidateVoice) is JsonElement message)
                                IntentReceived?.Invoke(this, message);
                        }
                        catch (Exception ex) when (ex is InvalidOperationException or IOException or
                                                   System.Runtime.InteropServices.COMException)
                        {
                            Console.Error.WriteLine("shell: could not open the local voice package dialog");
                        }
                        finally { _choosingFile = false; }
                    });
                    return;
                }
            }
            if (name.GetString() == "memory_file")
            {
                if (args.Source != $"https://{VirtualHost}/index.html" || !parameters.TryGetProperty("args", out var fields) ||
                    fields.ValueKind != JsonValueKind.Object || fields.TryGetProperty("path", out _) ||
                    !fields.TryGetProperty("kind", out var kind) || kind.ValueKind != JsonValueKind.String ||
                    !MemoryFilePicker.Allows(Kind, kind.GetString())) return;
                if (kind.GetString() != "legacy")
                {
                    if (_choosingFile || ForceOffScreen) return;
                    _choosingFile = true;
                    var request = fields.Clone();
                    // Never start a modal message loop from a WebView2 callback.
                    BeginInvoke(() =>
                    {
                        try
                        {
                            if (!IsDisposed && MemoryFilePicker.Choose(this, id, request) is JsonElement message)
                                IntentReceived?.Invoke(this, message);
                        }
                        catch (Exception ex) when (ex is InvalidOperationException or IOException or
                                                   System.Runtime.InteropServices.COMException)
                        {
                            Console.Error.WriteLine("shell: could not open the memory file dialog");
                        }
                        finally { _choosingFile = false; }
                    });
                    return;
                }
            }
            IntentReceived?.Invoke(this, parsed.RootElement.Clone());
            return;
        }
        Console.Error.WriteLine("shell: dropped a page message that was neither an intent nor a layout report");
    }

    private static bool IsAllowedUri(string uri) =>
        Uri.TryCreate(uri, UriKind.Absolute, out Uri? parsed) &&
        parsed.Scheme == Uri.UriSchemeHttps &&
        string.Equals(parsed.Host, VirtualHost, StringComparison.OrdinalIgnoreCase);

    private static TaskCompletionSource<Plate> NewLayoutWaiter() =>
        new(TaskCreationOptions.RunContinuationsAsynchronously);

    /// <summary>
    /// Injected at document creation. It reports the first child of <c>#surface</c> (its border box and
    /// top-left radius) to the shell whenever it appears or changes size. The shell never forwards it.
    /// </summary>
    private const string LayoutScript = """
        (() => {
          let last = null;
          const post = (force) => {
            const host = document.querySelector('#surface');
            if (!host) return;
            const plate = host.firstElementChild;
            if (!plate) return;
            const r = plate.getBoundingClientRect();
            if (!(r.width > 0) || !(r.height > 0)) return;
            let radius = 0;
            try { radius = parseFloat(getComputedStyle(plate).borderTopLeftRadius) || 0; } catch (e) { }
            // A resize observation repeats the first synchronous measurement on most shows.
            // A replacement plate, even one the same size, needs a fresh show acknowledgement.
            if (!force && last && last.left === r.left && last.top === r.top &&
                last.width === r.width && last.height === r.height && last.radius === radius) return;
            const webview = globalThis.chrome && globalThis.chrome.webview;
            if (!webview) return;
            last = { left: r.left, top: r.top, width: r.width, height: r.height, radius };
            webview.postMessage({ po_shell: 'layout', plate: [r.left, r.top, r.width, r.height], radius: radius });
          };
          let frame = 0;
          const schedule = () => {
            if (frame) return;
            frame = requestAnimationFrame(() => { frame = 0; post(false); });
          };
          const ro = new ResizeObserver(() => {
            if (document.querySelector('#surface > .fb-entry')) post(false);
            else schedule();
          });
          const observePlate = () => {
            const host = document.querySelector('#surface');
            ro.disconnect();
            if (!host || !host.firstElementChild) { last = null; return; }
            ro.observe(host);
            ro.observe(host.firstElementChild);
            // Report now: a pooled window is hidden, and hidden pages run neither animation frames
            // nor ResizeObserver callbacks, so a scheduled report would only arrive after the
            // shell's layout timeout. getBoundingClientRect lays the page out synchronously.
            post(true);
          };
          const start = () => {
            const host = document.querySelector('#surface');
            if (!host) { requestAnimationFrame(start); return; }
            new MutationObserver(observePlate).observe(host, { childList: true });
            window.addEventListener('po-plate-ready', () => post(true));
            observePlate();
          };
          if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', start, { once: true });
          } else {
            start();
          }
        })();
        """;

    /// <summary>
    /// Probe-only re-measurement: the same measurement and message shape as <see cref="LayoutScript"/>,
    /// executed on demand so a scale change can be confirmed by a real layout report.
    /// </summary>
    private const string LayoutReportScript = """
        (() => {
          const host = document.querySelector('#surface');
          if (!host) return { ok: false, error: 'no #surface' };
          const plate = host.firstElementChild;
          if (!plate) return { ok: false, error: 'no plate' };
          const r = plate.getBoundingClientRect();
          if (!(r.width > 0) || !(r.height > 0)) return { ok: false, error: 'empty plate' };
          let radius = 0;
          try { radius = parseFloat(getComputedStyle(plate).borderTopLeftRadius) || 0; } catch (e) { }
          const webview = globalThis.chrome && globalThis.chrome.webview;
          if (!webview) return { ok: false, error: 'no webview' };
          webview.postMessage({ po_shell: 'layout', plate: [r.left, r.top, r.width, r.height], radius: radius });
          return { ok: true, plate: [r.left, r.top, r.width, r.height] };
        })()
        """;

    /// <summary>Window surfaces get a draggable titlebar; the kit's controls stay clickable.</summary>
    protected const string DragScript = """
        (() => {
          document.addEventListener('click', event => {
            if (!event.isTrusted) return;
            const button = event.target.closest?.('.winctl button:not(.close)');
            if (!button) return;
            const action = button.getAttribute('aria-label') === 'Maximize' ? 'po.maximize' : 'po.minimize';
            window.chrome.webview.postMessage(action);
          });
          const css = `.titlebar,.rwin-head{app-region:drag;-webkit-app-region:drag}
            .rwin-head button,.rwin-head .seg,.titlebar button,.titlebar input,.titlebar select,.titlebar textarea,.titlebar a,.titlebar [role="button"]{app-region:no-drag;-webkit-app-region:no-drag}`;
          const add = () => {
            if (document.getElementById('po-shell-drag')) return;
            const style = document.createElement('style');
            style.id = 'po-shell-drag';
            style.textContent = css;
            (document.head || document.documentElement).appendChild(style);
          };
          if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', add, { once: true });
          } else {
            add();
          }
        })();
        """;
}
