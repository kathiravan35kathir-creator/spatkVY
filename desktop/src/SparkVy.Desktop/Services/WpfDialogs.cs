using System.Diagnostics;
using System.Windows;
using Microsoft.Win32;
using SparkVy.Core.Services;
using SparkVy.Desktop.Views;

namespace SparkVy.Desktop.Services;

public sealed class WpfDialogs : IDialogs
{
    private static Window? Owner => Application.Current?.Windows.OfType<Window>().FirstOrDefault(w => w.IsActive) ?? Application.Current?.MainWindow;

    public void Info(string message, string title = "SparkVy") => Show(message, title, MessageBoxImage.Information);

    public void Error(string message, string title = "SparkVy") => Show(message, title, MessageBoxImage.Warning);

    private static void Show(string message, string title, MessageBoxImage icon)
    {
        if (Owner is { } owner) MessageBox.Show(owner, message, title, MessageBoxButton.OK, icon);
        else MessageBox.Show(message, title, MessageBoxButton.OK, icon);
    }

    public bool Confirm(string message, string title = "SparkVy")
    {
        var result = Owner is { } owner
            ? MessageBox.Show(owner, message, title, MessageBoxButton.YesNo, MessageBoxImage.Question)
            : MessageBox.Show(message, title, MessageBoxButton.YesNo, MessageBoxImage.Question);
        return result == MessageBoxResult.Yes;
    }

    public string? Prompt(string message, string title, bool required)
    {
        var window = new PromptWindow(message, title, required) { Owner = Owner };
        return window.ShowDialog() == true ? window.Answer : null;
    }

    public string? PickFile(string filter)
    {
        var dialog = new OpenFileDialog { Filter = filter, CheckFileExists = true };
        return dialog.ShowDialog(Owner) == true ? dialog.FileName : null;
    }

    public void OpenUrl(string url)
    {
        // Only links the server signed for us (http/https); never a local path.
        if (Uri.TryCreate(url, UriKind.Absolute, out var uri) && (uri.Scheme == Uri.UriSchemeHttps || uri.Scheme == Uri.UriSchemeHttp))
            Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true });
    }
}
