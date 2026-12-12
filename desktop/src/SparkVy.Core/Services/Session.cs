using SparkVy.ApiClient;

namespace SparkVy.Core.Services;

/// <summary>Who is signed in and what their role allows. The server enforces every permission; this only decides
/// which screens and buttons to show.</summary>
public sealed class Session
{
    public Me? Me { get; private set; }
    public Lookups? Lookups { get; private set; }

    public string DisplayName => Me?.Name ?? "";
    public string RoleName => Me?.Role ?? "";

    public void Set(Me me, Lookups lookups)
    {
        Me = me;
        Lookups = lookups;
    }

    public void Clear()
    {
        Me = null;
        Lookups = null;
    }

    public bool Can(string module, string action) =>
        Me?.Modules is { } modules && modules.TryGetValue(module, out var actions) && actions.Contains(action);

    public IReadOnlyList<Staff> Staff => Lookups?.Staff?.ToList() ?? [];

    public LabelLayout LabelLayout => LabelLayout.From(Lookups?.Label_template);
}
