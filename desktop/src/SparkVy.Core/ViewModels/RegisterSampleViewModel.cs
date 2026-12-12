using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Cache;
using SparkVy.Core.Forms;
using SparkVy.Core.Services;

namespace SparkVy.Core.ViewModels;

/// <summary>
/// Counter registration: a client walks in with samples. Same result as the client filling the form link
/// (request, sample codes, test jobs); optionally marks every sample received and prints the labels.
/// Client and test lists come from the local cache so search is instant.
/// </summary>
public sealed partial class RegisterSampleViewModel : PageViewModel
{
    private readonly ISparkVyApi _api;
    private readonly LocalCache _cache;
    private readonly Session _session;
    private readonly INavigator _navigator;
    private readonly ILabelPrinter _printer;
    private readonly IDialogs _dialogs;
    private readonly Connectivity _connectivity;

    public RegisterSampleViewModel(ISparkVyApi api, LocalCache cache, Session session, INavigator navigator, ILabelPrinter printer,
        IDialogs dialogs, Connectivity connectivity)
    {
        _api = api;
        _cache = cache;
        _session = session;
        _navigator = navigator;
        _printer = printer;
        _dialogs = dialogs;
        _connectivity = connectivity;
        _receiveNow = session.Can("samples", "edit");
    }

    public override string Title => "Register samples";

    [ObservableProperty] private string _clientQuery = "";
    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(SubmitCommand))]
    private ClientList? _client;
    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(SubmitCommand))]
    private SyncContact? _contact;
    [ObservableProperty] private FilterOption? _category;
    [ObservableProperty] private string _reference = "";
    [ObservableProperty] private string _notes = "";
    [ObservableProperty] private bool _receiveNow;

    public ObservableCollection<ClientList> ClientResults { get; } = [];
    public ObservableCollection<SyncContact> Contacts { get; } = [];
    public ObservableCollection<MaterialEntry> Materials { get; } = [];
    public IReadOnlyList<FilterOption> Categories { get; } = [new("industry", "Industry"), new("academy", "Academy")];
    public bool CanReceive => _session.Can("samples", "edit");
    public IReadOnlyList<TestType> TestTypes { get; private set; } = [];

    public override Task LoadAsync()
    {
        TestTypes = _cache.ActiveTestTypes();
        OnPropertyChanged(nameof(TestTypes));
        if (Materials.Count == 0) AddMaterial();
        SearchClients();
        return Task.CompletedTask;
    }

    partial void OnClientQueryChanged(string value) => SearchClients();

    private void SearchClients()
    {
        ClientResults.Clear();
        foreach (var c in _cache.SearchClients(ClientQuery)) ClientResults.Add(c);
    }

    partial void OnClientChanged(ClientList? value)
    {
        Contacts.Clear();
        Contact = null;
        if (value is null) return;
        foreach (var c in _cache.ContactsFor(value.Id)) Contacts.Add(c);
        Contact = Contacts.FirstOrDefault();
        Category = Categories.FirstOrDefault(c => c.Value == EnumMemberConverter.ToWire(value.Customer_category)) ?? Categories[0];
    }

    [RelayCommand]
    private void AddMaterial() => Materials.Add(new MaterialEntry(TestTypes, Materials.Count + 1));

    [RelayCommand]
    private void RemoveMaterial(MaterialEntry? entry)
    {
        if (entry is null || Materials.Count <= 1) return;
        Materials.Remove(entry);
        for (var i = 0; i < Materials.Count; i++) Materials[i].Number = i + 1;
    }

    private bool CanSubmit() => Client is not null && Contact is not null;

    /// <summary>Checks everything locally first so the user sees all problems at once; the server checks again.</summary>
    internal string? Validate()
    {
        if (Client is null || Contact is null) return "Choose the client and the contact person.";
        var problems = new List<string>();
        foreach (var m in Materials)
        {
            if (string.IsNullOrWhiteSpace(m.Material)) problems.Add($"Sample {m.Number}: enter what the material is.");
            var chosen = m.Tests.Where(t => t.IsSelected).ToList();
            if (chosen.Count == 0) problems.Add($"Sample {m.Number}: choose at least one test.");
            foreach (var t in chosen)
                if (t.Fields.Select(f => f.Validate()).Any(e => e is not null))
                    problems.Add($"Sample {m.Number}, {t.TestType.Name}: some details need attention.");
        }
        return problems.Count == 0 ? null : string.Join("\n", problems);
    }

    internal RegisterRequest BuildRequest() => new()
    {
        Customer = Client!.Id,
        Contact = Contact!.Id,
        Customer_reference = Reference.Trim(),
        Notes = Notes.Trim(),
        Applicant_category = EnumMemberConverter.FromWire<RegisterApplicantCategoryEnum>(Category?.Value ?? "industry"),
        Receive_now = ReceiveNow && CanReceive,
        Materials = Materials.Select(m => new MaterialRequest
        {
            Material = m.Material.Trim(),
            Description = m.Description.Trim(),
            Quantity = m.Quantity.Trim(),
            Nature = m.Nature?.Value ?? "",
            Elements_present = m.ElementsPresent.Trim(),
            Safety_info = m.SafetyInfo.Trim(),
            Tests = m.Tests.Where(t => t.IsSelected).Select(t => new TestRequestRequest
            {
                Test_type = t.TestType.Id,
                Values = FieldEditor.Collect(t.Fields)!,
            }).ToList(),
        }).ToList(),
    };

    [RelayCommand(CanExecute = nameof(CanSubmit))]
    private async Task SubmitAsync()
    {
        if (!_connectivity.IsOnline)
        {
            Error = "You are offline. Registering samples needs a connection.";
            return;
        }
        if (Validate() is { } problem)
        {
            Error = problem;
            return;
        }
        RequestDetail? created = null;
        if (!await RunAsync(async () => created = await _api.Requests_register_createAsync(BuildRequest())) || created is null)
            return;
        var codes = string.Join(", ", (created.Samples ?? []).Select(s => s.Sample_code));
        if (_dialogs.Confirm($"Registered {created.Request_no}: {codes}.\n\nPrint the sample labels now?", "Samples registered"))
            _printer.Print((created.Samples ?? []).Select(SampleLabel.From).ToList());
        await _navigator.OpenRequestAsync(created.Id);
    }
}

public sealed partial class MaterialEntry : ObservableObject
{
    public MaterialEntry(IEnumerable<TestType> testTypes, int number)
    {
        Number = number;
        _nature = Natures[0];
        Tests = new ObservableCollection<TestChoice>(testTypes.Select(t => new TestChoice(t)));
    }

    [ObservableProperty] private int _number;
    [ObservableProperty] private string _material = "";
    [ObservableProperty] private string _description = "";
    [ObservableProperty] private string _quantity = "";
    [ObservableProperty] private FilterOption? _nature;
    [ObservableProperty] private string _elementsPresent = "";
    [ObservableProperty] private string _safetyInfo = "";

    public ObservableCollection<TestChoice> Tests { get; }

    public static IReadOnlyList<FilterOption> Natures { get; } =
        [new("", "—"), .. Enum.GetValues<NatureEnum>().Select(n => new FilterOption(EnumMemberConverter.ToWire(n), n.ToString()))];
}

/// <summary>A test the sample may get; ticking it shows that test's own intake questions.</summary>
public sealed partial class TestChoice(TestType testType) : ObservableObject
{
    public TestType TestType { get; } = testType;
    public string Label => string.IsNullOrEmpty(TestType.Code) ? TestType.Name : $"{TestType.Name} ({TestType.Code})";

    [ObservableProperty] private bool _isSelected;

    public ObservableCollection<FieldEditor> Fields { get; } = new(
        (testType.Form_fields ?? []).Where(f => f.Audience == AudienceEnum.Intake).Select(f => new FieldEditor(f)).Where(f => f.IsSupported));
}
