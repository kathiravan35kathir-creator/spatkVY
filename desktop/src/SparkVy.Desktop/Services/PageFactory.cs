using Microsoft.Extensions.DependencyInjection;
using SparkVy.Core.ViewModels;

namespace SparkVy.Desktop.Services;

public sealed class PageFactory(IServiceProvider services) : IPageFactory
{
    public T Create<T>() where T : PageViewModel => services.GetRequiredService<T>();
}
