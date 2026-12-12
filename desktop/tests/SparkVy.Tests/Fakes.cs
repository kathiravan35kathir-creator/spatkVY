using System.Net;
using SparkVy.ApiClient;
using SparkVy.Core.Services;

namespace SparkVy.Tests;

internal static class Fakes
{
    public static Session SessionWith(params string[] grants)
    {
        var modules = new Dictionary<string, ICollection<string>>();
        foreach (var grant in grants)
        {
            var (module, action) = (grant.Split('.')[0], grant.Split('.')[1]);
            if (!modules.TryGetValue(module, out var actions)) modules[module] = actions = new List<string>();
            actions.Add(action);
        }
        var session = new Session();
        session.Set(new Me { Id = 1, Username = "asha", Name = "Asha", Role = "Lab Staff", Modules = modules, Company = new CompanyInfo() },
            new Lookups
            {
                Staff = [new Staff { Id = 1, Username = "asha", Name = "Asha" }, new Staff { Id = 2, Username = "ravi", Name = "Ravi" }],
                Test_statuses = [new Choice { Value = "pending", Label = "Pending" }, new Choice { Value = "in_testing", Label = "In Progress" }],
            });
        return session;
    }

    public static FieldSpec Field(string key, string type, bool required = false, string audience = "result", string? min = null,
        string? max = null, params string[] options) => new()
    {
        Key = key, Label = key.ToUpperInvariant(), Type = EnumMemberConverter.FromWire<TypeEnum>(type),
        Audience = EnumMemberConverter.FromWire<AudienceEnum>(audience), Required = required, Min = min, Max = max,
        Options = options, Unit = "", Help_text = "",
    };

    public static JobDetail Job(string status = "in_testing", string version = "v1", params NextAction[] actions) => new()
    {
        Id = Guid.NewGuid(), Job_code = "SVY-2612-0001-T1", Test_name = "Tensile", Sample_code = "SVY-2612-0001",
        Status = EnumMemberConverter.FromWire<TestStatusEnum>(status), Status_label = status, Version = version,
        Priority = PriorityEnum.Normal, Assigned_to = "ravi",
        Result_fields = [Field("load", "number", required: true, min: "0"), Field("ok", "checkbox")],
        Result_data = new Dictionary<string, object> { ["load"] = "12.5", ["ok"] = true },
        Intake_fields = [Field("grade", "text", audience: "intake")],
        Intake_data = new Dictionary<string, object> { ["grade"] = "Fe500" },
        History = [], Attachments = [], Next_actions = actions,
    };
}

/// <summary>Records requests and answers from a script of responses.</summary>
internal sealed class ScriptedHandler(params Func<HttpRequestMessage, HttpResponseMessage>[] responses) : HttpMessageHandler
{
    private int _next;
    public List<(string Url, string? Auth, string? IfMatch)> Seen { get; } = [];

    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        Seen.Add((request.RequestUri!.ToString(), request.Headers.Authorization?.Parameter,
            request.Headers.TryGetValues("If-Match", out var v) ? v.Single() : null));
        var respond = responses[Math.Min(_next++, responses.Length - 1)];
        return Task.FromResult(respond(request));
    }

    public static HttpResponseMessage Json(HttpStatusCode code, string body) =>
        new(code) { Content = new StringContent(body, System.Text.Encoding.UTF8, code == HttpStatusCode.OK ? "application/json" : "application/problem+json") };
}
