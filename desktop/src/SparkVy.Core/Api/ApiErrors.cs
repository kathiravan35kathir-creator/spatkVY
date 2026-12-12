using System.Text.Json;
using SparkVy.ApiClient;

namespace SparkVy.Core.Api;

/// <summary>Turns an exception from an API call into a sentence a lab user can act on (server errors are RFC 7807 problem+json).</summary>
public static class ApiErrors
{
    public static string Describe(Exception error)
    {
        switch (error)
        {
            case OfflineException offline:
                return offline.Message;
            case ApiException api:
                var problem = Problem.Parse(api.Response);
                return api.StatusCode switch
                {
                    409 => "Someone else changed this record after you opened it. Reload to see their change, then make yours again.",
                    401 => "Your session has ended. Please sign in again.",
                    403 => problem?.Detail is { Length: > 0 } d ? d : "Your role does not allow this.",
                    404 => problem?.Detail is { Length: > 0 } nf && nf != "Not found." ? nf : "Not found. It may have been removed.",
                    429 => "Too many attempts. Wait a minute and try again.",
                    >= 500 => "The server had a problem. Try again; if it keeps happening, tell the administrator.",
                    _ => problem?.Detail is { Length: > 0 } detail ? detail : problem?.Title ?? $"Request failed ({api.StatusCode}).",
                };
            default:
                return error.Message;
        }
    }

    /// <summary>The server's own explanation (problem+json "detail"), when it sent one.</summary>
    public static string? ServerDetail(Exception error) =>
        error is ApiException api && Problem.Parse(api.Response)?.Detail is { Length: > 0 } detail ? detail : null;

    /// <summary>The server's machine-readable error code (problem+json "code"), e.g. pin_wrong.</summary>
    public static string? Code(Exception error) => error is ApiException api ? Problem.Parse(api.Response)?.Code : null;

    /// <summary>Field errors from a 400, keyed by field name.</summary>
    public static IReadOnlyDictionary<string, string> FieldErrors(Exception error)
    {
        if (error is not ApiException { StatusCode: 400 } api || Problem.Parse(api.Response) is not { Errors: { } errors })
            return new Dictionary<string, string>();
        var result = new Dictionary<string, string>();
        foreach (var property in errors.EnumerateObject())
            result[property.Name] = First(property.Value);
        return result;
    }

    private static string First(JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.Array when value.GetArrayLength() > 0 => First(value[0]),
        JsonValueKind.String => value.GetString() ?? "",
        JsonValueKind.Object => string.Join("; ", value.EnumerateObject().Select(p => $"{p.Name}: {First(p.Value)}")),
        _ => value.ToString(),
    };

    private sealed record Problem(string? Title, string? Detail, JsonElement? Errors, string? Code = null)
    {
        public static Problem? Parse(string? body)
        {
            if (string.IsNullOrWhiteSpace(body)) return null;
            try
            {
                using var doc = JsonDocument.Parse(body);
                var root = doc.RootElement;
                if (root.ValueKind != JsonValueKind.Object) return null;
                string? Str(string name) => root.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
                JsonElement? errors = root.TryGetProperty("errors", out var e) && e.ValueKind == JsonValueKind.Object ? e.Clone() : null;
                return new Problem(Str("title"), Str("detail"), errors, Str("code"));
            }
            catch (JsonException)
            {
                return null;
            }
        }
    }
}
