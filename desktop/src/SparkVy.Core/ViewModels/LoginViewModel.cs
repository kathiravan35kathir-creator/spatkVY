using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Auth;

namespace SparkVy.Core.ViewModels;

/// <summary>
/// Sign-in, as on the web: username + password, then the 6-digit authenticator code. After that full sign-in the
/// app offers a 4–6 digit PIN for this computer; from then on it opens with the PIN until the server ends it
/// (14 days, 5 wrong PINs, password change, or removed by the user or the Owner).
/// </summary>
public sealed partial class LoginViewModel : ObservableObject
{
    private readonly AuthService _auth;
    private readonly ISparkVyApi? _api;
    private string? _challenge;

    public LoginViewModel(AuthService auth, ISparkVyApi? api = null)
    {
        _auth = auth;
        _api = api;
        if (auth.PinDevice is { } device)
        {
            PinName = string.IsNullOrWhiteSpace(device.Name) ? device.Username : device.Name;
            IsPinStep = true;
        }
    }

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(SignInCommand))]
    private string _username = "";

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(SignInCommand))]
    private string _password = "";

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(VerifyCommand))]
    private string _code = "";

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(OpenWithPinCommand))]
    private string _pin = "";

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(SavePinCommand))]
    private string _newPin = "";

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(SavePinCommand))]
    private string _newPinAgain = "";

    [ObservableProperty] [NotifyPropertyChangedFor(nameof(IsPasswordStep))] private bool _isCodeStep;
    [ObservableProperty] [NotifyPropertyChangedFor(nameof(IsPasswordStep))] private bool _isPinStep;
    [ObservableProperty] [NotifyPropertyChangedFor(nameof(IsPasswordStep))] private bool _isPinSetupStep;
    [ObservableProperty] private string _pinName = "";
    [ObservableProperty] private bool _isBusy;
    [ObservableProperty] private string? _error;

    public bool IsPasswordStep => !IsCodeStep && !IsPinStep && !IsPinSetupStep;

    public event EventHandler? SignedIn;

    private bool CanSignIn() => !string.IsNullOrWhiteSpace(Username) && !string.IsNullOrEmpty(Password);

    [RelayCommand(CanExecute = nameof(CanSignIn))]
    private async Task SignInAsync()
    {
        await Run(async () =>
        {
            _challenge = await _auth.LoginAsync(Username, Password);
            Password = "";
            if (_challenge is null)
                AfterFullSignIn();
            else
                IsCodeStep = true;
        }, wrongCredentials: "Wrong username or password.");
    }

    private bool CanVerify() => Code.Replace(" ", "").Length == 6;

    [RelayCommand(CanExecute = nameof(CanVerify))]
    private async Task VerifyAsync()
    {
        await Run(async () =>
        {
            await _auth.VerifyCodeAsync(_challenge!, Code);
            Code = "";
            IsCodeStep = false;
            AfterFullSignIn();
        }, wrongCredentials: "That code is not right, or it has expired. Enter the current code from the authenticator app.");
    }

    /// <summary>Offer a PIN for this computer unless it already has one.</summary>
    private void AfterFullSignIn()
    {
        if (_api is not null && _auth.PinDevice is null)
            IsPinSetupStep = true;
        else
            SignedIn?.Invoke(this, EventArgs.Empty);
    }

    private static bool IsPinShape(string value) => value.Length is >= 4 and <= 6 && value.All(char.IsAsciiDigit);

    private bool CanOpenWithPin() => IsPinShape(Pin.Trim());

    [RelayCommand(CanExecute = nameof(CanOpenWithPin))]
    private async Task OpenWithPinAsync()
    {
        IsBusy = true;
        Error = null;
        try
        {
            await _auth.PinLoginAsync(Pin);
            Pin = "";
            SignedIn?.Invoke(this, EventArgs.Empty);
        }
        catch (PinEndedException ended)
        {
            Pin = "";
            IsPinStep = false;
            Error = ended.Message;
        }
        catch (ApiException ex) when (ex.StatusCode is 400 or 401 or 403)
        {
            Pin = "";
            Error = ApiErrors.ServerDetail(ex) ?? "Wrong PIN.";
        }
        catch (Exception ex)
        {
            Error = ApiErrors.Describe(ex);
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    private void UsePassword()
    {
        Pin = "";
        Error = null;
        IsPinStep = false;
    }

    [RelayCommand]
    private async Task ForgetPinAsync()
    {
        IsBusy = true;
        await _auth.ForgetPinAsync();
        IsBusy = false;
        Pin = "";
        Error = null;
        IsPinStep = false;
    }

    private bool CanSavePin() => IsPinShape(NewPin.Trim()) && NewPinAgain.Trim().Length >= 4;

    [RelayCommand(CanExecute = nameof(CanSavePin))]
    private async Task SavePinAsync()
    {
        if (NewPin.Trim() != NewPinAgain.Trim())
        {
            Error = "The two PINs do not match.";
            return;
        }
        await Run(async () =>
        {
            var me = await _api!.Me_retrieveAsync();
            await _auth.SetUpPinAsync(_api!, NewPin, me.Username, me.Name, Environment.MachineName);
            NewPin = NewPinAgain = "";
            IsPinSetupStep = false;
            SignedIn?.Invoke(this, EventArgs.Empty);
        }, wrongCredentials: "That PIN cannot be used. Use 4 to 6 digits, not 1111 or 1234.");
    }

    [RelayCommand]
    private void SkipPin()
    {
        NewPin = NewPinAgain = "";
        IsPinSetupStep = false;
        SignedIn?.Invoke(this, EventArgs.Empty);
    }

    [RelayCommand]
    private void Back()
    {
        _challenge = null;
        Code = "";
        Error = null;
        IsCodeStep = false;
    }

    private async Task Run(Func<Task> action, string wrongCredentials)
    {
        IsBusy = true;
        Error = null;
        try
        {
            await action();
        }
        catch (ApiException ex) when (ex.StatusCode is 400 or 401 or 403)
        {
            Error = ApiErrors.ServerDetail(ex) ?? wrongCredentials;
        }
        catch (Exception ex)
        {
            Error = ApiErrors.Describe(ex);
        }
        finally
        {
            IsBusy = false;
        }
    }
}
