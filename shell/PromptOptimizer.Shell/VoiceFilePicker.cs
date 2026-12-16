using System.Text.Json;

namespace PromptOptimizer.Shell;

/// <summary>Grant just the explicitly chosen local data file, never a path sent by web content.</summary>
internal static class VoiceFilePicker
{
    internal static JsonElement? Choose(SurfaceWindow window, string id, JsonElement args, bool candidateVoice)
    {
        bool VoiceSurface() => candidateVoice
            ? window.Kind is SurfaceKind.Result or SurfaceKind.Review : window.Kind == SurfaceKind.Settings;
        bool Current() => !window.IsDisposed && !window.ForceOffScreen && VoiceSurface() &&
            window.SurfaceId == id && Native.IsWindowVisible(window.Handle);
        if (!Current() || args.TryGetProperty("source", out _) || !ReadString(args, "token", 128, out var token))
            return null;

        int index = 0;
        string? text = null, candidate = null, generation = null;
        if (candidateVoice)
        {
            if (!args.TryGetProperty("index", out var row) || row.ValueKind != JsonValueKind.Number ||
                !row.TryGetInt32(out index) || index is < 0 or > 5 ||
                !ReadString(args, "candidate_token", 128, out candidate) ||
                !ReadString(args, "generation_token", 128, out generation))
                return null;
        }
        else if (!args.TryGetProperty("text", out var draft) || draft.ValueKind != JsonValueKind.String)
            return null;
        else
            text = draft.GetString();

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
        object fields = candidateVoice
            ? new { command = "install", token, index, candidate_token = candidate, generation_token = generation, source = file }
            : new { command = "install", token, text, source = file };
        return JsonSerializer.SerializeToElement(new
        {
            jsonrpc = "2.0", contract_version = Contract.Version, method = "intent",
            @params = new { surface_id = id, name = candidateVoice ? "candidate_voice" : "voice_input", args = fields }
        });
    }

    private static bool ReadString(JsonElement args, string key, int maxLength, out string? value)
    {
        value = args.TryGetProperty(key, out var field) && field.ValueKind == JsonValueKind.String
            ? field.GetString() : null;
        return value is { Length: > 0 } && value.Length <= maxLength;
    }
}
