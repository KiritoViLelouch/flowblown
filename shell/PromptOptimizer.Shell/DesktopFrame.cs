using System.Drawing;
using System.Text.Json;

namespace PromptOptimizer.Shell;

/// <summary>Frame choices belong to one open settings or result session, never to a pooled HWND.
/// The compact result and the editable review can retain different sizes and positions.</summary>
internal sealed class DesktopFrame
{
    internal readonly record struct Choice(Point Origin, Size? Size);
    private readonly Dictionary<SurfaceKind, Choice> _choices = new();
    private Gesture? _gesture;

    private sealed record Gesture(string Id, string Edge, double X, double Y, double Scale, Placement.Rect Start,
                                  Point? Origin = null);

    private static SurfaceKind Key(SurfaceKind kind) =>
        kind == SurfaceKind.Memory ? SurfaceKind.Settings : kind;

    internal Choice? For(SurfaceKind kind) =>
        _choices.TryGetValue(Key(kind), out var choice) ? choice : null;

    internal void Follow(SurfaceKind from, SurfaceKind to)
    {
        _gesture = null;
        if (For(from) is { } last && For(to) is null)
            _choices[Key(to)] = new Choice(last.Origin, null);
    }

    internal void Cancel() => _gesture = null;

    internal static Size Minimum(SurfaceKind kind, double scale)
    {
        var (width, height) = kind switch
        {
            SurfaceKind.Result => (340, 240),
            SurfaceKind.Review => (800, 510),
            _ => (880, 600)
        };
        return new Size((int)Math.Ceiling(width * scale), (int)Math.Ceiling(height * scale));
    }

    internal static Placement.Rect Fit(Choice choice, Placement.Rect natural, WorkArea work)
    {
        var size = choice.Size ?? new Size(natural.Width, natural.Height);
        int width = Math.Min(size.Width, work.Width), height = Math.Min(size.Height, work.Height);
        // Keep all controls reachable, including after unplugging a monitor.
        return new Placement.Rect(Math.Clamp(choice.Origin.X, work.Left, work.Right - width),
                                  Math.Clamp(choice.Origin.Y, work.Top, work.Bottom - height), width, height);
    }

    internal bool Input(SurfaceWindow window, JsonElement value, ref WorkArea work)
    {
        if (window.SurfaceId is not { } id || window.IsExpanded || window.ForceOffScreen ||
            !Native.IsWindowVisible(window.Handle) || !value.TryGetProperty("id", out var target) ||
            target.ValueKind != JsonValueKind.String || target.GetString() != id ||
            !value.TryGetProperty("phase", out var phase) || phase.ValueKind != JsonValueKind.String ||
            !Number(value, "x", out var x) || !Number(value, "y", out var y)) return false;

        string? step = phase.GetString();
        if (step == "start")
        {
            if (!value.TryGetProperty("edge", out var name) || name.ValueKind != JsonValueKind.String ||
                name.GetString() is not ("move" or "n" or "s" or "w" or "e" or "nw" or "ne" or "sw" or "se"))
                return false;
            _gesture = null;
            if (window is FloatingSurfaceWindow floating)
            {
                if (floating.LeftDown is { } point)
                    _gesture = new Gesture(id, name.GetString()!, point.X, point.Y, 1, window.LastFrame);
            }
            else
            {
                // screenX/Y are Windows screen coordinates in DIPs, independent of the
                // page zoom or a rasterization-scale override on this WebView.
                var dpi = Native.GetDpiForWindow(window.Handle);
                double scale = dpi > 0 ? dpi / 96.0 : window.LastScale;
                var frame = window.LastFrame;
                string edge = name.GetString()!;
                Point? origin = null;
                if (edge != "move" && window is NormalSurfaceWindow normal &&
                    Number(value, "workLeft", out var left) && Number(value, "workTop", out var top) &&
                    value.TryGetProperty("sequence", out var sequence) && sequence.ValueKind == JsonValueKind.Number &&
                    sequence.TryGetInt32(out int token))
                {
                    // Use the physical work area as a common reference. CSS client
                    // sizes are rounded up and can accumulate an error on each resize.
                    var area = Screen.FromHandle(window.Handle).WorkingArea;
                    var point = new Point(area.Left + (int)Math.Round((x - left) * scale),
                                          area.Top + (int)Math.Round((y - top) * scale));
                    var bounds = new Rectangle(frame.X, frame.Y, frame.Width, frame.Height);
                    bounds.Inflate(2, 2);
                    if (bounds.Contains(point) && normal.BeginSizing(edge, token)) origin = point;
                }
                _gesture = new Gesture(id, edge, x, y, scale, frame, origin);
            }
            return false;
        }
        if (window is FloatingSurfaceWindow) return false;
        if (window is NormalSurfaceWindow { Sizing: true } sizing)
        {
            // The child loses capture on handoff. A very quick click can already
            // have a final WebView pointerup in flight when capture is acquired.
            if (step != "end") return false;
            sizing.EndSizing();
        }
        if (step == "cancel") { Cancel(); return false; }
        if (step is not ("move" or "end")) return false;
        return Move(window, x, y, step == "end", ref work, fromPage: true);
    }

    internal bool Move(SurfaceWindow window, double x, double y, bool end, ref WorkArea work, bool fromPage = false)
    {
        var drag = _gesture;
        if (end) _gesture = null;
        if (drag is null || drag.Id != window.SurfaceId) return false;
        var start = drag.Start;
        int dx, dy;
        if (!fromPage && drag.Origin is { } p)
        {
            dx = (int)x - p.X;
            dy = (int)y - p.Y;
        }
        else
        {
            dx = (int)Math.Round((x - drag.X) * drag.Scale);
            dy = (int)Math.Round((y - drag.Y) * drag.Scale);
        }
        if (dx == 0 && dy == 0 && window.LastFrame == start) return false;
        Choice next;
        if (drag.Edge == "move")
        {
            var point = new Point(start.X + dx, start.Y + dy);
            var screen = Native.MonitorForPoint(point.X + start.Width / 2, point.Y + start.Height / 2);
            var area = Native.MonitorWorkArea(screen);
            work = new WorkArea(area.Left, area.Top, area.Width, area.Height);
            next = new Choice(point, For(window.Kind)?.Size);
        }
        else
        {
            Size minimum = Minimum(window.Kind, window.LastScale);
            int left = start.X, top = start.Y, right = left + start.Width, bottom = top + start.Height;
            int minWidth = Math.Min(minimum.Width, work.Width);
            int minHeight = Math.Min(minimum.Height, work.Height);
            if (drag.Edge.Contains('w')) left = Math.Max(work.Left, Math.Min(left + dx, right - minWidth));
            if (drag.Edge.Contains('e')) right = Math.Min(work.Right, Math.Max(right + dx, left + minWidth));
            if (drag.Edge.Contains('n')) top = Math.Max(work.Top, Math.Min(top + dy, bottom - minHeight));
            if (drag.Edge.Contains('s')) bottom = Math.Min(work.Bottom, Math.Max(bottom + dy, top + minHeight));
            next = new Choice(new Point(left, top), new Size(right - left, bottom - top));
        }
        _choices[Key(window.Kind)] = next;
        return true;
    }

    private static bool Number(JsonElement root, string name, out double value)
    {
        value = 0;
        return root.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.Number &&
               item.TryGetDouble(out value) && Math.Abs(value) < 1000000;
    }

    // Both WebView2 child HWNDs and the composition controller deliver trusted pointer events.
    // Capture on the persistent document, so even a streamed plate replacement cannot lose a drag.
    // No system-wide mouse hooks, activation, synthetic keystrokes or modal Win32 move loop.
    internal const string Script = """
        (() => {
          const html = () => document.documentElement;
          document.addEventListener('DOMContentLoaded', () => html().classList.add('po-frame'), {once:true});
          const plate = () => document.querySelector('#surface > :is(.win,.rwin,.result).po-live');
          let drag, sequence = 0;
          function hit(e) {
            const p = plate();
            if (!p || html().classList.contains('po-maximized')) return '';
            const r = p.getBoundingClientRect(), x = e.clientX - r.x, y = e.clientY - r.y;
            if (x < 0 || x > r.width || y < 0 || y > r.height) return '';
            const mx = Math.min(x, r.width-x), my = Math.min(y, r.height-y);
            const corner = mx < 13 && my < 13;
            const h = mx < 5 || corner ? (x < r.width/2 ? 'w' : 'e') : '';
            const v = my < 5 || corner ? (y < r.height/2 ? 'n' : 's') : '';
            if (v || h) return v+h;
            if (!e.target.closest('.titlebar,.rwin-head,.result-head') ||
                e.target.closest('button,input,textarea,select,label,a,summary,.seg,.winctl,[contenteditable],[data-act],[role=button],[role=combobox]')) return '';
            return 'move';
          }
          const post = (phase, e) => chrome.webview.postMessage({po_shell:'frame', id:drag.id,
              phase, edge:drag.edge, x:e.screenX, y:e.screenY, ...drag.grip});
          function cursor(edge) {
            const next = edge && edge !== 'move' ? edge+'-resize' : '';
            if (html().style.getPropertyValue('--po-cursor') !== next) {
              html().style.setProperty('--po-cursor', next);
              html().classList.toggle('po-edge', !!next);
            }
          }
          document.addEventListener('pointerdown', e => {
            if (!e.isTrusted || e.button !== 0 || !e.isPrimary) return;
            const edge = hit(e);
            if (!edge) return;
            e.preventDefault();
            e.stopImmediatePropagation();
            drag = {id:plate().dataset.surface, pointer:e.pointerId, edge};
            if (edge !== 'move' && e.pointerType === 'mouse') {
              drag.grip = {sequence:++sequence, workLeft:screen.availLeft, workTop:screen.availTop};
            }
            html().setPointerCapture(e.pointerId);
            cursor(edge);
            post('start', e);
          }, true);
          document.addEventListener('pointermove', e => {
            if (!e.isTrusted || !e.isPrimary) return;
            if (!drag) { cursor(hit(e)); return; }
            if (drag.pointer !== e.pointerId) return;
            if (!(e.buttons & 1)) { finish('cancel',e); return; }
            e.preventDefault();
            post('move', e);
          }, true);
          function finish(phase,e) {
            if (!e.isTrusted || !drag || drag.pointer !== e.pointerId) return;
            post(phase,e);
            drag = null;
            cursor('');
          }
          document.addEventListener('pointerup', e => finish('end',e), true);
          document.addEventListener('pointercancel', e => finish('cancel',e), true);
          document.addEventListener('lostpointercapture', e => finish('cancel',e), true);
          document.addEventListener('pointerleave', () => { if (!drag) cursor(''); });
          function clearGrip() {
            const prior = drag;
            drag = null;
            cursor('');
            if (prior && html().hasPointerCapture(prior.pointer)) html().releasePointerCapture(prior.pointer);
          }
          window.addEventListener('po-grip-release', e => {
            if (drag?.grip && drag.grip.sequence === e.detail) clearGrip();
          });
          chrome.webview.addEventListener('message', ({data}) => {
            if (data?.method === 'surface.hide' || data?.method === 'surface.show') clearGrip();
          });
        })();
        """;
}
