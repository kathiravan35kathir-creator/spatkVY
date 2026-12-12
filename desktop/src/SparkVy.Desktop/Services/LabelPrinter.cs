using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using QRCoder;
using SparkVy.Core.Services;

namespace SparkVy.Desktop.Services;

/// <summary>
/// Prints one label per sample: QR (opens the sample when scanned), the sample code in large type, and the
/// material, client, tests and date as the default "Sample label" template on the server says. The Windows
/// print dialog picks the printer and the label stock, so any label printer with a Windows driver works.
/// </summary>
public sealed class LabelPrinter(Session session) : ILabelPrinter
{
    private const double Mm = 96 / 25.4;

    public bool Print(IReadOnlyList<SampleLabel> labels)
    {
        if (labels.Count == 0) return false;
        var dialog = new PrintDialog();
        if (dialog.ShowDialog() != true) return false;
        var document = Build(labels, session.LabelLayout);
        dialog.PrintDocument(((IDocumentPaginatorSource)document).DocumentPaginator,
            labels.Count == 1 ? $"SparkVy label {labels[0].SampleCode}" : $"SparkVy labels ({labels.Count})");
        return true;
    }

    public static Size SizeOf(LabelLayout layout) => new(layout.WidthMm * Mm, layout.HeightMm * Mm);

    public static FixedDocument Build(IEnumerable<SampleLabel> labels, LabelLayout? layout = null)
    {
        layout ??= LabelLayout.Standard;
        var size = SizeOf(layout);
        var document = new FixedDocument();
        document.DocumentPaginator.PageSize = size;
        foreach (var label in labels)
        {
            var page = new FixedPage { Width = size.Width, Height = size.Height, Background = Brushes.White };
            var visual = Render(label, layout);
            visual.Measure(size);
            visual.Arrange(new Rect(size));
            page.Children.Add(visual);
            document.Pages.Add(new PageContent { Child = page });
        }
        return document;
    }

    public static FrameworkElement Render(SampleLabel label, LabelLayout? layout = null)
    {
        layout ??= LabelLayout.Standard;
        var size = SizeOf(layout);
        var scale = Math.Clamp(layout.HeightMm / 25.0, 0.8, 2.0); // text grows with taller labels
        var pad = 1.5 * Mm * scale;
        var grid = new Grid { Width = size.Width, Height = size.Height, Margin = new Thickness(0) };
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(size.Height) });
        grid.ColumnDefinitions.Add(new ColumnDefinition());

        var qr = new Image { Source = Qr(label.QrPayload), Margin = new Thickness(pad), Stretch = Stretch.Uniform };
        RenderOptions.SetBitmapScalingMode(qr, BitmapScalingMode.NearestNeighbor);
        grid.Children.Add(qr);

        var text = new StackPanel { Margin = new Thickness(0, pad, pad, pad * 0.7), VerticalAlignment = VerticalAlignment.Center };
        // The code is what people read and type: shrink it to fit rather than cut it off.
        text.Children.Add(new Viewbox { Child = Line(label.SampleCode, 11 * scale, FontWeights.Bold), StretchDirection = StretchDirection.DownOnly,
                                        HorizontalAlignment = HorizontalAlignment.Left });
        if (layout.ShowMaterial) text.Children.Add(Line(label.Material, 7 * scale, FontWeights.SemiBold));
        if (layout.ShowCustomer) text.Children.Add(Line(label.Customer, 6.5 * scale, FontWeights.Normal));
        if (layout.ShowTests && label.Tests.Length > 0) text.Children.Add(Line(label.Tests, 6 * scale, FontWeights.Normal));
        if (layout.ShowDate && label.ReceivedAt is { } received)
            text.Children.Add(Line("Recd " + received.ToLocalTime().ToString("dd-MM-yy HH:mm"), 6 * scale, FontWeights.Normal));
        Grid.SetColumn(text, 1);
        grid.Children.Add(text);
        return grid;
    }
    private static TextBlock Line(string value, double points, FontWeight weight) => new()
    {
        Text = value,
        FontSize = points * 96 / 72,
        FontWeight = weight,
        FontFamily = new FontFamily("Segoe UI"),
        Foreground = Brushes.Black,
        TextTrimming = TextTrimming.CharacterEllipsis,
    };

    private static BitmapImage Qr(string payload)
    {
        using var generator = new QRCodeGenerator();
        using var data = generator.CreateQrCode(payload, QRCodeGenerator.ECCLevel.M);
        var png = new PngByteQRCode(data).GetGraphic(8);
        var image = new BitmapImage();
        image.BeginInit();
        image.StreamSource = new MemoryStream(png);
        image.CacheOption = BitmapCacheOption.OnLoad;
        image.EndInit();
        image.Freeze();
        return image;
    }
}
