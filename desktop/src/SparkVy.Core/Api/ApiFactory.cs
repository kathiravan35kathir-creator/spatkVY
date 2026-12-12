using SparkVy.ApiClient;
using SparkVy.Core.Auth;

namespace SparkVy.Core.Api;

public static class ApiFactory
{
    /// <summary>The client every screen uses: bearer token, refresh-on-401, If-Match and connectivity tracking.</summary>
    public static ISparkVyApi Create(Uri baseAddress, AuthService auth, Connectivity connectivity, HttpMessageHandler? inner = null)
    {
        var handler = new AuthHandler(auth, connectivity) { InnerHandler = inner ?? new HttpClientHandler() };
        return new SparkVyApi(new HttpClient(handler) { BaseAddress = baseAddress, Timeout = TimeSpan.FromSeconds(30) });
    }

    /// <summary>A bare client for the sign-in calls (login, OTP, refresh), which must not carry or refresh a token.</summary>
    public static ISparkVyApi CreateAnonymous(Uri baseAddress, HttpMessageHandler? inner = null) =>
        new SparkVyApi(new HttpClient(inner ?? new HttpClientHandler(), disposeHandler: inner is null)
        {
            BaseAddress = baseAddress,
            Timeout = TimeSpan.FromSeconds(30),
        });
}
