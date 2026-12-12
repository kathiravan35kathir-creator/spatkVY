using CommunityToolkit.Mvvm.ComponentModel;

namespace SparkVy.Core.Api;

/// <summary>Online/offline state. Every API response marks it online; a network failure marks it offline.
/// While offline the app shows a banner and blocks saves (PLAN v2 §6: reads may come from the cache, writes never queue).</summary>
public sealed partial class Connectivity : ObservableObject
{
    [ObservableProperty]
    private bool _isOnline = true;

    [ObservableProperty]
    private DateTimeOffset? _lastContact;

    public void MarkOnline()
    {
        LastContact = DateTimeOffset.Now;
        IsOnline = true;
    }

    public void MarkOffline() => IsOnline = false;
}

/// <summary>The server could not be reached.</summary>
public sealed class OfflineException(string message, Exception inner) : Exception(message, inner);
