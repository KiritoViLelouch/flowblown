using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Win32;

namespace PromptOptimizer.Shell;

internal enum GlassStatus
{
    Active,
    ThemeOpaque,
    AppDisabled,
    HighContrast,
    WindowsDisabled,
    SystemRestricted,
    RenderFailed,
    Offscreen,
}

/// <summary>Apply a real per-HWND desktop material. The browser and its text remain fully opaque
/// except for the deliberately translucent surfaces painted over the system backdrop.</summary>
internal sealed class DesktopMaterial : IDisposable
{
    private const uint UseHostBackdropBrush = 17;
    private WindowsInterface? _target, _visual, _geometry;
    private nint _window;
    private (int Width, int Height, float Radius) _size;

    internal static GlassStatus Evaluate(string envelope, bool offscreen, Func<GlassStatus> readWindows,
                                         GlassStatus? probeFallback = null)
    {
        using var data = JsonDocument.Parse(envelope);
        var p = data.RootElement.GetProperty("params");
        if (p.GetProperty("theme").GetString() != "glass") return GlassStatus.ThemeOpaque;
        if (!p.GetProperty("transparency").GetBoolean()) return GlassStatus.AppDisabled;
        if (p.GetProperty("high_contrast").GetBoolean()) return GlassStatus.HighContrast;
        if (offscreen) return GlassStatus.Offscreen;
        GlassStatus windows = readWindows();
        return windows == GlassStatus.Active ? probeFallback ?? windows : windows;
    }

    internal static GlassStatus ReadWindowsStatus()
    {
        if (SystemInformation.HighContrast) return GlassStatus.HighContrast;
        if (!OperatingSystem.IsWindowsVersionAtLeast(10, 0, 22621) || SystemInformation.TerminalServerSession)
            return GlassStatus.SystemRestricted;
        try
        {
            const string path = @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
            object? transparency = Registry.GetValue(path, "EnableTransparency", null);
            if (transparency is 0) return GlassStatus.WindowsDisabled;
            return transparency is 1 &&
                   Native.GetSystemPowerStatus(out var power) && power.BatterySaver == 0 &&
                   Native.DwmIsCompositionEnabled(out var composed) == 0 && composed != 0
                ? GlassStatus.Active
                : GlassStatus.SystemRestricted;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            return GlassStatus.SystemRestricted;
        }
    }

    internal bool Apply(GlassDevice device, nint hwnd)
    {
        if (_target is not null) return true;
        try
        {
            var compositor = device.Compositor;
            int on = 1;
            if (Native.DwmSetWindowAttribute(hwnd, UseHostBackdropBrush, ref on, sizeof(int)) != 0) return false;
            _window = hwnd;
            using var desktop = compositor.DesktopTarget(hwnd);
            _target = desktop.Query("a1bea8ba-d726-4663-8129-6b5e7927ffa6"); // ICompositionTarget
            using var factory = compositor.Query("b403ca50-7f8c-4e83-985f-cc45060036d8"); // ICompositor
            using var sprite = factory.Create(22); // CreateSpriteVisual
            _visual = sprite.Query("117e202d-a859-4c89-873b-c2aa566788e3"); // IVisual
            using var factory3 = compositor.Query("c9dd8ef0-6eb1-4e3c-a658-675d9c64d4ab"); // ICompositor3
            using var backdrop = factory3.Create(6); // CreateHostBackdropBrush
            using var brush = backdrop.Query("ab0d7608-30c0-40e9-b568-b60a6bd1fb46"); // ICompositionBrush
            sprite.Set(7, brush); // ISpriteVisual.Brush
            using var factory5 = compositor.Query("48ea31ad-7fcd-4076-a79c-90cc4b852c9b");
            _geometry = factory5.Create(20); // CreateRoundedRectangleGeometry
            using var shape = _geometry.Query("e985217c-6a17-4207-abd8-5fd3dd612a9d"); // ICompositionGeometry
            using var factory6 = compositor.Query("7a38b2bd-cec8-4eeb-830f-d8d07aedebc3");
            using var clip = factory6.Create(6); // CreateGeometricClip
            clip.Set(7, shape); // ICompositionGeometricClip.Geometry
            using var clipBase = clip.Query("1ccd2a52-cfc7-4ace-9983-146bb8eb6a3c"); // ICompositionClip
            _visual.Set(15, clipBase); // IVisual.Clip
            _target.Set(7, _visual); // ICompositionTarget.Root
            return true;
        }
        catch (Exception error) when (Unavailable(error))
        {
            Console.Error.WriteLine($"shell: native glass unavailable (0x{error.HResult:X8})");
            Dispose();
            return false;
        }
    }

    private static bool Unavailable(Exception error) => error is COMException or NotSupportedException
        or EntryPointNotFoundException or DllNotFoundException or InvalidCastException or ArgumentException
        or UnauthorizedAccessException or InvalidOperationException or NotImplementedException;

    internal bool Resize(int width, int height, double radius)
    {
        if (_visual is null || _geometry is null || width <= 0 || height <= 0) return true;
        float corner = Math.Clamp((float)radius, 0, Math.Min(width,height)/2f);
        if (_size == (width, height, corner)) return true;
        try
        {
            _geometry.SetVector(11, width, height); // ICompositionRoundedRectangleGeometry.Size
            _geometry.SetVector(7, corner, corner); // CornerRadius
            _visual.SetVector(36, width, height); // IVisual.Size
            _size = (width, height, corner);
            return true;
        }
        catch (Exception error) when (Unavailable(error))
        {
            Dispose();
            return false;
        }
    }

    public void Dispose()
    {
        try { _target?.Set(7, null); }
        catch (Exception error) when (Unavailable(error)) { }
        _geometry?.Dispose();
        _visual?.Dispose();
        _target?.Dispose();
        _target = _geometry = _visual = null;
        _size = default;
        if (_window != 0)
        {
            int off = 0;
            Native.DwmSetWindowAttribute(_window, UseHostBackdropBrush, ref off, sizeof(int));
            _window = 0;
        }
    }
}

internal static partial class Native
{
    [StructLayout(LayoutKind.Sequential)]
    internal struct PowerStatus
    {
        internal byte Line, Battery, Percent, BatterySaver;
        internal uint Lifetime, FullLifetime;
    }

    [LibraryImport("kernel32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    internal static partial bool GetSystemPowerStatus(out PowerStatus status);

    [LibraryImport("dwmapi.dll")]
    internal static partial int DwmIsCompositionEnabled(out int enabled);
}
