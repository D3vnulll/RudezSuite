using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launcher {
    [STAThread] static void Main() {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try {
            Process.Start(new ProcessStartInfo(Path.Combine(root, "runtime", "pythonw.exe"),
                "\"" + Path.Combine(root, "rudez_suite.py") + "\"") { WorkingDirectory=root, UseShellExecute=false });
        } catch (Exception ex) { MessageBox.Show(ex.Message, "RudezSuite"); }
    }
}
