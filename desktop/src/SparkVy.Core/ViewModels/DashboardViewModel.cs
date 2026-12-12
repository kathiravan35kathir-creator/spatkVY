using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

public enum StepState { Todo, Done, Current }

/// <summary>One sample on the live tracker: its stage as a 5-step bar plus its tests.</summary>
public sealed record LiveSampleRow(LiveSample Sample, IReadOnlyList<StepState> Steps)
{
    public static LiveSampleRow From(LiveSample sample, int stageCount) => new(sample,
        Enumerable.Range(0, stageCount).Select(i => i < sample.Stage_index ? StepState.Done
                                                  : i == sample.Stage_index ? StepState.Current : StepState.Todo).ToList());
}

public sealed partial class DashboardViewModel(ISparkVyApi api, INavigator navigator) : PageViewModel
{
    public override string Title => "Dashboard";

    [ObservableProperty] private DashboardCounts? _counts;
    [ObservableProperty] private DateTimeOffset? _liveUpdatedAt;
    [ObservableProperty] private string? _liveError;
    public ObservableCollection<Workload> Workload { get; } = [];
    public ObservableCollection<JobList> Overdue { get; } = [];
    public ObservableCollection<LiveSampleRow> LiveSamples { get; } = [];
    public ObservableCollection<LiveEvent> LiveEvents { get; } = [];
    public ObservableCollection<string> Stages { get; } = [];

    public override Task LoadAsync() => RunAsync(async () =>
    {
        var data = await api.Dashboard_lab_retrieveAsync();
        Counts = data.Counts;
        Workload.Clear();
        foreach (var w in data.Workload ?? []) Workload.Add(w);
        Overdue.Clear();
        foreach (var j in data.Overdue ?? []) Overdue.Add(j);
        await RefreshLiveAsync();
    });

    /// <summary>Polled every 15 seconds while the dashboard is on screen. Failures only show a small note.</summary>
    [RelayCommand]
    public async Task RefreshLiveAsync()
    {
        try
        {
            var feed = await api.Dashboard_live_retrieveAsync();
            var stages = feed.Stages?.ToList() ?? [];
            if (!Stages.SequenceEqual(stages))
            {
                Stages.Clear();
                foreach (var s in stages) Stages.Add(s);
            }
            LiveSamples.Clear();
            foreach (var s in feed.Samples ?? []) LiveSamples.Add(LiveSampleRow.From(s, Math.Max(stages.Count, 5)));
            LiveEvents.Clear();
            foreach (var e in feed.Events ?? []) LiveEvents.Add(e);
            LiveUpdatedAt = DateTimeOffset.Now;
            LiveError = null;
        }
        catch (Exception ex)
        {
            LiveError = "Live feed not updated: " + Api.ApiErrors.Describe(ex);
        }
    }

    [RelayCommand]
    private Task OpenTestAsync(JobList? job) => job is null ? Task.CompletedTask : navigator.OpenTestAsync(job.Id);

    [RelayCommand]
    private Task OpenLiveSampleAsync(LiveSampleRow? row) => row is null ? Task.CompletedTask : navigator.OpenSampleAsync(row.Sample.Id);

    [RelayCommand]
    private Task OpenLiveTestAsync(LiveTest? test) => test is null ? Task.CompletedTask : navigator.OpenTestAsync(test.Id);
}
