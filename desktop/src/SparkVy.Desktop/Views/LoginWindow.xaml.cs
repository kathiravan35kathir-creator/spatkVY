using System.ComponentModel;
using System.Windows;
using SparkVy.Core.ViewModels;

namespace SparkVy.Desktop.Views;

public partial class LoginWindow : Window
{
    private readonly LoginViewModel _vm;

    public LoginWindow(LoginViewModel vm, Uri server)
    {
        InitializeComponent();
        DataContext = _vm = vm;
        ServerText.Text = "Server: " + server.GetLeftPart(UriPartial.Authority);
        vm.PropertyChanged += OnChanged;
        Loaded += (_, _) => FocusCurrentStep();
    }

    private void FocusCurrentStep()
    {
        if (_vm.IsPinStep) PinBox.Focus();
        else if (_vm.IsPinSetupStep) NewPinBox.Focus();
        else if (_vm.IsCodeStep) CodeBox.Focus();
        else UsernameBox.Focus();
    }

    private void OnPinChanged(object sender, RoutedEventArgs e) => _vm.Pin = PinBox.Password;
    private void OnNewPinChanged(object sender, RoutedEventArgs e) => _vm.NewPin = NewPinBox.Password;
    private void OnNewPinAgainChanged(object sender, RoutedEventArgs e) => _vm.NewPinAgain = NewPinAgainBox.Password;

    // PasswordBox does not bind (by design, so the password is not kept in a dependency property).
    private void OnPasswordChanged(object sender, RoutedEventArgs e) => _vm.Password = PasswordBox.Password;

    private void OnChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(LoginViewModel.IsCodeStep))
        {
            if (_vm.IsCodeStep) Dispatcher.BeginInvoke(() => CodeBox.Focus());
            else PasswordBox.Clear();
        }
        if (e.PropertyName is nameof(LoginViewModel.IsPinStep) or nameof(LoginViewModel.IsPinSetupStep))
            Dispatcher.BeginInvoke(FocusCurrentStep);
        if (e.PropertyName == nameof(LoginViewModel.Pin) && _vm.Pin.Length == 0 && PinBox.Password.Length > 0) PinBox.Clear();
        if (e.PropertyName == nameof(LoginViewModel.NewPin) && _vm.NewPin.Length == 0) { NewPinBox.Clear(); NewPinAgainBox.Clear(); }
    }
}
