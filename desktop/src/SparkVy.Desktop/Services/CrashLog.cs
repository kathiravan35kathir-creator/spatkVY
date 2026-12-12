using System.IO;

namespace SparkVy.Desktop.Services;

/// <summary>Writes unexpected errors to %LOCALAPPDATA%\SparkVy\logs (one file a day, kept 14 days) so support can
/// see what happened. Nothing is uploaded; tokens and passwords never reach an exception message.</summary>
public static class CrashLog
{
    public static string Folder => Path.Combine(AppSettings.DataFolder, "logs");

    public static void Write(Exception error, string where)
    {
        try
        {
            Directory.CreateDirectory(Folder);
            var file = Path.Combine(Folder, $"sparkvy-{DateTime.Now:yyyyMMdd}.log");
            File.AppendAllText(file, $"[{DateTime.Now:yyyy-MM-dd HH:mm:ss}] {where} (v{typeof(CrashLog).Assembly.GetName().Version})\n{error}\n\n");
            foreach (var old in Directory.GetFiles(Folder, "sparkvy-*.log").Where(f => File.GetLastWriteTime(f) < DateTime.Now.AddDays(-14)))
                File.Delete(old);
        }
        catch (IOException)
        {
            // Logging must never take the app down.
        }
        catch (UnauthorizedAccessException)
        {
        }
    }
}
