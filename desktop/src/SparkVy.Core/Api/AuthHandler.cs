using System.Net;
using System.Net.Http.Headers;
using SparkVy.Core.Auth;

namespace SparkVy.Core.Api;

/// <summary>
/// HTTP pipeline for every API call: adds the bearer token and If-Match header, refreshes the access token once
/// on a 401 and retries, and keeps <see cref="Connectivity"/> current.
/// </summary>
public sealed class AuthHandler(AuthService auth, Connectivity connectivity) : DelegatingHandler
{
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        var isAuthCall = request.RequestUri?.OriginalString.Contains("api/v1/auth/", StringComparison.Ordinal) == true;
        if (request.Content is not null)
            await request.Content.LoadIntoBufferAsync().ConfigureAwait(false); // so the request can be re-sent after a refresh

        var ifMatch = IfMatch.Value;
        var response = await SendOnce(request, ifMatch, isAuthCall, cancellationToken).ConfigureAwait(false);
        if (response.StatusCode != HttpStatusCode.Unauthorized || isAuthCall || auth.AccessToken is null)
            return response;

        if (!await auth.RefreshAsync(cancellationToken).ConfigureAwait(false))
            return response; // refresh failed: AuthService has signed out and raised SessionExpired

        response.Dispose();
        using var retry = await CloneAsync(request).ConfigureAwait(false);
        return await SendOnce(retry, ifMatch, isAuthCall, cancellationToken).ConfigureAwait(false);
    }

    private async Task<HttpResponseMessage> SendOnce(HttpRequestMessage request, string? ifMatch, bool isAuthCall, CancellationToken ct)
    {
        request.Headers.Authorization = !isAuthCall && auth.AccessToken is { } token ? new AuthenticationHeaderValue("Bearer", token) : null;
        request.Headers.Remove("If-Match");
        if (!string.IsNullOrEmpty(ifMatch))
            request.Headers.TryAddWithoutValidation("If-Match", $"\"{ifMatch}\"");
        try
        {
            var response = await base.SendAsync(request, ct).ConfigureAwait(false);
            connectivity.MarkOnline();
            return response;
        }
        catch (HttpRequestException ex)
        {
            connectivity.MarkOffline();
            throw new OfflineException("Cannot reach the SparkVy server. Check the network and try again.", ex);
        }
        catch (TaskCanceledException ex) when (!ct.IsCancellationRequested)
        {
            connectivity.MarkOffline();
            throw new OfflineException("The SparkVy server did not answer in time.", ex);
        }
    }

    private static async Task<HttpRequestMessage> CloneAsync(HttpRequestMessage original)
    {
        var clone = new HttpRequestMessage(original.Method, original.RequestUri) { Version = original.Version };
        foreach (var header in original.Headers)
            clone.Headers.TryAddWithoutValidation(header.Key, header.Value);
        if (original.Content is not null)
        {
            var bytes = await original.Content.ReadAsByteArrayAsync().ConfigureAwait(false);
            clone.Content = new ByteArrayContent(bytes);
            foreach (var header in original.Content.Headers)
                clone.Content.Headers.TryAddWithoutValidation(header.Key, header.Value);
        }
        return clone;
    }
}
