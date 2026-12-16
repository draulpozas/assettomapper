// AssettoMapper-Setup.exe does what docs/install.md steps 2-4 do by hand, with a window instead of a console. It runs
// from the root of the repository, or alone (e.g. from Downloads): then it first downloads the code of the latest
// release from GitHub into the folder chosen. It is safe to run again (it repairs what is missing, skips what is done,
// and never overwrites a copy of the code that is already there):
//   0. downloads and unzips the code, if the setup is not next to it;
//   1. finds Python 3.13, or downloads the official installer (per user, no admin) and checks that it is signed by the
//      Python Software Foundation;
//   2. creates .venv and installs requirements.txt;
//   3. writes settings.json with the Assetto Corsa folder (found in the Steam libraries, or chosen with Browse);
//   4. runs tools\fetch_assets.py (CC0 textures and the tree sprite pack; resumable);
//   5. optionally puts a shortcut on the desktop and starts the app.
// Everything is also written to setup.log. Command line (no window, for support):
//   AssettoMapper-Setup.exe --silent [--dir "<install folder>"] [--ac-root "<folder>"] [--skip-assets]
// Build: tools\launcher\build.ps1 (C# 5: the compiler that comes with Windows).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

class Installer
{
    public const string PythonVersion = "3.13.0";
    public const string Repo = "draulpozas/assettomapper";
    const string PartialMark = ".setup-partial";       // present while the code is being unzipped
    public string Root;
    public string AcRoot = "";
    public bool SkipAssets;
    public Action<string> Sink;             // one line of the log (a line that starts with '\r' replaces the last one)
    public Action<int, string> Step;        // 1..5 and its title

    public Installer(string root, Action<string> sink, Action<int, string> step)
    {
        Root = root; Sink = sink; Step = step;
        WriteLog("\r\n=== " + DateTime.Now.ToString("yyyy-MM-dd HH:mm"));
    }

    // setup.log in the install folder; in the temporary folder while that does not exist yet.
    void WriteLog(string s)
    {
        string file = Directory.Exists(Root) ? Path.Combine(Root, "setup.log") : Path.Combine(Path.GetTempPath(), "AssettoMapper-setup.log");
        try { File.AppendAllText(file, s + "\r\n"); } catch { }
    }

    public void Log(string s)
    {
        if (!s.StartsWith("\r")) WriteLog(s);
        if (Sink != null) Sink(s);
    }

    string Venv { get { return Path.Combine(Root, ".venv", "Scripts", "python.exe"); } }

    // ------------------------------------------------------------------------------------------------ processes
    // Runs a program, sends its output to the log, returns the exit code (-1 if it cannot start).
    public int Run(string exe, string args, out string output, IDictionary<string, string> env)
    {
        var sb = new StringBuilder();
        var psi = new ProcessStartInfo(exe, args)
        {
            WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        psi.EnvironmentVariables["PIP_DISABLE_PIP_VERSION_CHECK"] = "1";
        if (env != null) foreach (var kv in env) psi.EnvironmentVariables[kv.Key] = kv.Value;
        Process p;
        try { p = Process.Start(psi); }
        catch (Exception e) { output = e.Message; return -1; }
        DataReceivedEventHandler h = delegate(object s, DataReceivedEventArgs a)
        {
            if (a.Data == null) return;
            lock (sb) sb.AppendLine(a.Data);
            if (a.Data.Trim().Length == 0) return;
            // the progress lines of fetch_assets.py ("  name.zip: 3.1 / 33.1 MB") replace each other in the window
            Log(Regex.IsMatch(a.Data, @"^\s+\S+: [\d.]+ / [\d.]+ MB") ? "\r" + a.Data : a.Data);
        };
        p.OutputDataReceived += h; p.ErrorDataReceived += h;
        p.BeginOutputReadLine(); p.BeginErrorReadLine();
        p.WaitForExit();
        p.WaitForExit();                                 // flushes the asynchronous output
        output = sb.ToString();
        return p.ExitCode;
    }

    // Output of a quick program, not logged. Null if it does not start or fails.
    static string Quick(string exe, string args)
    {
        try
        {
            var psi = new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true };
            using (var p = Process.Start(psi))
            {
                string o = p.StandardOutput.ReadToEnd(); p.StandardError.ReadToEnd();
                p.WaitForExit();
                return p.ExitCode == 0 ? o.Trim() : null;
            }
        }
        catch { return null; }
    }

    // ------------------------------------------------------------------------------------------------ 1. code
    public static bool HasCode(string dir)
    {
        return File.Exists(Path.Combine(dir, "requirements.txt")) && File.Exists(Path.Combine(dir, "tools", "gui.ps1"))
            && !File.Exists(Path.Combine(dir, PartialMark));
    }

    // Empty, not there, or left half done by this setup: the code can be unzipped into it.
    static bool IsFree(string dir)
    {
        if (!Directory.Exists(dir) || File.Exists(Path.Combine(dir, PartialMark))) return true;
        foreach (string f in Directory.GetFileSystemEntries(dir))
        {
            string n = Path.GetFileName(f);
            if (n != "setup.log" && !n.StartsWith("AssettoMapper-Setup", StringComparison.OrdinalIgnoreCase)) return false;
        }
        return true;
    }

    // The folder to install in, from the one chosen: a folder with other things in it gets an AssettoMapper subfolder.
    public static string ResolveTarget(string chosen)
    {
        string dir = Path.GetFullPath(chosen);
        return HasCode(dir) || IsFree(dir) ? dir : Path.Combine(dir, "AssettoMapper");
    }

    static void Tls12()
    {
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;     // TLS 1.2 (not the default of .NET 4.0/4.5)
    }

    public bool EnsureCode()
    {
        Step(1, "AssettoMapper code");
        if (HasCode(Root)) { Log("The code is there: " + Root); return true; }
        if (!IsFree(Root)) { Log("The folder has other files in it: choose an empty one. " + Root); return false; }
        string tag;
        try
        {
            Tls12();
            using (var wc = new WebClient())
            {
                wc.Headers["User-Agent"] = "AssettoMapper-Setup";
                string json = wc.DownloadString("https://api.github.com/repos/" + Repo + "/releases/latest");
                var m = Regex.Match(json, "\"tag_name\"\\s*:\\s*\"([\\w.\\-]+)\"");
                if (!m.Success) { Log("GitHub did not say which is the latest release."); return false; }
                tag = m.Groups[1].Value;
            }
        }
        catch (Exception e) { Log("Could not ask GitHub for the latest release: " + e.Message); return false; }
        Log("Downloading the code of " + tag + " from github.com/" + Repo + " ...");
        string zip = Path.Combine(Path.GetTempPath(), "assettomapper-" + tag + ".zip");
        if (!Download("https://github.com/" + Repo + "/archive/refs/tags/" + tag + ".zip", zip)) return false;
        try
        {
            Directory.CreateDirectory(Root);
            string mark = Path.Combine(Root, PartialMark);
            File.WriteAllText(mark, tag);
            Unzip(zip, Root);
            File.Delete(mark);
            File.Delete(zip);
        }
        catch (Exception e) { Log("Could not unzip the code into " + Root + ": " + e.Message); return false; }
        if (!HasCode(Root)) { Log("The downloaded code is not complete."); return false; }
        Log("Code unzipped in " + Root);
        return true;
    }

    // The zip of GitHub has everything under one folder (assettomapper-<version>/), which is left out.
    static void Unzip(string zip, string dir)
    {
        string top = Path.GetFullPath(dir).TrimEnd('\\') + "\\";
        using (ZipArchive z = ZipFile.OpenRead(zip))
            foreach (ZipArchiveEntry e in z.Entries)
            {
                int slash = e.FullName.IndexOf('/');
                if (slash < 0 || slash == e.FullName.Length - 1) continue;
                string dest = Path.GetFullPath(Path.Combine(dir, e.FullName.Substring(slash + 1)));
                if (!dest.StartsWith(top, StringComparison.OrdinalIgnoreCase)) throw new IOException("unsafe path in the zip: " + e.FullName);
                if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(dest); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(dest));
                e.ExtractToFile(dest, true);
            }
    }

    // ------------------------------------------------------------------------------------------------ 2. python
    static bool IsPython313(string exe)
    {
        if (exe == null || !File.Exists(exe)) return false;
        string v = Quick(exe, "--version");
        return v != null && v.StartsWith("Python 3.13");
    }

    string FindPython()
    {
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? "";
        string pf = Environment.GetEnvironmentVariable("ProgramFiles") ?? "";
        string fromPy = Quick("py", "-3.13 -c \"import sys;print(sys.executable)\"");
        foreach (string c in new string[] {
            fromPy, Path.Combine(local, "Programs", "Python", "Python313", "python.exe"), Path.Combine(pf, "Python313", "python.exe") })
            if (IsPython313(c)) return c;
        return null;
    }

    bool Download(string url, string dest)
    {
        try
        {
            Tls12();
            using (var wc = new WebClient())
            {
                wc.Headers["User-Agent"] = "AssettoMapper-Setup";
                int last = -10;
                var done = new ManualResetEvent(false);
                Exception err = null;
                wc.DownloadProgressChanged += delegate(object s, DownloadProgressChangedEventArgs a)
                {
                    if (a.ProgressPercentage >= last + 10) { last = a.ProgressPercentage; Log("\r  " + Path.GetFileName(dest) + ": " + a.ProgressPercentage + " %"); }
                };
                wc.DownloadFileCompleted += delegate(object s, System.ComponentModel.AsyncCompletedEventArgs a) { err = a.Error; done.Set(); };
                wc.DownloadFileAsync(new Uri(url), dest);
                done.WaitOne();
                if (err != null) throw err;
            }
            return true;
        }
        catch (Exception e)
        {
            Log("Could not download " + url + ": " + e.Message);
            if (e.Message.Contains("SSL") || e.Message.Contains("TLS") || e.Message.Contains("trust"))
                Log("A proxy or an antivirus that scans HTTPS may be in the way: see docs/troubleshooting.md, \"CERTIFICATE_VERIFY_FAILED\".");
            return false;
        }
    }

    public string EnsurePython()
    {
        Step(2, "Python 3.13");
        string py = FindPython();
        if (py != null) { Log("Python found: " + py); return py; }
        Log("Python 3.13 is not installed. Downloading the official installer (python.org, about 25 MB).");
        string exe = Path.Combine(Path.GetTempPath(), "python-" + PythonVersion + "-amd64.exe");
        if (!Download("https://www.python.org/ftp/python/" + PythonVersion + "/python-" + PythonVersion + "-amd64.exe", exe)) return null;
        try
        {
            var cert = new X509Certificate2(X509Certificate.CreateFromSignedFile(exe));
            if (cert.Subject.IndexOf("Python Software Foundation", StringComparison.OrdinalIgnoreCase) < 0)
            { Log("The downloaded installer is not signed by the Python Software Foundation (" + cert.Subject + "). Not running it."); return null; }
        }
        catch (Exception e) { Log("The downloaded installer has no valid signature (" + e.Message + "). Not running it."); return null; }
        Log("Installing Python " + PythonVersion + " for this user (no administrator needed)...");
        string o;
        int code = Run(exe, "/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 Shortcuts=0", out o, null);
        try { File.Delete(exe); } catch { }
        if (code != 0) { Log("The Python installer ended with code " + code + "."); return null; }
        py = FindPython();
        if (py == null) Log("Python was installed but cannot be found. Close this window and run the setup again.");
        else Log("Python installed: " + py);
        return py;
    }

    // ------------------------------------------------------------------------------------------------ 3. venv
    public bool EnsureVenv(string py)
    {
        Step(3, "Python environment and libraries");
        string o;
        if (!IsPython313(Venv))
        {
            string dir = Path.Combine(Root, ".venv");
            if (Directory.Exists(dir))
            {
                Log("The existing .venv does not work: creating it again.");
                try { Directory.Delete(dir, true); } catch (Exception e) { Log("Cannot remove .venv: " + e.Message); return false; }
            }
            Log("Creating .venv ...");
            if (Run(py, "-m venv \"" + dir + "\"", out o, null) != 0 || !File.Exists(Venv)) { Log("Could not create .venv."); return false; }
        }
        else Log(".venv is there.");
        Log("Installing the libraries of requirements.txt (about 250 MB; a few minutes the first time) ...");
        int code = Run(Venv, "-m pip install --disable-pip-version-check -r requirements.txt", out o, null);
        if (code != 0)
        {
            Log("pip failed (code " + code + ").");
            if (o.Contains("SSL") || o.Contains("CERTIFICATE"))
                Log("pip cannot verify the certificate: an antivirus or a proxy that scans HTTPS, most likely. Turn that off for python.exe, or set SSL_CERT_FILE to the .pem of your company (docs/troubleshooting.md).");
            return false;
        }
        return true;
    }

    // ------------------------------------------------------------------------------------------------ 4. settings
    public static string DetectAcRoot()
    {
        var libs = new List<string>();
        string steam = null;
        try { steam = Registry.GetValue(@"HKEY_CURRENT_USER\Software\Valve\Steam", "SteamPath", null) as string; } catch { }
        if (!string.IsNullOrEmpty(steam))
        {
            steam = steam.Replace('/', '\\');
            libs.Add(steam);
            try
            {
                string vdf = File.ReadAllText(Path.Combine(steam, "steamapps", "libraryfolders.vdf"));
                foreach (Match m in Regex.Matches(vdf, "\"path\"\\s+\"([^\"]+)\""))
                    libs.Add(m.Groups[1].Value.Replace("\\\\", "\\"));
            }
            catch { }
        }
        foreach (string d in new string[] { @"C:\Program Files (x86)\Steam", @"C:\Program Files\Steam", @"D:\Steam", @"D:\SteamLibrary", @"E:\SteamLibrary" }) libs.Add(d);
        foreach (string l in libs)
        {
            string c = Path.Combine(l, "steamapps", "common", "assettocorsa");
            if (File.Exists(Path.Combine(c, "acs.exe"))) return c;
        }
        return "";
    }

    static string CurrentAcRoot(string root)
    {
        try
        {
            string s = File.ReadAllText(Path.Combine(root, "settings.json"));
            var m = Regex.Match(s, "\"ac_root\"\\s*:\\s*\"([^\"]*)\"");
            if (m.Success) { string p = m.Groups[1].Value.Replace("\\\\", "\\").Replace('/', '\\'); if (File.Exists(Path.Combine(p, "acs.exe"))) return p; }
        }
        catch { }
        return "";
    }

    public static string InitialAcRoot(string root)
    {
        string c = CurrentAcRoot(root);
        return c.Length > 0 ? c : DetectAcRoot();
    }

    public bool WriteSettings()
    {
        Step(4, "Assetto Corsa folder");
        string file = Path.Combine(Root, "settings.json");
        if (AcRoot.Length == 0) AcRoot = InitialAcRoot(Root);
        if (AcRoot.Length == 0 || !File.Exists(Path.Combine(AcRoot, "acs.exe")))
        { Log("The Assetto Corsa folder is not valid (it must contain acs.exe): " + AcRoot); return false; }
        string ac = AcRoot.Replace('\\', '/').Replace("\"", "");
        string text;
        if (File.Exists(file)) text = File.ReadAllText(file);
        else text = File.ReadAllText(Path.Combine(Root, "settings.example.json"));
        if (Regex.IsMatch(text, "\"ac_root\"\\s*:\\s*\"[^\"]*\""))
            text = Regex.Replace(text, "\"ac_root\"\\s*:\\s*\"[^\"]*\"", delegate(Match m) { return "\"ac_root\": \"" + ac + "\""; });
        else text = "{\r\n  \"ac_root\": \"" + ac + "\"\r\n}\r\n";
        File.WriteAllText(file, text, new UTF8Encoding(false));
        Log("settings.json: ac_root = " + ac);
        return true;
    }

    // ------------------------------------------------------------------------------------------------ 5. assets
    public bool FetchAssets()
    {
        Step(5, "Textures and tree sprites");
        if (SkipAssets) { Log("Assets skipped (--skip-assets)."); return true; }
        Log("Downloading the shared assets (CC0 textures, and the sprite pack of about 330 MB). It resumes if it is interrupted.");
        string o;
        int code = Run(Venv, "tools\\fetch_assets.py", out o, null);
        if (code != 0) { Log("The download of the assets did not finish. Run the setup again: it goes on where it stopped."); return false; }
        return true;
    }

    // ------------------------------------------------------------------------------------------------ 6. shortcut
    public void Shortcut()
    {
        try
        {
            string lnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "AssettoMapper.lnk");
            Type t = Type.GetTypeFromProgID("WScript.Shell");
            object sh = Activator.CreateInstance(t);
            object s = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, sh, new object[] { lnk });
            Type st = s.GetType();
            string exe = Path.Combine(Root, "AssettoMapper.exe");
            st.InvokeMember("TargetPath", BindingFlags.SetProperty, null, s, new object[] { exe });
            st.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, s, new object[] { Root });
            st.InvokeMember("Save", BindingFlags.InvokeMethod, null, s, null);
            Log("Shortcut on the desktop: " + lnk);
        }
        catch (Exception e) { Log("Could not make the shortcut: " + e.Message); }
    }

    // All the steps. True if the app can be started.
    public bool All(bool shortcut)
    {
        Log("Folder: " + Root);
        if (!EnsureCode()) return false;
        string py = EnsurePython();
        if (py == null) return false;
        if (!EnsureVenv(py)) return false;
        if (!WriteSettings()) return false;
        if (!FetchAssets()) return false;
        Step(6, "Done");
        if (shortcut) Shortcut();
        Log("Everything is installed.");
        return true;
    }
}

class SetupForm : Form
{
    string root;
    TextBox dirBox, acBox, logBox;
    Button browseDir;
    CheckBox shortcutBox, startBox;
    Button go, browse, close;
    ProgressBar bar;
    Label stepLabel;
    bool finished;

    public SetupForm(string exeDir)
    {
        bool alone = !Installer.HasCode(exeDir);         // then the code is downloaded, into a folder to choose
        root = alone ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "AssettoMapper") : exeDir;
        Text = "AssettoMapper setup";
        ClientSize = new Size(640, 516);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Segoe UI", 9f);
        try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { }

        Controls.Add(new Label { Left = 16, Top = 12, Width = 608, Height = 36,
            Text = "This installs AssettoMapper and what it needs: the code, Python 3.13 (if missing) and its libraries,\r\nyour settings, and the shared textures and trees." });
        Controls.Add(new Label { Left = 16, Top = 56, Width = 608, Text = alone ? "Install AssettoMapper in:" : "AssettoMapper folder:" });
        dirBox = new TextBox { Left = 16, Top = 76, Width = 520, Text = root, ReadOnly = !alone };
        browseDir = new Button { Left = 544, Top = 74, Width = 80, Text = "Browse...", Enabled = alone };
        browseDir.Click += delegate
        {
            using (var d = new FolderBrowserDialog { Description = "Choose where to install AssettoMapper" })
                if (d.ShowDialog(this) == DialogResult.OK) dirBox.Text = Installer.ResolveTarget(d.SelectedPath);
        };
        Controls.AddRange(new Control[] { dirBox, browseDir });
        Controls.Add(new Label { Left = 16, Top = 108, Width = 400, Text = "Assetto Corsa folder (the one with acs.exe):" });
        acBox = new TextBox { Left = 16, Top = 128, Width = 520, Text = Installer.InitialAcRoot(root) };
        browse = new Button { Left = 544, Top = 126, Width = 80, Text = "Browse..." };
        browse.Click += delegate
        {
            using (var d = new FolderBrowserDialog { Description = "Choose the Assetto Corsa folder (it contains acs.exe)", SelectedPath = acBox.Text })
                if (d.ShowDialog(this) == DialogResult.OK) acBox.Text = d.SelectedPath;
        };
        shortcutBox = new CheckBox { Left = 16, Top = 160, Width = 300, Text = "Shortcut on the desktop", Checked = true };
        startBox = new CheckBox { Left = 330, Top = 160, Width = 290, Text = "Start AssettoMapper when it finishes", Checked = true };
        stepLabel = new Label { Left = 16, Top = 192, Width = 608, Text = "Ready." };
        bar = new ProgressBar { Left = 16, Top = 214, Width = 608, Height = 18, Minimum = 0, Maximum = 6 };
        logBox = new TextBox { Left = 16, Top = 242, Width = 608, Height = 220, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, Font = new Font("Consolas", 8.5f), BackColor = Color.White };
        go = new Button { Left = 444, Top = 474, Width = 100, Height = 28, Text = "Install" };
        close = new Button { Left = 552, Top = 474, Width = 72, Height = 28, Text = "Close" };
        close.Click += delegate { Close(); };
        go.Click += delegate { if (finished) { Launch(); Close(); } else Start(); };
        Controls.AddRange(new Control[] { acBox, browse, shortcutBox, startBox, stepLabel, bar, logBox, go, close });
        AcceptButton = go;
    }

    bool lastWasProgress;

    void Append(string s)
    {
        if (InvokeRequired) { BeginInvoke(new Action<string>(Append), s); return; }
        bool progress = s.StartsWith("\r");
        if (progress) s = s.Substring(1);
        if (lastWasProgress)                             // the last line was a progress line: it is replaced
        {
            string t = logBox.Text.TrimEnd('\r', '\n');
            int i = t.LastIndexOf('\n');
            logBox.Text = i >= 0 ? t.Substring(0, i + 1) : "";
        }
        logBox.AppendText(s + "\r\n");
        lastWasProgress = progress;
    }

    void Start()
    {
        string ac = acBox.Text.Trim();
        if (!File.Exists(Path.Combine(ac, "acs.exe")))
        {
            MessageBox.Show(this, "That folder does not contain acs.exe.\r\nChoose the Assetto Corsa folder (usually ...\\steamapps\\common\\assettocorsa).", "AssettoMapper setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        try { root = Installer.ResolveTarget(dirBox.Text.Trim()); }
        catch (Exception e) { MessageBox.Show(this, "That is not a valid folder.\r\n" + e.Message, "AssettoMapper setup", MessageBoxButtons.OK, MessageBoxIcon.Warning); return; }
        dirBox.Text = root;
        bool alone = browseDir.Enabled;
        go.Enabled = false; browse.Enabled = false; acBox.Enabled = false; close.Enabled = false; browseDir.Enabled = false; dirBox.Enabled = false;
        bool shortcut = shortcutBox.Checked, start = startBox.Checked;
        var th = new Thread(delegate()
        {
            var ins = new Installer(root, Append, delegate(int n, string title)
            {
                BeginInvoke(new Action(delegate { bar.Value = n - 1; stepLabel.Text = n + " / 6   " + title; }));
            });
            ins.AcRoot = ac;
            bool ok = false;
            try { ok = ins.All(shortcut); } catch (Exception e) { ins.Log("Unexpected error: " + e); }
            BeginInvoke(new Action(delegate
            {
                close.Enabled = true;
                if (ok)
                {
                    bar.Value = 6; stepLabel.Text = "Done.";
                    if (start) { Launch(); Close(); }
                    else { finished = true; go.Text = "Start the app"; go.Enabled = true; }
                }
                else
                {
                    stepLabel.Text = "Something failed: read the last lines of the log (also in setup.log) and press Install to try again.";
                    go.Enabled = true; browse.Enabled = true; acBox.Enabled = true; browseDir.Enabled = alone; dirBox.Enabled = true;
                }
            }));
        });
        th.IsBackground = true;
        th.Start();
    }

    void Launch()
    {
        try { Process.Start(new ProcessStartInfo(Path.Combine(root, "AssettoMapper.exe")) { WorkingDirectory = root, UseShellExecute = true }); }
        catch (Exception e) { MessageBox.Show(this, e.Message, "AssettoMapper"); }
    }
}

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        var list = new List<string>(args);
        if (list.Contains("--silent"))
        {
            int d = list.IndexOf("--dir");
            if (d >= 0 && d + 1 < list.Count) root = Installer.ResolveTarget(list[d + 1]);
            var ins = new Installer(root, delegate(string s) { }, delegate(int n, string t) { });
            int i = list.IndexOf("--ac-root");
            if (i >= 0 && i + 1 < list.Count) ins.AcRoot = list[i + 1];
            ins.SkipAssets = list.Contains("--skip-assets");
            return ins.All(false) ? 0 : 1;
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm(root));
        return 0;
    }
}
