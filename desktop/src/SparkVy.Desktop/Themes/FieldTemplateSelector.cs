using System.Windows;
using System.Windows.Controls;
using SparkVy.Core.Forms;

namespace SparkVy.Desktop.Themes;

public sealed class FieldTemplateSelector : DataTemplateSelector
{
    public DataTemplate? Text { get; set; }
    public DataTemplate? Textarea { get; set; }
    public DataTemplate? Number { get; set; }
    public DataTemplate? Select { get; set; }
    public DataTemplate? Multiselect { get; set; }
    public DataTemplate? Date { get; set; }
    public DataTemplate? Checkbox { get; set; }
    public DataTemplate? File { get; set; }

    public override DataTemplate? SelectTemplate(object item, DependencyObject container) => (item as FieldEditor)?.Kind switch
    {
        "textarea" => Textarea,
        "number" => Number,
        "select" => Select,
        "multiselect" => Multiselect,
        "date" => Date,
        "checkbox" => Checkbox,
        "file" => File,
        _ => Text,
    };
}
