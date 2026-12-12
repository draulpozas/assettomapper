// AssettoMapper.exe, in the root of the repository: starts the local web GUI (tools\gui.ps1), which opens the browser.
// The console window stays open while the GUI runs; closing it stops it. Build: tools\launcher\build.ps1
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;

class AssettoMapper
{
    static int Main(string[] args)
    {
        string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string script = Path.Combine(root, "tools", "gui.ps1");
        Console.Title = "AssettoMapper (close this window to stop)";
        if (!File.Exists(script)) return Fail("AssettoMapper.exe has to stay in the AssettoMapper folder: " + script + " is not there.");
        string line = "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"";
        foreach (string a in args) line += " \"" + a + "\"";
        var p = Process.Start(new ProcessStartInfo("powershell.exe", line) { UseShellExecute = false });
        p.WaitForExit();
        return p.ExitCode == 0 ? 0 : Fail(null);
    }

    static int Fail(string message)
    {
        if (message != null) Console.WriteLine(message);
        Console.WriteLine("Press a key to close.");
        Console.ReadKey(true);
        return 1;
    }
}
