using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

public sealed record FilterOption(string Value, string Label);

public sealed partial class SamplesViewModel(ISparkVyApi api, INavigator navigator, ILabelPrinter printer) : PageViewModel
{
    public const int PageSize = 50;

    public override string Title => "Samples";

    public IReadOnlyList<FilterOption> Filters { get; } =
    [
        new("", "All samples"),
        new("not_received", "Waiting to be received"),
        new("in_lab", "In the lab"),
    ];

    [ObservableProperty] private string _query = "";
    [ObservableProperty] private FilterOption? _filter;
    [ObservableProperty] private Sample? _selected;
    [ObservableProperty] private int _page = 1;
    [ObservableProperty] private int _total;

    public ObservableCollection<Sample> Items { get; } = [];
    public bool HasNext => Page * PageSize < Total;
    public bool HasPrevious => Page > 1;
    public string PageText => Total == 0 ? "No samples" : $"{(Page - 1) * PageSize + 1}–{Math.Min(Page * PageSize, Total)} of {Total}";

    partial void OnFilterChanged(FilterOption? value) => _ = SearchAsync();

    public override Task LoadAsync() => RunAsync(async () =>
    {
        var filter = Filter?.Value ?? "";
        var result = await api.Samples_listAsync(
            in_lab: filter == "in_lab" ? "1" : null,
            received: filter == "not_received" ? "0" : null,
            q: string.IsNullOrWhiteSpace(Query) ? null : Query.Trim(),
            page: Page, page_size: PageSize);
        Total = result.Count;
        Items.Clear();
        foreach (var s in result.Results ?? []) Items.Add(s);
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
    private Task OpenAsync(Sample? sample) => (sample ?? Selected) is { } s ? navigator.OpenSampleAsync(s.Id) : Task.CompletedTask;

    [RelayCommand]
    private void PrintLabel(Sample? sample)
    {
        if ((sample ?? Selected) is { } s) printer.Print([SampleLabel.From(s)]);
    }
}
