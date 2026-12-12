using System.Collections.ObjectModel;
using System.Globalization;
using System.Text.Json;
using CommunityToolkit.Mvvm.ComponentModel;
using SparkVy.ApiClient;

namespace SparkVy.Core.Forms;

/// <summary>
/// One input built from a test form field spec (the same specs the web form uses), so the desktop shows exactly
/// the fields an admin designed in the form builder. The server validates again on save.
/// </summary>
public sealed partial class FieldEditor : ObservableObject
{
    public FieldEditor(FieldSpec spec, object? initial = null)
    {
        Spec = spec;
        Options = new ObservableCollection<OptionChoice>((spec.Options ?? []).Select(o => new OptionChoice(o)));
        Load(initial);
    }

    public FieldSpec Spec { get; }
    public string Key => Spec.Key;
    public string Label => string.IsNullOrEmpty(Spec.Unit) ? Spec.Label : $"{Spec.Label} ({Spec.Unit})";
    public string Kind => EnumWire(Spec.Type);
    public bool IsRequired => Spec.Required;
    public string HelpText => Spec.Help_text ?? "";
    public ObservableCollection<OptionChoice> Options { get; }

    /// <summary>File fields are filled from the web for now (Phase 1 desktop attaches files to the test instead).</summary>
    public bool IsSupported => Kind != "file";

    [ObservableProperty] private string _text = "";
    [ObservableProperty] private bool _isChecked;
    [ObservableProperty] private DateTime? _date;
    [ObservableProperty] private string? _error;

    public string? Validate()
    {
        Error = Check();
        return Error;
    }

    private string? Check()
    {
        if (!IsSupported) return null;
        var empty = Kind switch
        {
            "checkbox" => false,
            "date" => Date is null,
            "multiselect" => !Options.Any(o => o.IsSelected),
            _ => string.IsNullOrWhiteSpace(Text),
        };
        if (empty)
            return IsRequired && Kind != "checkbox" ? "Required." : null;
        if (Kind == "number")
        {
            if (!decimal.TryParse(Text.Trim(), NumberStyles.Number, CultureInfo.InvariantCulture, out var n))
                return "Enter a number.";
            if (Spec.Min is { } min && decimal.TryParse(min, NumberStyles.Number, CultureInfo.InvariantCulture, out var lo) && n < lo)
                return $"Must be at least {lo}.";
            if (Spec.Max is { } max && decimal.TryParse(max, NumberStyles.Number, CultureInfo.InvariantCulture, out var hi) && n > hi)
                return $"Must be at most {hi}.";
        }
        if (Kind == "select" && Options.Count > 0 && Options.All(o => o.Value != Text))
            return "Choose one of the options.";
        return null;
    }

    /// <summary>The value as the server stores it (same shapes as the web form's cleaned data).</summary>
    public object? ToValue() => Kind switch
    {
        "checkbox" => IsChecked,
        "date" => Date?.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture),
        "multiselect" => Options.Where(o => o.IsSelected).Select(o => o.Value).ToList(),
        "number" => string.IsNullOrWhiteSpace(Text) ? null : Text.Trim(),
        "file" => null,
        _ => Text.Trim(),
    };

    private void Load(object? initial)
    {
        if (initial is JsonElement json)
            initial = json.ValueKind switch
            {
                JsonValueKind.True => true,
                JsonValueKind.False => false,
                JsonValueKind.Null or JsonValueKind.Undefined => null,
                JsonValueKind.Array => json.EnumerateArray().Select(e => e.ToString()).ToList(),
                JsonValueKind.Number => json.GetRawText(),
                _ => json.ToString(),
            };
        switch (initial)
        {
            case null:
                return;
            case bool b:
                IsChecked = b;
                break;
            case IEnumerable<string> many:
                var chosen = many.ToHashSet();
                foreach (var o in Options) o.IsSelected = chosen.Contains(o.Value);
                break;
            default:
                var text = Convert.ToString(initial, CultureInfo.InvariantCulture) ?? "";
                if (Kind == "date")
                    Date = DateTime.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.None, out var d) ? d : null;
                else if (Kind == "checkbox")
                    IsChecked = text.Equals("true", StringComparison.OrdinalIgnoreCase);
                else
                    Text = text;
                break;
        }
    }

    public static Dictionary<string, object?> Collect(IEnumerable<FieldEditor> editors) =>
        editors.Where(e => e.IsSupported).ToDictionary(e => e.Key, e => e.ToValue());

    public static IEnumerable<FieldEditor> Build(IEnumerable<FieldSpec>? specs, object? data)
    {
        var values = ReadValues(data);
        return (specs ?? []).Select(s => new FieldEditor(s, values.GetValueOrDefault(s.Key)));
    }

    /// <summary>intake_data / result_data arrive as a JSON object (JsonElement) or an already-parsed dictionary.</summary>
    internal static Dictionary<string, object?> ReadValues(object? data) => data switch
    {
        JsonElement { ValueKind: JsonValueKind.Object } json => json.EnumerateObject().ToDictionary(p => p.Name, p => (object?)p.Value.Clone()),
        IDictionary<string, object> dict => dict.ToDictionary(p => p.Key, p => (object?)p.Value),
        _ => new Dictionary<string, object?>(),
    };

    private static string EnumWire<T>(T value) where T : struct, Enum => EnumMemberConverter.ToWire(value);
}

public sealed partial class OptionChoice(string value) : ObservableObject
{
    public string Value { get; } = value;
    [ObservableProperty] private bool _isSelected;
}
