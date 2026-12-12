namespace SparkVy.Core.Api;

/// <summary>
/// Sends <c>If-Match: &lt;version&gt;</c> with the API calls made inside the scope, so a save fails with 409
/// instead of silently overwriting someone else's change. Usage:
/// <code>using (IfMatch.Use(job.Version)) await api.Tests_results_updateAsync(...);</code>
/// </summary>
public static class IfMatch
{
    private static readonly AsyncLocal<string?> Current = new();

    internal static string? Value => Current.Value;

    public static IDisposable Use(string? version)
    {
        var previous = Current.Value;
        Current.Value = version;
        return new Restore(previous);
    }

    private sealed class Restore(string? previous) : IDisposable
    {
        public void Dispose() => Current.Value = previous;
    }
}
