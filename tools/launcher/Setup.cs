// AssettoMapper-Setup.exe installs AssettoMapper, and updates it, with a window instead of a console. English and Spanish
// (the language of Windows; the box at the top right changes it; --lang en|es).
// It runs from the root of the repository, or alone (e.g. from Downloads): then it first downloads the code of the latest
// release from GitHub into the folder chosen. It is safe to run again (it repairs what is missing and skips what is done):
//   1. code: downloads and unzips it if it is not there. If it is there, it reads VERSION, asks GitHub for the latest
//      release and, if that is newer (or the installed one is unknown), asks whether to update. Updating unzips the
//      release over the code, and never touches maps\<id>, settings.json, assets, .venv or the tracks installed in AC;
//      a git clone is not overwritten (use git pull);
//   2. finds Python 3.13, or downloads the official installer (per user, no admin) and checks that it is signed by the
//      Python Software Foundation;
//   3. creates .venv and installs requirements.txt;
//   4. writes settings.json with the Assetto Corsa folder (found in the Steam libraries, or chosen with Browse);
//   5. runs tools\fetch_assets.py (CC0 textures and the tree sprite pack; resumable; a new pack comes with an update);
//   6. optionally puts a shortcut on the desktop and starts the app.
// Everything is also written to setup.log. Command line (no window, for support):
//   AssettoMapper-Setup.exe --silent [--dir "<install folder>"] [--ac-root "<folder>"] [--skip-assets] [--update] [--lang es]
// (--update accepts a newer version; without it a silent run only says that there is one.)
// Build: tools\launcher\build.ps1 (C# 5: the compiler that comes with Windows).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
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

static class Loc
{
    public static bool Es = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "es";
    public static string T(string en, string es) { return Es ? es : en; }
}

class Installer
{
    public const string PythonVersion = "3.13.0";
    public const string Repo = "draulpozas/assettomapper";
    const string PartialMark = ".setup-partial";       // present while the code is being unzipped
    public string Root;
    public string AcRoot = "";
    public bool SkipAssets;
    public bool Update;                     // the user accepted to update the code of a folder that has it
    public Action<string> Sink;             // one line of the log (a line that starts with '\r' replaces the last one)
    public Action<int, string> Step;        // 1..6 and its title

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

    // ------------------------------------------------------------------------------------------------ versions
    // "v0.3.3" -> "0.3.3". The VERSION file of the folder; "" if there is none.
    public static string InstalledVersion(string dir)
    {
        try { return File.ReadAllText(Path.Combine(dir, "VERSION")).Trim().TrimStart('v', 'V'); } catch { return ""; }
    }

    public static string ShowVersion(string v) { return v.Length > 0 ? v : Loc.T("unknown", "desconocida"); }

    // Numbers of a version ("0.3.3", "0.3.3-6-gabc1234" -> 0,3,3); null if it has none.
    static int[] Parts(string v)
    {
        var m = Regex.Match((v ?? "").TrimStart('v', 'V'), @"^(\d+)\.(\d+)(?:\.(\d+))?");
        if (!m.Success) return null;
        return new int[] { int.Parse(m.Groups[1].Value), int.Parse(m.Groups[2].Value), m.Groups[3].Success ? int.Parse(m.Groups[3].Value) : 0 };
    }

    // True if `latest` is newer than `installed`, or if the installed one is not known (then it may be an old one).
    public static bool IsNewer(string installed, string latest)
    {
        int[] l = Parts(latest);
        if (l == null) return false;
        int[] i = Parts(installed);
        if (i == null) return true;
        for (int k = 0; k < 3; k++) if (l[k] != i[k]) return l[k] > i[k];
        return false;
    }

    // Tag of the latest release of GitHub ("v0.4.0"), or null.
    public string LatestTag()
    {
        try
        {
            Tls12();
            using (var wc = new WebClient())
            {
                wc.Headers["User-Agent"] = "AssettoMapper-Setup";
                string json = wc.DownloadString("https://api.github.com/repos/" + Repo + "/releases/latest");
                var m = Regex.Match(json, "\"tag_name\"\\s*:\\s*\"([\\w.\\-]+)\"");
                if (m.Success) return m.Groups[1].Value;
                Log(Loc.T("GitHub did not say which is the latest release.", "GitHub no dice cuál es la última versión."));
            }
        }
        catch (Exception e) { Log(Loc.T("Could not ask GitHub for the latest release: ", "No se pudo consultar a GitHub la última versión: ") + e.Message); }
        return null;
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

    // The code of release `tag`, unzipped into Root (a fresh install, or an update over the code that is there).
    bool GetCode(string tag, bool update)
    {
        Log(Loc.T("Downloading the code of " + tag + " from github.com/" + Repo + " ...",
                  "Descargando el código de " + tag + " desde github.com/" + Repo + " ..."));
        string zip = Path.Combine(Path.GetTempPath(), "assettomapper-" + tag + ".zip");
        if (!Download("https://github.com/" + Repo + "/archive/refs/tags/" + tag + ".zip", zip)) return false;
        try
        {
            Directory.CreateDirectory(Root);
            string mark = Path.Combine(Root, PartialMark);
            File.WriteAllText(mark, tag);
            int skipped = Unzip(zip, Root);
            File.WriteAllText(Path.Combine(Root, "VERSION"), tag.TrimStart('v', 'V') + "\n");
            File.Delete(mark);
            File.Delete(zip);
            if (skipped > 0) Log(Loc.T(skipped + " file(s) of your own were left as they are.", "Se han dejado como estaban " + skipped + " archivo(s) tuyos."));
        }
        catch (Exception e)
        {
            Log(Loc.T("Could not unzip the code into " + Root + ": ", "No se pudo descomprimir el código en " + Root + ": ") + e.Message);
            return false;
        }
        if (!HasCode(Root)) { Log(Loc.T("The downloaded code is not complete.", "El código descargado no está completo.")); return false; }
        Log(update ? Loc.T("Code updated to " + tag + ".", "Código actualizado a " + tag + ".")
                   : Loc.T("Code unzipped in " + Root, "Código descomprimido en " + Root));
        return true;
    }

    public bool EnsureCode()
    {
        if (HasCode(Root))
        {
            Step(1, Update ? Loc.T("Updating AssettoMapper", "Actualizando AssettoMapper") : Loc.T("AssettoMapper code", "Código de AssettoMapper"));
            if (!Update) { Log(Loc.T("The code is there: " + Root, "El código está en: " + Root)); return true; }
            if (Directory.Exists(Path.Combine(Root, ".git")))
            {
                Log(Loc.T("This folder is a git clone: its code is not overwritten. Update it with: git pull",
                          "Esta carpeta es un clon de git: no se sobrescribe su código. Actualízalo con: git pull"));
                return true;
            }
            string latest = LatestTag();
            if (latest == null) return false;
            Log(Loc.T("Installed version: " + ShowVersion(InstalledVersion(Root)) + ". Latest: " + latest.TrimStart('v') + ".",
                      "Versión instalada: " + ShowVersion(InstalledVersion(Root)) + ". Última: " + latest.TrimStart('v') + "."));
            if (!GetCode(latest, true)) return false;
            Log(Loc.T("Your maps (maps\\<id>), settings.json, the assets and the tracks installed in Assetto Corsa were not changed.",
                      "Tus mapas (maps\\<id>), settings.json, los assets y las pistas instaladas en Assetto Corsa no se han tocado."));
            return true;
        }
        Step(1, Loc.T("AssettoMapper code", "Código de AssettoMapper"));
        if (!IsFree(Root)) { Log(Loc.T("The folder has other files in it: choose an empty one. ", "La carpeta tiene otros archivos: elige una vacía. ") + Root); return false; }
        string tag = LatestTag();
        if (tag == null) return false;
        return GetCode(tag, false);
    }

    // The zip of GitHub has everything under one folder (assettomapper-<version>/), which is left out. Of maps\ only the
    // template and testbed are taken, and never settings.json or the setup that is running. A file that is open (the app
    // is running) stops the update. Returns the number of files left alone.
    static int Unzip(string zip, string dir)
    {
        string top = Path.GetFullPath(dir).TrimEnd('\\') + "\\";
        string self = Assembly.GetExecutingAssembly().Location;
        int skipped = 0;
        var locked = new List<string>();
        using (ZipArchive z = ZipFile.OpenRead(zip))
            foreach (ZipArchiveEntry e in z.Entries)
            {
                int slash = e.FullName.IndexOf('/');
                if (slash < 0 || slash == e.FullName.Length - 1) continue;
                string rel = e.FullName.Substring(slash + 1);
                string dest = Path.GetFullPath(Path.Combine(dir, rel));
                if (!dest.StartsWith(top, StringComparison.OrdinalIgnoreCase)) throw new IOException("unsafe path in the zip: " + e.FullName);
                string[] part = rel.Split('/');
                bool mine = (part[0] == "maps" && !(part.Length > 1 && (part[1] == "_template" || part[1] == "testbed")))
                    || rel == "settings.json" || rel == "setup.log" || rel == "BUILDS.txt";
                if (mine || string.Equals(dest, self, StringComparison.OrdinalIgnoreCase)) { if (!e.FullName.EndsWith("/") && File.Exists(dest)) skipped++; continue; }
                if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(dest); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(dest));
                try { e.ExtractToFile(dest, true); }
                catch (IOException) { locked.Add(rel); }
            }
        if (locked.Count > 0)
            throw new IOException(Loc.T("these files are in use (close AssettoMapper and run the setup again): ",
                                        "estos archivos están en uso (cierra AssettoMapper y vuelve a ejecutar el instalador): ") + string.Join(", ", locked.ToArray()));
        return skipped;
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
            Log(Loc.T("Could not download ", "No se pudo descargar ") + url + ": " + e.Message);
            if (e.Message.Contains("SSL") || e.Message.Contains("TLS") || e.Message.Contains("trust"))
                Log(Loc.T("A proxy or an antivirus that scans HTTPS may be in the way: see docs/troubleshooting.md, \"CERTIFICATE_VERIFY_FAILED\".",
                          "Puede que un proxy o un antivirus que analiza HTTPS lo impida: mira docs/troubleshooting.md, \"CERTIFICATE_VERIFY_FAILED\"."));
            return false;
        }
    }

    public string EnsurePython()
    {
        Step(2, "Python 3.13");
        string py = FindPython();
        if (py != null) { Log(Loc.T("Python found: ", "Python encontrado: ") + py); return py; }
        Log(Loc.T("Python 3.13 is not installed. Downloading the official installer (python.org, about 25 MB).",
                  "Python 3.13 no está instalado. Descargando el instalador oficial (python.org, unos 25 MB)."));
        string exe = Path.Combine(Path.GetTempPath(), "python-" + PythonVersion + "-amd64.exe");
        if (!Download("https://www.python.org/ftp/python/" + PythonVersion + "/python-" + PythonVersion + "-amd64.exe", exe)) return null;
        try
        {
            var cert = new X509Certificate2(X509Certificate.CreateFromSignedFile(exe));
            if (cert.Subject.IndexOf("Python Software Foundation", StringComparison.OrdinalIgnoreCase) < 0)
            {
                Log(Loc.T("The downloaded installer is not signed by the Python Software Foundation (" + cert.Subject + "). Not running it.",
                          "El instalador descargado no está firmado por la Python Software Foundation (" + cert.Subject + "). No se ejecuta."));
                return null;
            }
        }
        catch (Exception e)
        {
            Log(Loc.T("The downloaded installer has no valid signature (" + e.Message + "). Not running it.",
                      "El instalador descargado no tiene una firma válida (" + e.Message + "). No se ejecuta."));
            return null;
        }
        Log(Loc.T("Installing Python " + PythonVersion + " for this user (no administrator needed)...",
                  "Instalando Python " + PythonVersion + " para este usuario (no hace falta administrador)..."));
        string o;
        int code = Run(exe, "/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 Shortcuts=0", out o, null);
        try { File.Delete(exe); } catch { }
        if (code != 0) { Log(Loc.T("The Python installer ended with code " + code + ".", "El instalador de Python terminó con el código " + code + ".")); return null; }
        py = FindPython();
        if (py == null) Log(Loc.T("Python was installed but cannot be found. Close this window and run the setup again.",
                                  "Python se instaló pero no se encuentra. Cierra esta ventana y ejecuta el instalador otra vez."));
        else Log(Loc.T("Python installed: ", "Python instalado: ") + py);
        return py;
    }

    // ------------------------------------------------------------------------------------------------ 3. venv
    public bool EnsureVenv(string py)
    {
        Step(3, Loc.T("Python environment and libraries", "Entorno de Python y librerías"));
        string o;
        if (!IsPython313(Venv))
        {
            string dir = Path.Combine(Root, ".venv");
            if (Directory.Exists(dir))
            {
                Log(Loc.T("The existing .venv does not work: creating it again.", "El .venv que hay no funciona: se crea de nuevo."));
                try { Directory.Delete(dir, true); } catch (Exception e) { Log(Loc.T("Cannot remove .venv: ", "No se puede borrar .venv: ") + e.Message); return false; }
            }
            Log(Loc.T("Creating .venv ...", "Creando .venv ..."));
            if (Run(py, "-m venv \"" + dir + "\"", out o, null) != 0 || !File.Exists(Venv)) { Log(Loc.T("Could not create .venv.", "No se pudo crear .venv.")); return false; }
        }
        else Log(Loc.T(".venv is there.", ".venv ya existe."));
        Log(Loc.T("Installing the libraries of requirements.txt (about 250 MB the first time; a few minutes) ...",
                  "Instalando las librerías de requirements.txt (unos 250 MB la primera vez; unos minutos) ..."));
        int code = Run(Venv, "-m pip install --disable-pip-version-check -r requirements.txt", out o, null);
        if (code != 0)
        {
            Log(Loc.T("pip failed (code " + code + ").", "pip falló (código " + code + ")."));
            if (o.Contains("SSL") || o.Contains("CERTIFICATE"))
                Log(Loc.T("pip cannot verify the certificate: an antivirus or a proxy that scans HTTPS, most likely. Turn that off for python.exe, or set SSL_CERT_FILE to the .pem of your company (docs/troubleshooting.md).",
                          "pip no puede verificar el certificado: lo más probable es un antivirus o un proxy que analiza HTTPS. Desactívalo para python.exe, o pon SSL_CERT_FILE con el .pem de tu empresa (docs/troubleshooting.md)."));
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
        Step(4, Loc.T("Assetto Corsa folder", "Carpeta de Assetto Corsa"));
        string file = Path.Combine(Root, "settings.json");
        if (AcRoot.Length == 0) AcRoot = InitialAcRoot(Root);
        if (AcRoot.Length == 0 || !File.Exists(Path.Combine(AcRoot, "acs.exe")))
        {
            Log(Loc.T("The Assetto Corsa folder is not valid (it must contain acs.exe): ", "La carpeta de Assetto Corsa no es válida (debe contener acs.exe): ") + AcRoot);
            return false;
        }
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
        Step(5, Loc.T("Textures and tree sprites", "Texturas y sprites de árboles"));
        if (SkipAssets) { Log(Loc.T("Assets skipped (--skip-assets).", "Assets omitidos (--skip-assets).")); return true; }
        Log(Loc.T("Downloading the shared assets (CC0 textures, and the sprite pack of about 330 MB; only what is missing or new). It resumes if it is interrupted.",
                  "Descargando los assets compartidos (texturas CC0 y el pack de sprites de unos 330 MB; solo lo que falta o es nuevo). Se reanuda si se interrumpe."));
        string o;
        int code = Run(Venv, "tools\\fetch_assets.py", out o, null);
        if (code != 0)
        {
            Log(Loc.T("The download of the assets did not finish. Run the setup again: it goes on where it stopped.",
                      "La descarga de los assets no terminó. Ejecuta el instalador otra vez: sigue donde se quedó."));
            return false;
        }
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
            Log(Loc.T("Shortcut on the desktop: ", "Acceso directo en el escritorio: ") + lnk);
        }
        catch (Exception e) { Log(Loc.T("Could not make the shortcut: ", "No se pudo crear el acceso directo: ") + e.Message); }
    }

    // All the steps. True if the app can be started.
    public bool All(bool shortcut)
    {
        Log(Loc.T("Folder: ", "Carpeta: ") + Root);
        if (!EnsureCode()) return false;
        string py = EnsurePython();
        if (py == null) return false;
        if (!EnsureVenv(py)) return false;
        if (!WriteSettings()) return false;
        if (!FetchAssets()) return false;
        Step(6, Loc.T("Done", "Terminado"));
        if (shortcut) Shortcut();
        if (Update) Log(Loc.T("Updated. The maps you already built keep working as they are; to get the improvements in one, build it again (see CHANGELOG.md for the step). If options were renamed, run: .venv\\Scripts\\python.exe tools\\migrate_config.py --all --dry-run",
                              "Actualizado. Los mapas que ya construiste siguen funcionando igual; para tener las mejoras en uno, constrúyelo otra vez (CHANGELOG.md dice desde qué paso). Si se renombraron opciones, ejecuta: .venv\\Scripts\\python.exe tools\\migrate_config.py --all --dry-run"));
        else Log(Loc.T("Everything is installed.", "Todo está instalado."));
        return true;
    }
}

class SetupForm : Form
{
    string root, exeDir, checkedRoot = "";
    TextBox dirBox, acBox, logBox;
    Button browseDir;
    CheckBox shortcutBox, startBox;
    Button go, browse, close;
    ProgressBar bar;
    Label introLabel, dirLabel, verLabel, acLabel, stepLabel;
    ComboBox langBox;
    bool finished, running, update;
    string installed = "", latest = "";

    public SetupForm(string exeDir)
    {
        this.exeDir = exeDir;
        bool alone = !Installer.HasCode(exeDir);         // then the code is downloaded, into a folder to choose
        root = alone ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "AssettoMapper") : exeDir;
        ClientSize = new Size(640, 516);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Segoe UI", 9f);
        try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { }

        introLabel = new Label { Left = 16, Top = 12, Width = 500, Height = 36 };
        langBox = new ComboBox { Left = 528, Top = 10, Width = 96, DropDownStyle = ComboBoxStyle.DropDownList };
        langBox.Items.AddRange(new object[] { "English", "Español" });
        langBox.SelectedIndex = Loc.Es ? 1 : 0;
        langBox.SelectedIndexChanged += delegate { Loc.Es = langBox.SelectedIndex == 1; Texts(); };
        dirLabel = new Label { Left = 16, Top = 56, Width = 608 };
        dirBox = new TextBox { Left = 16, Top = 76, Width = 520, Text = root, ReadOnly = !alone };
        browseDir = new Button { Left = 544, Top = 74, Width = 80, Enabled = alone };
        browseDir.Click += delegate
        {
            using (var d = new FolderBrowserDialog { Description = Loc.T("Choose where to install AssettoMapper", "Elige dónde instalar AssettoMapper") })
                if (d.ShowDialog(this) == DialogResult.OK) dirBox.Text = Installer.ResolveTarget(d.SelectedPath);
        };
        verLabel = new Label { Left = 16, Top = 106, Width = 608, Height = 18, ForeColor = Color.DarkBlue };
        acLabel = new Label { Left = 16, Top = 130, Width = 400 };
        acBox = new TextBox { Left = 16, Top = 150, Width = 520, Text = Installer.InitialAcRoot(root) };
        browse = new Button { Left = 544, Top = 148, Width = 80 };
        browse.Click += delegate
        {
            using (var d = new FolderBrowserDialog { Description = Loc.T("Choose the Assetto Corsa folder (it contains acs.exe)", "Elige la carpeta de Assetto Corsa (contiene acs.exe)"), SelectedPath = acBox.Text })
                if (d.ShowDialog(this) == DialogResult.OK) acBox.Text = d.SelectedPath;
        };
        shortcutBox = new CheckBox { Left = 16, Top = 182, Width = 300, Checked = true };
        startBox = new CheckBox { Left = 330, Top = 182, Width = 290, Checked = true };
        stepLabel = new Label { Left = 16, Top = 214, Width = 608 };
        bar = new ProgressBar { Left = 16, Top = 236, Width = 608, Height = 18, Minimum = 0, Maximum = 6 };
        logBox = new TextBox { Left = 16, Top = 264, Width = 608, Height = 200, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, Font = new Font("Consolas", 8.5f), BackColor = Color.White };
        go = new Button { Left = 444, Top = 474, Width = 100, Height = 28 };
        close = new Button { Left = 552, Top = 474, Width = 72, Height = 28 };
        close.Click += delegate { Close(); };
        go.Click += delegate { if (finished) { Launch(); Close(); } else Start(); };
        Controls.AddRange(new Control[] { introLabel, langBox, dirLabel, dirBox, browseDir, verLabel, acLabel, acBox, browse, shortcutBox, startBox, stepLabel, bar, logBox, go, close });
        AcceptButton = go;
        Texts();
        stepLabel.Text = Loc.T("Ready.", "Listo.");
        Shown += delegate { if (Installer.HasCode(exeDir)) CheckVersion(exeDir, true); };
    }

    // Texts of the window in the language chosen.
    void Texts()
    {
        bool alone = browseDir.Enabled || !Installer.HasCode(root);
        Text = Loc.T("AssettoMapper setup", "Instalador de AssettoMapper");
        introLabel.Text = Loc.T("This installs and updates AssettoMapper and what it needs: the code, Python 3.13 (if missing)\r\nand its libraries, your settings, and the shared textures and trees.",
                                "Instala y actualiza AssettoMapper y lo que necesita: el código, Python 3.13 (si falta) y sus\r\nlibrerías, tus ajustes, y las texturas y árboles compartidos.");
        dirLabel.Text = alone ? Loc.T("Install AssettoMapper in:", "Instalar AssettoMapper en:") : Loc.T("AssettoMapper folder:", "Carpeta de AssettoMapper:");
        browseDir.Text = Loc.T("Browse...", "Examinar...");
        browse.Text = Loc.T("Browse...", "Examinar...");
        acLabel.Text = Loc.T("Assetto Corsa folder (the one with acs.exe):", "Carpeta de Assetto Corsa (la que contiene acs.exe):");
        shortcutBox.Text = Loc.T("Shortcut on the desktop", "Acceso directo en el escritorio");
        startBox.Text = Loc.T("Start AssettoMapper when it finishes", "Abrir AssettoMapper al terminar");
        close.Text = Loc.T("Close", "Cerrar");
        go.Text = finished ? Loc.T("Start the app", "Abrir la app") : (alone ? Loc.T("Install", "Instalar") : (update ? Loc.T("Update", "Actualizar") : Loc.T("Repair", "Reparar")));
        ShowVersions();
    }

    void ShowVersions()
    {
        if (latest.Length == 0 && installed.Length == 0) { verLabel.Text = ""; return; }
        string t = Loc.T("Installed version: ", "Versión instalada: ") + Installer.ShowVersion(installed);
        if (latest.Length > 0) t += Loc.T("    Latest: ", "    Última: ") + latest.TrimStart('v');
        verLabel.Text = t;
    }

    // Reads the version installed in `dir` and the latest of GitHub; if the latest is newer, says it and asks.
    void CheckVersion(string dir, bool askNow)
    {
        checkedRoot = dir;
        installed = Installer.InstalledVersion(dir);
        ShowVersions();
        var th = new Thread(delegate()
        {
            string tag = new Installer(dir, delegate(string s) { }, delegate(int n, string t) { }).LatestTag();
            if (tag == null) return;
            BeginInvoke(new Action(delegate
            {
                if (running || checkedRoot != dir) return;
                latest = tag;
                ShowVersions();
                if (!Installer.IsNewer(installed, tag)) return;
                if (AskUpdate()) { update = true; Texts(); if (askNow) Start(); }
                else { update = false; Texts(); }
            }));
        });
        th.IsBackground = true;
        th.Start();
    }

    bool AskUpdate()
    {
        string msg = Loc.T(
            "A newer version of AssettoMapper is available.\r\n\r\nInstalled: " + Installer.ShowVersion(installed) + "\r\nLatest: " + latest.TrimStart('v')
            + "\r\n\r\nUpdate now? It downloads the new code, the libraries and the tree sprites if they changed.\r\n\r\nThe maps you already installed in Assetto Corsa are NOT changed, nor are your map folders and settings: to get the improvements in a map, build it again.",
            "Hay una versión más reciente de AssettoMapper.\r\n\r\nInstalada: " + Installer.ShowVersion(installed) + "\r\nÚltima: " + latest.TrimStart('v')
            + "\r\n\r\n¿Actualizar ahora? Descarga el código nuevo, las librerías y los sprites de árboles si cambiaron.\r\n\r\nLos mapas que ya instalaste en Assetto Corsa NO cambian, ni tus carpetas de mapas ni tus ajustes: para tener las mejoras en un mapa, constrúyelo otra vez.");
        return MessageBox.Show(this, msg, Loc.T("AssettoMapper update", "Actualización de AssettoMapper"), MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes;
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
        if (running) return;
        string ac = acBox.Text.Trim();
        if (!File.Exists(Path.Combine(ac, "acs.exe")))
        {
            MessageBox.Show(this, Loc.T("That folder does not contain acs.exe.\r\nChoose the Assetto Corsa folder (usually ...\\steamapps\\common\\assettocorsa).",
                                        "Esa carpeta no contiene acs.exe.\r\nElige la carpeta de Assetto Corsa (normalmente ...\\steamapps\\common\\assettocorsa)."),
                            Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        try { root = Installer.ResolveTarget(dirBox.Text.Trim()); }
        catch (Exception e) { MessageBox.Show(this, Loc.T("That is not a valid folder.\r\n", "Esa carpeta no es válida.\r\n") + e.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning); return; }
        dirBox.Text = root;
        bool alone = browseDir.Enabled;
        if (alone && Installer.HasCode(root) && checkedRoot != root)      // a folder with code was chosen: is it old?
        {
            checkedRoot = root;
            installed = Installer.InstalledVersion(root);
            string tag = new Installer(root, delegate(string s) { }, delegate(int n, string t) { }).LatestTag();
            if (tag != null)
            {
                latest = tag; ShowVersions();
                if (Installer.IsNewer(installed, tag)) update = AskUpdate();
            }
        }
        running = true;
        go.Enabled = false; browse.Enabled = false; acBox.Enabled = false; close.Enabled = false; browseDir.Enabled = false; dirBox.Enabled = false; langBox.Enabled = false;
        bool shortcut = shortcutBox.Checked, start = startBox.Checked, doUpdate = update;
        var th = new Thread(delegate()
        {
            var ins = new Installer(root, Append, delegate(int n, string title)
            {
                BeginInvoke(new Action(delegate { bar.Value = n - 1; stepLabel.Text = n + " / 6   " + title; }));
            });
            ins.AcRoot = ac;
            ins.Update = doUpdate;
            bool ok = false;
            try { ok = ins.All(shortcut); } catch (Exception e) { ins.Log(Loc.T("Unexpected error: ", "Error inesperado: ") + e); }
            BeginInvoke(new Action(delegate
            {
                running = false;
                close.Enabled = true; langBox.Enabled = true;
                if (ok)
                {
                    bar.Value = 6; stepLabel.Text = Loc.T("Done.", "Terminado.");
                    if (start) { Launch(); Close(); }
                    else { finished = true; go.Enabled = true; Texts(); }
                }
                else
                {
                    stepLabel.Text = Loc.T("Something failed: read the last lines of the log (also in setup.log) and press the button to try again.",
                                           "Algo falló: lee las últimas líneas del registro (también en setup.log) y pulsa el botón para reintentar.");
                    go.Enabled = true; browse.Enabled = true; acBox.Enabled = true; browseDir.Enabled = alone; dirBox.Enabled = true;
                    checkedRoot = "";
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
        int l = list.IndexOf("--lang");
        if (l >= 0 && l + 1 < list.Count) Loc.Es = list[l + 1].ToLowerInvariant().StartsWith("es");
        if (list.Contains("--silent"))
        {
            try { Console.OutputEncoding = new UTF8Encoding(false); } catch { }
            int d = list.IndexOf("--dir");
            if (d >= 0 && d + 1 < list.Count) root = Installer.ResolveTarget(list[d + 1]);
            var ins = new Installer(root, delegate(string s) { Console.WriteLine(s.TrimStart('\r')); }, delegate(int n, string t) { });
            int i = list.IndexOf("--ac-root");
            if (i >= 0 && i + 1 < list.Count) ins.AcRoot = list[i + 1];
            ins.SkipAssets = list.Contains("--skip-assets");
            if (Installer.HasCode(root))
            {
                string have = Installer.InstalledVersion(root), tag = ins.LatestTag();
                if (tag != null && Installer.IsNewer(have, tag))
                {
                    if (list.Contains("--update")) ins.Update = true;
                    else ins.Log(Loc.T("A newer version is available (" + tag.TrimStart('v') + ", installed " + Installer.ShowVersion(have) + "): run with --update to install it.",
                                       "Hay una versión más reciente (" + tag.TrimStart('v') + ", instalada " + Installer.ShowVersion(have) + "): ejecuta con --update para instalarla."));
                }
            }
            return ins.All(false) ? 0 : 1;
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm(root));
        return 0;
    }
}
