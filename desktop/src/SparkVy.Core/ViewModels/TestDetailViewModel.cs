using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Forms;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

public sealed record DisplayRow(string Label, string Value);

/// <summary>One test: status buttons (only the moves the server allows this user), result entry built from the
/// test's form, attachments, and assignment. Every save sends the version it was loaded at (If-Match).</summary>
public sealed partial class TestDetailViewModel(ISparkVyApi api, Session session, IDialogs dialogs, Connectivity connectivity,
    INavigator navigator) : PageViewModel
{
    public Guid Id { get; set; }
    public override string Title => Job?.Job_code ?? "Test";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(Title), nameof(CanEnterResults), nameof(CanAssign), nameof(HasReport))]
    private JobDetail? _job;

    [ObservableProperty] private string _labNotes = "";
    [ObservableProperty] private Staff? _assignee;
    [ObservableProperty] private FilterOption? _priority;
    [ObservableProperty] private bool _attachmentVisibleToCustomer;

    public ObservableCollection<FieldEditor> ResultFields { get; } = [];
    public ObservableCollection<DisplayRow> IntakeRows { get; } = [];
    public ObservableCollection<StatusLog> History { get; } = [];
    public ObservableCollection<Attachment> Attachments { get; } = [];
    public ObservableCollection<NextAction> Actions { get; } = [];
    private IReadOnlyList<Staff>? _staffList;
    public IReadOnlyList<Staff> StaffList => _staffList ??= [new Staff { Id = 0, Username = "", Name = "Nobody" }, .. session.Staff];
    public IReadOnlyList<FilterOption> Priorities { get; } = [new("normal", "Normal"), new("urgent", "Urgent")];

    private static readonly string[] ResultStatuses = ["in_testing", "completed"];

    /// <summary>Results can be entered while the test is in progress or completed (before the report is out).</summary>
    public bool CanEnterResults => Job is not null && session.Can("tests", "edit") && ResultStatuses.Contains(Wire(Job.Status));
    public bool CanAssign => Job is not null && session.Can("tests", "edit");
    public bool HasReport => Job?.Report_file_id is not null;
    public bool IsOnline => connectivity.IsOnline;

    public override Task LoadAsync() => RunAsync(async () => Show(await api.Tests_retrieveAsync(Id)));

    internal void Show(JobDetail job)
    {
        Job = job;
        LabNotes = job.Lab_notes ?? "";
        ResultFields.Clear();
        foreach (var editor in FieldEditor.Build(job.Result_fields, job.Result_data)) ResultFields.Add(editor);
        IntakeRows.Clear();
        var intake = FieldEditor.ReadValues(job.Intake_data);
        foreach (var spec in job.Intake_fields ?? [])
            IntakeRows.Add(new DisplayRow(spec.Label, Format(new FieldEditor(spec, intake.GetValueOrDefault(spec.Key)).ToValue(), spec.Unit)));
        History.Clear();
        foreach (var h in (job.History ?? []).OrderByDescending(h => h.Changed_at)) History.Add(h);
        Attachments.Clear();
        foreach (var a in job.Attachments ?? []) Attachments.Add(a);
        Actions.Clear();
        foreach (var a in job.Next_actions ?? []) Actions.Add(a);
        Assignee = StaffList.FirstOrDefault(s => s.Username == job.Assigned_to) ?? StaffList[0];
        Priority = Priorities.First(p => p.Value == Wire(job.Priority));
    }

    private static string Format(object? value, string? unit) => value switch
    {
        null => "",
        bool b => b ? "Yes" : "No",
        IEnumerable<string> many => string.Join(", ", many),
        _ => string.IsNullOrEmpty(unit) || string.IsNullOrEmpty(value.ToString()) ? value.ToString() ?? "" : $"{value} {unit}",
    };

    private static string Wire<T>(T value) where T : struct, Enum => EnumMemberConverter.ToWire(value);

    /// <summary>A status button: asks for the note when the move needs one, and for the signed PDF on "Report Ready".</summary>
    [RelayCommand]
    private async Task DoActionAsync(NextAction? action)
    {
        if (Job is null || action is null) return;
        if (!connectivity.IsOnline)
        {
            Error = "You are offline. Status changes need a connection.";
            return;
        }
        var note = "";
        if (action.Note_required)
        {
            var answer = dialogs.Prompt($"Why? (\"{action.Label}\" needs a reason, which is kept in the test history.)", action.Label, required: true);
            if (answer is null) return;
            note = answer;
        }
        var status = EnumMemberConverter.FromWire<TestStatusEnum>(action.Status);
        if (action.Status == "report_uploaded")
        {
            var path = dialogs.PickFile("Signed report (PDF)|*.pdf");
            if (path is null) return;
            await RunAsync(async () =>
            {
                await using var stream = File.OpenRead(path);
                using (IfMatch.Use(Job.Version))
                    Show(await api.Tests_status_with_reportAsync(Id, status, note, new FileParameter(stream, Path.GetFileName(path), "application/pdf")));
            });
            return;
        }
        if (action.Status is "rejected" or "cancelled" && !dialogs.Confirm($"{action.Label} {Job.Job_code}? This cannot be undone from the desktop.", action.Label))
            return;
        await RunAsync(async () =>
        {
            using (IfMatch.Use(Job.Version))
                Show(await api.Tests_status_createAsync(Id, new StatusChangeRequest { Status = status, Note = note }));
        });
    }

    [RelayCommand]
    private async Task SaveResultsAsync()
    {
        if (Job is null) return;
        var invalid = ResultFields.Select(f => f.Validate()).Count(e => e is not null);
        if (invalid > 0)
        {
            Error = invalid == 1 ? "One result needs attention." : $"{invalid} results need attention.";
            return;
        }
        var body = new Dictionary<string, object> { ["values"] = FieldEditor.Collect(ResultFields), ["lab_notes"] = LabNotes };
        await RunAsync(async () =>
        {
            using (IfMatch.Use(Job.Version))
                Show(await api.Tests_results_updateAsync(Id, body));
        });
    }

    protected override void OnFailed(Exception error)
    {
        foreach (var (key, message) in ApiErrors.FieldErrors(error))
            if (ResultFields.FirstOrDefault(f => f.Key == key) is { } field)
                field.Error = message;
    }

    [RelayCommand]
    private async Task AssignAsync()
    {
        if (Job is null) return;
        var request = new AssignRequest
        {
            Assigned_to = Assignee is { Id: > 0 } a ? a.Id : null,
            Priority = EnumMemberConverter.FromWire<PriorityEnum>(Priority?.Value ?? "normal"),
        };
        await RunAsync(async () =>
        {
            using (IfMatch.Use(Job.Version))
                Show(await api.Tests_assign_createAsync(Id, request));
        });
    }

    [RelayCommand]
    private async Task AttachFileAsync()
    {
        var path = dialogs.PickFile("Raw data and photos|*.pdf;*.csv;*.xlsx;*.xls;*.txt;*.jpg;*.jpeg;*.png|All files|*.*");
        if (path is null) return;
        await RunAsync(async () =>
        {
            await using var stream = File.OpenRead(path);
            Show(await api.Tests_files_createAsync(Id, new FileParameter(stream, Path.GetFileName(path)), AttachmentVisibleToCustomer));
        });
    }

    [RelayCommand]
    private Task OpenAttachmentAsync(Attachment? attachment) => attachment is null ? Task.CompletedTask : OpenFileAsync(attachment.File_id);

    [RelayCommand]
    private Task OpenReportAsync() => Job?.Report_file_id is { } id ? OpenFileAsync(id) : Task.CompletedTask;

    private Task OpenFileAsync(Guid fileId) => RunAsync(async () =>
    {
        var link = await api.Files_link_retrieveAsync(fileId);
        dialogs.OpenUrl(link.Url);
    });

    [RelayCommand]
    private Task OpenSampleAsync() => Job is null ? Task.CompletedTask : SampleOf(Job);

    private async Task SampleOf(JobDetail job)
    {
        var hit = await api.Samples_by_code_retrieveAsync(job.Sample_code);
        await navigator.OpenSampleAsync(hit.Id);
    }
}
