using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using SparkVy.Core.Scanning;
using SparkVy.Core.ViewModels;

namespace SparkVy.Desktop.Views;

public partial class MainWindow : Window
{
    private readonly ShellViewModel _shell;
    private readonly ScannerBuffer _scanner = new();

    public MainWindow(ShellViewModel shell)
    {
        InitializeComponent();
        DataContext = _shell = shell;
        // A USB scanner types like a keyboard: catch it wherever the focus is.
        PreviewTextInput += OnPreviewTextInput;
        PreviewKeyDown += OnPreviewKeyDown;
    }

    private void OnPreviewTextInput(object sender, TextCompositionEventArgs e)
    {
        foreach (var c in e.Text) _scanner.Feed(c, DateTimeOffset.UtcNow);
    }

    private void OnPreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Enter) return;
        var code = _scanner.Enter(DateTimeOffset.UtcNow);
        if (code is null) return;
        e.Handled = true;
        // The scan also typed into whichever box had focus: take it back out.
        if (Keyboard.FocusedElement is TextBox box && box.Text.EndsWith(code, StringComparison.Ordinal))
            box.Text = box.Text[..^code.Length];
        _ = _shell.ScanAsync(code);
    }
}
