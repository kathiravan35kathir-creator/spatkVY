// SparkVy.exe: the SparkVy desktop app. It opens in its own window (Windows' WebView2 engine), not a browser.
//
// Two ways to run, decided by what sits next to the exe:
//   Main PC   (runtime\python is present): starts the database and server from this folder, shows a tray icon,
//             and opens the app window. Closing the window asks whether to stop SparkVy or keep it running
//             for the other office PCs.
//   Other PCs (only SparkVy.exe and its WebView2 files): asks once for the main PC's address, then opens the
//             app window connected to it.
// Built by packaging/build.ps1 with the C# compiler that ships with Windows (.NET Framework 4.x) and the
// WebView2 files in packaging/launcher/webview2.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("SparkVy")]
[assembly: System.Reflection.AssemblyProduct("SparkVy")]
[assembly: System.Reflection.AssemblyVersion("1.1.0.0")]

namespace SparkVyLauncher
{
    static class Native
    {
        [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int RegisterWindowMessage(string name);
        [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);
        [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
        [DllImport("user32.dll")] public static extern IntPtr GetSystemMenu(IntPtr hWnd, bool revert);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern bool AppendMenu(IntPtr menu, int flags, int id, string text);
        public static readonly IntPtr HWND_BROADCAST = new IntPtr(0xffff);
        public const int WM_SYSCOMMAND = 0x0112, MF_STRING = 0x0, MF_SEPARATOR = 0x800;
        public static int ShowMessage;
    }

    static class Program
    {
        [STAThread]
        static void Main()
        {
            try { Native.SetProcessDPIAware(); } catch (Exception) { }  // sharp text on scaled screens
            string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            string key = Math.Abs(root.ToLowerInvariant().GetHashCode()).ToString();
            Native.ShowMessage = Native.RegisterWindowMessage("SparkVy-Show-" + key);
            bool first;
            using (var mutex = new Mutex(true, "SparkVy-" + key, out first))
            {
                if (!first)
                {   // already running from this folder: bring its window forward
                    Native.PostMessage(Native.HWND_BROADCAST, Native.ShowMessage, IntPtr.Zero, IntPtr.Zero);
                    return;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                bool mainPc = File.Exists(Path.Combine(root, "runtime", "python", "pythonw.exe"));
                Application.Run(new Launcher(root, mainPc));
            }
        }
    }

    // data\run\status.json written by app\sparkvy_service.py
    class Status
    {
        readonly Dictionary<string, string> values = new Dictionary<string, string>();
        public List<string> LanUrls = new List<string>();
        public string Get(string key) { string v; return values.TryGetValue(key, out v) ? v : ""; }

        public static Status Read(string root)
        {
            var s = new Status();
            try
            {
                string text = File.ReadAllText(Path.Combine(root, "data", "run", "status.json"), Encoding.UTF8);
                foreach (Match m in Regex.Matches(text, "\"(\\w+)\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\""))
                    s.values[m.Groups[1].Value] = Regex.Unescape(m.Groups[2].Value);
                var list = Regex.Match(text, "\"lan_urls\"\\s*:\\s*\\[([^\\]]*)\\]");
                if (list.Success)
                    foreach (Match m in Regex.Matches(list.Groups[1].Value, "\"([^\"]+)\"")) s.LanUrls.Add(m.Groups[1].Value);
            }
            catch (Exception) { }
            return s;
        }
    }

    // Per-user settings in %LOCALAPPDATA%\SparkVy (window size, the main PC's address on other PCs).
    static class Settings
    {
        public static readonly string Folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SparkVy");
        public static string Read(string name)
        {
            try { return File.ReadAllText(Path.Combine(Folder, name), Encoding.UTF8).Trim(); } catch (Exception) { return ""; }
        }
        public static void Write(string name, string value)
        {
            try { Directory.CreateDirectory(Folder); File.WriteAllText(Path.Combine(Folder, name), value, Encoding.UTF8); } catch (Exception) { }
        }
    }

    class Launcher : ApplicationContext
    {
        readonly string root, python, service, dataDir;
        readonly bool mainPc;
        readonly NotifyIcon tray;
        readonly System.Windows.Forms.Timer timer;
        readonly AppWindow window;
        Process server;
        bool ready, stopping;
        DateTime started = DateTime.Now;
        Status last = new Status();
        public static Icon AppIcon;

        public Launcher(string root, bool mainPc)
        {
            this.root = root;
            this.mainPc = mainPc;
            python = Path.Combine(root, "runtime", "python", "pythonw.exe");
            service = Path.Combine(root, "app", "sparkvy_service.py");
            dataDir = Path.Combine(root, "data");
            try { AppIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { AppIcon = SystemIcons.Application; }

            string problem = FolderProblem();
            if (problem != null) { MessageBox.Show(problem, "SparkVy", MessageBoxButtons.OK, MessageBoxIcon.Error); ExitSoon(); return; }

            window = new AppWindow(this, mainPc);
            window.FormClosed += (s, e) => { if (!mainPc || stopping) ExitThread(); };
            window.Show();

            if (!mainPc) { Later(() => Connect(false)); return; }

            var menu = new ContextMenuStrip();
            menu.Items.Add("Open SparkVy", null, (s, e) => window.ShowAndFocus());
            menu.Items.Add("Addresses for other office PCs", null, (s, e) => ShowAddresses());
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Open data folder (backups)", null, (s, e) => OpenFolder(dataDir));
            menu.Items.Add("Open logs", null, (s, e) => OpenFolder(Path.Combine(dataDir, "logs")));
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Stop SparkVy", null, (s, e) => StopAndExit());
            tray = new NotifyIcon { Icon = AppIcon, Text = "SparkVy - starting...", ContextMenuStrip = menu, Visible = true };
            tray.DoubleClick += (s, e) => window.ShowAndFocus();
            tray.BalloonTipClicked += (s, e) => window.ShowAndFocus();
            SystemEvents.SessionEnding += (s, e) => StopServices();

            window.ShowStarting("Starting SparkVy...", "The first start takes a minute or two.");
            StartServer();
            timer = new System.Windows.Forms.Timer { Interval = 700 };
            timer.Tick += (s, e) => Poll();
            timer.Start();
        }

        void ExitSoon() { Later(ExitThread); }

        // Runs after Application.Run has started the message loop (ExitThread and dialogs need it).
        static void Later(Action action)
        {
            var t = new System.Windows.Forms.Timer { Interval = 10 };
            t.Tick += (s, e) => { t.Stop(); t.Dispose(); action(); };
            t.Start();
        }

        string FolderProblem()
        {
            if (!mainPc) return null;
            if (!File.Exists(service))
                return "Some SparkVy files are missing. Extract the whole zip again (all folders), then run SparkVy.exe from the extracted folder.";
            if (root.StartsWith(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), StringComparison.OrdinalIgnoreCase)
                || root.StartsWith(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), StringComparison.OrdinalIgnoreCase))
                return "SparkVy cannot run from Program Files (Windows does not let it save data there). Move the SparkVy folder to C:\\SparkVy or Documents and run it again.";
            if (root.IndexOf("OneDrive", StringComparison.OrdinalIgnoreCase) >= 0 || root.IndexOf("Dropbox", StringComparison.OrdinalIgnoreCase) >= 0
                || root.IndexOf("Google Drive", StringComparison.OrdinalIgnoreCase) >= 0)
                return "SparkVy cannot run inside a OneDrive / Dropbox / Google Drive folder: syncing the live database can damage it. Move the SparkVy folder to C:\\SparkVy and run it again. (Copying the backups folder to the cloud is fine.)";
            if (root.IndexOf(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) == 0 || root.ToLowerInvariant().Contains(".zip"))
                return "It looks like SparkVy is being run from inside the zip. Right-click the zip, choose 'Extract All...', then run SparkVy.exe from the extracted folder.";
            return null;
        }

        // ---- main PC ---------------------------------------------------------------------------------------
        void StartServer()
        {
            try { File.Delete(Path.Combine(dataDir, "run", "status.json")); } catch (Exception) { }
            var psi = new ProcessStartInfo(python, "-I \"" + service + "\" start")
            {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Path.Combine(root, "app"),
            };
            foreach (var key in new[] { "PYTHONHOME", "PYTHONPATH", "DJANGO_SETTINGS_MODULE", "VIRTUAL_ENV", "PGDATA", "PGPORT", "PGHOST", "PGUSER", "PGPASSWORD" })
                psi.EnvironmentVariables.Remove(key);
            server = Process.Start(psi);
        }

        void Poll()
        {
            if (stopping) return;
            last = Status.Read(root);
            string state = last.Get("state");
            if (!ready && state == "ready")
            {
                ready = true;
                tray.Text = "SparkVy - running";
                window.Open(last.Get("url"));
            }
            else if (!ready && state == "starting")
            {
                string step = last.Get("step");
                string text = "SparkVy - " + (step == "" ? "starting..." : step);
                tray.Text = text.Substring(0, Math.Min(63, text.Length));
                if (step != "") window.ShowStarting("Starting SparkVy...", char.ToUpper(step[0]) + step.Substring(1));
            }
            if (state == "failed")
            {
                Fail("SparkVy could not start:\n\n" + last.Get("error") + "\n\nDetails are in " + Path.Combine(dataDir, "logs") + ".");
                return;
            }
            if (server != null && server.HasExited)
            {
                Fail(ready ? "SparkVy stopped unexpectedly. Run SparkVy.exe again. Details are in " + Path.Combine(dataDir, "logs") + "."
                           : "SparkVy could not start. Details are in " + Path.Combine(dataDir, "logs") + ".");
                return;
            }
            if (!ready && (DateTime.Now - started).TotalMinutes > 10)
                Fail("SparkVy is taking too long to start. Details are in " + Path.Combine(dataDir, "logs") + ".");
        }

        public string ServerUrl { get { return ready ? last.Get("url") : ""; } }

        public void ShowAddresses()
        {
            if (!mainPc) { Connect(true); return; }
            if (!ready) { MessageBox.Show("SparkVy is still starting. Try again in a moment.", "SparkVy"); return; }
            var urls = last.LanUrls.Count > 0 ? last.LanUrls : new List<string> { last.Get("url") };
            string text = "On other PCs in the office, run the SparkVy Connect app and enter this address (or open it in a browser):\n\n   "
                + string.Join("\n   ", urls) + "\n\nThis PC must stay on with SparkVy running. If another PC cannot connect, allow SparkVy (python) in Windows Firewall for Private networks.\n\nCopy the first address?";
            if (MessageBox.Show(text, "SparkVy addresses", MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                try { Clipboard.SetText(urls.First()); } catch (Exception) { }
        }

        // Closing the main PC's window: stop everything, or keep serving the other PCs from the tray.
        public bool ConfirmClose()
        {
            if (!mainPc || stopping) return true;
            var answer = MessageBox.Show(
                "Stop SparkVy?\n\nYes: stop SparkVy on this PC. Other office PCs lose access until it is started again.\n"
                + "No: close the window but keep SparkVy running for the other PCs (icon by the clock).",
                "Close SparkVy", MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);
            if (answer == DialogResult.Yes)
            {
                window.ShowCover("Stopping SparkVy...", "Saving and shutting down the database.");
                window.Cursor = Cursors.WaitCursor;
                window.Refresh();
                StopServices();
                tray.Visible = false;
                return true;   // the window closes; FormClosed then ends the app
            }
            if (answer == DialogResult.No)
            {
                window.Hide();
                tray.ShowBalloonTip(4000, "SparkVy is still running", "Double-click this icon to open it again. Right-click it to stop.", ToolTipIcon.Info);
            }
            return false;
        }

        void Fail(string message)
        {
            if (stopping) return;
            if (timer != null) timer.Stop();
            StopServices();
            MessageBox.Show(message, "SparkVy", MessageBoxButtons.OK, MessageBoxIcon.Error);
            if (tray != null) tray.Visible = false;
            window.CloseForGood();
            ExitThread();
        }

        void StopAndExit()
        {
            if (tray != null) tray.Text = "SparkVy - stopping...";
            window.ShowCover("Stopping SparkVy...", "Saving and shutting down the database.");
            StopServices();
            if (tray != null) tray.Visible = false;
            window.CloseForGood();
            ExitThread();
        }

        void StopServices()
        {
            if (stopping || !mainPc) return;
            stopping = true;
            if (timer != null) timer.Stop();
            try { if (server != null && !server.HasExited) { server.Kill(); server.WaitForExit(10000); } } catch (Exception) { }
            try
            {
                var psi = new ProcessStartInfo(python, "-I \"" + service + "\" stop") { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Path.Combine(root, "app") };
                using (var p = Process.Start(psi)) p.WaitForExit(60000);
            }
            catch (Exception) { }
        }

        static void OpenFolder(string path)
        {
            Directory.CreateDirectory(path);
            Process.Start(new ProcessStartInfo("explorer.exe", "\"" + path + "\"") { UseShellExecute = true });
        }

        // ---- other PCs: connect to the main PC ------------------------------------------------------------
        public void Connect(bool askAgain)
        {
            string address = Settings.Read("server.txt");
            if (askAgain || address == "")
            {
                string typed = AddressDialog.Ask(address);
                if (typed == null)
                {
                    if (address == "") { window.CloseForGood(); ExitThread(); }
                    return;
                }
                address = typed;
                Settings.Write("server.txt", address);
            }
            window.ShowStarting("Connecting to SparkVy...", address);
            string probe = address;
            ThreadPool.QueueUserWorkItem(_ =>
            {
                string error = Reachable(probe);
                window.BeginInvoke(new Action(() =>
                {
                    if (error == null) window.Open(probe);
                    else window.ShowProblem("Cannot reach SparkVy at " + probe,
                        error + "\n\nCheck that the main PC is on with SparkVy running, and that this PC is on the same office network.",
                        "Try again", () => Connect(false), "Change address", () => Connect(true));
                }));
            });
        }

        static string Reachable(string address)
        {
            try
            {
                var request = (HttpWebRequest)WebRequest.Create(address + "accounts/login/");
                request.Timeout = 6000;
                request.AllowAutoRedirect = false;
                using (request.GetResponse()) { }
                return null;
            }
            catch (WebException e)
            {
                if (e.Response != null) { e.Response.Close(); return null; }  // any HTTP answer means the server is there
                return e.Message;
            }
            catch (Exception e) { return e.Message; }
        }

        public static void OpenInBrowser(string url)
        {
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); } catch (Exception) { }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) { if (tray != null) tray.Dispose(); if (timer != null) timer.Dispose(); }
            base.Dispose(disposing);
        }
    }

    // The app window: the WebView2 page plus a "starting / problem" screen shown over it until the app is ready.
    class AppWindow : Form
    {
        static CoreWebView2Environment environment;
        static Task<CoreWebView2Environment> environmentTask;
        const int MenuAddresses = 0x1001, MenuReload = 0x1002;

        readonly Launcher launcher;
        readonly bool isMain, mainPc;
        readonly WebView2 web;
        readonly Panel cover;
        readonly Label title, detail;
        readonly FlowLayoutPanel buttons;
        readonly TaskCompletionSource<bool> webReady = new TaskCompletionSource<bool>();
        string origin = "", pendingUrl;
        bool shown, closingForGood, noEngine;

        public AppWindow(Launcher launcher, bool mainPc) : this(launcher, mainPc, true) { }

        AppWindow(Launcher launcher, bool mainPc, bool isMain)
        {
            this.launcher = launcher;
            this.mainPc = mainPc;
            this.isMain = isMain;
            Text = "SparkVy";
            Icon = Launcher.AppIcon;
            BackColor = Color.White;
            MinimumSize = new Size(760, 520);
            StartPosition = FormStartPosition.Manual;
            LoadBounds(isMain ? "window.txt" : "popup.txt");

            web = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.White, Visible = false };
            Controls.Add(web);

            cover = new Panel { Dock = DockStyle.Fill, BackColor = Color.FromArgb(11, 61, 117) };
            var inner = new TableLayoutPanel { ColumnCount = 1, RowCount = 5, Dock = DockStyle.Fill, BackColor = Color.Transparent };
            inner.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            inner.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            inner.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            inner.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            inner.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            title = new Label { AutoSize = true, ForeColor = Color.White, Font = new Font("Segoe UI Semibold", 18f), Anchor = AnchorStyles.None, Text = "SparkVy" };
            detail = new Label { AutoSize = true, ForeColor = Color.FromArgb(205, 222, 240), Font = new Font("Segoe UI", 10.5f), Anchor = AnchorStyles.None,
                                 MaximumSize = new Size(620, 0), TextAlign = ContentAlignment.MiddleCenter, Margin = new Padding(0, 10, 0, 18) };
            buttons = new FlowLayoutPanel { AutoSize = true, Anchor = AnchorStyles.None, BackColor = Color.Transparent, Visible = false };
            inner.Controls.Add(new Label(), 0, 0);
            inner.Controls.Add(title, 0, 1);
            inner.Controls.Add(detail, 0, 2);
            inner.Controls.Add(buttons, 0, 3);
            var accent = new Panel { Dock = DockStyle.Top, Height = 4, BackColor = Color.FromArgb(242, 140, 40) };
            cover.Controls.Add(inner);
            cover.Controls.Add(accent);
            Controls.Add(cover);
            cover.BringToFront();

            Load += async (s, e) => await StartEngine();
            FormClosing += OnClosing;
        }

        // ---- the WebView2 engine --------------------------------------------------------------------------
        async Task StartEngine()
        {
            try
            {
                if (environmentTask == null)
                    environmentTask = CoreWebView2Environment.CreateAsync(null, Path.Combine(Settings.Folder, "WebView2"), null);
                environment = await environmentTask;
                await web.EnsureCoreWebView2Async(environment);
            }
            catch (Exception)
            {
                noEngine = true;
                webReady.TrySetResult(false);
                ShowProblem("This PC needs the Microsoft WebView2 Runtime",
                    "SparkVy shows its window with Microsoft's WebView2 Runtime, which is part of Windows 11 and most Windows 10 PCs but is missing here. "
                    + "Install the free \"Evergreen Standalone Installer (x64)\" from Microsoft, then open SparkVy again. Until then you can use SparkVy in your browser.",
                    "Get WebView2", () => Launcher.OpenInBrowser("https://developer.microsoft.com/microsoft-edge/webview2/"),
                    "Open in browser", () => { if (pendingUrl != null) Launcher.OpenInBrowser(pendingUrl); });
                return;
            }
            var core = web.CoreWebView2;
            var settings = core.Settings;
            settings.IsStatusBarEnabled = false;
            settings.AreDevToolsEnabled = Environment.GetEnvironmentVariable("SPARKVY_DEVTOOLS") == "1";
            settings.IsPasswordAutosaveEnabled = false;
            settings.IsGeneralAutofillEnabled = true;
            settings.AreDefaultContextMenusEnabled = true;
            settings.IsZoomControlEnabled = true;
            core.DocumentTitleChanged += (s, e) => { string t = core.DocumentTitle; Text = string.IsNullOrWhiteSpace(t) || t.StartsWith("http") ? "SparkVy" : t; };
            core.NavigationStarting += OnNavigationStarting;
            core.NavigationCompleted += (s, e) =>
            {
                if (!shown && e.IsSuccess) { shown = true; web.Visible = true; cover.Visible = false; web.Focus(); }
                else if (!shown && !e.IsSuccess)
                    ShowProblem("SparkVy did not open", "The page could not be loaded (" + e.WebErrorStatus + ").",
                        "Try again", () => { if (pendingUrl != null) core.Navigate(pendingUrl); }, null, null);
            };
            core.NewWindowRequested += OnNewWindowRequested;
            core.WindowCloseRequested += (s, e) => { if (!isMain) BeginInvoke(new Action(Close)); };
            core.ProcessFailed += (s, e) =>
            {
                if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited) return;
                BeginInvoke(new Action(() => { try { core.Reload(); } catch (Exception) { } }));
            };
            webReady.TrySetResult(true);
            if (pendingUrl != null && isMain) core.Navigate(pendingUrl);
        }

        public void Open(string url)
        {
            pendingUrl = url;
            try { var u = new Uri(url); origin = u.GetLeftPart(UriPartial.Authority); } catch (Exception) { }
            if (noEngine) return;
            ShowStarting("Opening SparkVy...", "");
            if (web.CoreWebView2 != null) web.CoreWebView2.Navigate(url);
        }

        bool SameApp(string url)
        {
            if (origin == "") return true;
            if (url.StartsWith("about:") || url.StartsWith("data:") || url.StartsWith("blob:")) return true;
            try { return new Uri(url).GetLeftPart(UriPartial.Authority).Equals(origin, StringComparison.OrdinalIgnoreCase); }
            catch (Exception) { return false; }
        }

        // Links to other sites (WhatsApp, Google Maps, payment pages, help) open in the normal browser.
        void OnNavigationStarting(object sender, CoreWebView2NavigationStartingEventArgs e)
        {
            if (SameApp(e.Uri)) return;
            e.Cancel = true;
            if (e.Uri.StartsWith("http://") || e.Uri.StartsWith("https://") || e.Uri.StartsWith("mailto:") || e.Uri.StartsWith("tel:"))
                Launcher.OpenInBrowser(e.Uri);
        }

        // Pages the app opens in a new tab (prints, PDFs, previews) open in their own SparkVy window.
        async void OnNewWindowRequested(object sender, CoreWebView2NewWindowRequestedEventArgs e)
        {
            if (!SameApp(e.Uri))
            {
                e.Handled = true;
                if (e.Uri.StartsWith("http://") || e.Uri.StartsWith("https://") || e.Uri.StartsWith("mailto:")) Launcher.OpenInBrowser(e.Uri);
                return;
            }
            var deferral = e.GetDeferral();
            try
            {
                var popup = new AppWindow(launcher, mainPc, false);
                popup.origin = origin;
                popup.shown = false;
                popup.Show();
                bool ok = await popup.webReady.Task;
                if (ok)
                {
                    popup.web.Visible = true;
                    popup.cover.Visible = false;
                    e.NewWindow = popup.web.CoreWebView2;
                    e.Handled = true;
                }
                else popup.Close();
            }
            catch (Exception) { }
            finally { deferral.Complete(); }
        }

        // ---- the cover screen -----------------------------------------------------------------------------
        public void ShowStarting(string heading, string text)
        {
            if (!shown) ShowCover(heading, text);
        }

        public void ShowCover(string heading, string text)
        {
            title.Text = heading;
            detail.Text = text;
            buttons.Visible = false;
            cover.Visible = true;
            cover.BringToFront();
        }

        public void ShowProblem(string heading, string text, string firstLabel, Action first, string secondLabel, Action second)
        {
            shown = false;
            web.Visible = false;
            title.Text = heading;
            detail.Text = text;
            buttons.Controls.Clear();
            if (firstLabel != null) buttons.Controls.Add(MakeButton(firstLabel, first, true));
            if (secondLabel != null) buttons.Controls.Add(MakeButton(secondLabel, second, false));
            buttons.Visible = buttons.Controls.Count > 0;
            cover.Visible = true;
            cover.BringToFront();
            ShowAndFocus();
        }

        static Button MakeButton(string text, Action action, bool primary)
        {
            var b = new Button
            {
                Text = text, AutoSize = true, FlatStyle = FlatStyle.Flat, Padding = new Padding(14, 6, 14, 6), Margin = new Padding(6),
                Font = new Font("Segoe UI Semibold", 10f), Cursor = Cursors.Hand,
                BackColor = primary ? Color.FromArgb(242, 140, 40) : Color.FromArgb(11, 61, 117), ForeColor = Color.White,
            };
            b.FlatAppearance.BorderColor = primary ? Color.FromArgb(242, 140, 40) : Color.FromArgb(150, 185, 220);
            b.Click += (s, e) => { if (action != null) action(); };
            return b;
        }

        // ---- window behaviour -----------------------------------------------------------------------------
        public void ShowAndFocus()
        {
            if (IsDisposed) return;
            if (!Visible) Show();
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
            Native.SetForegroundWindow(Handle);
        }

        public void CloseForGood()
        {
            closingForGood = true;
            if (!IsDisposed) Close();
        }

        void OnClosing(object sender, FormClosingEventArgs e)
        {
            if (isMain && !closingForGood && e.CloseReason == CloseReason.UserClosing && !launcher.ConfirmClose())
            {
                e.Cancel = true;
                return;
            }
            SaveBounds(isMain ? "window.txt" : "popup.txt");
        }

        void LoadBounds(string file)
        {
            var area = Screen.PrimaryScreen.WorkingArea;
            Size = new Size(Math.Min(1366, area.Width - 40), Math.Min(860, area.Height - 40));
            Location = new Point(area.Left + (area.Width - Width) / 2, area.Top + (area.Height - Height) / 2);
            if (isMain) WindowState = FormWindowState.Maximized;
            var parts = Settings.Read(file).Split(',');
            int x, y, w, h;
            if (parts.Length == 5 && int.TryParse(parts[0], out x) && int.TryParse(parts[1], out y) && int.TryParse(parts[2], out w) && int.TryParse(parts[3], out h))
            {
                var r = new Rectangle(x, y, w, h);
                if (w >= 600 && h >= 400 && Screen.AllScreens.Any(sc => sc.WorkingArea.IntersectsWith(r)))
                {
                    Bounds = r;
                    WindowState = parts[4] == "max" ? FormWindowState.Maximized : FormWindowState.Normal;
                }
            }
        }

        void SaveBounds(string file)
        {
            var r = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
            Settings.Write(file, string.Join(",", r.X, r.Y, r.Width, r.Height, WindowState == FormWindowState.Maximized ? "max" : "normal"));
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            if (!isMain) return;
            IntPtr menu = Native.GetSystemMenu(Handle, false);
            Native.AppendMenu(menu, Native.MF_SEPARATOR, 0, null);
            Native.AppendMenu(menu, Native.MF_STRING, MenuReload, "Reload page\tF5");
            Native.AppendMenu(menu, Native.MF_STRING, MenuAddresses, mainPc ? "Addresses for other office PCs..." : "Change main PC address...");
        }

        protected override void WndProc(ref Message m)
        {
            if (Native.ShowMessage != 0 && m.Msg == Native.ShowMessage && isMain) { ShowAndFocus(); return; }
            if (m.Msg == Native.WM_SYSCOMMAND)
            {
                int id = m.WParam.ToInt32() & 0xFFFF;
                if (id == MenuAddresses) { launcher.ShowAddresses(); return; }
                if (id == MenuReload) { if (web.CoreWebView2 != null) web.CoreWebView2.Reload(); return; }
            }
            base.WndProc(ref m);
        }
    }

    // Asks other PCs for the main PC's address once (it is shown by "Addresses for other office PCs" on the main PC).
    static class AddressDialog
    {
        public static string Ask(string current)
        {
            using (var form = new Form())
            {
                form.Text = "Connect to SparkVy";
                form.Icon = Launcher.AppIcon;
                form.FormBorderStyle = FormBorderStyle.FixedDialog;
                form.MaximizeBox = form.MinimizeBox = false;
                form.StartPosition = FormStartPosition.CenterScreen;
                form.AutoSize = true;
                form.AutoSizeMode = AutoSizeMode.GrowAndShrink;
                form.Padding = new Padding(16);
                form.Font = new Font("Segoe UI", 10f);
                var layout = new TableLayoutPanel { ColumnCount = 1, AutoSize = true, Dock = DockStyle.Fill };
                layout.Controls.Add(new Label
                {
                    AutoSize = true, MaximumSize = new Size(460, 0), Margin = new Padding(0, 0, 0, 10),
                    Text = "Enter the address of the main PC where SparkVy runs. On that PC, right-click the SparkVy icon by the clock and choose \"Addresses for other office PCs\".",
                });
                var box = new TextBox { Width = 460, Text = current == "" ? "http://" : current };
                layout.Controls.Add(box);
                layout.Controls.Add(new Label { AutoSize = true, ForeColor = Color.DimGray, Text = "For example  http://192.168.1.20:8000", Margin = new Padding(0, 4, 0, 12) });
                var row = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.RightToLeft, Dock = DockStyle.Fill };
                var cancel = new Button { Text = "Cancel", DialogResult = DialogResult.Cancel, AutoSize = true };
                var ok = new Button { Text = "Connect", DialogResult = DialogResult.OK, AutoSize = true };
                row.Controls.Add(cancel);
                row.Controls.Add(ok);
                layout.Controls.Add(row);
                form.Controls.Add(layout);
                form.AcceptButton = ok;
                form.CancelButton = cancel;
                while (true)
                {
                    if (form.ShowDialog() != DialogResult.OK) return null;
                    string address = Normalise(box.Text);
                    if (address != null) return address;
                    MessageBox.Show("That does not look like an address. Type it like  http://192.168.1.20:8000", "Connect to SparkVy");
                }
            }
        }

        static string Normalise(string text)
        {
            text = (text ?? "").Trim();
            if (text == "" || text == "http://") return null;
            if (!text.StartsWith("http://", StringComparison.OrdinalIgnoreCase) && !text.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
                text = "http://" + text;
            Uri uri;
            if (!Uri.TryCreate(text, UriKind.Absolute, out uri) || uri.Host == "") return null;
            return uri.GetLeftPart(UriPartial.Authority) + "/";
        }
    }
}
