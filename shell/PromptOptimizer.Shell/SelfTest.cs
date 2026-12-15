using System.Diagnostics;
using System.Globalization;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace PromptOptimizer.Shell;

internal sealed record CheckResult(string name, bool pass, Dictionary<string, object?> measured);

/// <summary>
/// M4.2 self-test. One process, no OS input injection, no other applications. Every surface stays
/// off-screen at (-32000,-32000); window surfaces are shown with SW_SHOWNOACTIVATE and never get
/// SetForegroundWindow. It runs the real shell host over its own named pipe and records checks a-r.
/// </summary>
internal static class SelfTest
{
    private static readonly TimeSpan ReadyTimeout = TimeSpan.FromSeconds(15);
    private static readonly TimeSpan ReadTimeout = TimeSpan.FromSeconds(5);
    private static readonly TimeSpan RenderTimeout = TimeSpan.FromSeconds(10);

    private const string ToastScript =
        "(() => { const t = document.querySelector('#surface .toast'); return t ? t.textContent : ''; })()";
    private const string GateScript =
        "(() => { const g = document.querySelector('#surface .float.result'); return g ? g.textContent : ''; })()";
    private const string ResultScript =
        "(() => { const r = document.querySelector('#surface .float.result'); return r ? 'rendered' : ''; })()";
    private const string SettingsScript = """
        (() => {
          const win = document.querySelector('#surface .win');
          const bar = document.querySelector('#surface .titlebar');
          if (!win || !bar) return null;
          const cs = getComputedStyle(bar);
          return {
            win: true,
            titlebar_app_region: cs.getPropertyValue('app-region'),
            titlebar_webkit_app_region: cs.getPropertyValue('-webkit-app-region'),
            app_name: (document.querySelector('#surface .titlebar .app-name') || {}).textContent || ''
          };
        })()
        """;

    internal static async Task<int> RunAsync(AppOptions options)
    {
        var checks = new List<CheckResult>();
        string? shellVersion = null;
        string? webViewVersion = null;
        string? fatal = null;
        uint[] reportedPids = [];
        uint[] alivePids = [];
        int dpi = 96;
        int exitCode = -1;

        // M5-P probe files live under the self-test user-data folder. They are created here so the
        // shell never has to create its input file, and so each run starts with no stale ops.
        string probeFileIn = Path.Combine(options.UserData, "m5p-probe-in.jsonl");
        string probeFileOut = Path.Combine(options.UserData, "m5p-probe-out.jsonl");
        try
        {
            Directory.CreateDirectory(options.UserData);
            File.WriteAllText(probeFileIn, string.Empty);
            if (File.Exists(probeFileOut)) File.Delete(probeFileOut);
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            // The s.probe check below records any failure that follows.
        }

        string pipeName = "po-m42-selftest-" + Guid.NewGuid().ToString("N");
        var hostOptions = options with
        {
            PipeName = pipeName,
            SelfTestOut = null,
            ParentPid = null,
            ForceOffScreen = true,
            ProbeOut = probeFileOut,
            ProbeIn = probeFileIn,
        };
        var host = new ShellHost(hostOptions);

        NamedPipeClientStream? client = null;
        PipeConnection? connection = null;
        Task<int>? hostTask = null;
        nint foregroundBefore = 0;
        SurfaceWindow? warm = null;

        try
        {
            hostTask = host.RunAsync();
            await host.Listening.WaitAsync(TimeSpan.FromSeconds(10));
            client = new NamedPipeClientStream(".", pipeName, PipeDirection.InOut, PipeOptions.Asynchronous);
            await client.ConnectAsync(5000);
            connection = new PipeConnection(client, ownsStream: false);
            PipeConnection pipe = connection;
            foregroundBefore = Native.GetForegroundWindow();

            // e: shell.ready is the first line and carries both versions.
            (string? readyLine, bool readyTimedOut) = await ReadAsync(pipe, ReadyTimeout);
            if (readyTimedOut) Add(checks, "e.shell_ready", false, Reason("shell.ready timed out"));
            else if (readyLine is null) Add(checks, "e.shell_ready", false, Reason("the pipe closed before shell.ready"));
            else
            {
                try
                {
                    using JsonDocument ready = JsonDocument.Parse(readyLine);
                    JsonElement root = ready.RootElement;
                    string? method = GetString(root, "method");
                    string? version = GetString(root, "contract_version");
                    string shell = "";
                    string webview = "";
                    if (root.TryGetProperty("params", out JsonElement parameters) &&
                        parameters.TryGetProperty("versions", out JsonElement versions))
                    {
                        shell = GetString(versions, "shell") ?? "";
                        webview = GetString(versions, "webview") ?? "";
                    }
                    bool pass = method == "shell.ready" && version == Contract.Version &&
                                shell.Length > 0 && webview.Length > 0;
                    Add(checks, "e.shell_ready", pass, new Dictionary<string, object?>
                    {
                        ["method"] = method,
                        ["contract_version"] = version,
                        ["shell"] = shell,
                        ["webview"] = webview,
                    });
                    shellVersion = shell;
                    webViewVersion = webview;
                }
                catch (JsonException exception)
                {
                    Add(checks, "e.shell_ready", false, Reason("invalid shell.ready JSON: " + exception.Message));
                }
            }

            // k: pure placement unit cases (no Win32 involved).
            checks.Add(CheckPlacement());
            checks.Add(CheckAnchorRects());

            SurfaceManager manager = host.Manager;
            await manager.WarmPoolReady.WaitAsync(TimeSpan.FromSeconds(20));
            warm = manager.WarmWindow;
            if (warm is null)
            {
                Add(checks, "p.warm_pool", false, Reason("the warm floating window was not created"));
            }
            else
            {
                dpi = (int)Native.GetDpiForWindow(warm.Handle);
                if (dpi <= 0) dpi = 96;
            }
            nint warmHandle = warm?.Handle ?? 0;
            int controllersAfterWarm = manager.ControllersCreated;

            // a: process DPI awareness is Per-Monitor-v2.
            int awarenessResult = Native.GetProcessDpiAwareness(0, out int awareness);
            Add(checks, "a.process_dpi_awareness", awarenessResult == 0 && awareness == 2,
                new Dictionary<string, object?>
                {
                    ["hresult"] = awarenessResult,
                    ["awareness"] = awareness,
                    ["expected"] = 2,
                    ["note"] = "2 = PROCESS_PER_MONITOR_DPI_AWARE",
                });

            // b: FLOATING extended styles (M4.0 guarantees).
            Dictionary<string, object?> floatingStyles = ReadExtendedStyle(warmHandle);
            uint floatingEx = (uint)(long)(floatingStyles["ex_style_value"] ?? 0L);
            bool noActivate = (floatingEx & Native.WS_EX_NOACTIVATE) != 0;
            bool toolWindow = (floatingEx & Native.WS_EX_TOOLWINDOW) != 0;
            bool topMost = (floatingEx & Native.WS_EX_TOPMOST) != 0;
            bool noRedirection = (floatingEx & Native.WS_EX_NOREDIRECTIONBITMAP) != 0;
            Add(checks, "b.window_extended_styles",
                warm is not null && noActivate && toolWindow && topMost,
                new Dictionary<string, object?>
                {
                    ["ex_style"] = floatingStyles["ex_style"],
                    ["noactivate"] = noActivate,
                    ["toolwindow"] = toolWindow,
                    ["topmost"] = topMost,
                    ["noredirectionbitmap"] = noRedirection,
                });

            // c: own WM_MOUSEACTIVATE gets MA_NOACTIVATE.
            nint mouseActivate = Native.SendMessage(warmHandle, Native.WM_MOUSEACTIVATE, 0, 0);
            Add(checks, "c.wm_mouseactivate", mouseActivate == Native.MA_NOACTIVATE,
                new Dictionary<string, object?>
                {
                    ["result"] = mouseActivate.ToInt64(),
                    ["expected"] = Native.MA_NOACTIVATE,
                });

            // f + p(first): toast rendered through the pre-created warm window.
            (string? toastType, JsonElement? toastView) =
                await ReadFixtureAsync(options.WebRoot, "toast-verified.json");
            bool toastRendered = false;
            double firstShowMs = -1;
            string toastText = "";
            string renderError = "";
            SurfaceWindow? toastWindow = null;
            if (toastType is null || toastView is null)
            {
                Add(checks, "f.toast_render", false, Reason("toast-verified.json was not found"));
            }
            else
            {
                await SendShowAsync(pipe, "selftest-toast", toastType, toastView.Value, null);
                var clock = Stopwatch.StartNew();
                while (clock.Elapsed < RenderTimeout)
                {
                    toastWindow = manager.Find("selftest-toast");
                    if (toastWindow is not null)
                    {
                        try
                        {
                            string result = await toastWindow.ExecuteScriptAsync(ToastScript);
                            toastText = JsonSerializer.Deserialize<string>(result) ?? "";
                            if (toastText.Length > 0)
                            {
                                toastRendered = true;
                                break;
                            }
                        }
                        catch (Exception exception)
                        {
                            renderError = exception.GetType().Name + ": " + exception.Message;
                        }
                    }
                    await Task.Delay(50);
                }
                firstShowMs = Math.Round(clock.Elapsed.TotalMilliseconds);
                await WaitShownAsync(toastWindow, TimeSpan.FromSeconds(5));
                Add(checks, "f.toast_render", toastRendered, new Dictionary<string, object?>
                {
                    ["type"] = toastType,
                    ["selector"] = "#surface .toast",
                    ["elapsed_ms"] = firstShowMs,
                    ["text"] = toastText,
                    ["last_error"] = renderError,
                    ["window_bounds"] = BoundsText(toastWindow?.LastFrame),
                    ["offscreen"] = IsOffScreen(toastWindow),
                });
            }

            // d: showing floating surfaces leaves the foreground window untouched.
            nint foregroundAfter = Native.GetForegroundWindow();
            bool foregroundSame = foregroundBefore == foregroundAfter;
            bool foregroundNotSurface = toastWindow is null || foregroundAfter != toastWindow.Handle;
            bool shown = toastWindow?.ShownAtLeastOnce == true;
            Add(checks, "d.foreground_unchanged", foregroundSame && foregroundNotSurface && shown,
                new Dictionary<string, object?>
                {
                    ["before"] = "0x" + foregroundBefore.ToString("X", CultureInfo.InvariantCulture),
                    ["after"] = "0x" + foregroundAfter.ToString("X", CultureInfo.InvariantCulture),
                    ["same"] = foregroundSame,
                    ["never_surface"] = foregroundNotSurface,
                    ["surface_shown"] = shown,
                });

            // g: a page intent reaches the pipe client (from the visible toast window).
            bool intentPass = false;
            string? intentName = null;
            string? intentSurface = null;
            bool intentTimedOut = false;
            if (toastWindow is not null)
            {
                var intentEnvelope = new Dictionary<string, object?>
                {
                    ["jsonrpc"] = "2.0",
                    ["contract_version"] = Contract.Version,
                    ["method"] = "intent",
                    ["params"] = new Dictionary<string, object?>
                    {
                        ["surface_id"] = "selftest-toast",
                        ["name"] = "dismiss",
                        ["args"] = new Dictionary<string, object?>(),
                    },
                };
                string intentJson = JsonSerializer.Serialize(intentEnvelope);
                await toastWindow.ExecuteScriptAsync(
                    "window.chrome.webview.postMessage(" + intentJson + ");");
                (string? intentLine, intentTimedOut) = await ReadAsync(pipe, ReadTimeout);
                if (intentLine is not null)
                {
                    try
                    {
                        using JsonDocument intent = JsonDocument.Parse(intentLine);
                        JsonElement root = intent.RootElement;
                        string? method = GetString(root, "method");
                        if (root.TryGetProperty("params", out JsonElement parameters))
                        {
                            intentName = GetString(parameters, "name");
                            intentSurface = GetString(parameters, "surface_id");
                        }
                        intentPass = method == "intent" && intentName == "dismiss" &&
                                     intentSurface == "selftest-toast";
                    }
                    catch (JsonException)
                    {
                        intentPass = false;
                    }
                }
            }
            Add(checks, "g.intent_to_pipe", intentPass, new Dictionary<string, object?>
            {
                ["name"] = intentName,
                ["surface_id"] = intentSurface,
                ["timed_out"] = intentTimedOut,
            });

            // h: external navigation and requests are blocked; the page stays on the virtual host.
            bool navigationBlocked = false;
            bool requestBlocked = false;
            bool sourceOnHost = false;
            int navigationsAt = 0;
            int requestsAt = 0;
            int allowedAt = 0;
            string pageSource = "";
            if (toastWindow is not null)
            {
                navigationsAt = toastWindow.BlockedNavigations;
                requestsAt = toastWindow.BlockedExternalRequests;
                toastWindow.NavigateForTest("https://example.com/");
                navigationBlocked = await PollAsync(
                    () => toastWindow.BlockedNavigations > navigationsAt, TimeSpan.FromSeconds(5));
                await toastWindow.ExecuteScriptAsync(
                    "fetch('https://example.com/m42-selftest',{mode:'no-cors'}).catch(()=>{}); 'ok'");
                requestBlocked = await PollAsync(
                    () => toastWindow.BlockedExternalRequests > requestsAt, TimeSpan.FromSeconds(5));
                await Task.Delay(150);
                pageSource = toastWindow.Source;
                sourceOnHost = pageSource.StartsWith(
                    "https://" + SurfaceWindow.VirtualHost + "/", StringComparison.OrdinalIgnoreCase);
                allowedAt = toastWindow.AllowedRequests;
                navigationsAt = toastWindow.BlockedNavigations;
                requestsAt = toastWindow.BlockedExternalRequests;
            }
            Add(checks, "h.network_blocked", navigationBlocked && requestBlocked && sourceOnHost,
                new Dictionary<string, object?>
                {
                    ["external_navigations"] = navigationsAt,
                    ["external_requests"] = requestsAt,
                    ["allowed_requests"] = allowedAt,
                    ["source"] = pageSource,
                    ["navigation_blocked"] = navigationBlocked,
                    ["request_blocked"] = requestBlocked,
                    ["source_on_host"] = sourceOnHost,
                });

            // l: two surfaces at once (toast + gate), two windows, both rendered, both FLOATING.
            (string? gateType, JsonElement? gateView) = await ReadFixtureAsync(options.WebRoot, "gate.json");
            bool gateRendered = false;
            string gateText = "";
            double secondShowMs = -1;
            SurfaceWindow? gateWindow = null;
            if (gateType is null || gateView is null)
            {
                Add(checks, "l.two_surfaces", false, Reason("gate.json was not found"));
            }
            else
            {
                await SendShowAsync(pipe, "selftest-gate", gateType, gateView.Value, null);
                var clock = Stopwatch.StartNew();
                while (clock.Elapsed < RenderTimeout)
                {
                    gateWindow = manager.Find("selftest-gate");
                    if (gateWindow is not null)
                    {
                        try
                        {
                            string result = await gateWindow.ExecuteScriptAsync(GateScript);
                            gateText = JsonSerializer.Deserialize<string>(result) ?? "";
                            if (gateText.Length > 0) { gateRendered = true; break; }
                        }
                        catch (Exception)
                        {
                            // Polled again below.
                        }
                    }
                    await Task.Delay(50);
                }
                secondShowMs = Math.Round(clock.Elapsed.TotalMilliseconds);
                await WaitShownAsync(gateWindow, TimeSpan.FromSeconds(5));
                Dictionary<string, object?> gateStyles = ReadExtendedStyle(gateWindow?.Handle ?? 0);
                uint gateEx = (uint)(long)(gateStyles["ex_style_value"] ?? 0L);
                bool gateFloating = (gateEx & Native.WS_EX_NOACTIVATE) != 0 &&
                                    (gateEx & Native.WS_EX_TOOLWINDOW) != 0 &&
                                    (gateEx & Native.WS_EX_TOPMOST) != 0;
                bool toastStillRendered = toastWindow is not null && toastText.Length > 0;
                bool distinct = toastWindow is not null && gateWindow is not null &&
                                toastWindow.Handle != gateWindow.Handle;
                Add(checks, "l.two_surfaces", gateRendered && toastStillRendered && distinct && gateFloating,
                    new Dictionary<string, object?>
                    {
                        ["toast_rendered"] = toastStillRendered,
                        ["gate_rendered"] = gateRendered,
                        ["toast_window"] = HandleText(toastWindow?.Handle ?? 0),
                        ["gate_window"] = HandleText(gateWindow?.Handle ?? 0),
                        ["distinct_windows"] = distinct,
                        ["both_visible"] = toastWindow?.ShownAtLeastOnce == true &&
                                           gateWindow?.ShownAtLeastOnce == true,
                        ["gate_ex_style"] = gateStyles["ex_style"],
                        ["gate_floating_styles"] = gateFloating,
                        ["gate_text"] = gateText[..Math.Min(gateText.Length, 80)],
                    });
            }

            // p: warm pool, first/second show latency, reuse after hide.
            bool firstUsedWarm = false;
            bool noControllerForFirstShow = false;
            nint reusedHandle = 0;
            nint hiddenToastHandle = toastWindow?.Handle ?? 0;
            bool reuseSameWindow = false;
            int controllersAfterSecond = manager.ControllersCreated;
            if (toastWindow is not null)
            {
                firstUsedWarm = toastWindow.Handle == warmHandle;
                noControllerForFirstShow = controllersAfterWarm == 1;
            }
            if (toastWindow is not null)
            {
                await HideAsync(pipe, "selftest-toast", "dismissed");
                await WaitHiddenAsync(toastWindow);
                controllersAfterSecond = manager.ControllersCreated;

                (string? resultType, JsonElement? resultView) =
                    await ReadFixtureAsync(options.WebRoot, "result-single.json");
                if (resultType is not null && resultView is not null)
                {
                    // The result reuses the hidden toast window, whose ShownAtLeastOnce and LastFrame are
                    // already set, so WaitShownAsync alone can return before ShowAsync applied the new
                    // layout. Measure only after the manager reports this surface shown (RC2 2026-12-12).
                    var resultShown = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                    void OnResultShown(SurfaceSnapshot snapshot)
                    {
                        if (snapshot.Id == "selftest-result") resultShown.TrySetResult();
                    }
                    manager.SurfaceShown += OnResultShown;
                    await SendShowAsync(pipe, "selftest-result", resultType, resultView.Value, null);
                    SurfaceWindow? resultWindow = null;
                    var clock = Stopwatch.StartNew();
                    while (clock.Elapsed < RenderTimeout)
                    {
                        resultWindow = manager.Find("selftest-result");
                        if (resultWindow is not null)
                        {
                            string result = await resultWindow.ExecuteScriptAsync(ResultScript);
                            string text = JsonSerializer.Deserialize<string>(result) ?? "";
                            if (text == "rendered") break;
                        }
                        await Task.Delay(50);
                    }
                    await WaitShownAsync(resultWindow, TimeSpan.FromSeconds(5));
                    try
                    {
                        await resultShown.Task.WaitAsync(TimeSpan.FromSeconds(5));
                    }
                    catch (TimeoutException)
                    {
                        // Measured anyway; a surface that never reports shown fails the size check.
                    }
                    manager.SurfaceShown -= OnResultShown;
                    reusedHandle = resultWindow?.Handle ?? 0;
                    reuseSameWindow = resultWindow is not null && resultWindow.Handle == hiddenToastHandle;
                    AddLayoutSizingCheck(resultWindow, checks);
                }
                else
                {
                    Add(checks, "n.layout_sizing", false, Reason("result-single.json was not found"));
                }
            }
            if (!checks.Any(check => check.name == "n.layout_sizing"))
            {
                Add(checks, "n.layout_sizing", false, Reason("the result window could not be measured"));
            }

            Add(checks, "p.warm_pool",
                firstUsedWarm && noControllerForFirstShow && reuseSameWindow &&
                firstShowMs >= 0 && secondShowMs >= 0,
                new Dictionary<string, object?>
                {
                    ["warm_window"] = HandleText(warmHandle),
                    ["warm_kind"] = warm?.Kind.ToString() ?? "",
                    ["controllers_after_warm"] = controllersAfterWarm,
                    ["controllers_after_first_show"] = controllersAfterWarm,
                    ["first_show_used_warm"] = firstUsedWarm,
                    ["no_new_controller_for_first_show"] = noControllerForFirstShow,
                    ["controllers_after_second_show"] = controllersAfterSecond,
                    ["first_show_to_render_ms"] = firstShowMs,
                    ["second_show_to_render_ms"] = secondShowMs,
                    ["hidden_window"] = HandleText(hiddenToastHandle),
                    ["reused_window"] = HandleText(reusedHandle),
                    ["same_window_reused"] = reuseSameWindow,
                });

            // q (part 1): surface.hide hides the window and sends no surface.closed.
            nint gateHandle = gateWindow?.Handle ?? 0;
            bool gateHidden = false;
            bool noClosedAfterHide = false;
            string afterHideLine = "";
            if (gateWindow is not null)
            {
                await HideAsync(pipe, "selftest-gate", "dismissed");
                gateHidden = await PollAsync(() => !Native.IsWindowVisible(gateHandle), TimeSpan.FromSeconds(3));
                (string? strayLine, bool timedOut) = await ReadAsync(pipe, TimeSpan.FromMilliseconds(800));
                noClosedAfterHide = timedOut || strayLine is null;
                if (strayLine is not null) afterHideLine = strayLine[..Math.Min(strayLine.Length, 160)];
            }

            // m: a WINDOW surface renders as a normal activatable window with an HWND-hosted controller.
            (string? settingsType, JsonElement? settingsView) =
                await ReadFixtureAsync(options.WebRoot, "settings-general.json");
            bool settingsRendered = false;
            bool titlebarDrag = false;
            bool noNoActivate = false;
            bool hasAppWindow = false;
            bool usesHwnd = false;
            bool nonClientSupport = false;
            bool dwmCorners = false;
            Dictionary<string, object?> windowStyles = new();
            string settingsTitlebar = "";
            SurfaceWindow? settingsWindow = null;
            if (settingsType is null || settingsView is null)
            {
                Add(checks, "m.window_surface", false, Reason("settings-general.json was not found"));
            }
            else
            {
                nint foregroundBeforeWindow = Native.GetForegroundWindow();
                await SendShowAsync(pipe, "selftest-settings", settingsType, settingsView.Value, null);
                var clock = Stopwatch.StartNew();
                while (clock.Elapsed < RenderTimeout)
                {
                    settingsWindow = manager.Find("selftest-settings");
                    if (settingsWindow is not null)
                    {
                        try
                        {
                            string raw = await settingsWindow.ExecuteScriptAsync(SettingsScript);
                            using JsonDocument parsed = JsonDocument.Parse(raw);
                            JsonElement root = parsed.RootElement;
                            if (root.ValueKind == JsonValueKind.Object &&
                                root.TryGetProperty("win", out JsonElement winFlag) &&
                                winFlag.ValueKind == JsonValueKind.True)
                            {
                                string app = GetString(root, "titlebar_app_region") ?? "";
                                string webkit = GetString(root, "titlebar_webkit_app_region") ?? "";
                                settingsTitlebar = app.Length > 0 ? app : webkit;
                                titlebarDrag = app == "drag" || webkit == "drag";
                                settingsRendered = true;
                                break;
                            }
                        }
                        catch (Exception)
                        {
                            // Polled again below.
                        }
                    }
                    await Task.Delay(50);
                }

                await WaitShownAsync(settingsWindow, TimeSpan.FromSeconds(5));
                nint foregroundAfterWindow = Native.GetForegroundWindow();
                bool windowForegroundSame = foregroundBeforeWindow == foregroundAfterWindow;
                if (settingsWindow is not null)
                {
                    windowStyles = ReadExtendedStyle(settingsWindow.Handle);
                    uint windowEx = (uint)(long)(windowStyles["ex_style_value"] ?? 0L);
                    noNoActivate = (windowEx & Native.WS_EX_NOACTIVATE) == 0;
                    hasAppWindow = (windowEx & Native.WS_EX_APPWINDOW) != 0;
                    usesHwnd = settingsWindow is NormalSurfaceWindow { UsesHwndController: true };
                    nonClientSupport = settingsWindow is NormalSurfaceWindow { NonClientRegionSupport: true };
                    dwmCorners = settingsWindow is NormalSurfaceWindow { DwmCornersApplied: true };
                }
                Add(checks, "m.window_surface",
                    settingsRendered && titlebarDrag && noNoActivate && hasAppWindow && usesHwnd &&
                    nonClientSupport && windowForegroundSame,
                    new Dictionary<string, object?>
                    {
                        ["rendered"] = settingsRendered,
                        ["ex_style"] = windowStyles["ex_style"],
                        ["no_noactivate"] = noNoActivate,
                        ["has_appwindow"] = hasAppWindow,
                        ["hwnd_hosted_controller"] = usesHwnd,
                        ["non_client_region_support"] = nonClientSupport,
                        ["dwm_round_corners"] = dwmCorners,
                        ["foreground_unchanged_after_show"] = windowForegroundSame,
                        ["titlebar_app_region"] = settingsTitlebar,
                        ["window_bounds"] = BoundsText(settingsWindow?.LastFrame),
                        ["offscreen"] = IsOffScreen(settingsWindow),
                    });
            }

            // o: glass fails closed; every live page reports data-transparency = off.
            var glassParams = new Dictionary<string, object?>
            {
                ["theme"] = "glass",
                ["glass_preset"] = "frosted",
                ["transparency"] = true,
                ["high_contrast"] = false,
            };
            await SendAsync(pipe, "theme.set", glassParams);
            var glassClock = Stopwatch.StartNew();
            await PollAsync(() => host.GlassForcedCount > 0, TimeSpan.FromSeconds(5));
            var glassPolicy = CheckGlassPolicy();
            var pageReports = new List<object>();
            bool everyPageOff = false;
            while (glassClock.Elapsed < TimeSpan.FromSeconds(6))
            {
                pageReports.Clear();
                everyPageOff = true;
                foreach (SurfaceWindow page in manager.Pages)
                {
                    string pageReport = "";
                    try
                    {
                        string raw = await page.ExecuteScriptAsync("""
                            (() => {
                              const d = document.documentElement.dataset;
                              return [d.transparency, d.transparencyReason, d.transparencyRequested].join(':');
                            })()
                            """);
                        pageReport = JsonSerializer.Deserialize<string>(raw) ?? "";
                    }
                    catch (Exception exception)
                    {
                        pageReport = "error: " + exception.GetType().Name;
                    }
                    bool off = pageReport == "off:offscreen:on";
                    if (!off) everyPageOff = false;
                    pageReports.Add(new Dictionary<string, object?>
                    {
                        ["surface_id"] = page.SurfaceId ?? "(pooled)",
                        ["kind"] = page.Kind.ToString(),
                        ["transparency"] = pageReport.Split(':')[0],
                        ["status"] = pageReport,
                    });
                }
                if (everyPageOff && pageReports.Count > 0) break;
                await Task.Delay(100);
            }
            Add(checks, "o.glass_fail_closed", everyPageOff && pageReports.Count > 0 && glassPolicy.Values.All(ok => ok),
                new Dictionary<string, object?>
                {
                    ["pages"] = pageReports,
                    ["pages_checked"] = pageReports.Count,
                    ["transparency_forced_count"] = host.GlassForcedCount,
                    ["theme"] = "glass",
                    ["expected"] = "off",
                    ["reason_and_actions"] = glassPolicy,
                });

            // n: layout sizing is reported above through N2; make its presence explicit.
            // (N2 adds the check; this keeps the identifier stable if the result fixture is missing.)

            // q (part 2): WM_CLOSE on the window surface sends surface.closed {id}.
            bool closeEventFound = false;
            string closeEventId = "";
            string closeRaw = "";
            if (settingsWindow is not null)
            {
                Native.PostMessage(settingsWindow.Handle, Native.WM_CLOSE, 0, 0);
                (string? line, _) = await ReadUntilAsync(
                    pipe, envelope => MethodIs(envelope, "surface.closed"), ReadTimeout);
                if (line is not null)
                {
                    closeRaw = line[..Math.Min(line.Length, 200)];
                    using JsonDocument parsed = JsonDocument.Parse(line);
                    JsonElement root = parsed.RootElement;
                    if (root.TryGetProperty("params", out JsonElement parameters))
                    {
                        closeEventId = GetString(parameters, "id") ?? "";
                    }
                    closeEventFound = closeEventId == "selftest-settings";
                }
            }
            Add(checks, "q.hide_and_close_events",
                gateHidden && noClosedAfterHide && closeEventFound,
                new Dictionary<string, object?>
                {
                    ["hidden_after_hide"] = gateHidden,
                    ["surface_closed_after_hide"] = !noClosedAfterHide,
                    ["stray_line_after_hide"] = afterHideLine,
                    ["wm_close_event"] = closeEventFound,
                    ["wm_close_id"] = closeEventId,
                    ["wm_close_raw"] = closeRaw,
                });

            // r: memory snapshot (read-only): shell and its WebView2 browser tree.
            int shellPid = Environment.ProcessId;
            double shellMb = Math.Round(Process.GetCurrentProcess().PrivateMemorySize64 / 1048576.0, 1);
            uint browserPid = manager.BrowserProcessIds.FirstOrDefault();
            (double treeMb, List<int> treePids) = ProcessTreePrivateMb((int)browserPid);
            Add(checks, "r.memory", shellMb > 0 && browserPid != 0 && treeMb > 0 && treePids.Count > 0,
                new Dictionary<string, object?>
                {
                    ["shell_pid"] = shellPid,
                    ["shell_private_mb"] = shellMb,
                    ["browser_pid"] = browserPid,
                    ["browser_tree_pids"] = treePids,
                    ["browser_tree_private_mb"] = treeMb,
                    ["note"] = "Process.PrivateMemorySize64 (private committed bytes) in MB",
                });

            // s: test-only probe (M5-P). A second ShellHost started in-process WITHOUT probe flags
            // must have no probe timer; the primary self-test host then exercises eval, click and
            // geometry against a toast surface through files only (no OS input).
            var probeMeasured = new Dictionary<string, object?>();
            bool probePass = false;
            string probeFatal = "";
            bool secondHostNoProbe = false;
            int secondHostPolls = -1;
            string probeEvalText = "";
            string probeClickIntent = "";
            bool probeEvalOk = false;
            bool probeClickOk = false;
            bool probeGeometryOk = false;
            bool probeListOk = false;
            try
            {
                // Negative control: same host, no probe flags.
                string secondPipe = "po-m5p-noprobe-" + Guid.NewGuid().ToString("N");
                string secondUserData = options.UserData + "-noprobe";
                Directory.CreateDirectory(secondUserData);
                var secondOptions = options with
                {
                    PipeName = secondPipe,
                    SelfTestOut = null,
                    ParentPid = null,
                    ForceOffScreen = true,
                    ProbeOut = null,
                    ProbeIn = null,
                    UserData = secondUserData,
                };
                var secondHost = new ShellHost(secondOptions);
                Task<int>? secondTask = null;
                NamedPipeClientStream? secondClient = null;
                PipeConnection? secondConnection = null;
                try
                {
                    secondTask = secondHost.RunAsync();
                    await secondHost.Listening.WaitAsync(TimeSpan.FromSeconds(10));
                    secondClient = new NamedPipeClientStream(
                        ".", secondPipe, PipeDirection.InOut, PipeOptions.Asynchronous);
                    await secondClient.ConnectAsync(5000);
                    secondConnection = new PipeConnection(secondClient, ownsStream: false);
                    (string? secondReady, bool secondTimedOut) =
                        await ReadAsync(secondConnection, ReadyTimeout);
                    await Task.Delay(300);
                    secondHostPolls = secondHost.ProbePolls;
                    secondHostNoProbe = !secondTimedOut && secondReady is not null &&
                                        !secondHost.ProbeActive && secondHost.ProbePolls == 0 &&
                                        secondHost.ProbeOutPath is null && secondHost.ProbeInPath is null;
                }
                finally
                {
                    secondConnection?.Dispose();
                    secondClient?.Dispose();
                    if (secondTask is not null)
                    {
                        try
                        {
                            if (!secondTask.IsCompleted)
                                await secondTask.WaitAsync(TimeSpan.FromSeconds(30));
                        }
                        catch (Exception)
                        {
                            // The check below records the failure.
                        }
                    }
                }

                // Primary host: show a fresh toast and drive it through the probe files only.
                (string? probeToastType, JsonElement? probeToastView) =
                    await ReadFixtureAsync(options.WebRoot, "toast-verified.json");
                if (probeToastType is null || probeToastView is null)
                {
                    throw new InvalidOperationException("toast-verified.json was not found");
                }
                await SendShowAsync(
                    pipe, "selftest-probe-toast", probeToastType, probeToastView.Value, null);
                SurfaceWindow? probeToast = null;
                var probeClock = Stopwatch.StartNew();
                while (probeClock.Elapsed < RenderTimeout)
                {
                    probeToast = manager.Find("selftest-probe-toast");
                    if (probeToast is not null)
                    {
                        string text = JsonSerializer.Deserialize<string>(
                            await probeToast.ExecuteScriptAsync(ToastScript)) ?? "";
                        if (text.Length > 0) break;
                    }
                    await Task.Delay(50);
                }
                await WaitShownAsync(probeToast, TimeSpan.FromSeconds(5));
                // The reused window is already "shown at least once", so wait for the probe's own
                // shown event to prove this specific show finished before driving the page.
                var shownClock = Stopwatch.StartNew();
                while (shownClock.Elapsed < TimeSpan.FromSeconds(5) &&
                       CountProbeEvents(
                           ReadAllTextShared(probeFileOut), "shown", "selftest-probe-toast") == 0)
                {
                    await Task.Delay(50);
                }

                await AppendProbeOpAsync(probeFileIn, new
                {
                    seq = 1,
                    op = "eval",
                    id = "selftest-probe-toast",
                    expr = "document.querySelector('#surface').innerText",
                });
                (bool evalFound, JsonElement evalLine) =
                    await WaitProbeResultAsync(probeFileOut, 1, TimeSpan.FromSeconds(10));
                if (evalFound && IsProbeOk(evalLine) && evalLine.TryGetProperty("value", out JsonElement evalValue) &&
                    evalValue.ValueKind == JsonValueKind.String)
                {
                    probeEvalText = evalValue.GetString() ?? "";
                    probeEvalOk = probeEvalText.Length > 0;
                }

                await AppendProbeOpAsync(probeFileIn, new
                {
                    seq = 2,
                    op = "click",
                    id = "selftest-probe-toast",
                    selector = "[data-act=\"undo\"]",
                });
                (bool clickFound, JsonElement clickLine) =
                    await WaitProbeResultAsync(probeFileOut, 2, TimeSpan.FromSeconds(10));
                probeClickOk = clickFound && IsProbeOk(clickLine);
                if (probeClickOk)
                {
                    (string? intentLine, _) = await ReadUntilAsync(
                        pipe,
                        envelope => MethodIs(envelope, "intent") &&
                                    envelope.TryGetProperty("params", out JsonElement intentParams) &&
                                    GetString(intentParams, "surface_id") == "selftest-probe-toast",
                        ReadTimeout);
                    if (intentLine is not null)
                    {
                        using JsonDocument intent = JsonDocument.Parse(intentLine);
                        if (intent.RootElement.TryGetProperty("params", out JsonElement intentParams))
                        {
                            probeClickIntent = GetString(intentParams, "name") ?? "";
                        }
                    }
                    probeClickOk = probeClickIntent.Length > 0;
                }

                await AppendProbeOpAsync(probeFileIn, new
                {
                    seq = 3,
                    op = "geometry",
                    id = "selftest-probe-toast",
                });
                (bool geometryFound, JsonElement geometryLine) =
                    await WaitProbeResultAsync(probeFileOut, 3, TimeSpan.FromSeconds(10));
                if (geometryFound && IsProbeOk(geometryLine) &&
                    geometryLine.TryGetProperty("value", out JsonElement geometry) &&
                    geometry.ValueKind == JsonValueKind.Object &&
                    geometry.TryGetProperty("window", out JsonElement windowRect) &&
                    windowRect.ValueKind == JsonValueKind.Array && windowRect.GetArrayLength() == 4)
                {
                    int x = windowRect[0].GetInt32();
                    int y = windowRect[1].GetInt32();
                    probeGeometryOk = x <= -32000 && y <= -32000 &&
                                      geometry.TryGetProperty("dpi", out _) &&
                                      geometry.TryGetProperty("work_area", out _);
                }

                await AppendProbeOpAsync(probeFileIn, new { seq = 4, op = "list" });
                (bool listFound, JsonElement listLine) =
                    await WaitProbeResultAsync(probeFileOut, 4, TimeSpan.FromSeconds(10));
                probeListOk = listFound && IsProbeOk(listLine) &&
                              listLine.TryGetProperty("value", out JsonElement listValue) &&
                              listValue.ValueKind == JsonValueKind.Array &&
                              listValue.EnumerateArray().Any(item =>
                                  GetString(item, "id") == "selftest-probe-toast");

                string probeEvents = ReadAllTextShared(probeFileOut);
                int shownEvents = CountProbeEvents(probeEvents, "shown", "selftest-probe-toast");
                int layoutEvents = CountProbeEvents(probeEvents, "layout", "selftest-probe-toast");
                probeMeasured["probe_out"] = probeFileOut;
                probeMeasured["probe_in"] = probeFileIn;
                probeMeasured["probe_out_bytes"] = probeEvents.Length;
                probeMeasured["shown_events"] = shownEvents;
                probeMeasured["layout_events"] = layoutEvents;
                probeMeasured["eval_ok"] = probeEvalOk;
                probeMeasured["eval_text"] = probeEvalText[..Math.Min(probeEvalText.Length, 120)];
                probeMeasured["click_ok"] = probeClickOk;
                probeMeasured["click_intent"] = probeClickIntent;
                probeMeasured["geometry_ok"] = probeGeometryOk;
                probeMeasured["list_ok"] = probeListOk;
                probeMeasured["second_host_no_probe"] = secondHostNoProbe;
                probeMeasured["second_host_polls"] = secondHostPolls;
                probePass = probeEvalOk && probeClickOk && probeGeometryOk && probeListOk &&
                            secondHostNoProbe && shownEvents > 0 && layoutEvents > 0;
            }
            catch (Exception exception)
            {
                probeFatal = exception.GetType().Name + ": " + exception.Message;
            }
            probeMeasured["fatal"] = probeFatal;
            Add(checks, "s.probe", probePass, probeMeasured);

            // u: M6 probe scale + capture. The toast is pinned to 1.25, then captured; the PNG must be
            // exactly the plate rect at that scale (±1 px of rounding).
            var captureMeasured = new Dictionary<string, object?>();
            bool capturePass = false;
            string captureFatal = "";
            try
            {
                await AppendProbeOpAsync(probeFileIn, new
                {
                    seq = 5,
                    op = "scale",
                    id = "selftest-probe-toast",
                    value = 1.25,
                });
                (bool scaleFound, JsonElement scaleLine) =
                    await WaitProbeResultAsync(probeFileOut, 5, TimeSpan.FromSeconds(10));
                bool scaleOk = scaleFound && IsProbeOk(scaleLine) &&
                               scaleLine.TryGetProperty("value", out JsonElement scaleValue) &&
                               scaleValue.ValueKind == JsonValueKind.Object &&
                               scaleValue.TryGetProperty("scale", out JsonElement appliedScale) &&
                               appliedScale.TryGetDouble(out double scaleNumber) &&
                               Math.Abs(scaleNumber - 1.25) < 0.0001;

                string capturePath = Path.Combine(options.UserData, "m6-capture-1.25.png");
                if (File.Exists(capturePath)) File.Delete(capturePath);
                int width = 0;
                int height = 0;
                double captureScale = 0;
                await AppendProbeOpAsync(probeFileIn, new
                {
                    seq = 6,
                    op = "capture",
                    id = "selftest-probe-toast",
                    path = capturePath,
                });
                (bool captureFound, JsonElement captureLine) =
                    await WaitProbeResultAsync(probeFileOut, 6, TimeSpan.FromSeconds(20));
                bool captureOk = captureFound && IsProbeOk(captureLine) &&
                                 captureLine.TryGetProperty("value", out JsonElement captureValue) &&
                                 captureValue.ValueKind == JsonValueKind.Object &&
                                 captureValue.TryGetProperty("width", out JsonElement capturedWidth) &&
                                 captureValue.TryGetProperty("height", out JsonElement capturedHeight) &&
                                 captureValue.TryGetProperty("scale", out JsonElement capturedScale) &&
                                 capturedWidth.TryGetInt32(out width) &&
                                 capturedHeight.TryGetInt32(out height) &&
                                 capturedScale.TryGetDouble(out captureScale);

                int expectedWidth = 0;
                int expectedHeight = 0;
                int pngWidth = 0;
                int pngHeight = 0;
                bool sizeOk = false;
                if (captureOk)
                {
                    await AppendProbeOpAsync(probeFileIn, new
                    {
                        seq = 7,
                        op = "geometry",
                        id = "selftest-probe-toast",
                    });
                    (bool geometryFound, JsonElement geometryLine) =
                        await WaitProbeResultAsync(probeFileOut, 7, TimeSpan.FromSeconds(10));
                    double plateWidth = 0;
                    double plateHeight = 0;
                    if (geometryFound && IsProbeOk(geometryLine) &&
                        geometryLine.TryGetProperty("value", out JsonElement geometry) &&
                        geometry.TryGetProperty("plate", out JsonElement plate) &&
                        plate.ValueKind == JsonValueKind.Array && plate.GetArrayLength() == 4)
                    {
                        plateWidth = plate[2].GetDouble();
                        plateHeight = plate[3].GetDouble();
                    }
                    double expectedScale = captureScale > 0 ? captureScale : 1.25;
                    expectedWidth = (int)Math.Round(plateWidth * expectedScale, MidpointRounding.AwayFromZero);
                    expectedHeight = (int)Math.Round(plateHeight * expectedScale, MidpointRounding.AwayFromZero);

                    if (File.Exists(capturePath))
                    {
                        using System.Drawing.Image png = System.Drawing.Image.FromFile(capturePath);
                        pngWidth = png.Width;
                        pngHeight = png.Height;
                    }
                    sizeOk = plateWidth > 0 && plateHeight > 0 &&
                             Math.Abs(width - expectedWidth) <= 1 &&
                             Math.Abs(height - expectedHeight) <= 1 &&
                             Math.Abs(pngWidth - width) <= 1 &&
                             Math.Abs(pngHeight - height) <= 1;
                }

                captureMeasured["scale_ok"] = scaleOk;
                captureMeasured["capture_ok"] = captureOk;
                captureMeasured["capture_path"] = capturePath;
                captureMeasured["plate_at_scale"] = expectedWidth + "x" + expectedHeight;
                captureMeasured["result_px"] = captureOk ? width + "x" + height : "";
                captureMeasured["png_px"] = pngWidth + "x" + pngHeight;
                captureMeasured["size_within_1px"] = sizeOk;
                captureMeasured["png_bytes"] = File.Exists(capturePath)
                    ? new FileInfo(capturePath).Length
                    : 0;
                capturePass = scaleOk && captureOk && sizeOk;
            }
            catch (Exception exception)
            {
                captureFatal = exception.GetType().Name + ": " + exception.Message;
            }
            captureMeasured["fatal"] = captureFatal;
            Add(checks, "u.probe_scale_capture", capturePass, captureMeasured);

            // i: LAST interactive check - a wrong contract version fails closed with -32600 and closes the pipe.
            var badEnvelope = new Dictionary<string, object?>
            {
                ["jsonrpc"] = "2.0",
                ["contract_version"] = "9.9.9",
                ["method"] = "surface.hide",
                ["params"] = new Dictionary<string, object?>
                {
                    ["id"] = "selftest-toast",
                    ["reason"] = "dismissed",
                },
            };
            await pipe.WriteLineAsync(
                JsonSerializer.Serialize(badEnvelope), CancellationToken.None);
            (string? errorLine, bool errorTimedOut) = await ReadAsync(pipe, ReadTimeout);
            int errorCode = 0;
            string errorMessage = "";
            string errorContract = "";
            if (errorLine is not null)
            {
                try
                {
                    using JsonDocument error = JsonDocument.Parse(errorLine);
                    JsonElement root = error.RootElement;
                    errorContract = GetString(root, "contract_version") ?? "";
                    if (root.TryGetProperty("error", out JsonElement detail))
                    {
                        if (detail.TryGetProperty("code", out JsonElement code) &&
                            code.TryGetInt32(out int parsedCode)) errorCode = parsedCode;
                        errorMessage = GetString(detail, "message") ?? "";
                    }
                }
                catch (JsonException)
                {
                    // The check below records the failure.
                }
            }
            (string? afterClose, bool closeTimedOut) = await ReadAsync(pipe, ReadTimeout);
            bool pipeClosed = afterClose is null && !closeTimedOut;
            exitCode = hostTask is null
                ? -1
                : await hostTask.WaitAsync(TimeSpan.FromSeconds(20));
            bool failClosed = errorCode == Contract.InvalidRequest &&
                              errorContract == Contract.Version &&
                              errorMessage.Length > 0 &&
                              pipeClosed && exitCode == 3;
            Add(checks, "i.fail_closed_version_mismatch", failClosed,
                new Dictionary<string, object?>
                {
                    ["error_code"] = errorCode,
                    ["message"] = errorMessage,
                    ["contract_version"] = errorContract,
                    ["error_timed_out"] = errorTimedOut,
                    ["pipe_closed"] = pipeClosed,
                    ["close_timed_out"] = closeTimedOut,
                    ["exit_code"] = exitCode,
                });
        }
        catch (Exception exception)
        {
            fatal = exception.GetType().Name + ": " + exception.Message;
        }
        finally
        {
            connection?.Dispose();
            client?.Dispose();
            if (hostTask is not null)
            {
                try
                {
                    if (!hostTask.IsCompleted)
                        await hostTask.WaitAsync(TimeSpan.FromSeconds(30));
                }
                catch (Exception)
                {
                    // The report below records whatever could be measured.
                }
            }
        }

        // j: every WebView2 browser process this shell reported is gone.
        if (hostTask is not null && !hostTask.IsCompleted)
        {
            try
            {
                await hostTask.WaitAsync(TimeSpan.FromSeconds(30));
            }
            catch (Exception)
            {
                // Recorded as alive/unknown below.
            }
        }
        reportedPids = host.BrowserProcessIds.ToArray();
        alivePids = host.AliveBrowserProcessIds.ToArray();
        Add(checks, "j.webview2_browser_exited", reportedPids.Length > 0 && alivePids.Length == 0,
            new Dictionary<string, object?>
            {
                ["browser_pids"] = reportedPids,
                ["alive"] = alivePids,
            });

        if (fatal is not null)
        {
            Add(checks, "fatal", false, Reason(fatal));
        }

        checks = checks
            .OrderBy(check => check.name.Length > 0 && check.name[0] is >= 'a' and <= 'r'
                ? check.name[0] - 'a'
                : 99)
            .ThenBy(check => check.name, StringComparer.Ordinal)
            .ToList();

        int passed = checks.Count(check => check.pass);
        int failed = checks.Count - passed;
        var report = new Dictionary<string, object?>
        {
            ["shell"] = shellVersion ?? "",
            ["webview"] = webViewVersion ?? "",
            ["os"] = RuntimeInformation.OSDescription + " (" +
                     Environment.OSVersion.Version.ToString() + ")",
            ["dpi"] = dpi,
            ["checks"] = checks,
            ["passed"] = passed,
            ["failed"] = failed,
        };

        string output = options.SelfTestOut ??
            throw new InvalidOperationException("self-test output path is missing");
        await File.WriteAllTextAsync(
            output,
            JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return failed == 0 ? 0 : 1;
    }

    private static Dictionary<string, bool> CheckGlassPolicy()
    {
        static string Theme(string theme, bool enabled = true, bool contrast = false) => JsonSerializer.Serialize(new
        {
            @params = new { theme, transparency = enabled, high_contrast = contrast },
        });
        static bool Action(string message, string id, AppearanceAction? expected)
        {
            using var json = JsonDocument.Parse(message);
            bool accepted = Contract.TryReadAppearanceAction(json.RootElement, id, out var action);
            return expected is { } valid ? accepted && action == valid : !accepted;
        }
        static GlassStatus Active() => GlassStatus.Active;
        static GlassStatus WindowsDisabled() => GlassStatus.WindowsDisabled;
        string requested = Theme("glass");
        using var applied = JsonDocument.Parse(Contract.ApplyMaterialStatus(requested, GlassStatus.RenderFailed));
        var parameters = applied.RootElement.GetProperty("params");
        const string open = """{"po_shell":"appearance","id":"appearance-1","action":"open_windows_colors"}""";
        return new Dictionary<string, bool>
        {
            ["opaque_theme"] = DesktopMaterial.Evaluate(Theme("dark"), false, Active) == GlassStatus.ThemeOpaque,
            ["app_disabled"] = DesktopMaterial.Evaluate(Theme("glass", enabled: false), false, Active) == GlassStatus.AppDisabled,
            ["high_contrast"] = DesktopMaterial.Evaluate(Theme("glass", contrast: true), false, Active) == GlassStatus.HighContrast,
            ["windows_disabled"] = DesktopMaterial.Evaluate(requested, false, WindowsDisabled) == GlassStatus.WindowsDisabled,
            ["system_restricted"] = DesktopMaterial.Evaluate(requested, false, () => GlassStatus.SystemRestricted) == GlassStatus.SystemRestricted,
            ["probe_fallback_and_clear"] = DesktopMaterial.Evaluate(requested, false, Active, GlassStatus.WindowsDisabled) == GlassStatus.WindowsDisabled &&
                DesktopMaterial.Evaluate(requested, false, Active) == GlassStatus.Active,
            ["probe_respects_windows"] = DesktopMaterial.Evaluate(requested, false, WindowsDisabled, GlassStatus.RenderFailed) == GlassStatus.WindowsDisabled,
            ["render_failure"] = !parameters.GetProperty("transparency").GetBoolean() &&
                parameters.GetProperty("transparency_requested").GetBoolean() &&
                parameters.GetProperty("transparency_reason").GetString() == "render_failed",
            ["fixed_colors_action"] = Action(open, "appearance-1", AppearanceAction.OpenWindowsColors),
            ["refresh_action"] = Action("""{"po_shell":"appearance","id":"appearance-1","action":"refresh"}""", "appearance-1", AppearanceAction.Refresh),
            ["stale_surface_refused"] = Action(open, "appearance-2", null),
            ["custom_uri_refused"] = Action("""{"po_shell":"appearance","id":"appearance-1","action":"open_windows_colors","uri":"https://example.invalid/"}""", "appearance-1", null),
        };
    }

    private static void AddLayoutSizingCheck(SurfaceWindow? resultWindow, List<CheckResult> checks)
    {
        if (resultWindow is null)
        {
            Add(checks, "n.layout_sizing", false, Reason("the result window was not found"));
            return;
        }

        bool rectRead = Native.GetWindowRect(resultWindow.Handle, out Native.RECT rect);
        int actualWidth = rect.Right - rect.Left;
        int actualHeight = rect.Bottom - rect.Top;
        Plate plate = resultWindow.LastPlate;
        double scale = resultWindow.LastScale;
        int expectedWidth = (int)Math.Round(plate.Width * scale, MidpointRounding.AwayFromZero);
        int expectedHeight = (int)Math.Round(plate.Height * scale, MidpointRounding.AwayFromZero);

        nint region = Native.CreateRectRgn(0, 0, 1, 1);
        int regionType = region == 0 ? 0 : Native.GetWindowRgn(resultWindow.Handle, region);
        if (region != 0) Native.DeleteObject(region);

        bool sizeOk = plate.Width > 0 && plate.Height > 0 && rectRead &&
                      Math.Abs(actualWidth - expectedWidth) <= 1 &&
                      Math.Abs(actualHeight - expectedHeight) <= 1;
        bool regionOk = regionType is 2 or 3; // SIMPLEREGION or COMPLEXREGION

        Add(checks, "n.layout_sizing", sizeOk && regionOk,
            new Dictionary<string, object?>
            {
                ["plate_css"] = string.Format(
                    CultureInfo.InvariantCulture, "{0:0.##}x{1:0.##}", plate.Width, plate.Height),
                ["scale"] = scale,
                ["expected_px"] = expectedWidth + "x" + expectedHeight,
                ["actual_px"] = actualWidth + "x" + actualHeight,
                ["size_within_1px"] = sizeOk,
                ["window_region_type"] = regionType,
                ["window_region_exists"] = regionOk,
                ["radius_css"] = plate.Radius,
                ["handle"] = HandleText(resultWindow.Handle),
                ["last_frame"] = BoundsText(resultWindow.LastFrame),
                ["last_scale"] = resultWindow.LastScale,
            });
    }

    /// <summary>Contract rects are [left, top, right, bottom]; a point is [x, y, x, y]; reversed rects are no anchor.</summary>
    private static CheckResult CheckAnchorRects()
    {
        (string Json, FieldRect? Expected)[] cases =
        {
            ("[100,200,100,200]", new FieldRect(100, 200, 0, 0)),
            ("[10,20,110,70]", new FieldRect(10, 20, 100, 50)),
            ("[-1920,-200,-1500,-100]", new FieldRect(-1920, -200, 420, 100)),
            ("[110,70,10,20]", null),
        };
        var failures = new List<string>();
        foreach ((string json, FieldRect? expected) in cases)
        {
            using JsonDocument document = JsonDocument.Parse(
                "{\"anchor\":{\"monitor\":\"m\",\"mode\":\"field\",\"field_rect\":" + json + "}}");
            Anchor? anchor = Contract.ReadAnchor(document.RootElement);
            FieldRect? actual = anchor?.FieldRect;
            if (actual != expected) failures.Add(json + " -> " + (actual?.ToString() ?? "null"));
        }
        return new CheckResult("t.anchor_rect_ltrb", failures.Count == 0,
            new Dictionary<string, object?> { ["cases"] = cases.Length, ["failures"] = failures });
    }

    private static CheckResult CheckPlacement()
    {
        var caseList = new List<PlacementCase>
        {
            new("below-field-1.0", SurfaceKind.Result, Field(100, 100, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.0, 100, 138, 300, 120),
            new("flip-above-1.0", SurfaceKind.Result, Field(100, 900, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.0, 100, 772, 300, 120),
            new("right-clamp-1.0", SurfaceKind.Gate, Field(1800, 100, 20, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.0, 1612, 138, 300, 120),
            new("left-clamp-1.0", SurfaceKind.Menu, Field(-50, 100, 20, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.0, 8, 138, 300, 120),
            new("point-below-1.0", SurfaceKind.Result, Field(500, 300, 0, 0, "docked"),
                300, 120, Work(0, 0, 1920, 1040), 1.0, 510, 316, 300, 120),
            new("point-flip-1.0", SurfaceKind.Result, Field(500, 960, 0, 0, "docked"),
                300, 120, Work(0, 0, 1920, 1040), 1.0, 510, 824, 300, 120),
            new("toast-null-1.0", SurfaceKind.Toast, null,
                456, 120, Work(0, 0, 1920, 1040), 1.0, 1456, 912, 456, 120),
            new("window-centred-1.0", SurfaceKind.Settings, null,
                1040, 720, Work(0, 0, 1920, 1040), 1.0, 440, 160, 1040, 720),
            new("tab-field-1.0", SurfaceKind.Tab, Field(300, 200, 22, 22, "field"),
                22, 22, Work(0, 0, 1920, 1040), 1.0, 300, 200, 22, 22),
            new("tab-right-clamp-1.0", SurfaceKind.Tab, Field(1900, 100, 22, 22, "field"),
                22, 22, Work(0, 0, 1920, 1040), 1.0, 1890, 100, 22, 22),
            new("capsule-field-1.0", SurfaceKind.Capsule, Field(300, 200, 200, 40, "field"),
                200, 40, Work(0, 0, 1920, 1040), 1.0, 300, 200, 200, 40),
            new("below-field-1.25", SurfaceKind.Result, Field(100, 100, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.25, 100, 140, 375, 150),
            new("point-below-1.25", SurfaceKind.Result, Field(500, 300, 0, 0, "docked"),
                300, 120, Work(0, 0, 1920, 1040), 1.25, 513, 320, 375, 150),
            new("right-clamp-1.25", SurfaceKind.Gate, Field(1800, 100, 20, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.25, 1535, 140, 375, 150),
            new("toast-null-1.25", SurfaceKind.Toast, null,
                456, 120, Work(0, 0, 1920, 1040), 1.25, 1340, 880, 570, 150),
            new("window-centred-1.25", SurfaceKind.Settings, null,
                1040, 720, Work(0, 0, 1920, 1040), 1.25, 310, 70, 1300, 900),
            new("below-field-1.5", SurfaceKind.Result, Field(100, 100, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.5, 100, 142, 450, 180),
            new("left-clamp-1.5", SurfaceKind.Menu, Field(-20, 100, 20, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.5, 12, 142, 450, 180),
            new("point-flip-1.5", SurfaceKind.Result, Field(500, 900, 0, 0, "docked"),
                300, 120, Work(0, 0, 1920, 1040), 1.5, 515, 696, 450, 180),
            new("window-clamped-1.5", SurfaceKind.Review, null,
                1040, 720, Work(0, 0, 1920, 1040), 1.5, 180, 12, 1560, 1016),
            new("below-field-1.75", SurfaceKind.Result, Field(100, 100, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.75, 100, 144, 525, 210),
            new("point-below-1.75", SurfaceKind.Result, Field(500, 300, 0, 0, "docked"),
                300, 120, Work(0, 0, 1920, 1040), 1.75, 518, 328, 525, 210),
            new("tab-field-1.75", SurfaceKind.Tab, Field(300, 200, 22, 22, "field"),
                22, 22, Work(0, 0, 1920, 1040), 1.75, 300, 200, 39, 39),
            new("below-field-2.0", SurfaceKind.Result, Field(100, 100, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 2.0, 100, 146, 600, 240),
            new("threshold-flip-2.0", SurfaceKind.Result, Field(100, 300, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 2.0, 100, 44, 600, 240),
            new("threshold-below-1.0", SurfaceKind.Result, Field(100, 300, 200, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 1.0, 100, 338, 300, 120),
            new("right-clamp-2.0", SurfaceKind.Gate, Field(1800, 100, 20, 30, "field"),
                300, 120, Work(0, 0, 1920, 1040), 2.0, 1304, 146, 600, 240),
            new("below-field-neg-1.0", SurfaceKind.Result, Field(-1800, -100, 200, 30, "field"),
                300, 120, Work(-1920, -200, 1920, 1040), 1.0, -1800, -62, 300, 120),
            new("point-flip-neg-1.5", SurfaceKind.Result, Field(-1800, 700, 0, 0, "docked"),
                300, 120, Work(-1920, -200, 1920, 1040), 1.5, -1785, 496, 450, 180),
            new("toast-null-neg-1.0", SurfaceKind.Toast, null,
                456, 120, Work(-1920, -200, 1920, 1040), 1.0, -464, 712, 456, 120),
            new("window-neg-1.0", SurfaceKind.Memory, null,
                1040, 720, Work(-1920, -200, 1920, 1040), 1.0, -1480, -40, 1040, 720),
            new("notice-default-1.75", SurfaceKind.Notice, null,
                300, 79, Work(0, 0, 3840, 2088), 1.75, 3301, 1936, 525, 138),
            new("notice-left-1.75", SurfaceKind.Notice, null,
                300, 79, Work(0, 0, 3840, 2088), 1.75, 2251, 1936, 525, 138,
                Placement.NoticeFallback.Left),
            new("notice-left-native-1.5", SurfaceKind.Notice, null,
                300, 79, Work(0, 0, 3840, 2088), 1.5, 2478, 1957, 450, 119,
                Placement.NoticeFallback.Left),
            new("notice-above-1.75", SurfaceKind.Notice, null,
                300, 79, Work(0, 0, 3840, 2088), 1.75, 3301, 1770, 525, 138,
                Placement.NoticeFallback.Above),
            new("notice-left-resized-negative", SurfaceKind.Notice, null,
                240, 80, Work(-1440, -220, 1440, 980), 1.5, -1092, 628, 360, 120,
                Placement.NoticeFallback.Left),
            new("notice-left-clamped", SurfaceKind.Notice, null,
                250, 60, Work(-400, -100, 535, 160), 2.0, -384, -76, 500, 120,
                Placement.NoticeFallback.Left),
            new("notice-too-wide-for-fallback", SurfaceKind.Notice, null,
                260, 60, Work(-400, -100, 535, 160), 2.0, -384, -76, 520, 120,
                Placement.NoticeFallback.Above),
        };

        var failures = new List<object>();
        int index = 0;
        foreach (PlacementCase item in caseList)
        {
            index++;
            Placement.Rect actual = Placement.Compute(
                item.Kind, item.Anchor, item.PlateWidth * item.Scale, item.PlateHeight * item.Scale,
                item.Work, item.Scale).Rect;
            if (item.NoticeFallback != Placement.NoticeFallback.None)
                actual = Placement.NoticeFrame(actual, item.Work, item.Scale, item.NoticeFallback);
            Placement.Rect expected = new(item.X, item.Y, item.Width, item.Height);
            if (actual != expected)
            {
                failures.Add(new Dictionary<string, object?>
                {
                    ["case"] = item.Name,
                    ["index"] = index,
                    ["expected"] = RectText(expected),
                    ["actual"] = RectText(actual),
                });
            }
        }

        return new CheckResult("k.placement_unit_cases", failures.Count == 0,
            new Dictionary<string, object?>
            {
                ["cases"] = caseList.Count,
                ["failures"] = failures,
            });
    }

    private sealed record PlacementCase(
        string Name, SurfaceKind Kind, Anchor? Anchor, double PlateWidth, double PlateHeight,
        WorkArea Work, double Scale, int X, int Y, int Width, int Height,
        Placement.NoticeFallback NoticeFallback = Placement.NoticeFallback.None);

    private static Anchor Field(int x, int y, int width, int height, string mode) =>
        new(mode, new FieldRect(x, y, width, height), "\\\\.\\DISPLAY1");

    private static WorkArea Work(int left, int top, int width, int height) =>
        new(left, top, width, height);

    private static string RectText(Placement.Rect rect) => string.Format(
        CultureInfo.InvariantCulture, "{0},{1},{2},{3}", rect.X, rect.Y, rect.Width, rect.Height);

    private static void Add(
        List<CheckResult> checks, string name, bool pass, Dictionary<string, object?> measured) =>
        checks.Add(new CheckResult(name, pass, measured));

    private static Dictionary<string, object?> Reason(string reason) =>
        new() { ["reason"] = reason };

    private static string? GetString(JsonElement element, string name) =>
        element.TryGetProperty(name, out JsonElement value) && value.ValueKind == JsonValueKind.String
            ? value.GetString()
            : null;

    private static string HandleText(nint handle) =>
        "0x" + handle.ToString("X", CultureInfo.InvariantCulture);

    private static string BoundsText(Placement.Rect? frame) => frame is { } rect
        ? string.Format(CultureInfo.InvariantCulture, "{0},{1},{2},{3}",
            rect.X, rect.Y, rect.Width, rect.Height)
        : "";

    private static bool IsOffScreen(SurfaceWindow? window) =>
        window is not null && window.LastFrame.X <= -32000 && window.LastFrame.Y <= -32000;

    private static Dictionary<string, object?> ReadExtendedStyle(nint handle)
    {
        long raw = Native.GetWindowLongPtr(handle, Native.GWL_EXSTYLE).ToInt64();
        uint extended = unchecked((uint)raw);
        return new Dictionary<string, object?>
        {
            ["ex_style_value"] = raw,
            ["ex_style"] = "0x" + extended.ToString("X8", CultureInfo.InvariantCulture),
        };
    }

    private static async Task SendAsync(
        PipeConnection connection, string method, Dictionary<string, object?> parameters)
    {
        var envelope = new Dictionary<string, object?>
        {
            ["jsonrpc"] = "2.0",
            ["contract_version"] = Contract.Version,
            ["method"] = method,
            ["params"] = parameters,
        };
        await connection.WriteLineAsync(JsonSerializer.Serialize(envelope), CancellationToken.None);
    }

    private static Task SendShowAsync(
        PipeConnection connection, string id, string type, JsonElement viewModel, JsonElement? anchor) =>
        SendAsync(connection, "surface.show", new Dictionary<string, object?>
        {
            ["id"] = id,
            ["type"] = type,
            ["anchor"] = anchor,
            ["view_model"] = viewModel,
        });

    private static Task HideAsync(PipeConnection connection, string id, string reason) =>
        SendAsync(connection, "surface.hide", new Dictionary<string, object?>
        {
            ["id"] = id,
            ["reason"] = reason,
        });

    private static async Task WaitShownAsync(SurfaceWindow? window, TimeSpan timeout)
    {
        if (window is null) return;
        await PollAsync(() => window.ShownAtLeastOnce && window.LastFrame.Width > 0, timeout);
    }

    private static async Task WaitHiddenAsync(SurfaceWindow window)
    {
        await PollAsync(() => !Native.IsWindowVisible(window.Handle), TimeSpan.FromSeconds(3));
    }

    private static async Task<(string? line, bool timedOut)> ReadAsync(
        PipeConnection connection, TimeSpan timeout)
    {
        using var cancellation = new CancellationTokenSource(timeout);
        try
        {
            return (await connection.ReadLineAsync(cancellation.Token), false);
        }
        catch (OperationCanceledException)
        {
            return (null, true);
        }
        catch (IOException)
        {
            return (null, false);
        }
        catch (ObjectDisposedException)
        {
            return (null, false);
        }
    }

    private static async Task<(string? line, bool timedOut)> ReadUntilAsync(
        PipeConnection connection, Func<JsonElement, bool> accept, TimeSpan timeout)
    {
        var clock = Stopwatch.StartNew();
        while (clock.Elapsed < timeout)
        {
            TimeSpan remaining = timeout - clock.Elapsed;
            if (remaining <= TimeSpan.Zero) break;
            (string? line, bool timedOut) = await ReadAsync(connection, remaining);
            if (line is null) return (null, timedOut);
            try
            {
                using JsonDocument parsed = JsonDocument.Parse(line);
                if (accept(parsed.RootElement)) return (line, false);
            }
            catch (JsonException)
            {
                // Ignore unrelated malformed lines; the shell itself would fail closed.
            }
        }
        return (null, true);
    }

    private static bool MethodIs(JsonElement envelope, string method) =>
        GetString(envelope, "method") == method;

    private static async Task<bool> PollAsync(Func<bool> predicate, TimeSpan timeout)
    {
        var clock = Stopwatch.StartNew();
        while (clock.Elapsed < timeout)
        {
            if (predicate()) return true;
            await Task.Delay(50);
        }
        return predicate();
    }

    /// <summary>M5-P: appends one op line (UTF-8, complete line) to the probe-in file.</summary>
    private static async Task AppendProbeOpAsync(string path, object op)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(op) + "\n");
        using var stream = new FileStream(
            path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete);
        await stream.WriteAsync(bytes);
        await stream.FlushAsync();
    }

    /// <summary>M5-P: waits for the probe's result line with the given seq.</summary>
    private static async Task<(bool found, JsonElement line)> WaitProbeResultAsync(
        string path, long seq, TimeSpan timeout)
    {
        var clock = Stopwatch.StartNew();
        while (clock.Elapsed < timeout)
        {
            foreach (string raw in ReadAllTextShared(path).Split('\n'))
            {
                string line = raw.TrimEnd('\r');
                if (line.Length == 0) continue;
                try
                {
                    using JsonDocument parsed = JsonDocument.Parse(line);
                    JsonElement root = parsed.RootElement;
                    if (GetString(root, "ev") == "result" &&
                        root.TryGetProperty("seq", out JsonElement value) &&
                        value.TryGetInt64(out long foundSeq) && foundSeq == seq)
                    {
                        return (true, root.Clone());
                    }
                }
                catch (JsonException)
                {
                    // A partial line is retried on the next tick.
                }
            }
            await Task.Delay(50);
        }
        return (false, default);
    }

    private static bool IsProbeOk(JsonElement line) =>
        line.TryGetProperty("ok", out JsonElement ok) && ok.ValueKind == JsonValueKind.True;

    private static string ReadAllTextShared(string path)
    {
        try
        {
            using var stream = new FileStream(
                path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            using var reader = new StreamReader(stream, Encoding.UTF8);
            return reader.ReadToEnd();
        }
        catch (IOException)
        {
            return "";
        }
        catch (UnauthorizedAccessException)
        {
            return "";
        }
    }

    private static int CountProbeEvents(string text, string ev, string id)
    {
        int count = 0;
        foreach (string raw in text.Split('\n'))
        {
            string line = raw.TrimEnd('\r');
            if (line.Length == 0) continue;
            try
            {
                using JsonDocument parsed = JsonDocument.Parse(line);
                JsonElement root = parsed.RootElement;
                if (GetString(root, "ev") == ev && GetString(root, "id") == id) count++;
            }
            catch (JsonException)
            {
                // Ignore a partial line.
            }
        }
        return count;
    }

    private static async Task<(string? type, JsonElement? viewModel)> ReadFixtureAsync(
        string webRoot, string name)
    {
        string candidate = Path.GetFullPath(
            Path.Combine(webRoot, "..", "test", "fixtures", name));
        if (!File.Exists(candidate))
        {
            candidate = Path.GetFullPath(
                Path.Combine("ui", "web", "test", "fixtures", name));
        }
        if (!File.Exists(candidate)) return (null, null);

        string json = await File.ReadAllTextAsync(candidate);
        using JsonDocument fixture = JsonDocument.Parse(json);
        JsonElement root = fixture.RootElement;
        string? type = GetString(root, "type");
        JsonElement? viewModel = root.TryGetProperty("view_model", out JsonElement model)
            ? model.Clone()
            : null;
        return (type, viewModel);
    }

    /// <summary>
    /// Read-only private-bytes sum for a process and every descendant (by parent pid). Used only to
    /// record the WebView2 browser tree; nothing is terminated or modified.
    /// </summary>
    private static (double megabytes, List<int> pids) ProcessTreePrivateMb(int rootPid)
    {
        var pids = new List<int>();
        if (rootPid <= 0) return (0, pids);

        Process[] all;
        try
        {
            all = Process.GetProcesses();
        }
        catch (Exception)
        {
            return (0, pids);
        }

        try
        {
            var parentOf = new Dictionary<int, int>();
            foreach (Process process in all)
            {
                try
                {
                    parentOf[process.Id] = Native.ParentProcessId(process.Id);
                }
                catch (Exception)
                {
                    // Access denied: not part of the tree we care about.
                }
            }

            var queue = new Queue<int>();
            queue.Enqueue(rootPid);
            var seen = new HashSet<int>();
            while (queue.Count > 0)
            {
                int pid = queue.Dequeue();
                if (!seen.Add(pid)) continue;
                pids.Add(pid);
                foreach ((int child, int parent) in parentOf)
                {
                    if (parent == pid && !seen.Contains(child)) queue.Enqueue(child);
                }
            }

            long bytes = 0;
            foreach (int pid in pids)
            {
                try
                {
                    using Process process = Process.GetProcessById(pid);
                    bytes += process.PrivateMemorySize64;
                }
                catch (Exception)
                {
                    // The process exited while measuring.
                }
            }
            return (Math.Round(bytes / 1048576.0, 1), pids);
        }
        finally
        {
            foreach (Process process in all) process.Dispose();
        }
    }
}
