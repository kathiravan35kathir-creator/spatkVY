using System.IO;
using System.Security.Cryptography;
using System.Text;
using SparkVy.Core.Auth;

namespace SparkVy.Desktop.Services;

/// <summary>Keeps the refresh token encrypted with Windows DPAPI (CurrentUser scope): only the same Windows user on
/// the same PC can read it. One file per server, so a test server and the live server never share a session.</summary>
public sealed class DpapiTokenStore(Uri server, string purpose = "session") : ITokenStore
{
    private byte[] Entropy => System.Text.Encoding.UTF8.GetBytes(purpose == "session" ? "SparkVy.Desktop.refresh.v1" : $"SparkVy.Desktop.{purpose}.v1");

    private string FilePath => Path.Combine(AppSettings.DataFolder,
        $"{purpose}-{Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(server.AbsoluteUri)))[..16]}.bin");

    public string? Load()
    {
        try
        {
            if (!File.Exists(FilePath)) return null;
            var plain = ProtectedData.Unprotect(File.ReadAllBytes(FilePath), Entropy, DataProtectionScope.CurrentUser);
            return Encoding.UTF8.GetString(plain);
        }
        catch (CryptographicException)
        {
            File.Delete(FilePath); // written by another Windows user or a copied profile: start a fresh sign-in
            return null;
        }
    }

    public void Save(string? refreshToken)
    {
        if (refreshToken is null)
        {
            if (File.Exists(FilePath)) File.Delete(FilePath);
            return;
        }
        File.WriteAllBytes(FilePath, ProtectedData.Protect(Encoding.UTF8.GetBytes(refreshToken), Entropy, DataProtectionScope.CurrentUser));
    }
}
