using System.Net;
using System.Text.Json;
using NSubstitute;
using NSubstitute.ExceptionExtensions;
using SparkVy.ApiClient;
using SparkVy.Core.Api;
using SparkVy.Core.Auth;

namespace SparkVy.Tests;

public class EnumMemberConverterTests
{
    private static readonly JsonSerializerOptions Options = new();

    [Fact]
    public void Reads_and_writes_server_wire_values()
    {
        var job = JsonSerializer.Deserialize<JobList>("""{"status":"in_testing","priority":"urgent"}""", Options)!;
        Assert.Equal(TestStatusEnum.In_testing, job.Status);
        Assert.Equal(PriorityEnum.Urgent, job.Priority);

        var json = JsonSerializer.Serialize(new StatusChangeRequest { Status = TestStatusEnum.Report_uploaded, Note = "" }, Options);
        Assert.Contains("\"status\":\"report_uploaded\"", json);
    }

    [Fact]
    public void Numeric_state_codes_round_trip()
    {
        Assert.Equal("33", EnumMemberConverter.ToWire(EnumMemberConverter.FromWire<StateCodeEnum>("33")));
    }

    [Fact]
    public void Unknown_or_blank_values_do_not_crash()
    {
        var job = JsonSerializer.Deserialize<JobList>("""{"status":"some_future_status","priority":""}""", Options)!;
        Assert.Equal(default, job.Status);
        Assert.Equal(default, job.Priority);
    }
}

public class AuthHandlerTests
{
    private static readonly Uri Server = new("http://sparkvy.test/");
    private const string Pair = """{"access":"A2","refresh":"R2","expires_in":900}""";
    private const string MeJson = """{"id":1,"username":"asha","name":"Asha","email":"","role":"Owner","modules":{},"company":{"name":"","short_name":"","state_code":"","gstin":"","sample_prefix":""},"server_time":"2026-12-11T10:00:00Z"}""";

    private static async Task<(AuthService Auth, ISparkVyApi Anon, ITokenStore Store)> SignedIn()
    {
        var anon = Substitute.For<ISparkVyApi>();
        anon.Auth_loginAsync(Arg.Any<LoginRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new LoginResult { Otp_required = false, Access = "A1", Refresh = "R1" });
        var store = new MemoryTokenStore();
        var auth = new AuthService(anon, store);
        await auth.LoginAsync("asha", "pw");
        return (auth, anon, store);
    }

    [Fact]
    public async Task Adds_bearer_token_and_marks_online()
    {
        var (auth, _, _) = await SignedIn();
        var handler = new ScriptedHandler(_ => ScriptedHandler.Json(HttpStatusCode.OK, MeJson));
        var connectivity = new Connectivity { IsOnline = false };
        var api = ApiFactory.Create(Server, auth, connectivity, handler);

        await api.Me_retrieveAsync();

        Assert.Equal("A1", handler.Seen.Single().Auth);
        Assert.True(connectivity.IsOnline);
    }

    [Fact]
    public async Task Refreshes_once_on_401_and_retries_with_new_token_and_same_if_match()
    {
        var (auth, anon, store) = await SignedIn();
        anon.Auth_refreshAsync(Arg.Is<RefreshRequest>(r => r.Refresh == "R1"), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new TokenPair { Access = "A2", Refresh = "R2" });
        var handler = new ScriptedHandler(
            _ => ScriptedHandler.Json(HttpStatusCode.Unauthorized, """{"title":"Not authenticated","status":401}"""),
            _ => ScriptedHandler.Json(HttpStatusCode.OK, MeJson));
        var api = ApiFactory.Create(Server, auth, new Connectivity(), handler);

        using (IfMatch.Use("2026-12-11T10:00:00+05:30"))
            await api.Me_retrieveAsync();

        Assert.Equal(2, handler.Seen.Count);
        Assert.Equal("A1", handler.Seen[0].Auth);
        Assert.Equal("A2", handler.Seen[1].Auth);
        Assert.Equal("\"2026-12-11T10:00:00+05:30\"", handler.Seen[1].IfMatch);
        Assert.Equal("R2", store.Load()); // rotated refresh token was saved
    }

    [Fact]
    public async Task Failed_refresh_signs_out_and_raises_session_expired()
    {
        var (auth, anon, store) = await SignedIn();
        anon.Auth_refreshAsync(Arg.Any<RefreshRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .ThrowsAsync(new ApiException("expired", 401, "", new Dictionary<string, IEnumerable<string>>(), null));
        var expired = false;
        auth.SessionExpired += (_, _) => expired = true;
        var api = ApiFactory.Create(Server, auth, new Connectivity(),
            new ScriptedHandler(_ => ScriptedHandler.Json(HttpStatusCode.Unauthorized, "{}")));

        var error = await Assert.ThrowsAsync<ApiException>(() => api.Me_retrieveAsync());

        Assert.Equal(401, error.StatusCode);
        Assert.True(expired);
        Assert.False(auth.IsSignedIn);
        Assert.Null(store.Load());
    }

    [Fact]
    public async Task Network_failure_marks_offline()
    {
        var (auth, _, _) = await SignedIn();
        var connectivity = new Connectivity();
        var api = ApiFactory.Create(Server, auth, connectivity, new ScriptedHandler(_ => throw new HttpRequestException("no route")));

        var error = await Assert.ThrowsAsync<OfflineException>(() => api.Me_retrieveAsync());

        Assert.False(connectivity.IsOnline);
        Assert.Contains("Cannot reach", ApiErrors.Describe(error));
    }

    [Fact]
    public void Conflict_and_validation_errors_read_well()
    {
        var conflict = new ApiException("x", 409, """{"title":"Conflict","status":409}""", new Dictionary<string, IEnumerable<string>>(), null);
        Assert.StartsWith("Someone else changed this record", ApiErrors.Describe(conflict));

        var invalid = new ApiException("x", 400, """{"title":"Please check the highlighted fields","detail":"load: Enter a number.","errors":{"load":["Enter a number."]}}""",
            new Dictionary<string, IEnumerable<string>>(), null);
        Assert.Equal("load: Enter a number.", ApiErrors.Describe(invalid));
        Assert.Equal("Enter a number.", ApiErrors.FieldErrors(invalid)["load"]);
    }
}

public class AuthServiceTests
{
    [Fact]
    public async Task Password_then_code_signs_in_and_stores_refresh_token()
    {
        var anon = Substitute.For<ISparkVyApi>();
        anon.Auth_loginAsync(Arg.Any<LoginRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new LoginResult { Otp_required = true, Challenge = "CH" });
        anon.Auth_otpAsync(Arg.Is<OTPRequest>(r => r.Challenge == "CH" && r.Code == "123456"), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new TokenPair { Access = "A", Refresh = "R" });
        var store = new MemoryTokenStore();
        var auth = new AuthService(anon, store);

        var challenge = await auth.LoginAsync(" asha ", "pw");
        Assert.Equal("CH", challenge);
        Assert.False(auth.IsSignedIn);

        await auth.VerifyCodeAsync(challenge!, "123 456");
        Assert.True(auth.IsSignedIn);
        Assert.Equal("R", store.Load());
        await anon.Received().Auth_loginAsync(Arg.Is<LoginRequest>(r => r.Username == "asha"), cancellationToken: Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task Concurrent_refreshes_share_one_call()
    {
        var anon = Substitute.For<ISparkVyApi>();
        var gate = new TaskCompletionSource<TokenPair>();
        anon.Auth_refreshAsync(Arg.Any<RefreshRequest>(), cancellationToken: Arg.Any<CancellationToken>()).Returns(gate.Task);
        var store = new MemoryTokenStore();
        store.Save("R0");
        var auth = new AuthService(anon, store);

        var first = auth.TryResumeAsync();
        var second = auth.RefreshAsync();
        gate.SetResult(new TokenPair { Access = "A1", Refresh = "R1" });

        Assert.True(await first);
        Assert.True(await second);
        await anon.Received(1).Auth_refreshAsync(Arg.Any<RefreshRequest>(), cancellationToken: Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task Sign_out_forgets_tokens_even_if_server_unreachable()
    {
        var anon = Substitute.For<ISparkVyApi>();
        anon.Auth_loginAsync(Arg.Any<LoginRequest>(), cancellationToken: Arg.Any<CancellationToken>())
            .Returns(new LoginResult { Otp_required = false, Access = "A", Refresh = "R" });
        anon.Auth_logoutAsync(Arg.Any<RefreshRequest>(), cancellationToken: Arg.Any<CancellationToken>()).ThrowsAsync(new HttpRequestException());
        var store = new MemoryTokenStore();
        var auth = new AuthService(anon, store);
        await auth.LoginAsync("asha", "pw");

        await auth.SignOutAsync();

        Assert.False(auth.IsSignedIn);
        Assert.Null(store.Load());
    }
}

public class LabelLayoutTests
{
    [Fact]
    public void Uses_server_label_template_and_falls_back_to_standard()
    {
        Assert.Equal(SparkVy.Core.Services.LabelLayout.Standard, SparkVy.Core.Services.LabelLayout.From(null));
        var layout = SparkVy.Core.Services.LabelLayout.From(new LabelTemplate
        {
            Name = "Small", Label_size = "38x25", Width_mm = 38, Height_mm = 25,
            Show_customer = false, Show_material = true, Show_tests = false, Show_date = true,
        });
        Assert.Equal(38, layout.WidthMm);
        Assert.False(layout.ShowCustomer);
        Assert.False(layout.ShowTests);
        Assert.True(layout.ShowDate);
    }

    [Fact]
    public void Lookups_json_carries_the_label_template()
    {
        var json = """{"label_template":{"name":"100 x 50 mm","label_size":"100x50","width_mm":100,"height_mm":50,"show_customer":true,"show_material":true,"show_tests":false,"show_date":true},"states":[],"gst_rates":[],"test_statuses":[],"priorities":[],"customer_categories":[],"units":[],"staff":[]}""";
        var lookups = JsonSerializer.Deserialize<Lookups>(json)!;
        var layout = SparkVy.Core.Services.LabelLayout.From(lookups.Label_template);
        Assert.Equal((100d, 50d), (layout.WidthMm, layout.HeightMm));
        Assert.False(layout.ShowTests);
    }
}
