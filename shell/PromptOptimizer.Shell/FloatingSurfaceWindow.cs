using System.Drawing;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;

namespace PromptOptimizer.Shell;

/// <summary>
/// FLOATING kind: composition-hosted, never-activating, topmost popup. It keeps every M4.0 guarantee
/// (WS_EX_NOACTIVATE | TOOLWINDOW | TOPMOST, MA_NOACTIVATE, SW_SHOWNOACTIVATE) and adds the per-plate
/// window region so pixels outside the rounded plate are click-through.
/// </summary>
internal sealed class FloatingSurfaceWindow : SurfaceWindow
{
    private CompositionHost? _composition;
    private CoreWebView2CompositionController? _controller;
    internal Point? LeftDown { get; private set; }
    internal event Action<SurfaceWindow, Point, bool>? PointerMotion;

    internal FloatingSurfaceWindow(string webRoot, bool forceOffScreen)
        : base(SurfaceKind.Result, webRoot, forceOffScreen)
    {
    }

    protected override int BaseExtendedStyle =>
        Native.WS_EX_NOACTIVATE | Native.WS_EX_TOOLWINDOW |
        Native.WS_EX_TOPMOST | Native.WS_EX_NOREDIRECTIONBITMAP;

    protected override async Task<CoreWebView2> CreateWebViewAsync(CoreWebView2Environment environment)
    {
        _composition = new CompositionHost(Handle);
        var options = InitialBackground(environment);
        _controller = options is null ? await environment.CreateCoreWebView2CompositionControllerAsync(Handle)
                                      : await environment.CreateCoreWebView2CompositionControllerAsync(Handle, options);
        _controller.RootVisualTarget = _composition.WebViewVisualTarget;
        _composition.Commit();
        // Test-only off-screen mode uses the same opaque white page backdrop the reference screenshot
        // composites onto; Chromium keeps LCD text and translucent dots match. Production stays
        // transparent so the desktop shows through outside the plate.
        _controller.DefaultBackgroundColor = ForceOffScreen ? Color.White : Color.Transparent;
        // Bounds are the layout viewport in DIP; the physical size follows RasterizationScale.
        _controller.BoundsMode = CoreWebView2BoundsMode.UseRasterizationScale;
        _controller.ShouldDetectMonitorScaleChanges = true;
        _controller.CursorChanged += OnCursorChanged;
        return _controller.CoreWebView2;
    }

    // One stationary composition target for the entry. WebView2 and DWM can present
    // different animation frames on the same refresh. Moving the HWND every time the
    // left edge changes would move a late browser frame (and its sparkle) sideways.
    // Only the visible pill has a Win32 region, including during the transition.
    private Rectangle? _entryRegion;
    // Reserve host width for the expanded capsule without clipping.
    private const int EntryWidth = 288, EntryHeight = 32;

    internal void SetEntryRegion(string? side, Placement.Rect frame, double scale)
    {
        _entryRegion = null;
        if (side is null || ForceOffScreen) return;
        int width = (int)Math.Round(EntryWidth * scale);
        int height = (int)Math.Round(EntryHeight * scale);
        _entryRegion = new Rectangle(side == "left" ? width - frame.Width : 0,
            (int)Math.Round((height - frame.Height) / 2.0, MidpointRounding.AwayFromZero),
            frame.Width, frame.Height);
    }

    internal override void ApplyFrame(Placement.Rect frame, Plate plate, double scale,
                                      double viewportWidthDip, double viewportHeightDip)
    {
        if (_entryRegion is { } region)
        {
            frame = new Placement.Rect(frame.X - region.X, frame.Y - region.Y,
                (int)Math.Round(EntryWidth * scale), (int)Math.Round(EntryHeight * scale));
        }
        base.ApplyFrame(frame, plate, scale, viewportWidthDip, viewportHeightDip);
    }

    protected override Rectangle ComputeViewport(Plate plate, double scale, double width,
                                                  double height, Placement.Rect frame) =>
        _entryRegion is not null ? new Rectangle(0, 0, EntryWidth, EntryHeight)
                                 : base.ComputeViewport(plate, scale, width, height, frame);

    protected override void ApplyViewport(Rectangle boundsDip, double scale)
    {
        if (_controller is null) return;
        _controller.RasterizationScale = scale;
        _controller.Bounds = boundsDip;
        _controller.NotifyParentWindowPositionChanged();
    }

    protected override void ApplyRasterizationScaleForTest(double scale)
    {
        if (_controller is null) return;
        _controller.ShouldDetectMonitorScaleChanges = false;
        _controller.RasterizationScale = scale;
    }

    protected override void OnShown()
    {
        if (_controller is not null) _controller.IsVisible = true;
    }

    // Only this page's rendered controls are inspected. The offset and scale below match
    // the physical hit coordinates used to forward mouse input to the controller.
    internal async Task<PointF[]?> ReadNoticeButtonsAsync(string id)
    {
        string script = $$"""
            (() => {
              const panel = document.querySelector('#surface')?.firstElementChild;
              if (panel?.dataset.surface !== {{JsonSerializer.Serialize(id)}}) return null;
              return Array.from(panel.querySelectorAll('button[data-act]:enabled'))
                .filter(button => button.checkVisibility())
                .map(button => {
                  const b = button.getBoundingClientRect();
                  return [b.left + b.width / 2, b.top + b.height / 2];
                });
            })()
            """;
        try
        {
            string json = await ExecuteScriptAsync(script).WaitAsync(TimeSpan.FromMilliseconds(200));
            return JsonSerializer.Deserialize<float[][]>(json)?
                .Where(point => point.Length == 2)
                .Select(point => new PointF(point[0], point[1])).ToArray();
        }
        catch (Exception exception) when (exception is TimeoutException or COMException or JsonException)
        {
            return null;
        }
    }

    internal bool NoticeButtonsReachable(PointF[] buttons)
    {
        foreach (PointF button in buttons)
        {
            int x = (int)Math.Round((ViewportBounds.X + button.X) * LastScale, MidpointRounding.AwayFromZero);
            int y = (int)Math.Round((ViewportBounds.Y + button.Y) * LastScale, MidpointRounding.AwayFromZero);
            if (x < 0 || x >= LastFrame.Width || y < 0 || y >= LastFrame.Height) return false;
            nint hit = Native.WindowFromPoint(new Native.POINT { X = LastFrame.X + x, Y = LastFrame.Y + y });
            if (hit != Handle && (hit == 0 || !Native.IsChild(Handle, hit))) return false;
        }
        return true;
    }

    /// <summary>Rounded window region: pixels outside the plate are not part of the window at all.</summary>
    protected override void ApplyRegion(int width, int height, double radiusDip, double scale)
    {
        if (width <= 0 || height <= 0) return;
        var rect = _entryRegion ?? new Rectangle(0, 0, width, height);
        int radius = (int)Math.Round(radiusDip * scale, MidpointRounding.AwayFromZero);
        radius = Math.Clamp(radius, 0, Math.Min(rect.Width, rect.Height) / 2);

        nint region = radius > 0
            ? Native.CreateRoundRectRgn(rect.Left, rect.Top, rect.Right + 1, rect.Bottom + 1, radius * 2, radius * 2)
            : Native.CreateRectRgn(rect.Left, rect.Top, rect.Right, rect.Bottom);
        if (region != 0 && Native.SetWindowRgn(Handle, region, true) != 0) return;
        if (region != 0) Native.DeleteObject(region);
        if (_entryRegion is null) return;
        HideSurface();
        throw new InvalidOperationException("Failed to restrict the entry hit area");
    }

    // Capture on the existing NOACTIVATE HWND. Keep Chromium out of the button
    // sequence so ending a drag can never synthesize an open/optimize click.
    private Point? _dotDown;
    private Point _dotStart;
    private bool _dotDragging, _dotRight;
    internal event Action<FloatingSurfaceWindow, string, Point>? DotGesture;
    internal Point DotOrigin => new(LastFrame.X + (_entryRegion?.X ?? 0),
                                    LastFrame.Y + (_entryRegion?.Y ?? 0));

    internal void CancelDotGesture()
    {
        if (_dotDown is null) return;
        _dotDown = null;
        _dotDragging = _dotRight = false;
        if (Capture) Capture = false;
    }

    protected override void OnMouseCaptureChanged(EventArgs e)
    {
        base.OnMouseCaptureChanged(e);
        if (Capture || _dotDown is null) return;
        bool moved = _dotDragging;
        CancelDotGesture();
        if (moved) DotGesture?.Invoke(this, "move_dot", DotOrigin);
    }

    private bool DotPointer(ref Message message)
    {
        int id = message.Msg;
        if (id is not (Native.WM_LBUTTONDOWN or Native.WM_LBUTTONUP or
                       Native.WM_RBUTTONDOWN or Native.WM_RBUTTONUP or Native.WM_MOUSEMOVE))
            return false;
        long l = message.LParam.ToInt64();
        var at = PointToScreen(new Point((short)l, (short)(l >> 16)));
        if (id is Native.WM_LBUTTONDOWN or Native.WM_RBUTTONDOWN)
        {
            if (_dotDown is not null) { CancelDotGesture(); return true; }
            _dotStart = DotOrigin;
            _dotDown = at;
            _dotRight = id == Native.WM_RBUTTONDOWN;
            _dotDragging = false;
            Capture = true;
            return true;
        }
        if (_dotDown is not { } start) return id != Native.WM_MOUSEMOVE;
        bool end = id != Native.WM_MOUSEMOVE;
        if (end && _dotRight != (id == Native.WM_RBUTTONUP)) { CancelDotGesture(); return true; }
        int dx = at.X - start.X, dy = at.Y - start.Y;
        int threshold = Math.Max(4, (int)Math.Round(4 * LastScale));
        if (Math.Max(Math.Abs(dx), Math.Abs(dy)) >= threshold) _dotDragging = true;
        if (_dotDragging && !_dotRight)
            DotGesture?.Invoke(this, "motion", new Point(_dotStart.X + dx, _dotStart.Y + dy));
        if (end && _dotDown is not null)
        {
            bool moved = _dotDragging, right = _dotRight;
            CancelDotGesture();
            if (!moved) DotGesture?.Invoke(this, right ? "shortcut_sheet" : "open_capsule", at);
            else if (!right) DotGesture?.Invoke(this, "move_dot", DotOrigin);
        }
        return true;
    }

    protected override bool ForwardPointer(ref Message message)
    {
        if (_controller is null) return false;
        if (Kind == SurfaceKind.Tab && DotPointer(ref message))
        {
            message.Result = 0;
            return true;
        }

        CoreWebView2MouseEventKind kind;
        switch (message.Msg)
        {
            case Native.WM_MOUSEMOVE:
                kind = CoreWebView2MouseEventKind.Move;
                break;
            // Win32 sends DBLCLK in place of the second DOWN on a double-click.
            case Native.WM_LBUTTONDBLCLK when Kind == SurfaceKind.Result:
            case Native.WM_LBUTTONDOWN:
                kind = message.Msg == Native.WM_LBUTTONDBLCLK
                    ? CoreWebView2MouseEventKind.LeftButtonDoubleClick
                    : CoreWebView2MouseEventKind.LeftButtonDown;
                Capture = true;
                break;
            case Native.WM_LBUTTONUP:
                kind = CoreWebView2MouseEventKind.LeftButtonUp;
                Capture = false;
                break;
            case Native.WM_RBUTTONDOWN:
                kind = CoreWebView2MouseEventKind.RightButtonDown;
                break;
            case Native.WM_RBUTTONUP:
                kind = CoreWebView2MouseEventKind.RightButtonUp;
                break;
            case Native.WM_MOUSEWHEEL:
                kind = CoreWebView2MouseEventKind.Wheel;
                break;
            case Native.WM_MOUSELEAVE:
                kind = CoreWebView2MouseEventKind.Leave;
                ResetMouseTracking();
                break;
            default:
                return false;
        }

        long lParam = message.LParam.ToInt64();
        long wParam = message.WParam.ToInt64();
        var point = new Point((short)(lParam & 0xFFFF), (short)((lParam >> 16) & 0xFFFF));
        if (Kind == SurfaceKind.Result)
        {
            // Chromium's composition controller may coalesce identical client positions as
            // the window follows the pointer. Keep exact physical coordinates for the drag.
            if (kind is CoreWebView2MouseEventKind.LeftButtonDown or CoreWebView2MouseEventKind.LeftButtonDoubleClick)
                LeftDown = PointToScreen(point);
            if (LeftDown.HasValue && message.Msg is Native.WM_MOUSEMOVE or Native.WM_LBUTTONUP)
            {
                bool end = message.Msg == Native.WM_LBUTTONUP || (wParam & 1) == 0;
                PointerMotion?.Invoke(this, PointToScreen(point), end);
                if (end) LeftDown = null;
            }
        }
        uint mouseData = 0;
        if (message.Msg == Native.WM_MOUSEWHEEL)
        {
            point = PointToClient(point);
            mouseData = (uint)(short)((wParam >> 16) & 0xFFFF);
        }
        if (kind == CoreWebView2MouseEventKind.Leave) point = Point.Empty;
        if (message.Msg == Native.WM_MOUSEMOVE) TrackMouse();

        // SendMouseInput takes physical client pixels of the WebView; WebView2 applies the
        // rasterization scale itself (measured on the real 175 % display, P0 2026-12-11: dividing
        // here scaled every click twice). The viewport is offset by ViewportBounds (DIP) so the
        // plate's top-left lands at the window's (0,0).
        double scale = LastScale > 0 ? LastScale : 1;
        var client = kind == CoreWebView2MouseEventKind.Leave
            ? Point.Empty
            : new Point(
                (int)Math.Round(point.X - ViewportBounds.X * scale, MidpointRounding.AwayFromZero),
                (int)Math.Round(point.Y - ViewportBounds.Y * scale, MidpointRounding.AwayFromZero));

        _controller.SendMouseInput(
            kind, (CoreWebView2MouseEventVirtualKeys)(wParam & 0xFFFF), mouseData, client);
        message.Result = 0;
        return true;
    }

    private void OnCursorChanged(object? sender, object args)
    {
        if (_controller is not null) Cursor = new Cursor(_controller.Cursor);
    }

    internal override void HideSurface()
    {
        CancelDotGesture();
        LeftDown = null;
        if (Capture) Capture = false;
        base.HideSurface();
    }

    protected override void CloseController()
    {
        if (_controller is null) return;
        _controller.CursorChanged -= OnCursorChanged;
        try
        {
            _controller.Close();
        }
        finally
        {
            _controller = null;
        }
        _composition?.Dispose();
        _composition = null;
    }
}
