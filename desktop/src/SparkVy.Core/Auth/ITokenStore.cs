namespace SparkVy.Core.Auth;

/// <summary>Where the refresh token lives between runs. The desktop stores it encrypted with Windows DPAPI for the
/// current Windows user only; the access token is never written to disk.</summary>
public interface ITokenStore
{
    string? Load();
    void Save(string? refreshToken);
}

public sealed class MemoryTokenStore : ITokenStore
{
    private string? _token;
    public string? Load() => _token;
    public void Save(string? refreshToken) => _token = refreshToken;
}
