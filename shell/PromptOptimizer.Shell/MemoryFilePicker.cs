using System.Text.Json;

namespace PromptOptimizer.Shell;

/// <summary>Only an explicit local dialog selection can grant a path to a memory action.</summary>
internal static class MemoryFilePicker
{
    internal static bool Allows(SurfaceKind surface, string? operation) => operation == "portrait_export"
        ? surface == SurfaceKind.Memory
        : surface == SurfaceKind.Settings && operation is ("file" or "directory" or "legacy" or "export" or "backup");

    internal static JsonElement? Choose(SurfaceWindow window, string id, JsonElement args)
    {
        if (window.ForceOffScreen || window.SurfaceId != id ||
            !Native.IsWindowVisible(window.Handle) || args.ValueKind != JsonValueKind.Object ||
            args.TryGetProperty("path", out _) || !args.TryGetProperty("kind", out var operation) ||
            operation.ValueKind != JsonValueKind.String) return null;
        var kind = operation.GetString();
        if (kind is null || kind == "legacy" || !Allows(window.Kind, kind)) return null;
        if (!Flag(args, "attested", out var attested) || !Flag(args, "generalize", out var generalize) ||
            !Flag(args, "local_time", out var local_time)) return null;
        var path = SelectPath(window, kind);
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path) ||
            path.StartsWith(@"\\", StringComparison.Ordinal) || path.Length > 4096 ||
            !Native.IsWindowVisible(window.Handle) || window.SurfaceId != id ||
            !Allows(window.Kind, kind)) return null;
        if (kind == "portrait_export" && new DriveInfo(Path.GetPathRoot(path)!).DriveType == DriveType.Network)
            return null;
        // Reconstruct the envelope from an allow-list. No raw path ever comes from the page.
        return JsonSerializer.SerializeToElement(new
        {
            jsonrpc = "2.0", contract_version = Contract.Version, method = "intent",
            @params = new
            {
                surface_id = id, name = "memory_file",
                args = new { kind, attested, generalize, local_time, path }
            }
        });
    }

    private static bool Flag(JsonElement args, string name, out bool flag)
    {
        flag = false;
        if (!args.TryGetProperty(name, out var value) ||
            value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) return false;
        flag = value.GetBoolean();
        return true;
    }

    private static string? SelectPath(Form owner, string kind)
    {
        if (kind == "directory")
        {
            using var folder = new FolderBrowserDialog { ShowNewFolderButton = false, AddToRecent = false };
            return folder.ShowDialog(owner) == DialogResult.OK ? folder.SelectedPath : null;
        }

        using FileDialog dialog = kind == "file"
            ? new OpenFileDialog { Multiselect = false, CheckFileExists = true,
                                   Filter = "JSON, JSONL|*.json;*.jsonl" }
            : new SaveFileDialog { DefaultExt = kind == "backup" ? "db" : "json",
                                   Filter = kind == "backup" ? "SQLite|*.db" : "JSON|*.json" };
        dialog.AddToRecent = false;
        dialog.RestoreDirectory = true;
        dialog.CheckPathExists = true;
        return dialog.ShowDialog(owner) == DialogResult.OK ? dialog.FileName : null;
    }
}
