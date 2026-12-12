using System.Text;

namespace SparkVy.Core.Scanning;

/// <summary>
/// Tells a USB barcode scanner apart from a person typing. Scanners act as keyboards ("keyboard wedge"):
/// they type the whole code within a few milliseconds and press Enter. Characters that arrive faster than
/// <see cref="MaxGap"/> and end with Enter are a scan; anything slower is ordinary typing and is ignored here.
/// </summary>
public sealed class ScannerBuffer
{
    public TimeSpan MaxGap { get; init; } = TimeSpan.FromMilliseconds(60);
    public int MinLength { get; init; } = 6;

    private readonly StringBuilder _buffer = new();
    private DateTimeOffset _last;

    /// <summary>Feed a typed character. Returns true when the character belongs to a scan in progress (the caller
    /// may then stop it reaching the focused text box).</summary>
    public bool Feed(char c, DateTimeOffset at)
    {
        if (_buffer.Length > 0 && at - _last > MaxGap)
            _buffer.Clear();
        _last = at;
        if (char.IsControl(c))
            return false;
        _buffer.Append(c);
        return _buffer.Length > 1;
    }

    /// <summary>Feed the Enter key. Returns the scanned code, or null when the keys were typed by a person.</summary>
    public string? Enter(DateTimeOffset at)
    {
        var fast = at - _last <= MaxGap;
        var code = _buffer.ToString().Trim();
        _buffer.Clear();
        return fast && code.Length >= MinLength ? code : null;
    }
}
