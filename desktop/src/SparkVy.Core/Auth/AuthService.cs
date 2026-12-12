using SparkVy.ApiClient;

namespace SparkVy.Core.Auth;

/// <summary>
/// Sign-in (password, then authenticator code), silent refresh and sign-out. Holds the short-lived access token
/// in memory only; the rotating refresh token goes to <see cref="ITokenStore"/>.
/// </summary>
public sealed class AuthService(ISparkVyApi anonymousApi, ITokenStore store, IPinStore? pinStore = null)
{
    private readonly SemaphoreSlim _refreshLock = new(1, 1);
    private readonly IPinStore _pins = pinStore ?? new PinStore(new MemoryTokenStore());

    /// <summary>This computer's PIN sign-in, if set and not expired. While it exists the session is not kept between runs:
    /// the app asks for the PIN each time it starts.</summary>
    public PinDeviceInfo? PinDevice
    {
        get
        {
            var device = _pins.Load();
            if (device is not null && device.ExpiresAt <= DateTimeOffset.UtcNow)
            {
                _pins.Save(null);
                return null;
            }
            return device;
        }
    }

    /// <summary>Open with the PIN. Throws <see cref="PinEndedException"/> when the computer must sign in fully again.</summary>
    public async Task PinLoginAsync(string pin, CancellationToken ct = default)
    {
        var device = PinDevice ?? throw new PinEndedException("PIN sign-in is not set up on this computer. Sign in with your password.");
        try
        {
            var pair = await anonymousApi.Auth_pin_loginAsync(new PinLoginRequest { Device = device.Credential, Pin = pin.Trim() }, cancellationToken: ct);
            Apply(pair.Access, pair.Refresh);
        }
        catch (ApiException ex) when (ex.StatusCode == 401 && Api.ApiErrors.Code(ex) == "pin_device_invalid")
        {
            _pins.Save(null);
            throw new PinEndedException(Api.ApiErrors.ServerDetail(ex) ?? "PIN sign-in has ended on this computer. Sign in with your password.");
        }
    }

    /// <summary>After a full sign-in: give this computer a PIN (the signed-in API proves who you are).</summary>
    public async Task SetUpPinAsync(ISparkVyApi signedInApi, string pin, string username, string name, string label, CancellationToken ct = default)
    {
        var result = await signedInApi.Auth_pin_setupAsync(new PinSetupRequest { Pin = pin.Trim(), Label = label }, cancellationToken: ct);
        var old = _pins.Load();
        _pins.Save(new PinDeviceInfo(result.Device, username, name, result.Expires_at));
        store.Save(null); // from now on the PIN, not a stored session, opens the app
        if (old is not null) await ForgetOnServer(old.Credential);
    }

    /// <summary>"Not you? / Remove PIN": end PIN sign-in on this computer, here and on the server.</summary>
    public async Task ForgetPinAsync()
    {
        var device = _pins.Load();
        _pins.Save(null);
        if (device is not null) await ForgetOnServer(device.Credential);
    }

    private async Task ForgetOnServer(string credential)
    {
        try
        {
            await anonymousApi.Auth_pin_forgetAsync(new PinForgetRequest { Device = credential });
        }
        catch (Exception)
        {
            // Offline: the local copy is gone, and the device still expires on the server.
        }
    }

    public string? AccessToken { get; private set; }
    private string? RefreshToken { get; set; }

    public bool IsSignedIn => AccessToken is not null;

    /// <summary>Raised when the session can no longer be refreshed (expired, revoked, or the account was disabled).</summary>
    public event EventHandler? SessionExpired;

    /// <summary>Step 1. Returns a challenge when an authenticator code is needed, or null when signed in already.</summary>
    public async Task<string?> LoginAsync(string username, string password, CancellationToken ct = default)
    {
        var result = await anonymousApi.Auth_loginAsync(new LoginRequest { Username = username.Trim(), Password = password }, cancellationToken: ct);
        if (result.Otp_required)
            return result.Challenge;
        Apply(result.Access, result.Refresh);
        return null;
    }

    /// <summary>Step 2: the 6-digit code from the authenticator app.</summary>
    public async Task VerifyCodeAsync(string challenge, string code, CancellationToken ct = default)
    {
        var pair = await anonymousApi.Auth_otpAsync(new OTPRequest { Challenge = challenge, Code = code.Replace(" ", "") }, cancellationToken: ct);
        Apply(pair.Access, pair.Refresh);
    }

    /// <summary>Start-up: resume with the stored refresh token, so staff are not asked to sign in every time.</summary>
    public async Task<bool> TryResumeAsync(CancellationToken ct = default)
    {
        if (PinDevice is not null)
        {
            store.Save(null);
            return false; // PIN set: always ask for it at start-up
        }
        RefreshToken = store.Load();
        return RefreshToken is not null && await RefreshAsync(ct, raiseOnFailure: false);
    }

    /// <summary>Swap the refresh token for a new pair. Concurrent callers share one refresh.</summary>
    public async Task<bool> RefreshAsync(CancellationToken ct = default) => await RefreshAsync(ct, raiseOnFailure: true);

    private async Task<bool> RefreshAsync(CancellationToken ct, bool raiseOnFailure)
    {
        var tokenBefore = AccessToken;
        await _refreshLock.WaitAsync(ct);
        try
        {
            if (AccessToken is not null && AccessToken != tokenBefore)
                return true; // another call refreshed while we waited
            if (RefreshToken is null)
                return false;
            try
            {
                var pair = await anonymousApi.Auth_refreshAsync(new RefreshRequest { Refresh = RefreshToken }, cancellationToken: ct);
                Apply(pair.Access, pair.Refresh);
                return true;
            }
            catch (ApiException ex) when (ex.StatusCode is 400 or 401 or 403)
            {
                Clear();
                if (raiseOnFailure) SessionExpired?.Invoke(this, EventArgs.Empty);
                return false;
            }
        }
        finally
        {
            _refreshLock.Release();
        }
    }

    public async Task SignOutAsync()
    {
        var refresh = RefreshToken;
        Clear();
        if (refresh is null) return;
        try
        {
            await anonymousApi.Auth_logoutAsync(new RefreshRequest { Refresh = refresh });
        }
        catch (Exception)
        {
            // Signing out locally is what matters; the token expires on the server anyway.
        }
    }

    private void Apply(string access, string refresh)
    {
        AccessToken = access;
        RefreshToken = refresh;
        store.Save(_pins.Load() is null ? refresh : null);
    }

    private void Clear()
    {
        AccessToken = null;
        RefreshToken = null;
        store.Save(null);
    }
}
