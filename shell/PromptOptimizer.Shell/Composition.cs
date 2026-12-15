using System.Drawing;
using Windows.Win32;
using Windows.Win32.Foundation;
using Windows.Win32.Graphics.DirectComposition;

namespace PromptOptimizer.Shell;

/// <summary>
/// DirectComposition tree for WebView2 visual hosting: target -> root -> webview visual (+ rounded clip).
/// Composition hosting is what lets the top-level window answer WM_MOUSEACTIVATE with MA_NOACTIVATE.
/// </summary>
internal sealed class CompositionHost : IDisposable
{
    private readonly IDCompositionDesktopDevice _device;
    private readonly IDCompositionTarget _target;
    private readonly IDCompositionVisual2 _root;
    private readonly IDCompositionVisual2 _web;
    private readonly IDCompositionRectangleClip _clip;
    private bool _disposed;

    internal object WebViewVisualTarget => _web;

    internal unsafe CompositionHost(nint hwnd)
    {
        Guid iid = typeof(IDCompositionDesktopDevice).GUID;
        PInvoke.DCompositionCreateDevice2(null, &iid, out object created).ThrowOnFailure();
        _device = (IDCompositionDesktopDevice)created;
        _device.CreateTargetForHwnd((HWND)hwnd, true, out _target);
        _device.CreateVisual(out _root);
        _device.CreateVisual(out _web);
        _root.AddVisual(_web, false, null);
        _target.SetRoot(_root);
        _device.CreateRectangleClip(out _clip);
        _device.Commit();
    }

    /// <summary>
    /// Publishes the tree after WebView2 attached its content to <see cref="WebViewVisualTarget"/>.
    /// Without this commit DWM never shows the hosted page: the window is visible and hit-testable
    /// but draws nothing (P0, 2026-12-11).
    /// </summary>
    internal void Commit() => _device.Commit();

    internal void Clip(Rectangle panel, float radius)
    {
        _clip.SetLeft(panel.Left);
        _clip.SetTop(panel.Top);
        _clip.SetRight(panel.Right);
        _clip.SetBottom(panel.Bottom);
        _clip.SetTopLeftRadiusX(radius);
        _clip.SetTopLeftRadiusY(radius);
        _clip.SetTopRightRadiusX(radius);
        _clip.SetTopRightRadiusY(radius);
        _clip.SetBottomLeftRadiusX(radius);
        _clip.SetBottomLeftRadiusY(radius);
        _clip.SetBottomRightRadiusX(radius);
        _clip.SetBottomRightRadiusY(radius);
        _web.SetClip(_clip);
        _device.Commit();
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        try
        {
            _target.SetRoot(null);
            _device.Commit();
        }
        catch (Exception)
        {
            // The window is going away; releasing the tree is best effort.
        }
    }
}
