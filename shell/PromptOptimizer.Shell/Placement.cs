using System.Drawing;

namespace PromptOptimizer.Shell;

/// <summary>Contract 1.1.0 surfaces, split into the two window kinds.</summary>
internal enum SurfaceKind
{
    Tab,
    Capsule,
    Result,
    Gate,
    Menu,
    Toast,
    Review,
    Settings,
    Memory,
    Onboarding,
    Notice,
    Confirm,
    Prediction,
}

internal static class SurfaceKinds
{
    internal static bool TryParse(string? type, out SurfaceKind kind)
    {
        switch (type)
        {
            case "tab": kind = SurfaceKind.Tab; return true;
            case "capsule": kind = SurfaceKind.Capsule; return true;
            case "result": kind = SurfaceKind.Result; return true;
            case "gate": kind = SurfaceKind.Gate; return true;
            case "menu": kind = SurfaceKind.Menu; return true;
            case "toast": kind = SurfaceKind.Toast; return true;
            case "review": kind = SurfaceKind.Review; return true;
            case "settings": kind = SurfaceKind.Settings; return true;
            case "memory": kind = SurfaceKind.Memory; return true;
            case "onboarding": kind = SurfaceKind.Onboarding; return true;
            case "notice": kind = SurfaceKind.Notice; return true;
            case "confirm": kind = SurfaceKind.Confirm; return true;
            case "prediction": kind = SurfaceKind.Prediction; return true;
            default: kind = default; return false;
        }
    }

    /// <summary>
    /// FLOATING = composition-hosted, never activating: tab, capsule, result, gate, menu, toast.
    /// WINDOW = normal activatable top-level window: review, settings, memory, onboarding.
    /// </summary>
    internal static bool IsFloating(this SurfaceKind kind) =>
        kind is SurfaceKind.Tab or SurfaceKind.Capsule or SurfaceKind.Result or
                SurfaceKind.Gate or SurfaceKind.Menu or SurfaceKind.Toast or SurfaceKind.Notice or SurfaceKind.Prediction;

    internal static bool IsWindow(this SurfaceKind kind) => !kind.IsFloating();

    internal static readonly SurfaceKind[] FloatingKinds =
    [
        SurfaceKind.Result,
        SurfaceKind.Toast,
        SurfaceKind.Notice,
        SurfaceKind.Prediction,
        SurfaceKind.Gate,
        SurfaceKind.Menu,
        SurfaceKind.Tab,
        SurfaceKind.Capsule,
    ];
}

/// <summary>Physical-pixel field rectangle from the Python anchor (screen coordinates).</summary>
internal readonly record struct FieldRect(int X, int Y, int Width, int Height)
{
    internal int Right => X + Width;
    internal int Bottom => Y + Height;
    internal bool IsDegenerate => Width <= 0 || Height <= 0;
    internal Point Center => new(X + Width / 2, Y + Height / 2);
}

/// <summary>An anchor exactly as contract 1.0.0 defines it (physical screen pixels).</summary>
internal sealed record Anchor(string Mode, FieldRect FieldRect, string? Monitor, string? EntrySide = null);

/// <summary>Physical-pixel work area of one monitor.</summary>
internal readonly record struct WorkArea(int Left, int Top, int Width, int Height)
{
    internal int Right => Left + Width;
    internal int Bottom => Top + Height;
}

/// <summary>
/// Pure, Win32-free placement (M4.2 §4). All coordinates are physical pixels; <paramref name="scale"/>
/// is the effective DPI of the monitor divided by 96. The class performs no calls and is unit-tested
/// directly by the self-test.
/// </summary>
internal static class Placement
{
    internal const double GapDip = 8;
    internal const double MarginDip = 8;
    internal const double PointOffsetXDip = 10;
    internal const double PointOffsetYDip = 16;
    internal const double FlipThresholdDip = 420;

    internal readonly record struct Rect(int X, int Y, int Width, int Height);

    internal readonly record struct Result(Rect Rect, bool Above);

    internal enum NoticeFallback { None, Left, Above }

    internal static Rect NoticeFrame(Rect dock, WorkArea work, double scale, NoticeFallback fallback)
    {
        int margin = Round(MarginDip * scale);
        if (fallback == NoticeFallback.None ||
            dock.Width > work.Width - 2 * margin || dock.Height > work.Height - 2 * margin)
            return dock;

        int gap = Round(2 * GapDip * scale);
        // Leave one full notice width between the default and left fallback. A nearer
        // position can still leave the right-aligned buttons under the same obstruction.
        int x = fallback == NoticeFallback.Left ? dock.X - 2 * dock.Width : dock.X;
        int y = fallback == NoticeFallback.Above ? dock.Y - dock.Height - gap : dock.Y;
        return Clamp(x, y, dock.Width, dock.Height, work, margin);
    }

    internal static Result Compute(
        SurfaceKind kind,
        Anchor? anchor,
        double plateWidthPx,
        double plateHeightPx,
        WorkArea work,
        double scale)
    {
        if (!(scale > 0)) scale = 1;
        int width = Math.Max(0, Round(plateWidthPx));
        int height = Math.Max(0, Round(plateHeightPx));
        int margin = Round(MarginDip * scale);

        if (kind.IsWindow())
        {
            int maxWidth = Math.Max(0, work.Width - 2 * margin);
            int maxHeight = Math.Max(0, work.Height - 2 * margin);
            width = Math.Min(width, maxWidth);
            height = Math.Min(height, maxHeight);
            int x = work.Left + (work.Width - width) / 2;
            int y = work.Top + (work.Height - height) / 2;
            return new Result(Clamp(x, y, width, height, work, margin), false);
        }

        if (kind is SurfaceKind.Tab or SurfaceKind.Capsule)
        {
            if (anchor is { } chip)
            {
                if (chip.EntrySide is not null)
                {
                    // The incoming rect always describes the 22 DIP resting icon. Lock its
                    // centre for every animation frame, reserving vertical space only in
                    // placement math. The native region excludes all unrevealed actions.
                    int rest = Round(22 * scale);
                    int extra = Round(5 * scale);
                    var origin = Clamp(chip.FieldRect.X, chip.FieldRect.Y - extra,
                                       rest, rest + extra * 2, work, margin);
                    int left = origin.X + (chip.EntrySide == "left" ? rest - width : 0);
                    int full = Round(32 * scale);
                    int top = origin.Y + extra + Round((rest - full) / 2.0) + Round((full - height) / 2.0);
                    return new Result(Clamp(left, top, width, height, work, margin), false);
                }
                return new Result(Clamp(chip.FieldRect.X, chip.FieldRect.Y, width, height, work, margin), false);
            }
            // No anchor: dock to the bottom-right like a toast, so the surface stays on-screen.
            return new Result(Clamp(
                work.Right - margin - width, work.Bottom - margin - height, width, height, work, margin), false);
        }

        if (anchor is null)
        {
            // Toast without an anchor: bottom-right of the monitor under the cursor.
            return new Result(Clamp(
                work.Right - margin - width, work.Bottom - margin - height, width, height, work, margin), false);
        }

        FieldRect field = anchor.FieldRect;
        if (field.IsDegenerate)
        {
            // Docked mode: Python sends the cursor point. Offset like the Qt baseline, flip above when
            // the plate would cross the bottom of the work area.
            int offsetX = Round(PointOffsetXDip * scale);
            int offsetY = Round(PointOffsetYDip * scale);
            int x = field.X + offsetX;
            int y = field.Y + offsetY;
            bool above = y + height > work.Bottom - margin;
            if (above) y = field.Y - offsetY - height;
            return new Result(Clamp(x, y, width, height, work, margin), above);
        }

        int gap = Round(GapDip * scale);
        bool flip = work.Bottom - field.Bottom < FlipThresholdDip * scale;
        int anchorX = field.X;
        int anchorY = flip ? field.Y - gap - height : field.Bottom + gap;
        return new Result(Clamp(anchorX, anchorY, width, height, work, margin), flip);
    }

    /// <summary>
    /// Shifts the rectangle so it stays <paramref name="margin"/> inside the work area. Never mirrors.
    /// </summary>
    private static Rect Clamp(int x, int y, int width, int height, WorkArea work, int margin)
    {
        int left = work.Left + margin;
        int top = work.Top + margin;
        int right = work.Right - margin;
        int bottom = work.Bottom - margin;

        int clampedX = width >= right - left
            ? left
            : Math.Clamp(x, left, right - width);
        int clampedY = height >= bottom - top
            ? top
            : Math.Clamp(y, top, bottom - height);
        return new Rect(clampedX, clampedY, width, height);
    }

    private static int Round(double value) => (int)Math.Round(value, MidpointRounding.AwayFromZero);
}
