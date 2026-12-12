using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using SparkVy.Core.ViewModels;

namespace SparkVy.Desktop.Views;

public partial class DashboardView : UserControl
{
    // The live tracker refreshes itself while the dashboard is on screen, like the web dashboard.
    private readonly DispatcherTimer _live = new() { Interval = TimeSpan.FromSeconds(15) };

    public DashboardView()
    {
        InitializeComponent();
        _live.Tick += async (_, _) =>
        {
            if (DataContext is DashboardViewModel vm && IsVisible) await vm.RefreshLiveAsync();
        };
        Loaded += (_, _) => _live.Start();
        Unloaded += (_, _) => _live.Stop();
    }
}
