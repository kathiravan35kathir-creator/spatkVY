using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

public sealed partial class TestsViewModel : PageViewModel
{
    public const int PageSize = 50;
    private readonly ISparkVyApi _api;
    private readonly INavigator _navigator;

    public TestsViewModel(ISparkVyApi api, INavigator navigator, Session session)
    {
        _api = api;
        _navigator = navigator;
        Statuses = [new("open", "All open tests"), new("", "Every status"),
            .. (session.Lookups?.Test_statuses ?? []).Select(c => new FilterOption(c.Value, c.Label))];
        _status = Statuses[0];
    }

    public override string Title => "Tests";
    public IReadOnlyList<FilterOption> Statuses { get; }

    [ObservableProperty] private string _query = "";
    [ObservableProperty] private FilterOption? _status;
    [ObservableProperty] private bool _mineOnly;
    [ObservableProperty] private bool _overdueOnly;
    [ObservableProperty] private bool _urgentOnly;
    [ObservableProperty] private JobList? _selected;
    [ObservableProperty] private int _page = 1;
    [ObservableProperty] private int _total;

    public ObservableCollection<JobList> Items { get; } = [];
    public bool HasNext => Page * PageSize < Total;
    public bool HasPrevious => Page > 1;
    public string PageText => Total == 0 ? "No tests" : $"{(Page - 1) * PageSize + 1}–{Math.Min(Page * PageSize, Total)} of {Total}";

    partial void OnStatusChanged(FilterOption? value) => _ = SearchAsync();
    partial void OnMineOnlyChanged(bool value) => _ = SearchAsync();
    partial void OnOverdueOnlyChanged(bool value) => _ = SearchAsync();
    partial void OnUrgentOnlyChanged(bool value) => _ = SearchAsync();

    public override Task LoadAsync() => RunAsync(async () =>
    {
        var result = await _api.Tests_listAsync(
            q: string.IsNullOrWhiteSpace(Query) ? null : Query.Trim(),
            status: string.IsNullOrEmpty(Status?.Value) ? null : Status.Value,
            mine: MineOnly ? "1" : null,
            overdue: OverdueOnly ? "1" : null,
            priority: UrgentOnly ? "urgent" : null,
            page: Page, page_size: PageSize);
        Total = result.Count;
        Items.Clear();
        foreach (var j in result.Results ?? []) Items.Add(j);
        OnPropertyChanged(nameof(HasNext));
        OnPropertyChanged(nameof(HasPrevious));
        OnPropertyChanged(nameof(PageText));
    });

    [RelayCommand]
    private Task SearchAsync()
    {
        Page = 1;
        return LoadAsync();
    }

    [RelayCommand]
    private Task NextAsync()
    {
        if (!HasNext) return Task.CompletedTask;
        Page++;
        return LoadAsync();
    }

    [RelayCommand]
    private Task PreviousAsync()
    {
        if (!HasPrevious) return Task.CompletedTask;
        Page--;
        return LoadAsync();
    }

    [RelayCommand]
    private Task OpenAsync(JobList? job) => (job ?? Selected) is { } j ? _navigator.OpenTestAsync(j.Id) : Task.CompletedTask;
}
