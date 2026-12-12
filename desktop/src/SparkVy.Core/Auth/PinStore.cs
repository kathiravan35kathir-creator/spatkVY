using System.Text.Json;

namespace SparkVy.Core.Auth;

/// <summary>This computer's PIN sign-in: the device credential from the server (never the PIN itself) and who it
/// belongs to. Kept with Windows DPAPI on the desktop, like the session.</summary>
public sealed record PinDeviceInfo(string Credential, string Username, string Name, DateTimeOffset ExpiresAt);

public interface IPinStore
{
    PinDeviceInfo? Load();
    void Save(PinDeviceInfo? device);
}

/// <summary>Stores <see cref="PinDeviceInfo"/> as JSON in any protected string store.</summary>
public sealed class PinStore(ITokenStore raw) : IPinStore
{
    public PinDeviceInfo? Load()
    {
        var json = raw.Load();
        if (string.IsNullOrEmpty(json)) return null;
        try
        {
            return JsonSerializer.Deserialize<PinDeviceInfo>(json);
        }
        catch (JsonException)
        {
            raw.Save(null);
            return null;
        }
    }

    public void Save(PinDeviceInfo? device) => raw.Save(device is null ? null : JsonSerializer.Serialize(device));
}

/// <summary>The server ended PIN sign-in on this computer (too many wrong PINs, expired, removed, password changed).</summary>
public sealed class PinEndedException(string message) : Exception(message);
