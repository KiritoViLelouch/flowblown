using System.Text.Json;

namespace PromptOptimizer.Shell;

/// <summary>Grant just the explicitly chosen local data file, never a path sent by web content.</summary>
internal static class VoiceFilePicker
{
    internal static JsonElement? Choose(SurfaceWindow window, string id, JsonElement args)
    {
        bool Current() => !window.IsDisposed && !window.ForceOffScreen &&
            window.Kind == SurfaceKind.Settings && window.SurfaceId == id && Native.IsWindowVisible(window.Handle);
        if (!Current() || args.TryGetProperty("source", out _) ||
            !args.TryGetProperty("token", out var token) || token.ValueKind != JsonValueKind.String ||
            !args.TryGetProperty("text", out var text) || text.ValueKind != JsonValueKind.String)
            return null;

        using var selector = new OpenFileDialog
        {
            Title = "FlowBlown · 选择离线语音包 / Choose local voice pack",
            Multiselect = false, CheckFileExists = true, CheckPathExists = true,
            RestoreDirectory = true, AddToRecent = false, DereferenceLinks = false,
            Filter = "FlowBlown Voice (*.zip, *.bin)|*.zip;*.bin"
        };
        if (selector.ShowDialog(window) != DialogResult.OK || !Current()) return null;
        string file = selector.FileName;
        if (file.Length > 4096 || !Path.IsPathFullyQualified(file) ||
            file.StartsWith(@"\\", StringComparison.Ordinal)) return null;
        return JsonSerializer.SerializeToElement(new
        {
            jsonrpc = "2.0", contract_version = Contract.Version, method = "intent",
            @params = new
            {
                surface_id = id, name = "voice_input",
                args = new { command = "install", token = token.GetString(), text = text.GetString(), source = file }
            }
        });
    }
}
