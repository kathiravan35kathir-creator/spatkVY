using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Windows;
using System.Windows.Threading;
using Microsoft.Extensions.DependencyInjection;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Auth;
using SparkVy.Core.Cache;
using SparkVy.Core.Services;
using SparkVy.Core.ViewModels;
using SparkVy.Desktop.Services;
using SparkVy.Desktop.Views;

namespace SparkVy.Desktop;

public partial class App : Application
{
    private ServiceProvider _services = null!;
    private MainWindow? _main;

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        DispatcherUnhandledException += OnUnhandled;
        AppDomain.CurrentDomain.UnhandledException += (_, args) => CrashLog.Write((Exception)args.ExceptionObject, "AppDomain");
        TaskScheduler.UnobservedTaskException += (_, args) =>
        {
            CrashLog.Write(args.Exception, "Background task");
            args.SetObserved();
        };
        _services = BuildServices(AppSettings.Load());

        var auth = _services.GetRequiredService<AuthService>();
        auth.SessionExpired += (_, _) => Dispatcher.Invoke(() => ShowLogin("Your session has ended. Please sign in again."));

        if (await TryResume(auth)) await ShowShell();
        else ShowLogin(null);
    }

    private static async Task<bool> TryResume(AuthService auth)
    {
        try
        {
            return await auth.TryResumeAsync();
        }
        catch (Exception)
        {
            return false; // offline or server down: show the sign-in window, which explains the problem
        }
    }

    internal static ServiceProvider BuildServices(AppSettings settings)
    {
        var services = new ServiceCollection();
        services.AddSingleton(settings);
        services.AddSingleton<Connectivity>();
        services.AddSingleton<Session>();
        services.AddSingleton<ITokenStore>(new DpapiTokenStore(settings.ServerUrl));
        services.AddSingleton<IPinStore>(new PinStore(new DpapiTokenStore(settings.ServerUrl, "pin")));
        services.AddSingleton(sp => new AuthService(ApiFactory.CreateAnonymous(settings.ServerUrl), sp.GetRequiredService<ITokenStore>(),
                                                    sp.GetRequiredService<IPinStore>()));
        services.AddSingleton(sp => ApiFactory.Create(settings.ServerUrl, sp.GetRequiredService<AuthService>(), sp.GetRequiredService<Connectivity>()));
        services.AddSingleton(_ => new LocalCache(CachePath(settings.ServerUrl)));
        services.AddSingleton<IDialogs, WpfDialogs>();
        services.AddSingleton<ILabelPrinter, LabelPrinter>();
        services.AddSingleton<IPageFactory, PageFactory>();
        services.AddSingleton<ShellViewModel>();
        services.AddSingleton<INavigator>(sp => sp.GetRequiredService<ShellViewModel>());
        services.AddTransient(sp => new LoginViewModel(sp.GetRequiredService<AuthService>(), sp.GetRequiredService<ISparkVyApi>()));
        services.AddTransient<DashboardViewModel>();
        services.AddTransient<SamplesViewModel>();
        services.AddTransient<SampleDetailViewModel>();
        services.AddTransient<RequestDetailViewModel>();
        services.AddTransient<RegisterSampleViewModel>();
        services.AddTransient<TestsViewModel>();
        services.AddTransient<TestDetailViewModel>();
        return services.BuildServiceProvider();
    }

    private static string CachePath(Uri server) => Path.Combine(AppSettings.DataFolder,
        $"cache-{Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(server.AbsoluteUri)))[..16]}.db");

    private void ShowLogin(string? message)
    {
        if (_main is not null)
        {
            var old = _main;
            _main = null;
            old.Close();
        }
        var vm = _services.GetRequiredService<LoginViewModel>();
        vm.Error = message;
        var window = new LoginWindow(vm, _services.GetRequiredService<AppSettings>().ServerUrl);
        var signedIn = false;
        vm.SignedIn += async (_, _) =>
        {
            signedIn = true;
            await ShowShell();
            window.Close();
        };
        window.Closed += (_, _) =>
        {
            if (!signedIn) Shutdown();
        };
        MainWindow = window;
        window.Show();
    }

    private async Task ShowShell()
    {
        var shell = _services.GetRequiredService<ShellViewModel>();
        try
        {
            await shell.StartAsync();
        }
        catch (Exception ex)
        {
            await _services.GetRequiredService<AuthService>().SignOutAsync();
            ShowLogin("Signed in, but could not load your account: " + ApiErrors.Describe(ex));
            return;
        }
        _main = new MainWindow(shell);
        shell.SignedOut += OnSignedOut;
        _main.Closed += (_, _) =>
        {
            shell.SignedOut -= OnSignedOut;
            if (_main is not null) Shutdown(); // closed by the user, not by sign-out
        };
        MainWindow = _main;
        _main.Show();
    }

    private void OnSignedOut(object? sender, EventArgs e) => ShowLogin(null);

    private void OnUnhandled(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        e.Handled = true;
        CrashLog.Write(e.Exception, "UI");
        _services?.GetService<IDialogs>()?.Error("Something went wrong: " + ApiErrors.Describe(e.Exception)
                                                 + $"\n\nDetails were saved in {CrashLog.Folder}.");
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _services?.Dispose();
        base.OnExit(e);
    }
}
