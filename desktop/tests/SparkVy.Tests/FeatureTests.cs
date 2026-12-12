using System.Text.Json;
using NSubstitute;
using NSubstitute.ExceptionExtensions;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Auth;
using SparkVy.Core.Cache;
using SparkVy.Core.Forms;
using SparkVy.Core.Scanning;
using SparkVy.Core.Services;
using SparkVy.Core.ViewModels;

namespace SparkVy.Tests;

public class ScannerTests
{
    private static readonly DateTimeOffset T0 = new(2026, 12, 11, 10, 0, 0, TimeSpan.Zero);

    [Fact]
    public void Fast_keys_ending_in_enter_are_a_scan()
    {
        var buffer = new ScannerBuffer();
        var t = T0;
        foreach (var c in "SVY-2612-0001") buffer.Feed(c, t = t.AddMilliseconds(8));
        Assert.Equal("SVY-2612-0001", buffer.Enter(t.AddMilliseconds(8)));
    }

    [Fact]
    public void Human_typing_is_not_a_scan()
    {
        var buffer = new ScannerBuffer();
        var t = T0;
        foreach (var c in "SVY-2612-0001") buffer.Feed(c, t = t.AddMilliseconds(180));
        Assert.Null(buffer.Enter(t.AddMilliseconds(150)));
    }

    [Fact]
    public void Short_bursts_are_ignored()
    {
        var buffer = new ScannerBuffer();
        buffer.Feed('a', T0);
        buffer.Feed('b', T0.AddMilliseconds(5));
        Assert.Null(buffer.Enter(T0.AddMilliseconds(10)));
    }

    [Theory]
    [InlineData("svy-2612-0001", "SVY-2612-0001")]
    [InlineData("https://admin.sparkvy.example/lab/s/SVY-2612-0001/", "SVY-2612-0001")]
    [InlineData("  SVY-2612-0001-T2 \r", "SVY-2612-0001-T2")]
    public void Scan_codes_and_qr_links_normalise(string raw, string code) => Assert.Equal(code, ScanRouter.Normalise(raw));

    [Fact]
    public async Task Scan_opens_the_matching_screen()
    {
        var api = Substitute.For<ISparkVyApi>();
        var navigator = Substitute.For<INavigator>();
        var testId = Guid.NewGuid();
        api.Samples_by_code_retrieveAsync("SVY-2612-0001-T1", Arg.Any<CancellationToken>())
            .Returns(new ScanResult { Kind = ScanResultKindEnum.Test, Id = testId, Code = "SVY-2612-0001-T1" });

        await new ScanRouter(api, navigator).OpenAsync("svy-2612-0001-t1");

        await navigator.Received().OpenTestAsync(testId);
    }
}

public class FieldEditorTests
{
    [Fact]
    public void Required_and_number_rules()
    {
        var load = new FieldEditor(Fakes.Field("load", "number", required: true, min: "0", max: "500"));
        Assert.Equal("Required.", load.Validate());
        load.Text = "abc";
        Assert.Equal("Enter a number.", load.Validate());
        load.Text = "-1";
        Assert.Equal("Must be at least 0.", load.Validate());
        load.Text = "12.50";
        Assert.Null(load.Validate());
        Assert.Equal("12.50", load.ToValue());
    }

    [Fact]
    public void Select_must_be_one_of_the_options()
    {
        var grade = new FieldEditor(Fakes.Field("grade", "select", options: ["Fe415", "Fe500"])) { Text = "Fe999" };
        Assert.Equal("Choose one of the options.", grade.Validate());
        grade.Text = "Fe500";
        Assert.Null(grade.Validate());
    }

    [Fact]
    public void Loads_saved_values_from_server_json()
    {
        using var doc = JsonDocument.Parse("""{"done":true,"when":"2026-12-01","tags":["a","c"],"load":12.5}""");
        var data = doc.RootElement.Clone();
        var editors = FieldEditor.Build(
            [Fakes.Field("done", "checkbox"), Fakes.Field("when", "date"), Fakes.Field("tags", "multiselect", options: ["a", "b", "c"]),
             Fakes.Field("load", "number")], data).ToList();

        var values = FieldEditor.Collect(editors);
        Assert.Equal(true, values["done"]);
        Assert.Equal("2026-12-01", values["when"]);
        Assert.Equal(["a", "c"], (List<string>)values["tags"]!);
        Assert.Equal("12.5", values["load"]);
    }

    [Fact]
    public void File_fields_are_left_to_the_web()
    {
        var file = new FieldEditor(Fakes.Field("photo", "file", required: true));
        Assert.False(file.IsSupported);
        Assert.Null(file.Validate());
        Assert.Empty(FieldEditor.Collect([file]));
    }
}

public class LocalCacheTests : IDisposable
{
    private readonly string _path = Path.Combine(Path.GetTempPath(), $"svy-cache-{Guid.NewGuid():N}.db");

    [Fact]
    public void Sync_fills_search_contacts_and_catalogue()
    {
        using var cache = new LocalCache(_path);
        var acme = Guid.NewGuid();
        cache.Apply(new Sync
        {
            Server_time = DateTimeOffset.Parse("2026-12-11T10:00:00Z"),
            Clients =
            [
                new ClientList { Id = acme, Party_name = "Acme Steels", Party_code = "C-001", Phone_number = "9840000000", Billing_city = "Chennai", Is_active = true },
                new ClientList { Id = Guid.NewGuid(), Party_name = "Old Client", Is_active = false },
            ],
            Contacts =
            [
                new SyncContact { Id = Guid.NewGuid(), Customer = acme, Name = "Zara", Is_primary = false },
                new SyncContact { Id = Guid.NewGuid(), Customer = acme, Name = "Mani", Is_primary = true },
            ],
            Test_types =
            [
                new TestType { Id = Guid.NewGuid(), Name = "Tensile", Is_active = true, Current_version = 2, Form_fields = [Fakes.Field("grade", "text", audience: "intake")] },
                new TestType { Id = Guid.NewGuid(), Name = "Draft test", Is_active = true, Current_version = 0 },
            ],
        });

        Assert.Equal("Acme Steels", Assert.Single(cache.SearchClients("acme chennai")).Party_name);
        Assert.Single(cache.SearchClients("9840"));
        Assert.Empty(cache.SearchClients("old"));                 // inactive clients are hidden
        Assert.Equal(["Mani", "Zara"], cache.ContactsFor(acme).Select(c => c.Name)); // primary contact first
        var tensile = Assert.Single(cache.ActiveTestTypes());      // unpublished tests are hidden
        Assert.Equal("grade", tensile.Form_fields.Single().Key);
        Assert.Equal(DateTimeOffset.Parse("2026-12-11T10:00:00Z"), cache.LastSync);
    }

    [Fact]
    public void Later_sync_updates_rows_in_place()
    {
        using var cache = new LocalCache(_path);
        var id = Guid.NewGuid();
        cache.Apply(new Sync { Server_time = DateTimeOffset.UtcNow, Clients = [new ClientList { Id = id, Party_name = "Acme", Is_active = true }] });
        cache.Apply(new Sync { Server_time = DateTimeOffset.UtcNow, Clients = [new ClientList { Id = id, Party_name = "Acme Steels Ltd", Is_active = true }] });
        Assert.Equal("Acme Steels Ltd", Assert.Single(cache.SearchClients("")).Party_name);
    }

    public void Dispose()
    {
        Microsoft.Data.Sqlite.SqliteConnection.ClearAllPools();
        File.Delete(_path);
    }
}

public class LoginViewModelTests
{
    [Fact]
    public async Task Code_step_then_signed_in()
    {
        var anon = Substitute.For<ISparkVyApi>();
        anon.Auth_loginAsync(Arg.Any<LoginRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new LoginResult { Otp_required = true, Challenge = "CH" });
        anon.Auth_otpAsync(Arg.Any<OTPRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new TokenPair { Access = "A", Refresh = "R" });
        var vm = new LoginViewModel(new AuthService(anon, new MemoryTokenStore())) { Username = "asha", Password = "pw" };
        var signedIn = false;
        vm.SignedIn += (_, _) => signedIn = true;

        await vm.SignInCommand.ExecuteAsync(null);
        Assert.True(vm.IsCodeStep);
        Assert.Equal("", vm.Password); // not kept in memory after use
        Assert.False(vm.VerifyCommand.CanExecute(null));

        vm.Code = "123 456";
        await vm.VerifyCommand.ExecuteAsync(null);
        Assert.True(signedIn);
    }

    [Fact]
    public async Task Wrong_password_shows_the_server_message()
    {
        var anon = Substitute.For<ISparkVyApi>();
        anon.Auth_loginAsync(Arg.Any<LoginRequest>(), cancellationToken: Arg.Any<CancellationToken>()).ThrowsAsync(new ApiException("x", 401,
            """{"title":"Authentication failed","detail":"Wrong username or password. After 5 wrong attempts sign-in is locked for 15 minutes.","status":401}""",
            new Dictionary<string, IEnumerable<string>>(), null));
        var vm = new LoginViewModel(new AuthService(anon, new MemoryTokenStore())) { Username = "asha", Password = "bad" };

        await vm.SignInCommand.ExecuteAsync(null);

        Assert.StartsWith("Wrong username or password", vm.Error);
        Assert.False(vm.IsCodeStep);
    }
}

public class ShellViewModelTests
{
    private static ShellViewModel Shell(Session session) => new(Substitute.For<ISparkVyApi>(), new AuthService(Substitute.For<ISparkVyApi>(), new MemoryTokenStore()),
        session, null!, new Connectivity(), Substitute.For<IPageFactory>(), Substitute.For<IDialogs>());

    [Fact]
    public void Navigation_follows_the_role()
    {
        var lab = Shell(Fakes.SessionWith("tests.view", "tests.edit", "samples.view"));
        lab.BuildNav();
        Assert.Equal(["dashboard", "samples", "tests"], lab.NavItems.Select(n => n.Key));

        var front = Shell(Fakes.SessionWith("samples.view", "samples.create", "clients.view", "catalogue.view"));
        front.BuildNav();
        Assert.Equal(["samples", "register"], front.NavItems.Select(n => n.Key));

        var accounts = Shell(Fakes.SessionWith("sales.view"));
        accounts.BuildNav();
        Assert.Empty(accounts.NavItems);
    }

    [Fact]
    public async Task Signing_in_again_forgets_the_previous_users_screens()
    {
        var api = Substitute.For<ISparkVyApi>();
        api.Me_retrieveAsync(Arg.Any<CancellationToken>()).Returns(new Me { Modules = new Dictionary<string, ICollection<string>> { ["tests"] = ["view"] } });
        api.Lookups_retrieveAsync(Arg.Any<CancellationToken>()).Returns(new Lookups());
        var session = Fakes.SessionWith("tests.view");
        var pages = Substitute.For<IPageFactory>();
        ShellViewModel shell = null!;
        pages.Create<TestDetailViewModel>().Returns(_ => new TestDetailViewModel(api, session, Substitute.For<IDialogs>(), new Connectivity(), shell));
        pages.Create<DashboardViewModel>().Returns(_ => new DashboardViewModel(api, shell));
        shell = new ShellViewModel(api, new AuthService(api, new MemoryTokenStore()), session, null!, new Connectivity(), pages, Substitute.For<IDialogs>());
        shell.BuildNav();
        shell.Go("dashboard");
        await shell.OpenTestAsync(Guid.NewGuid());
        Assert.True(shell.BackCommand.CanExecute(null));

        await shell.StartAsync(); // session expired, someone signs in again

        Assert.IsType<DashboardViewModel>(shell.CurrentPage);
        Assert.False(shell.BackCommand.CanExecute(null));
    }

    [Fact]
    public async Task Detail_screens_highlight_their_section()
    {
        var api = Substitute.For<ISparkVyApi>();
        var session = Fakes.SessionWith("tests.view", "samples.view", "samples.create", "clients.view", "catalogue.view");
        var pages = Substitute.For<IPageFactory>();
        ShellViewModel shell = null!;
        pages.Create<TestDetailViewModel>().Returns(_ => new TestDetailViewModel(api, session, Substitute.For<IDialogs>(), new Connectivity(), shell));
        pages.Create<DashboardViewModel>().Returns(_ => new DashboardViewModel(api, shell));
        shell = new ShellViewModel(api, new AuthService(api, new MemoryTokenStore()), session, null!, new Connectivity(), pages, Substitute.For<IDialogs>());
        shell.BuildNav();

        shell.Go("dashboard");
        await shell.OpenTestAsync(Guid.NewGuid());

        Assert.IsType<TestDetailViewModel>(shell.CurrentPage); // highlighting did not navigate away
        Assert.Equal("tests", shell.SelectedNav?.Key);
        shell.BackCommand.Execute(null);
        Assert.Equal("dashboard", shell.SelectedNav?.Key);
    }
}

public class TestDetailViewModelTests
{
    private readonly ISparkVyApi _api = Substitute.For<ISparkVyApi>();
    private readonly IDialogs _dialogs = Substitute.For<IDialogs>();
    private readonly Connectivity _connectivity = new();

    private TestDetailViewModel Vm(JobDetail job, params string[] grants)
    {
        var vm = new TestDetailViewModel(_api, Fakes.SessionWith(grants.Length > 0 ? grants : ["tests.view", "tests.edit"]), _dialogs, _connectivity,
            Substitute.For<INavigator>()) { Id = job.Id };
        vm.Show(job);
        return vm;
    }

    [Fact]
    public void Shows_saved_results_intake_and_assignment()
    {
        var vm = Vm(Fakes.Job());
        Assert.Equal("12.5", vm.ResultFields.Single(f => f.Key == "load").Text);
        Assert.True(vm.ResultFields.Single(f => f.Key == "ok").IsChecked);
        Assert.Equal(new DisplayRow("GRADE", "Fe500"), vm.IntakeRows.Single());
        Assert.Equal("ravi", vm.Assignee!.Username);
        Assert.True(vm.CanEnterResults);
    }

    [Fact]
    public void Unassigned_test_selects_nobody_from_the_same_list()
    {
        var job = Fakes.Job();
        job.Assigned_to = null!;
        var vm = Vm(job);
        Assert.Same(vm.StaffList[0], vm.Assignee);
        Assert.Contains(vm.Assignee, vm.StaffList);
    }

    [Fact]
    public void Results_locked_outside_testing_or_without_the_right()
    {
        Assert.False(Vm(Fakes.Job(status: "pending")).CanEnterResults);
        Assert.False(Vm(Fakes.Job(status: "report_uploaded")).CanEnterResults);
        Assert.False(Vm(Fakes.Job(), "tests.view").CanEnterResults);
    }

    [Fact]
    public async Task Save_sends_values_with_the_loaded_version()
    {
        var job = Fakes.Job(version: "2026-12-11T10:00:00+05:30");
        string? sentVersion = null;
        IDictionary<string, object>? sentBody = null;
        _api.Tests_results_updateAsync(job.Id, Arg.Any<IDictionary<string, object>>(), Arg.Any<CancellationToken>()).Returns(ci =>
        {
            sentVersion = IfMatch.Value;
            sentBody = ci.ArgAt<IDictionary<string, object>>(1);
            return Fakes.Job(version: "v2");
        });
        var vm = Vm(job);
        vm.ResultFields.Single(f => f.Key == "load").Text = "15";
        vm.LabNotes = "Specimen necked at mid-length";

        await vm.SaveResultsCommand.ExecuteAsync(null);

        Assert.Null(vm.Error);
        Assert.Equal("2026-12-11T10:00:00+05:30", sentVersion);
        Assert.Equal("15", ((Dictionary<string, object?>)sentBody!["values"])["load"]);
        Assert.Equal("Specimen necked at mid-length", sentBody["lab_notes"]);
        Assert.Equal("v2", vm.Job!.Version);
    }

    [Fact]
    public async Task Invalid_results_are_not_sent()
    {
        var vm = Vm(Fakes.Job());
        vm.ResultFields.Single(f => f.Key == "load").Text = "";

        await vm.SaveResultsCommand.ExecuteAsync(null);

        Assert.Equal("One result needs attention.", vm.Error);
        await _api.DidNotReceiveWithAnyArgs().Tests_results_updateAsync(default, default, default);
    }

    [Fact]
    public async Task Someone_elses_save_shows_a_conflict()
    {
        var job = Fakes.Job();
        _api.Tests_results_updateAsync(job.Id, Arg.Any<IDictionary<string, object>>(), Arg.Any<CancellationToken>())
            .ThrowsAsync(new ApiException("x", 409, """{"title":"Conflict","status":409}""", new Dictionary<string, IEnumerable<string>>(), null));
        var vm = Vm(job);

        await vm.SaveResultsCommand.ExecuteAsync(null);

        Assert.StartsWith("Someone else changed this record", vm.Error);
    }

    [Fact]
    public async Task Hold_asks_for_a_reason_and_sends_it()
    {
        var hold = new NextAction { Status = "on_hold", Label = "Put on hold", Note_required = true };
        var job = Fakes.Job(actions: hold);
        _dialogs.Prompt(Arg.Any<string>(), "Put on hold", true).Returns("Machine under calibration");
        _api.Tests_status_createAsync(job.Id, Arg.Any<StatusChangeRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(Fakes.Job(status: "on_hold"));
        var vm = Vm(job);

        await vm.DoActionCommand.ExecuteAsync(hold);

        await _api.Received().Tests_status_createAsync(job.Id,
            Arg.Is<StatusChangeRequest>(r => r.Status == TestStatusEnum.On_hold && r.Note == "Machine under calibration"),
            cancellationToken: Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task Cancelled_reason_prompt_changes_nothing()
    {
        var reject = new NextAction { Status = "rejected", Label = "Reject", Note_required = true };
        var vm = Vm(Fakes.Job(actions: reject));
        _dialogs.Prompt(Arg.Any<string>(), Arg.Any<string>(), Arg.Any<bool>()).Returns((string?)null);

        await vm.DoActionCommand.ExecuteAsync(reject);

        await _api.DidNotReceiveWithAnyArgs().Tests_status_createAsync(default, default!);
    }

    [Fact]
    public async Task Offline_blocks_status_changes()
    {
        var start = new NextAction { Status = "in_testing", Label = "Start test", Note_required = false };
        var vm = Vm(Fakes.Job(status: "pending", actions: start));
        _connectivity.MarkOffline();

        await vm.DoActionCommand.ExecuteAsync(start);

        Assert.Contains("offline", vm.Error);
        await _api.DidNotReceiveWithAnyArgs().Tests_status_createAsync(default, default!);
    }
}

public class RegisterSampleViewModelTests : IDisposable
{
    private readonly string _path = Path.Combine(Path.GetTempPath(), $"svy-reg-{Guid.NewGuid():N}.db");
    private readonly ISparkVyApi _api = Substitute.For<ISparkVyApi>();
    private readonly Guid _acme = Guid.NewGuid();
    private readonly Guid _contact = Guid.NewGuid();
    private readonly Guid _tensile = Guid.NewGuid();
    private readonly LocalCache _cache;

    public RegisterSampleViewModelTests()
    {
        _cache = new LocalCache(_path);
        _cache.Apply(new Sync
        {
            Server_time = DateTimeOffset.UtcNow,
            Clients = [new ClientList { Id = _acme, Party_name = "Acme", Is_active = true, Customer_category = ApplicantCategoryEnum.Academy }],
            Contacts = [new SyncContact { Id = _contact, Customer = _acme, Name = "Mani", Is_primary = true }],
            Test_types = [new TestType { Id = _tensile, Name = "Tensile", Is_active = true, Current_version = 1,
                Form_fields = [Fakes.Field("grade", "select", required: true, audience: "intake", options: ["Fe415", "Fe500"]), Fakes.Field("load", "number", audience: "result")] }],
        });
    }

    private RegisterSampleViewModel Vm(params string[] grants)
    {
        var vm = new RegisterSampleViewModel(_api, _cache, Fakes.SessionWith(grants), Substitute.For<INavigator>(), Substitute.For<ILabelPrinter>(),
            Substitute.For<IDialogs>(), new Connectivity());
        vm.LoadAsync();
        return vm;
    }

    [Fact]
    public void Picking_a_client_fills_contact_and_rate_category()
    {
        var vm = Vm("samples.create");
        vm.Client = vm.ClientResults.Single();
        Assert.Equal("Mani", vm.Contact!.Name);
        Assert.Equal("academy", vm.Category!.Value);
        // Only the intake questions of a test appear at the counter.
        Assert.Equal("grade", vm.Materials.Single().Tests.Single().Fields.Single().Key);
    }

    [Fact]
    public void Every_problem_is_listed_before_sending()
    {
        var vm = Vm("samples.create");
        vm.Client = vm.ClientResults.Single();
        vm.AddMaterialCommand.Execute(null);
        vm.Materials[1].Material = "Rebar";
        vm.Materials[1].Tests.Single().IsSelected = true; // grade left empty

        var problems = vm.Validate()!;
        Assert.Contains("Sample 1: enter what the material is.", problems);
        Assert.Contains("Sample 1: choose at least one test.", problems);
        Assert.Contains("Sample 2, Tensile: some details need attention.", problems);
    }

    [Fact]
    public void Request_carries_tests_values_and_receive_flag()
    {
        var vm = Vm("samples.create", "samples.edit");
        vm.Client = vm.ClientResults.Single();
        vm.Reference = " PO-77 ";
        vm.ReceiveNow = true;
        var m = vm.Materials.Single();
        m.Material = "TMT bar 12mm";
        m.Tests.Single().IsSelected = true;
        m.Tests.Single().Fields.Single().Text = "Fe500";
        Assert.Null(vm.Validate());

        var request = vm.BuildRequest();

        Assert.Equal(_acme, request.Customer);
        Assert.Equal(_contact, request.Contact);
        Assert.Equal("PO-77", request.Customer_reference);
        Assert.Equal(RegisterApplicantCategoryEnum.Academy, request.Applicant_category);
        Assert.True(request.Receive_now);
        var test = request.Materials.Single().Tests.Single();
        Assert.Equal(_tensile, test.Test_type);
        Assert.Equal("Fe500", test.Values["grade"]);
    }

    [Fact]
    public void Receive_flag_needs_the_right()
    {
        var vm = Vm("samples.create");
        vm.Client = vm.ClientResults.Single();
        vm.ReceiveNow = true;
        Assert.False(vm.CanReceive);
        Assert.False(vm.BuildRequest().Receive_now);
    }

    public void Dispose()
    {
        _cache.Dispose();
        Microsoft.Data.Sqlite.SqliteConnection.ClearAllPools();
        File.Delete(_path);
    }
}

public class PinSignInTests
{
    private static ApiException Problem(int status, string code, string detail) => new("x", status,
        $$"""{"title":"Authentication failed","detail":"{{detail}}","status":{{status}},"code":"{{code}}"}""",
        new Dictionary<string, IEnumerable<string>>(), null);

    private static (ISparkVyApi anon, ISparkVyApi signedIn, MemoryTokenStore tokens, PinStore pins, AuthService auth) Setup()
    {
        var anon = Substitute.For<ISparkVyApi>();
        var signedIn = Substitute.For<ISparkVyApi>();
        anon.Auth_loginAsync(Arg.Any<LoginRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new LoginResult { Otp_required = true, Challenge = "CH" });
        anon.Auth_otpAsync(Arg.Any<OTPRequest>(), cancellationToken: Arg.Any<CancellationToken>()).Returns(new TokenPair { Access = "A", Refresh = "R" });
        signedIn.Me_retrieveAsync(Arg.Any<CancellationToken>()).Returns(new Me { Username = "asha", Name = "Asha R" });
        signedIn.Auth_pin_setupAsync(Arg.Any<PinSetupRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new PinDevice { Device = "dev.secret", Expires_at = DateTimeOffset.UtcNow.AddDays(14) });
        var tokens = new MemoryTokenStore();
        var pins = new PinStore(new MemoryTokenStore());
        return (anon, signedIn, tokens, pins, new AuthService(anon, tokens, pins));
    }

    [Fact]
    public async Task Full_sign_in_offers_pin_then_next_start_asks_for_it()
    {
        var (anon, signedIn, tokens, pins, auth) = Setup();
        var vm = new LoginViewModel(auth, signedIn) { Username = "asha", Password = "pw" };
        var opened = 0;
        vm.SignedIn += (_, _) => opened++;
        await vm.SignInCommand.ExecuteAsync(null);
        vm.Code = "123456";
        await vm.VerifyCommand.ExecuteAsync(null);
        Assert.True(vm.IsPinSetupStep);
        Assert.Equal(0, opened);

        vm.NewPin = "4826";
        vm.NewPinAgain = "4862";
        await vm.SavePinCommand.ExecuteAsync(null);
        Assert.Equal("The two PINs do not match.", vm.Error);
        vm.NewPinAgain = "4826";
        await vm.SavePinCommand.ExecuteAsync(null);
        Assert.Equal(1, opened);
        Assert.Equal("dev.secret", pins.Load()!.Credential);
        Assert.Null(tokens.Load()); // with a PIN the session is not kept between runs
        await signedIn.Received().Auth_pin_setupAsync(Arg.Is<PinSetupRequest>(r => r.Pin == "4826"), cancellationToken: Arg.Any<CancellationToken>());

        // Next start: PIN screen, and resume is refused.
        Assert.False(await auth.TryResumeAsync());
        var next = new LoginViewModel(auth, signedIn);
        Assert.True(next.IsPinStep);
        Assert.Equal("Asha R", next.PinName);
        anon.Auth_pin_loginAsync(Arg.Is<PinLoginRequest>(r => r.Device == "dev.secret" && r.Pin == "4826"), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new TokenPair { Access = "A2", Refresh = "R2" });
        var openedNext = false;
        next.SignedIn += (_, _) => openedNext = true;
        next.Pin = "4826";
        await next.OpenWithPinCommand.ExecuteAsync(null);
        Assert.True(openedNext);
        Assert.True(auth.IsSignedIn);
        Assert.Null(tokens.Load());
    }

    [Fact]
    public async Task Wrong_pin_keeps_pin_screen_but_ended_device_goes_to_password()
    {
        var (anon, _, _, pins, auth) = Setup();
        pins.Save(new PinDeviceInfo("dev.secret", "asha", "Asha R", DateTimeOffset.UtcNow.AddDays(3)));
        var vm = new LoginViewModel(auth, Substitute.For<ISparkVyApi>());
        anon.Auth_pin_loginAsync(Arg.Any<PinLoginRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .ThrowsAsync(Problem(401, "pin_wrong", "Wrong PIN. 4 tries left."));
        vm.Pin = "1357";
        await vm.OpenWithPinCommand.ExecuteAsync(null);
        Assert.True(vm.IsPinStep);
        Assert.Equal("Wrong PIN. 4 tries left.", vm.Error);
        Assert.Equal("", vm.Pin);

        anon.Auth_pin_loginAsync(Arg.Any<PinLoginRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .ThrowsAsync(Problem(401, "pin_device_invalid", "Too many wrong PINs."));
        vm.Pin = "1357";
        await vm.OpenWithPinCommand.ExecuteAsync(null);
        Assert.False(vm.IsPinStep);
        Assert.True(vm.IsPasswordStep);
        Assert.Equal("Too many wrong PINs.", vm.Error);
        Assert.Null(pins.Load());
    }

    [Fact]
    public async Task Expired_or_forgotten_pin_means_password()
    {
        var (anon, _, _, pins, auth) = Setup();
        pins.Save(new PinDeviceInfo("dev.secret", "asha", "Asha R", DateTimeOffset.UtcNow.AddMinutes(-1)));
        Assert.Null(auth.PinDevice);
        Assert.True(new LoginViewModel(auth).IsPasswordStep);

        pins.Save(new PinDeviceInfo("dev.secret", "asha", "Asha R", DateTimeOffset.UtcNow.AddDays(3)));
        var vm = new LoginViewModel(auth);
        await vm.ForgetPinCommand.ExecuteAsync(null);
        Assert.True(vm.IsPasswordStep);
        Assert.Null(pins.Load());
        await anon.Received().Auth_pin_forgetAsync(Arg.Is<PinForgetRequest>(r => r.Device == "dev.secret"), cancellationToken: Arg.Any<CancellationToken>());
    }

    [Fact]
    public void Live_row_marks_done_current_and_todo_steps()
    {
        var row = LiveSampleRow.From(new LiveSample { Sample_code = "SVY-1", Stage_index = 2, Stage = "Testing" }, 5);
        Assert.Equal([StepState.Done, StepState.Done, StepState.Current, StepState.Todo, StepState.Todo], row.Steps);
    }
}
