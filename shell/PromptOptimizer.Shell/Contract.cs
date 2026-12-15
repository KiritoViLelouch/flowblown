using System.Text.Json;
using System.Text.Json.Nodes;

namespace PromptOptimizer.Shell;

internal enum AppearanceAction
{
    Refresh,
    OpenWindowsColors,
}

/// <summary>
/// PO 2.4 M3 contract 1.1.0, shell side. The shell only understands the listed commands; every other
/// frame fails closed. Validation is deliberately strict and never guesses.
/// </summary>
internal static class Contract
{
    internal const string Version = "1.1.0";
    internal const int MaxLineBytes = 1024 * 1024;
    internal const int InvalidRequest = -32600;

    private static readonly HashSet<string> Commands = new(StringComparer.Ordinal)
    {
        "surface.show",
        "surface.update",
        "surface.hide",
        "surface.activate",
        "theme.set",
        "locale.set",
    };

    private static readonly HashSet<string> SurfaceTypes = new(StringComparer.Ordinal)
    {
        "toast", "gate", "result", "menu", "tab", "capsule",
        "review", "settings", "memory", "onboarding", "notice", "confirm", "prediction",
    };

    private static readonly HashSet<string> AnchorModes = new(StringComparer.Ordinal)
    {
        "field", "margin", "docked",
    };

    private static readonly HashSet<string> HideReasons = new(StringComparer.Ordinal)
    {
        "dismissed", "obstructed", "replaced", "expired", "disconnected",
    };

    private static readonly HashSet<string> Themes = new(StringComparer.Ordinal)
    {
        "dark", "light", "glass",
    };

    private static readonly HashSet<string> GlassPresets = new(StringComparer.Ordinal)
    {
        "frosted", "liquid", "clear",
    };

    internal static string ReadyEnvelope(string shellVersion, string webViewVersion) =>
        JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["jsonrpc"] = "2.0",
            ["contract_version"] = Version,
            ["method"] = "shell.ready",
            ["params"] = new Dictionary<string, object?>
            {
                ["versions"] = new Dictionary<string, object?>
                {
                    ["shell"] = shellVersion,
                    ["webview"] = webViewVersion,
                },
            },
        });

    internal static string ErrorEnvelope(JsonElement? id, string message)
    {
        string idJson = id is { } value ? value.GetRawText() : "null";
        string text = JsonSerializer.Serialize(Limit(message));
        return "{\"jsonrpc\":\"2.0\",\"contract_version\":\"" + Version + "\",\"id\":" +
               idJson + ",\"error\":{\"code\":" + InvalidRequest + ",\"message\":" + text + "}}";
    }

    internal static string ClosedEnvelope(JsonElement id) =>
        JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["jsonrpc"] = "2.0",
            ["contract_version"] = Version,
            ["method"] = "surface.closed",
            ["params"] = new Dictionary<string, object?> { ["id"] = id },
        });

    internal static string ClosedEnvelope(string id, long sourceWindow, string? sourceActivation)
    {
        var parameters = new Dictionary<string, object?> { ["id"] = id };
        if (sourceActivation is not null)
        {
            parameters["source_window"] = sourceWindow;
            parameters["source_activation"] = sourceActivation;
        }
        return JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["jsonrpc"] = "2.0",
            ["contract_version"] = Version,
            ["method"] = "surface.closed",
            ["params"] = parameters,
        });
    }

    internal static string FocusChangedEnvelope(string id, bool focused, long window, long other, bool presented,
                                                string? activation = null)
    {
        var parameters = new Dictionary<string, object?> { ["id"] = id, ["focused"] = focused };
        if (window != 0)
        {
            parameters["window"] = window;
            parameters["other"] = other;
            parameters["presented"] = presented;
        }
        if (activation is not null) parameters["activation"] = activation;
        return JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["jsonrpc"] = "2.0",
            ["contract_version"] = Version,
            ["method"] = "surface.focus_changed",
            ["params"] = parameters,
        });
    }

    internal static string DisplayChangedEnvelope(string monitor, uint dpi) =>
        JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["jsonrpc"] = "2.0",
            ["contract_version"] = Version,
            ["method"] = "display.changed",
            ["params"] = new Dictionary<string, object?>
            {
                ["monitor"] = monitor,
                ["dpi"] = dpi,
            },
        });

    /// <summary>
    /// The pipe carries the application preference. A WebView receives the effective material
    /// of its own HWND, together with the preference and the reason for any fallback.
    /// </summary>
    internal static string ApplyMaterialStatus(string line, GlassStatus status)
    {
        JsonNode envelope = JsonNode.Parse(line)!;
        JsonNode parameters = envelope["params"]!;
        parameters["transparency_requested"] = parameters["transparency"]!.GetValue<bool>();
        parameters["transparency"] = status == GlassStatus.Active;
        parameters["transparency_reason"] = JsonNamingPolicy.SnakeCaseLower.ConvertName(status.ToString());
        return envelope.ToJsonString();
    }

    /// <summary>Shell-only appearance actions carry no arguments, paths or URIs.</summary>
    internal static bool TryReadAppearanceAction(JsonElement data, string? currentId, out AppearanceAction action)
    {
        action = default;
        if (currentId is null || data.ValueKind != JsonValueKind.Object || data.EnumerateObject().Count() != 3 ||
            !data.TryGetProperty("po_shell", out var marker) || marker.ValueKind != JsonValueKind.String ||
            marker.GetString() != "appearance" ||
            !data.TryGetProperty("id", out var id) || id.ValueKind != JsonValueKind.String ||
            id.GetString() != currentId ||
            !data.TryGetProperty("action", out var name) || name.ValueKind != JsonValueKind.String)
            return false;
        switch (name.GetString())
        {
            case "refresh":
                action = AppearanceAction.Refresh;
                return true;
            case "open_windows_colors":
                action = AppearanceAction.OpenWindowsColors;
                return true;
            default:
                return false;
        }
    }

    /// <summary>Shell-internal layout report from the injected observer; never forwarded to the pipe.</summary>
    internal static bool TryReadLayout(string json, out Plate plate)
    {
        plate = default;
        JsonDocument parsed;
        try
        {
            parsed = JsonDocument.Parse(json);
        }
        catch (JsonException)
        {
            return false;
        }

        using (parsed)
        {
            JsonElement root = parsed.RootElement;
            if (root.ValueKind != JsonValueKind.Object ||
                !root.TryGetProperty("po_shell", out JsonElement marker) ||
                marker.ValueKind != JsonValueKind.String ||
                marker.GetString() != "layout")
            {
                return false;
            }
            if (!root.TryGetProperty("plate", out JsonElement array) ||
                array.ValueKind != JsonValueKind.Array ||
                array.GetArrayLength() != 4)
            {
                return true;
            }
            Span<double> numbers = stackalloc double[4];
            int index = 0;
            foreach (JsonElement item in array.EnumerateArray())
            {
                if (item.ValueKind != JsonValueKind.Number || !item.TryGetDouble(out numbers[index]))
                {
                    return true;
                }
                index++;
            }
            double radius = 0;
            if (root.TryGetProperty("radius", out JsonElement radiusElement) &&
                radiusElement.ValueKind == JsonValueKind.Number)
            {
                radiusElement.TryGetDouble(out radius);
            }
            plate = new Plate(numbers[0], numbers[1], numbers[2], numbers[3], radius);
            return true;
        }
    }

    internal static Anchor? ReadAnchor(JsonElement parameters)
    {
        if (parameters.ValueKind != JsonValueKind.Object ||
            !parameters.TryGetProperty("anchor", out JsonElement anchor) ||
            anchor.ValueKind != JsonValueKind.Object)
        {
            return null;
        }

        string mode = anchor.TryGetProperty("mode", out JsonElement modeElement) &&
                      modeElement.ValueKind == JsonValueKind.String
            ? modeElement.GetString() ?? "field"
            : "field";

        FieldRect rect = default;
        bool haveRect = false;
        if (anchor.TryGetProperty("field_rect", out JsonElement field) &&
            field.ValueKind == JsonValueKind.Array &&
            field.GetArrayLength() == 4)
        {
            Span<int> numbers = stackalloc int[4];
            int index = 0;
            bool valid = true;
            foreach (JsonElement item in field.EnumerateArray())
            {
                if (item.ValueKind != JsonValueKind.Number || !item.TryGetInt32(out numbers[index]))
                {
                    valid = false;
                    break;
                }
                index++;
            }
            // Contract rects are [left, top, right, bottom] in physical screen pixels (Win32 RECT,
            // as the Python core produces them; a point anchor is [x, y, x, y]).
            if (valid && numbers[2] >= numbers[0] && numbers[3] >= numbers[1])
            {
                rect = new FieldRect(numbers[0], numbers[1], numbers[2] - numbers[0], numbers[3] - numbers[1]);
                haveRect = true;
            }
        }

        // No usable rect: place as if there were no anchor rather than at the screen origin.
        if (!haveRect) return null;

        string? monitor = null;
        if (anchor.TryGetProperty("monitor", out JsonElement monitorElement))
        {
            monitor = monitorElement.ValueKind switch
            {
                JsonValueKind.String => monitorElement.GetString(),
                JsonValueKind.Number => monitorElement.GetRawText(),
                _ => null,
            };
        }
        string? side = parameters.TryGetProperty("view_model", out var view) &&
            view.ValueKind == JsonValueKind.Object && view.TryGetProperty("entry_side", out var sideValue) &&
            sideValue.ValueKind == JsonValueKind.String && sideValue.GetString() is "left" or "right"
                ? sideValue.GetString() : null;
        return new Anchor(mode, rect, monitor, side);
    }


    /// <summary>Reads the parameters object of an already validated command.</summary>
    internal static JsonElement Params(JsonElement root) =>
        root.TryGetProperty("params", out var p) && p.ValueKind == JsonValueKind.Object ? p : default;

    internal static JsonElement? OptionalId(JsonElement root)
    {
        if (!root.TryGetProperty("id", out var id)) return null;
        return id.ValueKind is JsonValueKind.String or JsonValueKind.Number or JsonValueKind.Null ? id : null;
    }

    /// <summary>
    /// Returns null and a live document on success; otherwise returns the fail-closed reason.
    /// The caller owns <paramref name="document"/> on success.
    /// </summary>
    internal static string? Validate(string line, out JsonDocument? document, out JsonElement id)
    {
        document = null;
        id = default;
        JsonDocument parsed;
        try
        {
            parsed = JsonDocument.Parse(line);
        }
        catch (JsonException)
        {
            return "invalid JSON";
        }

        JsonElement root = parsed.RootElement;
        if (root.ValueKind != JsonValueKind.Object)
        {
            parsed.Dispose();
            return "envelope must be a JSON object";
        }
        if (HasDuplicateField(root))
        {
            parsed.Dispose();
            return "duplicate JSON field";
        }
        if (!root.TryGetProperty("jsonrpc", out var jsonrpc) ||
            jsonrpc.ValueKind != JsonValueKind.String ||
            jsonrpc.GetString() != "2.0")
        {
            parsed.Dispose();
            return "jsonrpc must be \"2.0\"";
        }
        if (!root.TryGetProperty("contract_version", out var contract) ||
            contract.ValueKind != JsonValueKind.String)
        {
            parsed.Dispose();
            return "contract_version is missing";
        }
        string? version = contract.GetString();
        if (version is not (Version or "1.0.0"))
        {
            parsed.Dispose();
            return "contract_version mismatch: " + (version ?? "null");
        }
        if (!root.TryGetProperty("method", out var method) ||
            method.ValueKind != JsonValueKind.String)
        {
            parsed.Dispose();
            return "method is missing";
        }
        string? name = method.GetString();
        if (name is null || !Commands.Contains(name))
        {
            parsed.Dispose();
            return "unknown method: " + (name ?? "null");
        }
        string? paramsError = ValidateParams(name, root);
        if (paramsError is not null)
        {
            parsed.Dispose();
            return paramsError;
        }
        if (root.TryGetProperty("id", out var idElement))
        {
            if (idElement.ValueKind is not (JsonValueKind.String or JsonValueKind.Number or JsonValueKind.Null))
            {
                parsed.Dispose();
                return "invalid envelope id";
            }
            id = idElement.Clone();
        }

        document = parsed;
        return null;
    }

    /// <summary>
    /// The page may only send intent envelopes back. Anything else is dropped and logged by the shell.
    /// </summary>
    internal static bool TryReadIntent(string json, out string? compact)
    {
        compact = null;
        JsonDocument parsed;
        try
        {
            parsed = JsonDocument.Parse(json);
        }
        catch (JsonException)
        {
            return false;
        }

        using (parsed)
        {
            JsonElement root = parsed.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return false;
            if (root.TryGetProperty("source_window", out _) || root.TryGetProperty("source_activation", out _)) return false;
            if (!root.TryGetProperty("jsonrpc", out var rpc) ||
                rpc.ValueKind != JsonValueKind.String || rpc.GetString() != "2.0") return false;
            if (!root.TryGetProperty("contract_version", out var contract) ||
                contract.ValueKind != JsonValueKind.String || contract.GetString() is not (Version or "1.0.0")) return false;
            if (!root.TryGetProperty("method", out var method) ||
                method.ValueKind != JsonValueKind.String || method.GetString() != "intent") return false;
            if (!root.TryGetProperty("params", out var parameters) ||
                parameters.ValueKind != JsonValueKind.Object) return false;

            string raw = root.GetRawText();
            if (raw.Contains('\n') || raw.Contains('\r')) return false;
            compact = raw;
            return true;
        }
    }

    /// <summary>Minimal, strict parameter validation for the five commands (contract 1.1.0).</summary>
    private static string? ValidateParams(string method, JsonElement root)
    {
        if (!root.TryGetProperty("params", out JsonElement parameters) ||
            parameters.ValueKind != JsonValueKind.Object)
        {
            return "params must be an object";
        }

        switch (method)
        {
            case "surface.show":
            {
                if (!HasValidId(parameters)) return "surface.show requires params.id";
                if (parameters.TryGetProperty("defer_focus", out var defer) &&
                    defer.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                    return "surface.show defer_focus must be a boolean";
                if (parameters.TryGetProperty("return_review", out var returns) &&
                    returns.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                    return "surface.show return_review must be a boolean";
                if (parameters.TryGetProperty("replaces", out var previous) &&
                    (previous.ValueKind != JsonValueKind.String || previous.GetString() is not { Length: > 0 and <= 128 } old ||
                     old == parameters.GetProperty("id").GetString()))
                    return "surface.show has an invalid predecessor";
                if (!parameters.TryGetProperty("type", out JsonElement type) ||
                    type.ValueKind != JsonValueKind.String ||
                    !SurfaceTypes.Contains(type.GetString() ?? string.Empty))
                {
                    return "surface.show requires a known params.type";
                }
                if (!parameters.TryGetProperty("view_model", out JsonElement viewModel) ||
                    viewModel.ValueKind != JsonValueKind.Object)
                {
                    return "surface.show requires an object params.view_model";
                }
                if (!parameters.TryGetProperty("anchor", out JsonElement anchor) ||
                    (anchor.ValueKind != JsonValueKind.Object && anchor.ValueKind != JsonValueKind.Null))
                {
                    return "surface.show requires params.anchor (object or null)";
                }
                if (anchor.ValueKind == JsonValueKind.Object && !IsValidAnchor(anchor))
                {
                    return "surface.show params.anchor is malformed";
                }
                return null;
            }
            case "surface.update":
            {
                if (!HasValidId(parameters)) return "surface.update requires params.id";
                if (parameters.TryGetProperty("return_review", out var returns) &&
                    returns.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                    return "surface.update return_review must be a boolean";
                if (!parameters.TryGetProperty("patch", out JsonElement patch) ||
                    patch.ValueKind != JsonValueKind.Object ||
                    !patch.EnumerateObject().Any())
                {
                    return "surface.update requires a non-empty params.patch";
                }
                return null;
            }
            case "surface.activate":
                if (!HasValidId(parameters)) return "surface.activate requires params.id";
                if (parameters.TryGetProperty("activation", out var activation) &&
                    (activation.ValueKind != JsonValueKind.String || activation.GetString() is not { Length: > 0 and <= 128 }
                    || !parameters.TryGetProperty("source_window", out var source) || source.ValueKind != JsonValueKind.Number
                    || !source.TryGetInt64(out long hwnd) || hwnd < 0))
                    return "surface.activate requires a valid activation and source_window";
                if (parameters.TryGetProperty("source_id", out var sourceId) &&
                    (sourceId.ValueKind != JsonValueKind.String ||
                     sourceId.GetString() is not { Length: > 0 and <= 128 } origin ||
                     origin == parameters.GetProperty("id").GetString() ||
                     activation.ValueKind != JsonValueKind.String))
                    return "surface.activate has an invalid handoff source";
                return null;
            case "surface.hide":
            {
                if (!HasValidId(parameters)) return "surface.hide requires params.id";
                if (!parameters.TryGetProperty("reason", out JsonElement reason) ||
                    reason.ValueKind != JsonValueKind.String ||
                    !HideReasons.Contains(reason.GetString() ?? string.Empty))
                {
                    return "surface.hide requires a known params.reason";
                }
                return null;
            }
            case "theme.set":
            {
                if (!IsEnum(parameters, "theme", Themes)) return "theme.set requires a known params.theme";
                if (!IsEnum(parameters, "glass_preset", GlassPresets))
                {
                    return "theme.set requires a known params.glass_preset";
                }
                if (!IsBool(parameters, "transparency")) return "theme.set requires params.transparency";
                if (!IsBool(parameters, "high_contrast")) return "theme.set requires params.high_contrast";
                return null;
            }
            case "locale.set":
            {
                if (!parameters.TryGetProperty("lang", out JsonElement lang) ||
                    lang.ValueKind != JsonValueKind.String ||
                    lang.GetString() is not ("en" or "zh"))
                {
                    return "locale.set requires params.lang en|zh";
                }
                return null;
            }
            default:
                return "unreachable command: " + method;
        }
    }

    private static bool HasValidId(JsonElement parameters) =>
        parameters.TryGetProperty("id", out JsonElement id) &&
        id.ValueKind == JsonValueKind.String &&
        id.GetString() is { Length: > 0 and <= 128 };

    private static bool IsEnum(JsonElement parameters, string name, HashSet<string> allowed) =>
        parameters.TryGetProperty(name, out JsonElement value) &&
        value.ValueKind == JsonValueKind.String &&
        allowed.Contains(value.GetString() ?? string.Empty);

    private static bool IsBool(JsonElement parameters, string name) =>
        parameters.TryGetProperty(name, out JsonElement value) &&
        value.ValueKind is JsonValueKind.True or JsonValueKind.False;

    private static bool IsValidAnchor(JsonElement anchor)
    {
        if (!IsEnum(anchor, "mode", AnchorModes)) return false;
        if (!anchor.TryGetProperty("field_rect", out JsonElement rect) ||
            rect.ValueKind != JsonValueKind.Array ||
            rect.GetArrayLength() != 4)
        {
            return false;
        }
        foreach (JsonElement item in rect.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Number || !item.TryGetInt32(out _)) return false;
        }
        return anchor.TryGetProperty("monitor", out JsonElement monitor) &&
               monitor.ValueKind is JsonValueKind.String or JsonValueKind.Number;
    }

    private static bool HasDuplicateField(JsonElement element)
    {
        switch (element.ValueKind)
        {
            case JsonValueKind.Object:
                var names = new HashSet<string>(StringComparer.Ordinal);
                foreach (JsonProperty property in element.EnumerateObject())
                {
                    if (!names.Add(property.Name)) return true;
                    if (HasDuplicateField(property.Value)) return true;
                }
                return false;
            case JsonValueKind.Array:
                foreach (JsonElement item in element.EnumerateArray())
                {
                    if (HasDuplicateField(item)) return true;
                }
                return false;
            default:
                return false;
        }
    }

    private static string Limit(string value) =>
        value.Length <= 128 ? value : value[..128];
}
