using System.Runtime.InteropServices;

namespace PromptOptimizer.Shell;

/// <summary>One UI-thread Windows.UI.Composition compositor. Keep the existing DirectComposition
/// web visual and attach only the material as a non-topmost desktop target.</summary>
internal sealed partial class GlassDevice : IDisposable
{
    private WindowsInterface? _dispatcher;
    private WindowsInterface? _compositor;
    private bool _initialized;

    internal WindowsInterface Compositor
    {
        get
        {
            if (_compositor is not null) return _compositor;
            if (!_initialized)
            {
                Marshal.ThrowExceptionForHR(RoInitialize(0)); // RO_INIT_SINGLETHREADED
                _initialized = true;
            }
            if (_dispatcher is null)
            {
                // DQTYPE_THREAD_CURRENT, DQTAT_COM_NONE. WinForms owns the STA message loop.
                Marshal.ThrowExceptionForHR(CreateDispatcherQueueController(new QueueOptions(12, 2, 0), out var queue));
                _dispatcher = new WindowsInterface(queue);
            }
            const string name = "Windows.UI.Composition.Compositor";
            Marshal.ThrowExceptionForHR(WindowsCreateString(name, name.Length, out var hstring));
            try
            {
                Marshal.ThrowExceptionForHR(RoActivateInstance(hstring, out var compositor));
                _compositor = new WindowsInterface(compositor);
                return _compositor;
            }
            finally { WindowsDeleteString(hstring); }
        }
    }

    public void Dispose()
    {
        _compositor?.Dispose();
        _compositor = null;
        if (_dispatcher is not null)
        {
            try { _dispatcher.Create(7).Dispose(); } // IDispatcherQueueController.ShutdownQueueAsync
            catch (COMException) { }
            _dispatcher.Dispose();
            _dispatcher = null;
        }
        if (_initialized) RoUninitialize();
        _initialized = false;
    }

    [StructLayout(LayoutKind.Sequential)]
    private readonly record struct QueueOptions(int Size, int ThreadType, int ApartmentType);

    [LibraryImport("CoreMessaging.dll")]
    private static partial int CreateDispatcherQueueController(QueueOptions options, out nint controller);

    [LibraryImport("combase.dll")]
    private static partial int RoInitialize(int type);

    [LibraryImport("combase.dll")]
    private static partial void RoUninitialize();

    [LibraryImport("combase.dll", StringMarshalling = StringMarshalling.Utf16)]
    private static partial int WindowsCreateString(string value, int length, out nint hstring);

    [LibraryImport("combase.dll")]
    private static partial int WindowsDeleteString(nint hstring);

    [LibraryImport("combase.dll")]
    private static partial int RoActivateInstance(nint hstring, out nint instance);
}

/// <summary>Narrow projection of the published x64 WinRT ABI. IIDs and method order from
/// Windows.UI.winmd (IInspectable methods occupy slots 0–5) and windows.ui.composition.interop.h.
/// Each instance owns one reference. No SDK runtime or WinAppSDK packaging dependency.</summary>
internal sealed unsafe class WindowsInterface(nint pointer) : IDisposable
{
    private nint _pointer = pointer != 0 ? pointer : throw new COMException("Null composition object");
    private nint Method(int slot) => (*(nint**)_pointer)[slot];

    internal WindowsInterface Query(string iid)
    {
        Guid id = new(iid);
        Marshal.ThrowExceptionForHR(Marshal.QueryInterface(_pointer, in id, out nint result));
        return new WindowsInterface(result);
    }

    internal WindowsInterface Create(int slot)
    {
        nint result;
        Marshal.ThrowExceptionForHR(((delegate* unmanaged[Stdcall]<nint, nint*, int>)Method(slot))(_pointer, &result));
        return new WindowsInterface(result);
    }

    internal WindowsInterface DesktopTarget(nint hwnd)
    {
        // ICompositorDesktopInterop derives directly from IUnknown.
        using var interop = Query("29e691fa-4567-4dca-b319-d0f207eb6807");
        nint target;
        Marshal.ThrowExceptionForHR(((delegate* unmanaged[Stdcall]<nint, nint, int, nint*, int>)interop.Method(3))
            (interop._pointer, hwnd, 0, &target));
        return new WindowsInterface(target);
    }

    internal void Set(int slot, WindowsInterface? value) =>
        Marshal.ThrowExceptionForHR(((delegate* unmanaged[Stdcall]<nint, nint, int>)Method(slot))
            (_pointer, value?._pointer ?? 0));

    [StructLayout(LayoutKind.Sequential)]
    private readonly record struct Vector(float X, float Y);

    internal void SetVector(int slot, float x, float y) =>
        Marshal.ThrowExceptionForHR(((delegate* unmanaged[Stdcall]<nint, Vector, int>)Method(slot))
            (_pointer, new Vector(x, y)));

    public void Dispose()
    {
        nint pointer = Interlocked.Exchange(ref _pointer, 0);
        if (pointer != 0) Marshal.Release(pointer);
    }
}
