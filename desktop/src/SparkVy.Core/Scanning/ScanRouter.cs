using SparkVy.ApiClient;
using SparkVy.Core.Services;

namespace SparkVy.Core.Scanning;

/// <summary>A scanned code (sample label QR, sample code, test code or request number) opens the matching screen.</summary>
public sealed class ScanRouter(ISparkVyApi api, INavigator navigator)
{
    /// <summary>Accepts the raw code or the QR payload URL (".../lab/s/SVY-2612-0001/").</summary>
    public static string Normalise(string raw) => raw.Trim().TrimEnd('/').Split('/')[^1].Trim().ToUpperInvariant();

    public async Task<ScanResult> OpenAsync(string raw)
    {
        var result = await api.Samples_by_code_retrieveAsync(Normalise(raw));
        switch (result.Kind)
        {
            case ScanResultKindEnum.Test:
                await navigator.OpenTestAsync(result.Id);
                break;
            case ScanResultKindEnum.Request:
                await navigator.OpenRequestAsync(result.Id);
                break;
            default:
                await navigator.OpenSampleAsync(result.Id);
                break;
        }
        return result;
    }
}
