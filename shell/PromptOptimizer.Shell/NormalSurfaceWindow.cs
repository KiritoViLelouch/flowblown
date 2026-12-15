using System.Drawing;
using Microsoft.Web.WebView2.Core;

namespace PromptOptimizer.Shell;

/// <summary>
/// WINDOW kind: a normal, activatable top-level window with an HWND-hosted CoreWebView2Controller.
/// Keyboard focus and IME work (review, settings, memory, onboarding), the taskbar shows a button, and
/// DWM rounds the frameless popup. The kit's <c>.titlebar</c> is a drag region.
/// </summary>
internal sealed class NormalSurfaceWindow : SurfaceWindow
{
    private CoreWebView2Controller? _controller;
    private bool _dwmCorners;
    private bool _expanded;
    private int? _sizing;
    internal bool Sizing => _sizing.HasValue;
    internal event Action<SurfaceWindow, Point, bool>? SizeMotion;
    internal event Action<SurfaceWindow>? SizeCancelled;
    private (Placement.Rect Frame, Plate Plate, double Scale, double Width, double Height) _normal;

    internal NormalSurfaceWindow(string webRoot, bool forceOffScreen)
        : base(SurfaceKind.Settings, webRoot, forceOffScreen)
    {
        // Frameless top-level window: DWM gets to round its corners (Windows 11).
        int preference = Native.DWMWCP_ROUND;
        _dwmCorners = Native.DwmSetWindowAttribute(
            Handle, Native.DWMWA_WINDOW_CORNER_PREFERENCE, ref preference, sizeof(int)) == 0;
    }

    internal bool DwmCornersApplied => _dwmCorners;

    internal bool NonClientRegionSupport => _controller?.CoreWebView2?.Settings.IsNonClientRegionSupportEnabled ?? false;

    internal bool UsesHwndController => _controller is not null;

    internal override bool IsExpanded => _expanded;

    protected override int BaseExtendedStyle =>
        Native.WS_EX_APPWINDOW | (ForceOffScreen ? 0 : Native.WS_EX_NOREDIRECTIONBITMAP);

    protected override IEnumerable<string> ExtraDocumentScripts => [DragScript];

    protected override async Task<CoreWebView2> CreateWebViewAsync(CoreWebView2Environment environment)
    {
        var options = InitialBackground(environment);
        _controller = options is null ? await environment.CreateCoreWebView2ControllerAsync(Handle)
                                      : await environment.CreateCoreWebView2ControllerAsync(Handle, options);
        _controller.DefaultBackgroundColor = ForceOffScreen ? Color.White : Color.Transparent;
        // Bounds are the layout viewport in DIP; the physical size follows RasterizationScale.
        _controller.BoundsMode = CoreWebView2BoundsMode.UseRasterizationScale;
        // The design pages are authored at 1440x1000 CSS px. Start there so viewport-sized content is
        // measured correctly; the first applied frame then sizes the window to the plate.
        _controller.Bounds = new Rectangle(0, 0, 1440, 1000);
        return _controller.CoreWebView2;
    }

    // At large desktop text scales a full kit window can be larger than the work area.
    // Preserve the layout viewport but fit the visible plate. Never crop the footer.
    internal override void ApplyFrame(Placement.Rect frame, Plate plate, double scale,
                                      double viewportWidthDip, double viewportHeightDip)
    {
        if (_expanded)
        {
            var work = Screen.FromHandle(Handle).WorkingArea;
            var full = new Placement.Rect(work.X, work.Y, work.Width, work.Height);
            double zoom = Fit(full, _normal.Plate, scale);
            if (_controller is not null) _controller.ZoomFactor = zoom;
            base.ApplyFrame(full, new Plate(0, 0, work.Width / scale / zoom, work.Height / scale / zoom, 0),
                            scale, Math.Floor(work.Width / scale), Math.Floor(work.Height / scale));
            return;
        }
        _normal = (frame, plate, scale, viewportWidthDip, viewportHeightDip);
        if (!ForceOffScreen && _controller is not null) _controller.ZoomFactor = Fit(frame, plate, scale);
        base.ApplyFrame(frame, plate, scale, viewportWidthDip, viewportHeightDip);
    }

    private static double Fit(Placement.Rect frame, Plate plate, double scale)
    {
        if (plate.Width <= 0 || plate.Height <= 0 || scale <= 0) return 1;
        double fit = Math.Min(frame.Width / (plate.Width * scale), frame.Height / (plate.Height * scale));
        return fit >= 0.998 ? 1 : Math.Max(.25, fit);
    }

    protected override void ToggleSize()
    {
        if (_normal.Plate.Width <= 0) return;
        _expanded = !_expanded;
        _ = ExecuteScriptAsync(_expanded ? "document.documentElement.classList.add('po-maximized')"
                                         : "document.documentElement.classList.remove('po-maximized')");
        ApplyFrame(_normal.Frame, _normal.Plate, _normal.Scale, _normal.Width, _normal.Height);
    }

    // The WebView child can stop forwarding moves after the first outward step
    // crosses its client edge. Capture only a trusted primary mouse resize here.
    // Title dragging, controls, touch, text selection and IME stay in the WebView.
    internal bool BeginSizing(string edge, int sequence)
    {
        Capture = true;
        if (!Capture) return false;
        _sizing = sequence;
        Cursor = edge switch
        {
            "n" or "s" => Cursors.SizeNS,
            "w" or "e" => Cursors.SizeWE,
            "nw" or "se" => Cursors.SizeNWSE,
            _ => Cursors.SizeNESW,
        };
        return true;
    }

    internal void EndSizing()
    {
        if (_sizing is not { } sequence) return;
        _sizing = null;
        if (Capture) Capture = false;
        Cursor = Cursors.Default;
        // The browser may never see pointerup after the HWND takes capture.
        // Retire only the originating grip, even when a second drag starts quickly.
        if (_controller is not null && !Disposing)
            _ = ExecuteScriptAsync($"window.dispatchEvent(new CustomEvent('po-grip-release',{{detail:{sequence}}}))");
    }

    protected override void OnMouseCaptureChanged(EventArgs e)
    {
        base.OnMouseCaptureChanged(e);
        if (!Sizing || Capture) return;
        EndSizing();
        SizeCancelled?.Invoke(this);
    }

    protected override void WndProc(ref Message message)
    {
        if (Sizing && message.Msg is Native.WM_MOUSEMOVE or Native.WM_LBUTTONUP)
        {
            bool end = message.Msg == Native.WM_LBUTTONUP;
            if (!end && (message.WParam.ToInt64() & 1) == 0)
            {
                EndSizing();
                SizeCancelled?.Invoke(this);
                return;
            }
            long xy = message.LParam.ToInt64();
            var at = PointToScreen(new Point((short)(xy & 0xffff), (short)((xy >> 16) & 0xffff)));
            if (end) EndSizing();
            SizeMotion?.Invoke(this, at, end);
            return;
        }
        base.WndProc(ref message);
    }

    internal override void HideSurface()
    {
        EndSizing();
        base.HideSurface();
        if (_expanded)
        {
            _expanded = false;
            _ = ExecuteScriptAsync("document.documentElement.classList.remove('po-maximized')");
        }
    }

    protected override void ApplyViewport(Rectangle boundsDip, double scale)
    {
        if (_controller is null) return;
        _controller.Bounds = boundsDip;
        _controller.NotifyParentWindowPositionChanged();
    }

    protected override void ApplyRasterizationScaleForTest(double scale)
    {
        if (_controller is null) return;
        _controller.ShouldDetectMonitorScaleChanges = false;
        _controller.RasterizationScale = scale;
    }

    /// <summary>Window surfaces use the same design layout viewport; the window itself is sized to the plate.</summary>
    protected override Rectangle ComputeViewport(
        Plate plate, double scale, double viewportWidthDip, double viewportHeightDip, Placement.Rect frame) =>
        new(
            (int)-Math.Floor(plate.X), (int)-Math.Floor(plate.Y),
            (int)Math.Ceiling(viewportWidthDip), (int)Math.Ceiling(viewportHeightDip));

    protected override void MoveFocusProgrammatic() =>
        _controller?.MoveFocus(CoreWebView2MoveFocusReason.Programmatic);

    protected override void OnShown()
    {
        if (_controller is not null) _controller.IsVisible = true;
    }

    protected override void CloseController()
    {
        if (_controller is null) return;
        try
        {
            _controller.Close();
        }
        finally
        {
            _controller = null;
        }
    }
}
