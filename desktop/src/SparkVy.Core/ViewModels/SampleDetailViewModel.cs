using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

public sealed partial class SampleDetailViewModel(ISparkVyApi api, Session session, INavigator navigator, ILabelPrinter printer,
    Connectivity connectivity, IDialogs dialogs) : PageViewModel
{
    public Guid Id { get; set; }
    public override string Title => Sample?.Sample_code ?? "Sample";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(Title), nameof(IsReceived), nameof(CanReceive))]
    [NotifyCanExecuteChangedFor(nameof(ReceiveCommand))]
    private Sample? _sample;

    [ObservableProperty] private string _condition = "";
    [ObservableProperty] private string _location = "";

    public ObservableCollection<JobList> Jobs { get; } = [];
    public bool IsReceived => Sample?.Received_at is not null;

    /// <summary>Receiving needs the samples "edit" right and a connection (writes never queue offline).</summary>
    public bool CanReceive => Sample is not null && !IsReceived && session.Can("samples", "edit") && connectivity.IsOnline;

    public override Task LoadAsync() => RunAsync(async () => Show(await api.Samples_retrieveAsync(Id)));

    private void Show(Sample sample)
    {
        Sample = sample;
        Condition = sample.Condition_on_receipt ?? "";
        Location = sample.Storage_location ?? "";
        Jobs.Clear();
        foreach (var j in sample.Jobs ?? []) Jobs.Add(j);
    }

    [RelayCommand(CanExecute = nameof(CanReceive))]
    private async Task ReceiveAsync()
    {
        var ok = await RunAsync(async () =>
            Show(await api.Samples_receive_createAsync(Id, new ReceiveRequest { Condition = Condition.Trim(), Location = Location.Trim() })));
        if (ok && dialogs.Confirm($"{Sample!.Sample_code} received. Print its label now?", "Sample received"))
            PrintLabel();
    }

    [RelayCommand]
    private void PrintLabel()
    {
        if (Sample is not null) printer.Print([SampleLabel.From(Sample)]);
    }

    [RelayCommand]
    private Task OpenTestAsync(JobList? job) => job is null ? Task.CompletedTask : navigator.OpenTestAsync(job.Id);

    [RelayCommand]
    private Task OpenRequestAsync() => Sample is null ? Task.CompletedTask : navigator.OpenRequestAsync(Sample.Request_id);
}
