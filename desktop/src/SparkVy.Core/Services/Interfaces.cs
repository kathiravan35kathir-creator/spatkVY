using SparkVy.ApiClient;

namespace SparkVy.Core.Services;

/// <summary>Opens screens. Implemented by the shell.</summary>
public interface INavigator
{
    void Go(string page);
    Task OpenSampleAsync(Guid id);
    Task OpenTestAsync(Guid id);
    Task OpenRequestAsync(Guid id);
}

/// <summary>Message boxes and pickers, kept behind an interface so view models can be tested.</summary>
public interface IDialogs
{
    void Info(string message, string title = "SparkVy");
    void Error(string message, string title = "SparkVy");
    bool Confirm(string message, string title = "SparkVy");
    /// <summary>Asks for a line of text; null when cancelled.</summary>
    string? Prompt(string message, string title, bool required);
    /// <summary>Picks a file to upload; null when cancelled.</summary>
    string? PickFile(string filter);
    void OpenUrl(string url);
}

/// <summary>Prints sample labels (QR + code) on the label printer.</summary>
public interface ILabelPrinter
{
    /// <summary>Returns false when the user cancels the print dialog.</summary>
    bool Print(IReadOnlyList<SampleLabel> labels);
}

public sealed record SampleLabel(string SampleCode, string Material, string Customer, string Tests, string QrPayload, DateTimeOffset? ReceivedAt)
{
    public static SampleLabel From(Sample sample) => new(
        sample.Sample_code, sample.Material, sample.Customer_name,
        string.Join(", ", (sample.Jobs ?? []).Select(j => j.Test_name)), sample.Qr_payload, sample.Received_at);
}

/// <summary>Size and content of a sample label, from the default "Sample label" template on the server
/// (Settings → Templates). Taken at sign-in; falls back to the standard 50 × 25 mm label.</summary>
public sealed record LabelLayout(double WidthMm, double HeightMm, bool ShowCustomer, bool ShowMaterial, bool ShowTests, bool ShowDate)
{
    public static readonly LabelLayout Standard = new(50, 25, true, true, true, true);

    public static LabelLayout From(LabelTemplate? template) =>
        template is null || template.Width_mm <= 0 || template.Height_mm <= 0
            ? Standard
            : new(template.Width_mm, template.Height_mm, template.Show_customer, template.Show_material, template.Show_tests, template.Show_date);
}
