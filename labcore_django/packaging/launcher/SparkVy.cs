// SparkVy.exe: starts the installed SparkVy (database + server) from the unzipped folder, shows a tray
// icon, opens the app in the browser, and stops everything cleanly on "Stop SparkVy".
// Built by packaging/build.ps1 with the C# compiler that ships with Windows (.NET Framework 4.x).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("SparkVy")]
[assembly: System.Reflection.AssemblyProduct("SparkVy")]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]

namespace SparkVyLauncher
{
    static class Program
    {
        [STAThread]
        static void Main()
        {
            string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            string mutexName = "SparkVy-" + Math.Abs(root.ToLowerInvariant().GetHashCode()).ToString();
            bool first;
            using (var mutex = new Mutex(true, mutexName, out first))
            {
                if (!first)
                {   // already running from this folder: just open it
                    string url = Status.Read(root).Get("url");
                    if (!string.IsNullOrEmpty(url)) Launcher.OpenBrowser(url);
                    else MessageBox.Show("SparkVy is still starting. It opens in your browser when ready.", "SparkVy");
                    return;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new Launcher(root));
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

    class Launcher : ApplicationContext
    {
        readonly string root, python, service, dataDir;
        readonly NotifyIcon tray;
        readonly System.Windows.Forms.Timer timer;
        Process server;
        bool ready, stopping;
        DateTime started = DateTime.Now;
        Status last = new Status();

        public Launcher(string root)
        {
            this.root = root;
            python = Path.Combine(root, "runtime", "python", "pythonw.exe");
            service = Path.Combine(root, "app", "sparkvy_service.py");
            dataDir = Path.Combine(root, "data");

            var menu = new ContextMenuStrip();
            menu.Items.Add("Open SparkVy", null, (s, e) => OpenApp());
            menu.Items.Add("Addresses for other office PCs", null, (s, e) => ShowAddresses());
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Open data folder (backups)", null, (s, e) => OpenFolder(dataDir));
            menu.Items.Add("Open logs", null, (s, e) => OpenFolder(Path.Combine(dataDir, "logs")));
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Stop SparkVy", null, (s, e) => StopAndExit());

            Icon icon;
            try { icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { icon = SystemIcons.Application; }
            tray = new NotifyIcon { Icon = icon, Text = "SparkVy - starting...", ContextMenuStrip = menu, Visible = true };
            tray.DoubleClick += (s, e) => OpenApp();
            tray.BalloonTipClicked += (s, e) => OpenApp();

            SystemEvents.SessionEnding += (s, e) => StopServices();

            if (!File.Exists(python) || !File.Exists(service))
            {
                Fail("Some SparkVy files are missing. Extract the whole zip again (all folders), then run SparkVy.exe from the extracted folder.");
                return;
            }
            if (root.StartsWith(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), StringComparison.OrdinalIgnoreCase)
                || root.StartsWith(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), StringComparison.OrdinalIgnoreCase))
            {
                Fail("SparkVy cannot run from Program Files (Windows does not let it save data there). Move the SparkVy folder to C:\\SparkVy or Documents and run it again.");
                return;
            }
            if (root.IndexOf("OneDrive", StringComparison.OrdinalIgnoreCase) >= 0 || root.IndexOf("Dropbox", StringComparison.OrdinalIgnoreCase) >= 0
                || root.IndexOf("Google Drive", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                Fail("SparkVy cannot run inside a OneDrive / Dropbox / Google Drive folder: syncing the live database can damage it. Move the SparkVy folder to C:\\SparkVy and run it again. (Copying the backups folder to the cloud is fine.)");
                return;
            }
            if (root.IndexOf(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) == 0 || root.ToLowerInvariant().Contains(".zip"))
            {
                Fail("It looks like SparkVy is being run from inside the zip. Right-click the zip, choose 'Extract All...', then run SparkVy.exe from the extracted folder.");
                return;
            }

            tray.ShowBalloonTip(4000, "SparkVy", "Starting... The first start takes a minute or two.", ToolTipIcon.Info);
            StartServer();
            timer = new System.Windows.Forms.Timer { Interval = 700 };
            timer.Tick += (s, e) => Poll();
            timer.Start();
        }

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
                tray.ShowBalloonTip(5000, "SparkVy is running", "Opening it in your browser. Right-click this icon for addresses for other PCs, or to stop.", ToolTipIcon.Info);
                OpenApp();
            }
            else if (!ready && state == "starting")
            {
                string step = last.Get("step");
                tray.Text = ("SparkVy - " + (step == "" ? "starting..." : step)).Substring(0, Math.Min(63, ("SparkVy - " + step).Length));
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

        void OpenApp()
        {
            if (!ready) { tray.ShowBalloonTip(3000, "SparkVy", "Still starting, please wait...", ToolTipIcon.Info); return; }
            OpenBrowser(last.Get("url"));
        }

        public static void OpenBrowser(string url)
        {
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); } catch (Exception) { }
        }

        static void OpenFolder(string path)
        {
            Directory.CreateDirectory(path);
            Process.Start(new ProcessStartInfo("explorer.exe", "\"" + path + "\"") { UseShellExecute = true });
        }

        void ShowAddresses()
        {
            if (!ready) { OpenApp(); return; }
            var urls = last.LanUrls.Count > 0 ? last.LanUrls : new List<string> { last.Get("url") };
            string text = "Other PCs on the same office network can open SparkVy in their browser at:\n\n   "
                + string.Join("\n   ", urls) + "\n\nThis PC must stay on with SparkVy running. If another PC cannot connect, allow SparkVy (python) in Windows Firewall for Private networks.\n\nCopy the first address?";
            if (MessageBox.Show(text, "SparkVy addresses", MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                try { Clipboard.SetText(urls.First()); } catch (Exception) { }
        }

        void Fail(string message)
        {
            if (stopping) return;
            if (timer != null) timer.Stop();
            StopServices();
            MessageBox.Show(message, "SparkVy", MessageBoxButtons.OK, MessageBoxIcon.Error);
            tray.Visible = false;
            ExitThread();
        }

        void StopAndExit()
        {
            tray.Text = "SparkVy - stopping...";
            StopServices();
            tray.Visible = false;
            ExitThread();
        }

        void StopServices()
        {
            if (stopping) return;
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

        protected override void Dispose(bool disposing)
        {
            if (disposing) { tray.Dispose(); if (timer != null) timer.Dispose(); }
            base.Dispose(disposing);
        }
    }
}
