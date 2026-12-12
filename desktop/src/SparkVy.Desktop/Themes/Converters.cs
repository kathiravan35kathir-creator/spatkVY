using System.Globalization;
using System.Windows;
using System.Windows.Data;
using System.Windows.Media;
using SparkVy.ApiClient;

namespace SparkVy.Desktop.Themes;

/// <summary>true / non-null / non-empty → Visible. ConverterParameter "invert" flips it.</summary>
public sealed class VisibleWhen : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        var on = value switch
        {
            null => false,
            bool b => b,
            string s => s.Length > 0,
            int i => i > 0,
            _ => true,
        };
        if (parameter as string == "invert") on = !on;
        return on ? Visibility.Visible : Visibility.Collapsed;
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

public sealed class Not : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture) => value is not true;
    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => value is not true;
}

/// <summary>Local date/time display; dates arrive as UTC offsets from the server.</summary>
public sealed class LocalTime : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture) => value switch
    {
        DateTimeOffset d when parameter as string == "date" => d.ToString("dd MMM yyyy", culture),
        DateTimeOffset d => d.ToLocalTime().ToString("dd MMM yyyy, HH:mm", culture),
        _ => "",
    };

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

/// <summary>Status chip colour, matching the web lab board.</summary>
public sealed class StatusBrush : IValueConverter
{
    private static SolidColorBrush B(string hex) => (SolidColorBrush)new BrushConverter().ConvertFromString(hex)!;
    private static readonly Dictionary<string, SolidColorBrush> Map = new()
    {
        ["pending"] = B("#66758A"),
        ["in_testing"] = B("#1D5FD0"),
        ["on_hold"] = B("#B76616"),
        ["completed"] = B("#0D9488"),
        ["report_uploaded"] = B("#16805D"),
        ["rejected"] = B("#C2413B"),
        ["cancelled"] = B("#8A94A6"),
    };

    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        var key = value is TestStatusEnum s ? EnumMemberConverter.ToWire(s) : value?.ToString() ?? "";
        return Map.TryGetValue(key, out var brush) ? brush : Map["pending"];
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

public sealed class IsUrgent : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture) =>
        value is PriorityEnum.Urgent ? Visibility.Visible : Visibility.Collapsed;

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

/// <summary>Bytes → "12 KB".</summary>
public sealed class FileSize : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture) => value is int n
        ? n < 1024 ? $"{n} B" : n < 1024 * 1024 ? $"{n / 1024.0:0} KB" : $"{n / 1048576.0:0.0} MB"
        : "";

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}


/// <summary>Colour of one step in the live tracker's stage bar.</summary>
public sealed class StepBrush : IValueConverter
{
    private static SolidColorBrush B(string hex) => (SolidColorBrush)new BrushConverter().ConvertFromString(hex)!;
    private static readonly SolidColorBrush Done = B("#0D9488"), Current = B("#F59E0B"), Todo = B("#E5EAF0");

    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture) => value switch
    {
        SparkVy.Core.ViewModels.StepState.Done => Done,
        SparkVy.Core.ViewModels.StepState.Current => Current,
        _ => Todo,
    };

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}
