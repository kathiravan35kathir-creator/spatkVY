using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Auth;
using SparkVy.Core.Cache;
using SparkVy.Core.Scanning;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

public sealed record NavItem(string Key, string Label, string Glyph);

/// <summary>The main window: navigation filtered by role, the current screen, the offline banner and the scanner.</summary>
public sealed partial class ShellViewModel : ObservableObject, INavigator
{
    private readonly ISparkVyApi _api;
    private readonly AuthService _auth;
    private readonly LocalCache _cache;
    private readonly IPageFactory _pages;
    private readonly IDialogs _dialogs;

    public ShellViewModel(ISparkVyApi api, AuthService auth, Session session, LocalCache cache, Connectivity connectivity,
        IPageFactory pages, IDialogs dialogs)
    {
        _api = api;
        _auth = auth;
        _cache = cache;
        _pages = pages;
        _dialogs = dialogs;
        Session = session;
        Connectivity = connectivity;
        Scanner = new ScanRouter(api, this);
    }

    public Session Session { get; }
    public Connectivity Connectivity { get; }
    public ScanRouter Scanner { get; }
    public ObservableCollection<NavItem> NavItems { get; } = [];

    [ObservableProperty] private PageViewModel? _currentPage;
    [ObservableProperty] private NavItem? _selectedNav;
    [ObservableProperty] private string _scanText = "";
    [ObservableProperty] private string? _status;

    public event EventHandler? SignedOut;

    /// <summary>After sign-in: who am I, what may I see, and refresh the local search cache.</summary>
    public async Task StartAsync()
    {
        // A fresh start after any sign-in: nothing from the previous user's screens may stay reachable via Back.
        _history.Clear();
        CurrentPage = null;
        Session.Clear();
        var me = await _api.Me_retrieveAsync();
        var lookups = await _api.Lookups_retrieveAsync();
        Session.Set(me, lookups);
        BuildNav();
        Go(NavItems.FirstOrDefault()?.Key ?? "none");
        await SyncCacheAsync();
    }

    internal void BuildNav()
    {
        NavItems.Clear();
        if (Session.Can("tests", "view")) NavItems.Add(new NavItem("dashboard", "Dashboard", ""));
        if (Session.Can("samples", "view")) NavItems.Add(new NavItem("samples", "Samples", ""));
        if (Session.Can("samples", "create") && Session.Can("clients", "view") && Session.Can("catalogue", "view")) NavItems.Add(new NavItem("register", "Register samples", ""));
        if (Session.Can("tests", "view")) NavItems.Add(new NavItem("tests", "Tests", ""));
    }

    [RelayCommand]
    private async Task SyncCacheAsync()
    {
        try
        {
            var rows = await _cache.SyncAsync(_api);
            Status = $"Client and test lists up to date ({DateTime.Now:t}){(rows > 0 ? $", {rows} updated" : "")}.";
        }
        catch (Exception ex)
        {
            Status = "Could not refresh the client and test lists: " + ApiErrors.Describe(ex);
        }
    }

    private bool _syncingNav;

    partial void OnSelectedNavChanged(NavItem? value)
    {
        if (!_syncingNav && value is not null && CurrentPage?.GetType() != PageType(value.Key))
            Go(value.Key);
    }

    /// <summary>Highlights the menu section the current screen belongs to (a test detail sits under Tests).</summary>
    private void SyncNav()
    {
        var key = CurrentPage switch
        {
            DashboardViewModel => "dashboard",
            SamplesViewModel or SampleDetailViewModel or RequestDetailViewModel => "samples",
            RegisterSampleViewModel => "register",
            TestsViewModel or TestDetailViewModel => "tests",
            _ => null,
        };
        _syncingNav = true;
        SelectedNav = NavItems.FirstOrDefault(n => n.Key == key);
        _syncingNav = false;
    }

    public void Go(string page)
    {
        PageViewModel? vm = page switch
        {
            "dashboard" => _pages.Create<DashboardViewModel>(),
            "samples" => _pages.Create<SamplesViewModel>(),
            "register" => _pages.Create<RegisterSampleViewModel>(),
            "tests" => _pages.Create<TestsViewModel>(),
            _ => null,
        };
        Show(vm);
    }

    private static Type? PageType(string key) => key switch
    {
        "dashboard" => typeof(DashboardViewModel),
        "samples" => typeof(SamplesViewModel),
        "register" => typeof(RegisterSampleViewModel),
        "tests" => typeof(TestsViewModel),
        _ => null,
    };

    public async Task OpenSampleAsync(Guid id)
    {
        var vm = _pages.Create<SampleDetailViewModel>();
        vm.Id = id;
        Show(vm);
        await Task.CompletedTask;
    }

    public async Task OpenTestAsync(Guid id)
    {
        var vm = _pages.Create<TestDetailViewModel>();
        vm.Id = id;
        Show(vm);
        await Task.CompletedTask;
    }

    public async Task OpenRequestAsync(Guid id)
    {
        var vm = _pages.Create<RequestDetailViewModel>();
        vm.Id = id;
        Show(vm);
        await Task.CompletedTask;
    }

    private readonly Stack<PageViewModel> _history = new();

    private void Show(PageViewModel? vm)
    {
        if (CurrentPage is not null && vm is not null) _history.Push(CurrentPage);
        CurrentPage = vm;
        SyncNav();
        BackCommand.NotifyCanExecuteChanged();
        _ = vm?.LoadAsync();
    }

    private bool CanBack() => _history.Count > 0;

    [RelayCommand(CanExecute = nameof(CanBack))]
    private void Back()
    {
        if (_history.Count == 0) return;
        CurrentPage = _history.Pop();
        SyncNav();
        BackCommand.NotifyCanExecuteChanged();
        _ = CurrentPage.LoadAsync();
    }

    [RelayCommand]
    private Task RefreshAsync() => CurrentPage?.LoadAsync() ?? Task.CompletedTask;

    /// <summary>A code from the USB scanner, or typed into the scan box.</summary>
    [RelayCommand]
    public async Task ScanAsync(string? code)
    {
        code ??= ScanText;
        if (string.IsNullOrWhiteSpace(code)) return;
        try
        {
            var hit = await Scanner.OpenAsync(code);
            Status = $"Scanned {hit.Code}.";
            ScanText = "";
        }
        catch (Exception ex)
        {
            Status = null;
            _dialogs.Error(ApiErrors.Describe(ex), "Scan");
        }
    }

    [RelayCommand]
    private async Task SignOutAsync()
    {
        await _auth.SignOutAsync();
        Session.Clear();
        _history.Clear();
        CurrentPage = null;
        SignedOut?.Invoke(this, EventArgs.Empty);
    }
}
