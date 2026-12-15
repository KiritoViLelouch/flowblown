using System.Collections.Concurrent;
using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace PromptOptimizer.Shell;

/// <summary>
/// M5-P test-only probe. It is created only when BOTH <c>--probe-out</c> and <c>--probe-in</c> are
/// given in pipe mode; without them no timer, file or script exists.
///
/// probe-out receives one JSON object per line (UTF-8, flushed per line): <c>shown</c> and
/// <c>hidden</c> for every surface, every applied <c>layout</c>, and every probe-in <c>result</c>.
/// probe-in is polled every 50 ms on a background timer; each new line is executed once, in order,
/// on the UI thread. The probe never writes to the pipe: a page click produces a normal intent
/// through the page's own postMessage path.
/// </summary>
internal sealed class ProbeChannel : IDisposable
{
    private static readonly TimeSpan PollInterval = TimeSpan.FromMilliseconds(50);

    private readonly SurfaceManager _manager;
    private readonly Stopwatch _clock;
    private readonly string _inPath;
    private readonly StreamWriter _writer;
    private readonly SynchronizationContext? _context;
    private readonly System.Threading.Timer _timer;
    private readonly ConcurrentQueue<string> _queue = new();
    private readonly object _readLock = new();
    private readonly object _writeLock = new();
    private readonly MemoryStream _pending = new();
    private long _offset;
    private int _draining;
    private int _polls;
    private int _writeErrorLogged;
    private volatile bool _disposed;

    internal ProbeChannel(SurfaceManager manager, string outPath, string inPath, Stopwatch clock)
    {
        _manager = manager;
        _clock = clock;
        _inPath = inPath;
        _context = SynchronizationContext.Current;

        _writer = new StreamWriter(
            new FileStream(outPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite),
            new UTF8Encoding(encoderShouldEmitUTF8Identifier: false))
        {
            AutoFlush = true,
        };

        manager.SurfaceShown += snapshot => WriteEvent("shown", snapshot);
        manager.SurfaceHidden += snapshot => WriteEvent("hidden", snapshot);
        manager.LayoutApplied += snapshot => WriteEvent("layout", snapshot);

        // Background timer: only file I/O and queueing happen off the UI thread. Ops themselves run
        // on the UI thread (posted through the WinForms synchronization context) so WebView2 calls
        // and geometry reads stay on their owning thread.
        _timer = new System.Threading.Timer(_ => Poll(), null, PollInterval, PollInterval);
    }

    /// <summary>Alive ticks of the background poll timer (0 when the probe is not active).</summary>
    internal int Polls => Volatile.Read(ref _polls);

    private void Poll()
    {
        if (_disposed) return;
        Interlocked.Increment(ref _polls);

        List<string> lines = ReadNewLines();
        if (lines.Count == 0) return;
        foreach (string line in lines) _queue.Enqueue(line);

        SynchronizationContext? context = _context;
        if (context is null)
        {
            _ = DrainAsync();
            return;
        }
        context.Post(_ => _ = DrainAsync(), null);
    }

    private async Task DrainAsync()
    {
        if (Interlocked.Exchange(ref _draining, 1) != 0) return;
        try
        {
            while (!_disposed && _queue.TryDequeue(out string? line))
            {
                try
                {
                    await ExecuteAsync(line);
                }
                catch (Exception exception)
                {
                    WriteResult(null, null, false, null,
                        "probe failed: " + exception.GetType().Name + ": " + exception.Message, null);
                }
            }
        }
        finally
        {
            Volatile.Write(ref _draining, 0);
        }
    }

    private async Task ExecuteAsync(string line)
    {
        JsonDocument document;
        try
        {
            document = JsonDocument.Parse(line);
        }
        catch (JsonException)
        {
            WriteResult(null, null, false, null, "invalid JSON", null);
            return;
        }

        using (document)
        {
            JsonElement root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
            {
                WriteResult(null, null, false, null, "op must be a JSON object", null);
                return;
            }

            long? seq = ReadSeq(root);
            string op = ReadString(root, "op") ?? "";
            if (seq is null)
            {
                WriteResult(null, op, false, null, "op needs a numeric seq", null);
                return;
            }

            SurfaceSnapshot? surface = null;
            if (op is not ("list" or "glass"))
            {
                string? id = ReadString(root, "id");
                if (string.IsNullOrEmpty(id) || !_manager.TrySnapshot(id, out surface))
                {
                    WriteResult(seq, op, false, null, "unknown id: " + (id ?? "null"), null);
                    return;
                }
            }

            switch (op)
            {
                case "eval":
                    await EvalAsync(seq.Value, root, surface!);
                    return;
                case "click":
                    await ClickAsync(seq.Value, root, surface!);
                    return;
                case "geometry":
                    WriteResult(seq.Value, "geometry", true, Geometry(surface!), null, surface);
                    return;
                case "scale":
                    await ScaleAsync(seq.Value, root, surface!);
                    return;
                case "capture":
                    await CaptureAsync(seq.Value, root, surface!);
                    return;
                case "list":
                    WriteResult(seq.Value, "list", true, ListSurfaces(), null, null);
                    return;
                case "glass":
                    SetGlassFallback(seq.Value, root);
                    return;
                default:
                    WriteResult(seq.Value, op, false, null, "unknown op: " + op, surface);
                    return;
            }
        }
    }

    private void SetGlassFallback(long seq, JsonElement root)
    {
        string? state = ReadString(root, "state");
        GlassStatus? fallback = state switch
        {
            "windows_disabled" => GlassStatus.WindowsDisabled,
            "system_restricted" => GlassStatus.SystemRestricted,
            "render_failed" => GlassStatus.RenderFailed,
            "high_contrast" => GlassStatus.HighContrast,
            _ => null,
        };
        if (fallback is null && state != "system")
        {
            WriteResult(seq, "glass", false, null, "unknown glass fallback", null);
            return;
        }
        _manager.SetGlassProbeFallback(fallback);
        WriteResult(seq, "glass", true, state, null, null);
    }

    private async Task EvalAsync(long seq, JsonElement root, SurfaceSnapshot surface)
    {
        string? expression = ReadString(root, "expr");
        if (expression is null)
        {
            WriteResult(seq, "eval", false, null, "eval needs expr", surface);
            return;
        }

        string raw;
        try
        {
            raw = await surface.Window.ExecuteScriptAsync(expression);
        }
        catch (Exception exception)
        {
            WriteResult(seq, "eval", false, null, exception.GetType().Name + ": " + exception.Message, surface);
            return;
        }

        if (!TryParseJson(raw, out JsonElement value))
        {
            WriteResult(seq, "eval", false, null, "invalid script result", surface);
            return;
        }
        WriteResult(seq, "eval", true, value, null, surface);
    }

    private async Task ClickAsync(long seq, JsonElement root, SurfaceSnapshot surface)
    {
        string? selector = ReadString(root, "selector");
        if (string.IsNullOrEmpty(selector))
        {
            WriteResult(seq, "click", false, null, "click needs selector", surface);
            return;
        }

        // A DOM click only: no OS input ever reaches the page or the desktop.
        string selectorJson = JsonSerializer.Serialize(selector);
        string script =
            "(() => { const el = document.querySelector(" + selectorJson + "); " +
            "if (!el) return { ok: false, error: 'not found' }; " +
            "el.click(); return { ok: true }; })()";

        string raw;
        try
        {
            raw = await surface.Window.ExecuteScriptAsync(script);
        }
        catch (Exception exception)
        {
            WriteResult(seq, "click", false, null,
                exception.GetType().Name + ": " + exception.Message, surface);
            return;
        }

        if (!TryParseJson(raw, out JsonElement value) || value.ValueKind != JsonValueKind.Object)
        {
            WriteResult(seq, "click", false, null, "invalid click result", surface);
            return;
        }

        bool clicked = value.TryGetProperty("ok", out JsonElement ok) &&
                       ok.ValueKind == JsonValueKind.True;
        if (!clicked)
        {
            string error = ReadString(value, "error") ?? "not found";
            WriteResult(seq, "click", false, null, error, surface);
            return;
        }
        WriteResult(seq, "click", true, value, null, surface);
    }

    private async Task ScaleAsync(long seq, JsonElement root, SurfaceSnapshot surface)
    {
        if (!root.TryGetProperty("value", out JsonElement value) ||
            value.ValueKind != JsonValueKind.Number ||
            !value.TryGetDouble(out double scale) ||
            !IsProbeScale(scale))
        {
            WriteResult(seq, "scale", false, null,
                "scale needs value 1.0, 1.25, 1.5, 1.75 or 2.0", surface);
            return;
        }

        try
        {
            (bool relaidOut, long elapsed) =
                await _manager.SetScaleForTestAsync(surface.Id, scale);
            WriteResult(seq, "scale", relaidOut, new Dictionary<string, object?>
            {
                ["scale"] = scale,
                ["relaid_out"] = relaidOut,
                ["layout_ms"] = elapsed,
            }, relaidOut ? null : "the page did not report a layout within 2 s", surface);
        }
        catch (Exception exception)
        {
            WriteResult(seq, "scale", false, null,
                exception.GetType().Name + ": " + exception.Message, surface);
        }
    }

    private async Task CaptureAsync(long seq, JsonElement root, SurfaceSnapshot surface)
    {
        string? path = ReadString(root, "path");
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathRooted(path) ||
            !string.Equals(Path.GetExtension(path), ".png", StringComparison.OrdinalIgnoreCase))
        {
            WriteResult(seq, "capture", false, null,
                "capture needs an absolute .png path", surface);
            return;
        }

        try
        {
            string? directory = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(directory)) Directory.CreateDirectory(directory);
            (int width, int height, double scale) =
                await _manager.CaptureForTestAsync(surface.Id, path);
            WriteResult(seq, "capture", true, new Dictionary<string, object?>
            {
                ["width"] = width,
                ["height"] = height,
                ["scale"] = scale,
            }, null, surface);
        }
        catch (Exception exception)
        {
            WriteResult(seq, "capture", false, null,
                exception.GetType().Name + ": " + exception.Message, surface);
        }
    }

    private static bool IsProbeScale(double value) =>
        value is 1.0 or 1.25 or 1.5 or 1.75 or 2.0;

    private List<Dictionary<string, object?>> ListSurfaces()
    {
        var list = new List<Dictionary<string, object?>>();
        foreach (SurfaceSnapshot surface in _manager.Snapshots())
        {
            list.Add(new Dictionary<string, object?>
            {
                ["id"] = surface.Id,
                ["kind"] = KindName(surface.Kind),
                ["visible"] = Native.IsWindowVisible(surface.Window.Handle),
            });
        }
        return list;
    }

    private Dictionary<string, object?> Geometry(SurfaceSnapshot surface)
    {
        SurfaceWindow window = surface.Window;
        nint monitor = Native.MonitorForWindow(window.Handle);
        System.Drawing.Rectangle work = Native.MonitorWorkArea(monitor);
        return new Dictionary<string, object?>
        {
            ["window"] = WindowArray(window.Handle),
            ["placed"] = window.PlacedFrame is { } placed
                ? new[] { placed.X, placed.Y, placed.Width, placed.Height }
                : null,
            ["offscreen"] = window.ForceOffScreen,
            ["handoff_ready"] = window.LastHandoffReady,
            ["plate"] = PlateArray(window.LastPlate),
            ["scale"] = Round(window.LastScale),
            ["work_area"] = new[] { work.X, work.Y, work.Width, work.Height },
            ["dpi"] = Native.DpiForMonitor(monitor),
            ["floating"] = surface.Kind.IsFloating(),
            ["visible"] = Native.IsWindowVisible(window.Handle),
            ["exstyle"] = ExStyle(window.Handle),
        };
    }

    private void WriteEvent(string ev, SurfaceSnapshot surface) => WriteLine(EventLine(ev, surface));

    private void WriteResult(
        long? seq, string? op, bool ok, object? value, string? error, SurfaceSnapshot? surface)
    {
        Dictionary<string, object?> line = EventLine("result", surface);
        line["seq"] = seq;
        line["op"] = op;
        line["ok"] = ok;
        line["value"] = value;
        line["error"] = error;
        WriteLine(line);
    }

    private Dictionary<string, object?> EventLine(string ev, SurfaceSnapshot? surface)
    {
        SurfaceWindow? window = surface?.Window;
        return new Dictionary<string, object?>
        {
            ["t"] = _clock.ElapsedMilliseconds,
            ["ev"] = ev,
            ["id"] = surface?.Id,
            ["kind"] = surface is null ? null : KindName(surface.Kind),
            ["floating"] = surface is null ? null : surface.Kind.IsFloating(),
            ["visible"] = window is null ? null : Native.IsWindowVisible(window.Handle),
            ["window"] = window is null ? null : WindowArray(window.Handle),
            ["plate"] = window is null ? null : PlateArray(window.LastPlate),
            ["scale"] = window is null ? null : Round(window.LastScale),
            ["exstyle"] = window is null ? null : ExStyle(window.Handle),
            ["foreground_is_surface"] =
                window is not null && Native.GetForegroundWindow() == window.Handle,
        };
    }

    private void WriteLine(Dictionary<string, object?> line)
    {
        if (_disposed) return;
        string json = JsonSerializer.Serialize(line);
        lock (_writeLock)
        {
            if (_disposed) return;
            try
            {
                _writer.WriteLine(json);
                _writer.Flush();
            }
            catch (Exception exception) when (exception is IOException or ObjectDisposedException)
            {
                if (Interlocked.Exchange(ref _writeErrorLogged, 1) == 0)
                {
                    Console.Error.WriteLine("shell: probe-out write failed: " + exception.Message);
                }
            }
        }
    }

    /// <summary>Reads complete new lines since the previous poll; a partial tail waits for the next one.</summary>
    private List<string> ReadNewLines()
    {
        var lines = new List<string>();
        lock (_readLock)
        {
            if (_disposed) return lines;
            try
            {
                if (!File.Exists(_inPath)) return lines;
                using var stream = new FileStream(
                    _inPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                if (stream.Length < _offset)
                {
                    // The writer replaced the file: start over so no line is skipped.
                    _offset = 0;
                    _pending.SetLength(0);
                }
                if (stream.Length == _offset) return lines;

                stream.Seek(_offset, SeekOrigin.Begin);
                byte[] buffer = new byte[8192];
                int read;
                while ((read = stream.Read(buffer, 0, buffer.Length)) > 0)
                {
                    _offset += read;
                    _pending.Write(buffer, 0, read);
                }

                byte[] all = _pending.ToArray();
                int start = 0;
                for (int index = 0; index < all.Length; index++)
                {
                    if (all[index] != (byte)'\n') continue;
                    int length = index - start;
                    if (length > 0 && all[start + length - 1] == (byte)'\r') length--;
                    lines.Add(Encoding.UTF8.GetString(all, start, length));
                    start = index + 1;
                }
                _pending.SetLength(0);
                if (start < all.Length) _pending.Write(all, start, all.Length - start);
            }
            catch (IOException)
            {
                // The writer may be mid-append; the next tick reads it again.
            }
            catch (UnauthorizedAccessException)
            {
                // The file is not readable (yet); keep polling.
            }
            return lines;
        }
    }

    private static long? ReadSeq(JsonElement root)
    {
        if (!root.TryGetProperty("seq", out JsonElement seq) || seq.ValueKind != JsonValueKind.Number)
        {
            return null;
        }
        if (seq.TryGetInt64(out long value)) return value;
        if (seq.TryGetDouble(out double real) && real == Math.Floor(real) &&
            real >= long.MinValue && real <= long.MaxValue)
        {
            return (long)real;
        }
        return null;
    }

    private static string? ReadString(JsonElement element, string name) =>
        element.TryGetProperty(name, out JsonElement value) && value.ValueKind == JsonValueKind.String
            ? value.GetString()
            : null;

    private static bool TryParseJson(string raw, out JsonElement value)
    {
        value = default;
        try
        {
            using JsonDocument parsed = JsonDocument.Parse(raw);
            value = parsed.RootElement.Clone();
            return true;
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private static string KindName(SurfaceKind kind) => kind switch
    {
        SurfaceKind.Tab => "tab",
        SurfaceKind.Capsule => "capsule",
        SurfaceKind.Result => "result",
        SurfaceKind.Gate => "gate",
        SurfaceKind.Menu => "menu",
        SurfaceKind.Toast => "toast",
        SurfaceKind.Review => "review",
        SurfaceKind.Settings => "settings",
        SurfaceKind.Memory => "memory",
        SurfaceKind.Confirm => "confirm",
        SurfaceKind.Notice => "notice",
        SurfaceKind.Prediction => "prediction",
        SurfaceKind.Onboarding => "onboarding",
        _ => kind.ToString().ToLowerInvariant(),
    };

    private static int[]? WindowArray(nint handle) =>
        Native.GetWindowRect(handle, out Native.RECT rect)
            ? new[] { rect.Left, rect.Top, rect.Right - rect.Left, rect.Bottom - rect.Top }
            : null;

    private static double[] PlateArray(Plate plate) =>
        new[] { plate.X, plate.Y, plate.Width, plate.Height };

    private static double Round(double value) =>
        Math.Round(value, 3, MidpointRounding.AwayFromZero);

    private static string ExStyle(nint handle) =>
        "0x" + unchecked((uint)Native.GetWindowLongPtr(handle, Native.GWL_EXSTYLE).ToInt64())
            .ToString("X8", CultureInfo.InvariantCulture);

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _timer.Dispose();
        lock (_writeLock)
        {
            try
            {
                _writer.Flush();
                _writer.Dispose();
            }
            catch (Exception exception) when (exception is IOException or ObjectDisposedException)
            {
                Console.Error.WriteLine("shell: probe-out close failed: " + exception.Message);
            }
        }
        lock (_readLock)
        {
            _pending.Dispose();
        }
    }
}
