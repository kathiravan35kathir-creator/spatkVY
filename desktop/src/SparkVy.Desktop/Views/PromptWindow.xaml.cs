using System.Windows;
using System.Windows.Controls;

namespace SparkVy.Desktop.Views;

public partial class PromptWindow : Window
{
    private readonly bool _required;

    public PromptWindow(string message, string title, bool required)
    {
        InitializeComponent();
        Title = title;
        MessageText.Text = message;
        _required = required;
        OkButton.IsEnabled = !required;
        Loaded += (_, _) => AnswerBox.Focus();
    }

    public string Answer => AnswerBox.Text.Trim();

    private void OnTextChanged(object sender, TextChangedEventArgs e) => OkButton.IsEnabled = !_required || Answer.Length > 0;

    private void OnOk(object sender, RoutedEventArgs e) => DialogResult = true;
}
