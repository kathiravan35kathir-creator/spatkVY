using CommunityToolkit.Mvvm.ComponentModel;
using SparkVy.Core.Api;

namespace SparkVy.Core.ViewModels;

/// <summary>Base for every screen: a title, a busy flag, and one place that turns failures into a message.</summary>
public abstract partial class PageViewModel : ObservableObject
{
    public abstract string Title { get; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsIdle))]
    private bool _isBusy;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasError))]
    private string? _error;

    public bool IsIdle => !IsBusy;
    public bool HasError => !string.IsNullOrEmpty(Error);

    /// <summary>Runs an API action with the busy flag set; a failure becomes <see cref="Error"/>. Returns false on failure.</summary>
    protected async Task<bool> RunAsync(Func<Task> action)
    {
        IsBusy = true;
        Error = null;
        try
        {
            await action();
            return true;
        }
        catch (Exception ex)
        {
            Error = ApiErrors.Describe(ex);
            OnFailed(ex);
            return false;
        }
        finally
        {
            IsBusy = false;
        }
    }

    protected virtual void OnFailed(Exception error) { }

    /// <summary>Called when the screen is shown, and by Refresh.</summary>
    public virtual Task LoadAsync() => Task.CompletedTask;
}

/// <summary>Creates screen view models (the desktop resolves them from its service container).</summary>
public interface IPageFactory
{
    T Create<T>() where T : PageViewModel;
}
