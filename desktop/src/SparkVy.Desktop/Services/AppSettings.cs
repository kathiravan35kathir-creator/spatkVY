using System.IO;
using System.Text.Json;

namespace SparkVy.Desktop.Services;

/// <summary>Where the server is. Order: SPARKVY_SERVER environment variable, then appsettings.json next to the exe.
/// No secrets live here: the app signs in with the user's own account.</summary>
public sealed class AppSettings
{
    public required Uri ServerUrl { get; init; }

    public static string DataFolder
    {
        get
        {
            var path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SparkVy");
            Directory.CreateDirectory(path);
            return path;
        }
    }

    public static AppSettings Load()
    {
        var url = Environment.GetEnvironmentVariable("SPARKVY_SERVER");
        if (string.IsNullOrWhiteSpace(url))
        {
            var file = Path.Combine(AppContext.BaseDirectory, "appsettings.json");
            if (File.Exists(file))
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(file));
                if (doc.RootElement.TryGetProperty("ServerUrl", out var value)) url = value.GetString();
            }
        }
        url = string.IsNullOrWhiteSpace(url) ? "http://localhost:8000/" : url.Trim();
        if (!url.EndsWith('/')) url += "/";
        return new AppSettings { ServerUrl = new Uri(url) };
    }
}
