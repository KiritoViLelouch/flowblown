using System.Drawing;
using System.Diagnostics;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;

namespace PromptOptimizer.Shell;

/// <summary>Immutable view of one shown surface, used by the test-only probe (M5-P).</summary>
internal sealed record SurfaceSnapshot(
    string Id, SurfaceKind Kind, SurfaceWindow Window, bool Visible, Plate Plate);

/// <summary>
/// M4.2 multi-surface host. Every surface id owns one window and one WebView2 page; several can be
/// visible at once. Hidden windows go to a per-kind pool and are reused without a reload. A single
/// warm floating window is created after <c>shell.ready</c> so the first result/toast needs no new
/// controller.
/// </summary>
internal sealed class SurfaceManager : IDisposable
{
    private static readonly TimeSpan LayoutTimeout = TimeSpan.FromMilliseconds(800);
    private static readonly TimeSpan WindowHandoffTimeout = TimeSpan.FromSeconds(3);

    private sealed record WindowHandoff(string Id, nint Handle, string Activation, long Started);

    /// <summary>Design layout viewport, in CSS pixels (the width the accepted web pages are authored at).</summary>
    private const double LayoutWidthDip = 1440;
    private const double LayoutHeightDip = 1000;
    // Match .win.onb.fb-tutorial. The directory and lesson share the same scroll viewport.
    private const double TutorialWidthDip = 640;
    private const double TutorialHeightDip = 570;

    private readonly string _webRoot;
    private readonly bool _selfTest;
    private readonly Dictionary<string, SurfaceEntry> _shown = new(StringComparer.Ordinal);
    private readonly Dictionary<SurfaceWindow, SurfaceEntry> _byWindow = new();
    private readonly Dictionary<SurfaceKind, Stack<SurfaceWindow>> _pools = new();
    private readonly List<SurfaceWindow> _all = new();
    private readonly GlassDevice _glass = new();
    private readonly Func<bool> _openWindowsColors;
    private readonly TaskCompletionSource _warmReady = new(TaskCreationOptions.RunContinuationsAsynchronously);

    private CoreWebView2Environment? _environment;
    private SurfaceWindow? _warm;
    private string? _lastTheme;
    private string? _lastLocale;
    private GlassStatus? _glassProbeFallback;
    private bool _appearanceRefreshQueued;
    private WindowHandoff? _windowHandoff;
    private int _controllersCreated;
    private bool _disposed;

    internal SurfaceManager(string webRoot, bool selfTest, Func<bool>? openWindowsColors = null)
    {
        _webRoot = webRoot;
        _selfTest = selfTest;
        _openWindowsColors = openWindowsColors ?? OpenWindowsColors;
    }

    internal event Action<JsonElement>? PageIntent;

    internal event Action<string, long, string?>? SurfaceClosed;

    internal event Action<string, bool, long, long, bool>? FocusChanged;

    internal event Action<string, uint>? DisplayChanged;

    /// <summary>Test-only probe observability (M5-P); has no effect unless the probe is active.</summary>
    internal event Action<SurfaceSnapshot>? SurfaceShown;

    internal event Action<SurfaceSnapshot>? SurfaceHidden;

    internal event Action<SurfaceSnapshot>? LayoutApplied;

    internal int ControllersCreated => _controllersCreated;

    internal int WindowsCreated => _all.Count;

    internal int HiddenPoolCount => _pools.Values.Sum(pool => pool.Count);

    internal Task WarmPoolReady => _warmReady.Task;

    internal SurfaceWindow? WarmWindow => _warm;

    internal SurfaceKind? WarmKind => _warm?.Kind;

    internal IReadOnlyList<SurfaceWindow> Pages =>
        _all.Where(window => window.IsInitialized).ToArray();

    internal IEnumerable<uint> BrowserProcessIds =>
        _all.Select(window => window.BrowserProcessId).Where(pid => pid != 0).Distinct();

    internal SurfaceWindow? Find(string id) =>
        _shown.TryGetValue(id, out SurfaceEntry? entry) ? entry.Window : null;

    /// <summary>One shown surface as the test-only probe sees it.</summary>
    internal bool TrySnapshot(string id, out SurfaceSnapshot snapshot)
    {
        if (_shown.TryGetValue(id, out SurfaceEntry? entry))
        {
            snapshot = Snapshot(entry);
            return true;
        }
        snapshot = null!;
        return false;
    }

    internal IReadOnlyList<SurfaceSnapshot> Snapshots() =>
        _shown.Values.Select(Snapshot).ToArray();

    internal async Task AttachAsync(CoreWebView2Environment environment)
    {
        _environment = environment;
        await Task.CompletedTask;
    }

    /// <summary>Creates the one warm floating window immediately after <c>shell.ready</c> is written.</summary>
    internal async Task StartWarmPoolAsync()
    {
        try
        {
            if (_environment is null) throw new InvalidOperationException("the environment is not attached");
            _warm = await CreateWindowAsync(SurfaceKind.Result);
            // "Warm" means the page has actually loaded, not just the controller created.
            await _warm.WaitForPageAsync();
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine("shell: warm pool unavailable: " + exception.Message);
        }
        finally
        {
            _warmReady.TrySetResult();
        }
    }

    private static bool CanRebind(SurfaceKind from, SurfaceKind to) =>
        (from is SurfaceKind.Tab or SurfaceKind.Capsule) && (to is SurfaceKind.Tab or SurfaceKind.Capsule) ||
        (from == to && from is SurfaceKind.Result or SurfaceKind.Review) ||
        (from is SurfaceKind.Settings or SurfaceKind.Memory) && (to is SurfaceKind.Settings or SurfaceKind.Memory);

    internal async Task ShowAsync(string id, SurfaceKind kind, string envelope, Anchor? anchor,
                                  string? replaces = null, bool guardedFocus = false, bool deferFocus = false,
                                  bool appearancePage = false, bool returnReview = false, bool tutorial = false)
    {
        if (replaces is not null && !_shown.ContainsKey(id) &&
            _shown.TryGetValue(replaces, out SurfaceEntry? old) && CanRebind(old.Kind, kind))
        {
            // Retire the old intent address without hiding, resizing, navigating or activating
            // the HWND. The same document owns the title bar, scroll rail and keyboard focus.
            _shown.Remove(replaces);
            if (old.Window is NormalSurfaceWindow normal) normal.EndSizing();
            if (old.Window is FloatingSurfaceWindow passive) passive.CancelDotGesture();
            old.Frame.Cancel();
            old.Id = id;
            old.Kind = old.Window.Kind = kind;
            old.Window.SurfaceId = id;
            old.GuardedFocus = guardedFocus;
            old.AppearancePage = appearancePage;
            old.ReturnReview = returnReview;
            old.NativeClosePending = false;
            old.AwaitingReviewFocus = false;
            old.FocusAfterHandoff = false;
            if (kind is SurfaceKind.Tab or SurfaceKind.Capsule && old.Anchor != anchor)
                (old.Work, old.Scale) = Resolve(anchor);
            old.Anchor = anchor;
            _shown.Add(id, old);
            old.Window.BeginLayoutWait();
            old.Window.PostToPage(envelope);
            await old.Window.WaitForLayoutReportAsync(LayoutTimeout);
            ReportGuardedPresentation(old);
            SurfaceShown?.Invoke(Snapshot(old));
            return;
        }
        if (_shown.TryGetValue(id, out SurfaceEntry? existing))
        {
            if (existing.Kind.IsFloating() == kind.IsFloating())
            {
                // An id already shown is updated in place: same window, same page, re-rendered.
                existing.Kind = kind;
                existing.GuardedFocus = guardedFocus;
                existing.AppearancePage = appearancePage;
                existing.ReturnReview = returnReview;
                existing.Tutorial = tutorial;
                existing.Anchor = anchor;
                if (kind != SurfaceKind.Notice || anchor is not null)
                    existing.NoticeFallback = Placement.NoticeFallback.None;
                (existing.Work, existing.Scale) = Resolve(anchor);
                await existing.Window.WaitForPageAsync();
                existing.Window.BeginLayoutWait();
                existing.Window.PostToPage(envelope);
                Plate? updated = await existing.Window.WaitForLayoutAsync(LayoutTimeout);
                if (updated is { } plate)
                {
                    // While visible, the layout observer already applied this report.
                    existing.Plate = plate;
                    ApplyGeometry(existing, plate, fromLayout: !existing.Visible);
                }
                if (!existing.Visible)
                {
                    existing.Window.ShowSurface(_selfTest, requestFocus: !existing.GuardedFocus && !deferFocus);
                    existing.Visible = true;
                    ReportGuardedPresentation(existing);
                    SurfaceShown?.Invoke(Snapshot(existing));
                }
                return;
            }

            // The type moved between the two window kinds: retire the old window without an event.
            await DetachAsync(existing, hideEnvelope: null);
        }

        // Editable review needs an activating WebView while the compact result must never
        // activate. Prepare the successor before retiring the other controller.
        SurfaceEntry? predecessor = null;
        if (replaces is not null && _shown.TryGetValue(replaces, out var prior) &&
            (kind is SurfaceKind.Result or SurfaceKind.Review) &&
            (prior.Kind is SurfaceKind.Result or SurfaceKind.Review))
            predecessor = prior;

        if (_environment is null) throw new InvalidOperationException("the environment is not attached");
        SurfaceWindow window = await AcquireAsync(kind);
        (WorkArea work, double scale) = Resolve(anchor);
        var entry = new SurfaceEntry(id, kind, window, anchor)
        {
            Work = work,
            Scale = scale,
            GuardedFocus = guardedFocus,
            AppearancePage = appearancePage,
            ReturnReview = returnReview,
            Tutorial = tutorial,
            AwaitingReviewFocus = kind == SurfaceKind.Review && deferFocus && !guardedFocus &&
                                  predecessor?.Kind == SurfaceKind.Result,
            Frame = predecessor?.Frame ?? new DesktopFrame(),
        };
        if (predecessor is not null)
        {
            entry.Frame.Follow(predecessor.Kind, kind);
            if (entry.Frame.For(kind) is not null)
            {
                entry.Work = predecessor.Work;
                entry.Scale = predecessor.Scale;
            }
        }
        _shown[id] = entry;
        _byWindow[window] = entry;
        window.SurfaceId = id;

        await window.WaitForPageAsync();
        ApplyStoredAppearance(window);
        window.SetClientSizing(entry.Frame.For(kind)?.Size is not null);
        window.BeginLayoutWait();
        window.PostToPage(envelope);
        // A pooled window still remembers the plate of the surface it showed before (for example a
        // toast reused for a result). On a slow first layout, fall back to this kind's default size,
        // never to that other surface's size; the late report is applied when it arrives.
        Plate measured = await window.WaitForLayoutReportAsync(LayoutTimeout) ? window.LastPlate : DefaultPlate(kind);
        entry.Plate = measured;
        ApplyGeometry(entry, measured, fromLayout: true);
        window.ShowSurface(_selfTest, requestFocus: !entry.GuardedFocus && !deferFocus);
        entry.Visible = true;
        if (predecessor is not null && !window.ForceOffScreen)
            await window.WaitForHandoffAsync();
        if (predecessor is not null && _shown.GetValueOrDefault(predecessor.Id) == predecessor)
        {
            string hide = JsonSerializer.Serialize(new
            {
                jsonrpc = "2.0", contract_version = Contract.Version, method = "surface.hide",
                @params = new { id = predecessor.Id, reason = "replaced" },
            });
            await DetachAsync(predecessor, hide);
        }
        // A layout report may have arrived between the first measurement and the show (while the window
        // was still hidden, so it was not applied). Re-apply the latest measured plate now.
        if (entry.Plate.Width > 0 &&
            (Math.Abs(entry.Plate.Width - measured.Width) > 0.01 ||
             Math.Abs(entry.Plate.Height - measured.Height) > 0.01))
        {
            ApplyGeometry(entry, entry.Plate, fromLayout: true);
        }
        if (entry.Kind == SurfaceKind.Notice && entry.Anchor is null && !window.ForceOffScreen)
            await PlaceUnobstructedNoticeAsync(entry, (FloatingSurfaceWindow)window);
        ReportGuardedPresentation(entry);
        SurfaceShown?.Invoke(Snapshot(entry));
    }

    private async Task PlaceUnobstructedNoticeAsync(SurfaceEntry entry, FloatingSurfaceWindow window)
    {
        // Read the live plate after ShowSurface has installed its region and enabled the WebView.
        // This is one pass per presentation, even when the same HWND is pulled from the pool.
        PointF[]? buttons = await window.ReadNoticeButtonsAsync(entry.Id);
        if (buttons is not { Length: > 0 } || _disposed || !entry.Visible ||
            _shown.GetValueOrDefault(entry.Id) != entry || !Native.IsWindowVisible(window.Handle) ||
            window.Capture || window.NoticeButtonsReachable(buttons))
            return;

        var dock = window.LastFrame;
        foreach (var fallback in new[] { Placement.NoticeFallback.Left, Placement.NoticeFallback.Above })
        {
            var frame = Placement.NoticeFrame(dock, entry.Work, entry.Scale, fallback);
            var bounds = new Rectangle(frame.X, frame.Y, frame.Width, frame.Height);
            if (frame == dock || _shown.Values.Any(other => other != entry && other.Visible &&
                new Rectangle(other.Window.LastFrame.X, other.Window.LastFrame.Y,
                    other.Window.LastFrame.Width, other.Window.LastFrame.Height).IntersectsWith(bounds)))
                continue;
            entry.NoticeFallback = fallback;
            ApplyGeometry(entry, entry.Plate, fromLayout: false);
            if (window.NoticeButtonsReachable(buttons)) return;
        }
        if (entry.NoticeFallback == Placement.NoticeFallback.None) return;
        entry.NoticeFallback = Placement.NoticeFallback.None;
        ApplyGeometry(entry, entry.Plate, fromLayout: false);
    }

    /// <summary>
    /// M6 probe only: pins the surface's rasterization scale, re-applies its placement and viewport,
    /// asks the page for a real layout report and waits for it (2 s fallback).
    /// </summary>
    internal async Task<(bool RelaidOut, long ElapsedMilliseconds)> SetScaleForTestAsync(
        string id, double scale)
    {
        if (!_shown.TryGetValue(id, out SurfaceEntry? entry))
        {
            throw new InvalidOperationException("unknown id: " + id);
        }

        var clock = Stopwatch.StartNew();
        entry.Window.SetRasterizationScaleForTest(scale);
        entry.Scale = scale;
        ApplyGeometry(entry, entry.Plate, fromLayout: false);
        // The visual parity harness needs its fixed viewport. Live desktop probes need a
        // resizable viewport so exercise only the actual WebView2 rasterization scale there.
        if (entry.Window.ForceOffScreen)
            await entry.Window.ApplyEmulatedMetricsForTestAsync(LayoutWidthDip, LayoutHeightDip, scale);
        entry.Window.BeginLayoutWait();
        await entry.Window.ReportLayoutForTestAsync();
        bool relaidOut = await entry.Window.WaitForLayoutReportAsync(TimeSpan.FromSeconds(2));
        return (relaidOut, clock.ElapsedMilliseconds);
    }

    /// <summary>M6 probe only: capture the shown surface's plate as a PNG at the applied scale.</summary>
    internal Task<(int Width, int Height, double Scale)> CaptureForTestAsync(string id, string path)
    {
        if (!_shown.TryGetValue(id, out SurfaceEntry? entry))
        {
            throw new InvalidOperationException("unknown id: " + id);
        }
        return entry.Window.CapturePlateAsync(path);
    }

    internal void RaiseInteractive(string id)
    {
        if (!_shown.TryGetValue(id, out var entry) || !entry.Visible || _selfTest ||
            (entry.Kind is not (SurfaceKind.Settings or SurfaceKind.Memory or SurfaceKind.Onboarding or SurfaceKind.Confirm)
             && !(entry.Kind == SurfaceKind.Review && entry.GuardedFocus)))
            return;
        var window = entry.Window;
        if (window.WindowState == FormWindowState.Minimized) window.WindowState = FormWindowState.Normal;
        window.BringToFront();
        window.Activate();
    }

    internal bool IsPassiveResult(string id) =>
        _shown.TryGetValue(id, out var entry) && entry.Kind == SurfaceKind.Result && IsVisible(entry);

    internal nint PrepareWindowActivation(string id, nint source)
    {
        // On a private desktop no foreground window exists. Restore only our own
        // minimized interactive setup window's visibility, never its activation.
        if (!_selfTest && source == 0 && Native.GetForegroundWindow() == 0 &&
            _shown.TryGetValue(id, out var dormant) && IsVisible(dormant) &&
            dormant.Window.WindowState == FormWindowState.Minimized &&
            dormant.Kind is SurfaceKind.Settings or SurfaceKind.Memory or SurfaceKind.Onboarding)
        {
            Native.ShowWindow(dormant.Window.Handle, Native.SW_SHOWNOACTIVATE);
            return 0;
        }
        if (_selfTest || source == 0 || Native.GetForegroundWindow() != source ||
            !_shown.TryGetValue(id, out var entry) || !IsVisible(entry) ||
            (entry.Kind is not (SurfaceKind.Settings or SurfaceKind.Memory or SurfaceKind.Onboarding or SurfaceKind.Confirm)
             && !(entry.Kind == SurfaceKind.Review && entry.AwaitingReviewFocus)))
            return 0;
        entry.AwaitingReviewFocus = false;
        var window = entry.Window;
        if (window.WindowState == FormWindowState.Minimized)
            Native.ShowWindow(window.Handle, Native.SW_SHOWNOACTIVATE);
        if (Native.GetForegroundWindow() != source) return 0;
        if (window.Handle != source)
            entry.FocusAfterHandoff = true;
        return window.Handle;
    }

    internal (long Window, string? Activation) CaptureWindowHandoff(string id, bool returning)
    {
        if (_selfTest || !_shown.TryGetValue(id, out var entry) ||
            (returning ? !IsSettingsWindow(entry.Kind) : entry.Kind != SurfaceKind.Review) ||
            !IsForeground(entry))
            return default;
        nint hwnd = entry.Window.Handle;
        // Two clicks before the first intent retires this address share its
        // existing authorization. Neither click extends the transfer window.
        if (_windowHandoff is not { } handoff || handoff.Id != id || handoff.Handle != hwnd ||
            Stopwatch.GetElapsedTime(handoff.Started) >= WindowHandoffTimeout)
        {
            handoff = new WindowHandoff(id, hwnd, Guid.NewGuid().ToString("N"), Stopwatch.GetTimestamp());
            _windowHandoff = handoff;
        }
        return (hwnd.ToInt64(), handoff.Activation);
    }

    internal void TransferWindowFocus(string id, string sourceId, nint hwnd, string activation)
    {
        if (_windowHandoff is not { } handoff || handoff.Activation != activation) return;
        try
        {
            // Both addresses resolve to native top-level windows owned by this shell.
            if (_selfTest || handoff.Id != sourceId || handoff.Handle != hwnd ||
                Stopwatch.GetElapsedTime(handoff.Started) >= WindowHandoffTimeout ||
                !_shown.TryGetValue(sourceId, out var source) || source.Window.Handle != hwnd ||
                !_shown.TryGetValue(id, out var target) || !IsVisible(target) ||
                (source.Kind == SurfaceKind.Review ? !IsSettingsWindow(target.Kind)
                                                   : !IsSettingsWindow(source.Kind) || target.Kind != SurfaceKind.Review) ||
                !IsForeground(source))
                return;

            var window = target.Window;
            if (window.WindowState == FormWindowState.Minimized)
                Native.ShowWindow(window.Handle, Native.SW_SHOWNOACTIVATE);
            if (_windowHandoff == handoff && source.Id == sourceId && target.Id == id && IsVisible(target) &&
                IsForeground(source) && Stopwatch.GetElapsedTime(handoff.Started) < WindowHandoffTimeout &&
                Native.SetForegroundWindow(window.Handle) && Native.GetForegroundWindow() == window.Handle &&
                !target.GuardedFocus)
                window.FocusPageWhenForeground();
        }
        finally
        {
            if (_windowHandoff == handoff) _windowHandoff = null;
        }
    }

    private static bool IsSettingsWindow(SurfaceKind kind) => kind is SurfaceKind.Settings or SurfaceKind.Memory;

    private static bool IsVisible(SurfaceEntry entry) =>
        entry.Visible && entry.Window.IsHandleCreated && Native.IsWindowVisible(entry.Window.Handle);

    private static bool IsForeground(SurfaceEntry entry) =>
        IsVisible(entry) && Native.GetForegroundWindow() == entry.Window.Handle;

    internal void Update(string id, string envelope, bool? appearancePage = null, bool? returnReview = null)
    {
        if (!_shown.TryGetValue(id, out SurfaceEntry? entry))
        {
            Console.Error.WriteLine("shell: surface.update for an id that is not shown: " + id);
            return;
        }
        if (appearancePage is { } value) entry.AppearancePage = value;
        if (returnReview is { } returns) entry.ReturnReview = returns;
        entry.Window.PostToPage(envelope);
    }

    /// <summary>Python-initiated hide: hide and pool the window; no <c>surface.closed</c> event.</summary>
    internal async Task<bool> HideAsync(string id, string? hideEnvelope)
    {
        if (!_shown.TryGetValue(id, out SurfaceEntry? entry)) return false;
        await DetachAsync(entry, hideEnvelope);
        return true;
    }

    internal void Broadcast(string envelope, bool theme)
    {
        if (theme)
        {
            _lastTheme = envelope;
            RefreshAppearance();
            return;
        }
        _lastLocale = envelope;
        foreach (SurfaceWindow window in _all)
        {
            if (window.IsInitialized) window.PostToPage(envelope);
        }
    }

    private GlassStatus EvaluateGlass(string theme) =>
        DesktopMaterial.Evaluate(theme, _selfTest, DesktopMaterial.ReadWindowsStatus, _glassProbeFallback);

    private void RefreshAppearance()
    {
        if (_disposed || _lastTheme is not { } theme) return;
        GlassStatus status = EvaluateGlass(theme);
        foreach (SurfaceWindow window in _all)
        {
            if (window.IsInitialized) window.ApplyTheme(_glass, theme, status);
        }
    }

    internal void SetGlassProbeFallback(GlassStatus? status)
    {
        _glassProbeFallback = status;
        RefreshAppearance();
    }

    private void OnDesktopAppearanceChanged(SurfaceWindow window)
    {
        if (_disposed || _lastTheme is null || _appearanceRefreshQueued || !window.IsHandleCreated) return;
        // The same system broadcast can reach every HWND. Recheck all windows once on the UI thread.
        _appearanceRefreshQueued = true;
        window.BeginInvoke(() =>
        {
            _appearanceRefreshQueued = false;
            RefreshAppearance();
        });
    }

    private void OnAppearanceAction(SurfaceWindow window, AppearanceAction action)
    {
        if (!_byWindow.TryGetValue(window, out var entry) || !entry.AppearancePage ||
            entry.Kind != SurfaceKind.Settings || !IsVisible(entry)) return;
        if (action == AppearanceAction.Refresh)
        {
            RefreshAppearance();
            return;
        }
        if (window.MaterialStatus != GlassStatus.WindowsDisabled || !IsForeground(entry)) return;
        string id = entry.Id;
        window.BeginInvoke(() =>
        {
            if (_disposed || entry.Id != id || _shown.GetValueOrDefault(id) != entry ||
                !entry.AppearancePage || !IsForeground(entry)) return;
            RefreshAppearance();
            if (window.MaterialStatus != GlassStatus.WindowsDisabled || _openWindowsColors()) return;
            window.PostToPage(JsonSerializer.Serialize(new { po_shell = "windows_colors_unavailable", id }));
        });
    }

    private static bool OpenWindowsColors()
    {
        try
        {
            using var started = Process.Start(new ProcessStartInfo("ms-settings:colors") { UseShellExecute = true });
            return true;
        }
        catch (Exception error) when (error is System.ComponentModel.Win32Exception or
                                      InvalidOperationException or System.Security.SecurityException)
        {
            return false;
        }
    }

    private async Task DetachAsync(SurfaceEntry entry, string? hideEnvelope)
    {
        if (_windowHandoff?.Id == entry.Id) _windowHandoff = null;
        _shown.Remove(entry.Id);
        _byWindow.Remove(entry.Window);
        if (hideEnvelope is not null) entry.Window.PostToPage(hideEnvelope);
        entry.Window.HideSurface();
        entry.Visible = false;
        entry.Window.SurfaceId = null;
        SurfaceHidden?.Invoke(Snapshot(entry));
        Release(entry.Window, entry.Kind);
        await Task.CompletedTask;
    }

    private void ApplyStoredAppearance(SurfaceWindow window)
    {
        if (_lastTheme is { } theme) window.ApplyTheme(_glass, theme, EvaluateGlass(theme), initial: true);
        if (_lastLocale is not null) window.PostToPage(_lastLocale);
    }

    private async Task<SurfaceWindow> AcquireAsync(SurfaceKind kind)
    {
        if (TryTake(kind, out SurfaceWindow? pooled) && pooled is not null)
        {
            pooled.Kind = kind;
            return pooled;
        }
        if (kind.IsFloating())
        {
            if (_warm is { } warm)
            {
                _warm = null;
                warm.Kind = kind;
                return warm;
            }
            foreach (SurfaceKind other in SurfaceKinds.FloatingKinds)
            {
                if (other == kind) continue;
                if (TryTake(other, out SurfaceWindow? reused) && reused is not null)
                {
                    reused.Kind = kind;
                    return reused;
                }
            }
        }
        if (_environment is null) throw new InvalidOperationException("the environment is not attached");
        return await CreateWindowAsync(kind);
    }

    private bool TryTake(SurfaceKind kind, out SurfaceWindow? window)
    {
        window = null;
        if (!_pools.TryGetValue(kind, out Stack<SurfaceWindow>? pool) || pool.Count == 0) return false;
        window = pool.Pop();
        return true;
    }

    private void Release(SurfaceWindow window, SurfaceKind kind)
    {
        if (!_pools.TryGetValue(kind, out Stack<SurfaceWindow>? pool))
        {
            pool = new Stack<SurfaceWindow>();
            _pools[kind] = pool;
        }
        pool.Push(window);
    }

    private async Task<SurfaceWindow> CreateWindowAsync(SurfaceKind kind)
    {
        if (_environment is null) throw new InvalidOperationException("the environment is not attached");
        SurfaceWindow window = kind.IsFloating()
            ? new FloatingSurfaceWindow(_webRoot, _selfTest)
            : new NormalSurfaceWindow(_webRoot, _selfTest);
        window.Kind = kind;
        window.LayoutChanged += OnLayoutChanged;
        window.FrameInput += OnFrameInput;
        if (window is FloatingSurfaceWindow passive)
        {
            passive.PointerMotion += OnPointerMotion;
            passive.DotGesture += OnDotGesture;
        }
        if (window is NormalSurfaceWindow normal)
        {
            normal.SizeMotion += OnPointerMotion;
            normal.SizeCancelled += w =>
            {
                if (_byWindow.TryGetValue(w, out var active)) active.Frame.Cancel();
            };
        }
        window.IntentReceived += (_, message) => PageIntent?.Invoke(message);
        window.AppearanceActionReceived += OnAppearanceAction;
        window.DesktopAppearanceChanged += OnDesktopAppearanceChanged;
        window.DisplayChanged += OnDisplayChanged;
        window.CloseRequested += OnCloseRequested;
        window.FocusChanged += OnFocusChanged;

        await window.InitializeAsync(_environment);
        if (_disposed)
        {
            // Shutdown raced the warm pool: never leak a controller or a browser process.
            window.ShutdownWebView();
            window.Dispose();
            throw new ObjectDisposedException(nameof(SurfaceManager));
        }
        _controllersCreated++;
        _all.Add(window);
        return window;
    }

    private void OnLayoutChanged(SurfaceWindow window, Plate plate)
    {
        if (!_byWindow.TryGetValue(window, out SurfaceEntry? entry)) return;
        entry.Plate = plate;
        if (!entry.Visible) return;
        ApplyGeometry(entry, plate, fromLayout: true);
    }

    private void OnFrameInput(SurfaceWindow window, JsonElement message)
    {
        if (!_byWindow.TryGetValue(window, out var entry) || !entry.Visible) return;
        var work = entry.Work;
        if (!entry.Frame.Input(window, message, ref work)) return;
        entry.Work = work;
        ApplyGeometry(entry, entry.Plate, fromLayout: false);
    }

    private void OnDotGesture(FloatingSurfaceWindow window, string action, Point origin)
    {
        if (!_byWindow.TryGetValue(window, out var entry) || !entry.Visible ||
            entry.Kind != SurfaceKind.Tab || entry.Anchor is not { } anchor) return;
        if (action == "motion")
        {
            // Anchor in physical pixels, clamped by the same work-area logic
            // used during expansion. The painted dot is smaller than its HWND.
            var rect = anchor.FieldRect with { X = origin.X, Y = origin.Y };
            entry.Anchor = anchor with { FieldRect = rect };
            if (!new Rectangle(entry.Work.Left, entry.Work.Top, entry.Work.Width, entry.Work.Height)
                    .Contains(rect.Center))
            {
                var next = Resolve(entry.Anchor);
                if (entry.Work != next.Work) (entry.Work, entry.Scale) = next;
            }
            ApplyGeometry(entry, entry.Plate, fromLayout: false);
            return;
        }
        // One bounded notification at release, never one round trip per pixel.
        object args = action == "move_dot" ? new { x = origin.X, y = origin.Y } : new { };
        PageIntent?.Invoke(JsonSerializer.SerializeToElement(new {
            jsonrpc = "2.0", contract_version = Contract.Version, method = "intent",
            @params = new { surface_id = entry.Id, name = action, args }
        }));
    }

    private void OnPointerMotion(SurfaceWindow window, Point point, bool end)
    {
        if (!_byWindow.TryGetValue(window, out var entry) || !entry.Visible) return;
        var work = entry.Work;
        if (!entry.Frame.Move(window, point.X, point.Y, end, ref work)) return;
        entry.Work = work;
        ApplyGeometry(entry, entry.Plate, fromLayout: false);
    }

    private void OnDisplayChanged(SurfaceWindow window)
    {
        if (!_byWindow.TryGetValue(window, out SurfaceEntry? entry) || !entry.Visible) return;
        (entry.Work, entry.Scale) = Resolve(entry.Anchor, window);
        ApplyGeometry(entry, entry.Plate, fromLayout: false);

        nint monitor = Native.MonitorForWindow(window.Handle);
        string device = Native.MonitorDeviceName(monitor);
        uint dpi = Native.DpiForMonitor(monitor);
        if (dpi == 0) dpi = Native.GetDpiForWindow(window.Handle);
        DisplayChanged?.Invoke(device, dpi);
    }

    private async void OnCloseRequested(SurfaceWindow window)
    {
        if (_disposed || !_byWindow.TryGetValue(window, out SurfaceEntry? entry) || entry.NativeClosePending) return;
        string id = entry.Id;
        (long sourceWindow, string? activation) = entry.ReturnReview ? CaptureWindowHandoff(id, returning: true) : default;
        if (activation is not null)
        {
            // Keep the source HWND available for the same guarded transfer as the page's return button.
            // The runtime still retires it with surface.hide; an unanswered close remains bounded.
            entry.NativeClosePending = true;
            SurfaceClosed?.Invoke(id, sourceWindow, activation);
            await Task.Delay(WindowHandoffTimeout);
            if (_shown.GetValueOrDefault(id) != entry) return;
        }
        await DetachAsync(entry, hideEnvelope: null);
        if (activation is null) SurfaceClosed?.Invoke(id, 0, null);
    }

    private void ReportGuardedPresentation(SurfaceEntry entry)
    {
        if (entry.GuardedFocus && entry.Visible && !_selfTest && _shown.GetValueOrDefault(entry.Id) == entry)
            FocusChanged?.Invoke(entry.Id, Native.GetForegroundWindow() == entry.Window.Handle,
                                 entry.Window.Handle.ToInt64(), 0, true);
    }

    private void OnFocusChanged(SurfaceWindow window, bool focused, nint other)
    {
        if (!_byWindow.TryGetValue(window, out SurfaceEntry? entry)) return;
        if (!focused && _windowHandoff?.Id == entry.Id) _windowHandoff = null;
        if ((entry.GuardedFocus || entry.FocusAfterHandoff) && focused && !_selfTest)
        {
            entry.FocusAfterHandoff = false;
            window.FocusPageWhenForeground();
        }
        long hwnd = entry.GuardedFocus ? window.Handle.ToInt64() : 0;
        FocusChanged?.Invoke(entry.Id, focused, hwnd, entry.GuardedFocus ? other.ToInt64() : 0, false);
    }

    private void ApplyGeometry(SurfaceEntry entry, Plate plate, bool fromLayout)
    {
        double scale = entry.Scale > 0 ? entry.Scale : 1;
        if (entry.Tutorial)
            plate = new Plate(0, 0, TutorialWidthDip, TutorialHeightDip, plate.Radius);
        Placement.Result placement = Placement.Compute(
            entry.Kind, entry.Anchor, plate.Width * scale, plate.Height * scale, entry.Work, scale);
        // The accepted design is authored at 1440x1000 CSS px. Pinning every page to that layout
        // viewport keeps viewport-sized surfaces identical to the reference and prevents a feedback
        // loop where a content plate that is a fraction wider than the viewport grows the viewport.
        var frame = entry.Kind == SurfaceKind.Notice && entry.Anchor is null
            ? Placement.NoticeFrame(placement.Rect, entry.Work, scale, entry.NoticeFallback)
            : placement.Rect;
        double viewportWidth = LayoutWidthDip, viewportHeight = LayoutHeightDip;
        if (entry.Tutorial)
        {
            // Scale the rendered CSS viewport to the physical work area without zooming the text down.
            // The lesson body scrolls inside this frame and leaves the footer reachable at high DPI.
            viewportWidth = Math.Floor(frame.Width / scale);
            viewportHeight = Math.Floor(frame.Height / scale);
            plate = new Plate(0, 0, viewportWidth, viewportHeight, plate.Radius);
        }
        else if (entry.Frame.For(entry.Kind) is { } choice)
        {
            frame = DesktopFrame.Fit(choice, frame, entry.Work);
            if (choice.Size is not null)
            {
                // Let this WebView lay out in its actual client area. The observer can report a
                // content change but cannot take a manually sized frame back from its owner.
                entry.Window.SetClientSizing(true);
                viewportWidth = Math.Ceiling(frame.Width / scale);
                viewportHeight = Math.Ceiling(frame.Height / scale);
                plate = new Plate(0, 0, viewportWidth, viewportHeight, plate.Radius);
            }
        }
        if (entry.Window is FloatingSurfaceWindow floating)
            floating.SetEntryRegion(entry.Kind is SurfaceKind.Tab or SurfaceKind.Capsule
                ? entry.Anchor?.EntrySide : null, frame, scale);
        entry.Window.ApplyFrame(frame, plate, scale, viewportWidth, viewportHeight);
        if (fromLayout) LayoutApplied?.Invoke(Snapshot(entry));
    }

    private (WorkArea Work, double Scale) Resolve(
        Anchor? anchor, SurfaceWindow? window = null)
    {
        nint monitor;
        if (window is not null && window.IsInitialized && Native.IsWindowVisible(window.Handle))
        {
            monitor = Native.MonitorForWindow(window.Handle);
        }
        else if (anchor is { } a)
        {
            Point probe = a.FieldRect.IsDegenerate
                ? new Point(a.FieldRect.X, a.FieldRect.Y)
                : a.FieldRect.Center;
            monitor = Native.MonitorForPoint(probe.X, probe.Y);
        }
        else
        {
            Point cursor = Native.CursorPosition();
            monitor = Native.MonitorForPoint(cursor.X, cursor.Y);
        }

        Rectangle work = Native.MonitorWorkArea(monitor);
        uint dpi = Native.DpiForMonitor(monitor);
        if (dpi == 0) dpi = 96;
        var area = new WorkArea(work.X, work.Y, work.Width, work.Height);
        return (area, dpi / 96.0);
    }

    private static Plate DefaultPlate(SurfaceKind kind) => SurfaceWindow.DefaultPlate(kind);

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        foreach (SurfaceWindow window in _all)
        {
            try
            {
                window.ShutdownWebView();
            }
            catch (Exception exception)
            {
                Console.Error.WriteLine("shell: controller close failed: " + exception.Message);
            }
            try
            {
                window.Dispose();
            }
            catch (Exception exception)
            {
                Console.Error.WriteLine("shell: window dispose failed: " + exception.Message);
            }
        }
        _all.Clear();
        _glass.Dispose();
        _shown.Clear();
        _byWindow.Clear();
        _pools.Clear();
        _warm = null;
        _environment = null;
    }

    private static SurfaceSnapshot Snapshot(SurfaceEntry entry) =>
        new(entry.Id, entry.Kind, entry.Window, entry.Visible, entry.Plate);

    private sealed class SurfaceEntry
    {
        internal SurfaceEntry(string id, SurfaceKind kind, SurfaceWindow window, Anchor? anchor)
        {
            Id = id;
            Kind = kind;
            Window = window;
            Anchor = anchor;
        }

        internal string Id { get; set; }

        internal SurfaceKind Kind { get; set; }
        internal bool AppearancePage { get; set; }
        internal bool ReturnReview { get; set; }
        internal bool Tutorial { get; set; }
        internal bool NativeClosePending { get; set; }

        internal SurfaceWindow Window { get; }

        internal Anchor? Anchor { get; set; }

        internal WorkArea Work { get; set; }

        internal double Scale { get; set; } = 1;

        internal Plate Plate { get; set; }

        internal Placement.NoticeFallback NoticeFallback { get; set; }

        internal DesktopFrame Frame { get; init; } = new();

        internal bool Visible { get; set; }

        internal bool GuardedFocus { get; set; }
        internal bool AwaitingReviewFocus { get; set; }
        internal bool FocusAfterHandoff { get; set; }
    }
}
