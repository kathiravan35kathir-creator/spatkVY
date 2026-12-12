using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

/// <summary>One submission (request) with all its samples: the screen staff land on after registering at the counter.</summary>
public sealed partial class RequestDetailViewModel(ISparkVyApi api, INavigator navigator, ILabelPrinter printer) : PageViewModel
{
    public Guid Id { get; set; }
    public override string Title => Request?.Request_no ?? "Request";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(Title))]
    private RequestDetail? _request;

    public ObservableCollection<Sample> Samples { get; } = [];

    public override Task LoadAsync() => RunAsync(async () =>
    {
        Request = await api.Requests_retrieveAsync(Id);
        Samples.Clear();
        foreach (var s in Request.Samples ?? []) Samples.Add(s);
    });

    [RelayCommand]
    private void PrintAllLabels()
    {
        if (Samples.Count > 0) printer.Print(Samples.Select(SampleLabel.From).ToList());
    }

    [RelayCommand]
    private Task OpenSampleAsync(Sample? sample) => sample is null ? Task.CompletedTask : navigator.OpenSampleAsync(sample.Id);
}
