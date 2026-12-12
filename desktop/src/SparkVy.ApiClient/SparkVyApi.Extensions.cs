using System.Net.Http.Headers;
using System.Text.Json;

namespace SparkVy.ApiClient;

public partial interface ISparkVyApi
{
    /// <summary>POST /api/v1/tests/{id}/status/ as multipart, so the signed report PDF travels with the
    /// "Report Ready" status change (the generated method only sends JSON).</summary>
    Task<JobDetail> Tests_status_with_reportAsync(Guid id, TestStatusEnum status, string note, FileParameter report, CancellationToken cancellationToken = default);
}

public partial class SparkVyApi
{
    public virtual async Task<JobDetail> Tests_status_with_reportAsync(Guid id, TestStatusEnum status, string note, FileParameter report,
        CancellationToken cancellationToken = default)
    {
        using var content = new MultipartFormDataContent();
        content.Add(new StringContent(EnumMemberConverter.ToWire(status)), "status");
        content.Add(new StringContent(note ?? ""), "note");
        var file = new StreamContent(report.Data);
        file.Headers.ContentType = MediaTypeHeaderValue.Parse(report.ContentType ?? "application/pdf");
        content.Add(file, "report", report.FileName ?? "report.pdf");

        using var request = new HttpRequestMessage(HttpMethod.Post, $"api/v1/tests/{Uri.EscapeDataString(id.ToString())}/status/") { Content = content };
        request.Headers.Accept.Add(MediaTypeWithQualityHeaderValue.Parse("application/json"));
        using var response = await _httpClient.SendAsync(request, cancellationToken).ConfigureAwait(false);
        var body = await response.Content.ReadAsStringAsync(cancellationToken).ConfigureAwait(false);
        var headers = response.Headers.ToDictionary(h => h.Key, h => h.Value);
        if (!response.IsSuccessStatusCode)
            throw new ApiException($"The HTTP status code of the response was not expected ({(int)response.StatusCode}).",
                (int)response.StatusCode, body, headers, null);
        return JsonSerializer.Deserialize<JobDetail>(body, JsonSerializerSettings)
               ?? throw new ApiException("Response was null which was not expected.", (int)response.StatusCode, body, headers, null);
    }
}
