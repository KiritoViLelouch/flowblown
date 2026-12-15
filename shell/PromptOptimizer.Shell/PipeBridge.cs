using System.IO.Pipes;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;

namespace PromptOptimizer.Shell;

internal sealed class FrameTooLargeException : Exception
{
    internal FrameTooLargeException() : base("frame exceeds 1 MiB") { }
}

/// <summary>
/// One named-pipe server instance (the shell is the server), restricted to the current user.
/// </summary>
internal sealed class PipeServer : IDisposable
{
    private readonly string _name;
    private readonly TaskCompletionSource _listening = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private NamedPipeServerStream? _pipe;

    internal PipeServer(string name) => _name = name;

    internal Task Listening => _listening.Task;

    internal void Start()
    {
        SecurityIdentifier? user = WindowsIdentity.GetCurrent().User;
        if (user is null) throw new InvalidOperationException("the current user SID is unavailable");

        var security = new PipeSecurity();
        security.SetOwner(user);
        // Drop inherited ACEs: only this user can connect.
        security.SetAccessRuleProtection(isProtected: true, preserveInheritance: false);
        security.AddAccessRule(new PipeAccessRule(user, PipeAccessRights.FullControl, AccessControlType.Allow));

        _pipe = NamedPipeServerStreamAcl.Create(
            _name,
            PipeDirection.InOut,
            maxNumberOfServerInstances: 1,
            PipeTransmissionMode.Byte,
            PipeOptions.Asynchronous,
            inBufferSize: 64 * 1024,
            outBufferSize: 64 * 1024,
            security);
        _listening.TrySetResult();
    }

    internal Task WaitForConnectionAsync(CancellationToken cancellationToken) =>
        _pipe?.WaitForConnectionAsync(cancellationToken) ?? throw new InvalidOperationException("pipe was not started");

    internal NamedPipeServerStream ConnectedPipe =>
        _pipe ?? throw new InvalidOperationException("pipe was not started");

    public void Dispose()
    {
        _pipe?.Dispose();
        _pipe = null;
    }
}

/// <summary>
/// UTF-8 NDJSON framing, one JSON-RPC envelope per line, maximum 1 MiB per line.
/// Strict UTF-8 decoding and bounded accumulation make malformed input fail closed.
/// </summary>
internal sealed class PipeConnection : IDisposable
{
    private static readonly UTF8Encoding StrictUtf8 = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    private readonly Stream _stream;
    private readonly bool _ownsStream;
    private readonly byte[] _buffer = new byte[16 * 1024];
    private readonly MemoryStream _line = new();
    private readonly SemaphoreSlim _writeLock = new(1, 1);
    private int _start;
    private int _end;
    private bool _eof;
    private bool _disposed;

    internal PipeConnection(Stream stream, bool ownsStream)
    {
        _stream = stream;
        _ownsStream = ownsStream;
    }

    /// <summary>Returns the next line without its terminator, or null on a clean EOF.</summary>
    internal async Task<string?> ReadLineAsync(CancellationToken cancellationToken)
    {
        while (true)
        {
            int newline = Array.IndexOf(_buffer, (byte)'\n', _start, _end - _start);
            if (newline >= 0)
            {
                int count = newline - _start;
                if (_line.Length + count > Contract.MaxLineBytes + 1) throw new FrameTooLargeException();
                _line.Write(_buffer, _start, count);
                _start = newline + 1;
                return FinishLine();
            }

            if (_end > _start)
            {
                _line.Write(_buffer, _start, _end - _start);
                _start = 0;
                _end = 0;
            }
            if (_line.Length > Contract.MaxLineBytes + 1) throw new FrameTooLargeException();
            if (_eof)
            {
                // A partial final frame is a disconnect, not a command. It is never dispatched.
                _line.SetLength(0);
                return null;
            }

            int read = await _stream.ReadAsync(_buffer.AsMemory(), cancellationToken);
            if (read == 0)
            {
                _eof = true;
                continue;
            }
            _start = 0;
            _end = read;
        }
    }

    private string FinishLine()
    {
        byte[] bytes = _line.ToArray();
        _line.SetLength(0);
        int length = bytes.Length;
        if (length > 0 && bytes[length - 1] == (byte)'\r') length--;
        if (length > Contract.MaxLineBytes) throw new FrameTooLargeException();
        return StrictUtf8.GetString(bytes, 0, length);
    }

    internal async Task WriteLineAsync(string json, CancellationToken cancellationToken)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(json + "\n");
        await _writeLock.WaitAsync(cancellationToken);
        try
        {
            await _stream.WriteAsync(bytes, cancellationToken);
            await _stream.FlushAsync(cancellationToken);
        }
        finally
        {
            _writeLock.Release();
        }
    }

    /// <summary>Best effort: let the pipe buffer drain before a fail-closed close.</summary>
    internal void Drain()
    {
        try
        {
            if (_stream is NamedPipeServerStream { IsConnected: true } pipe) pipe.WaitForPipeDrain();
        }
        catch (IOException)
        {
            // The client already went away; closing still fails closed.
        }
        catch (ObjectDisposedException)
        {
            // Same.
        }
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _writeLock.Dispose();
        if (_ownsStream) _stream.Dispose();
    }
}
