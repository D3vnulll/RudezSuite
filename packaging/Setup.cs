using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Management;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Setup {
    const string Product="RudezSuite";
    const string Version="2.3.0";
    const string Key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\RudezSuite";

    static bool Existing(string path) { return File.Exists(Path.Combine(path,"rudez_suite.py")) || File.Exists(Path.Combine(path,"RudezSuite.exe")); }
    static string KnownLocation() {
        using(var key=Registry.CurrentUser.OpenSubKey(Key)) {
            string value=key==null ? null : key.GetValue("InstallLocation") as string;
            return !String.IsNullOrEmpty(value) && Existing(value) ? value : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs",Product);
        }
    }

    [STAThread] static int Main(string[] args) {
        AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);
        AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
        Application.EnableVisualStyles(); bool quiet=args.Contains("/quiet");
        try {
            if(Path.GetFileName(Application.ExecutablePath).Equals("Uninstall.exe",StringComparison.OrdinalIgnoreCase)) {
                if(!quiet && MessageBox.Show("Uninstall RudezSuite? Workspace data and user files will be kept.",Product,MessageBoxButtons.YesNo)!=DialogResult.Yes)return 0;
                Uninstall(); return 0;
            }
            string update=args.FirstOrDefault(a=>a.StartsWith("/update=",StringComparison.OrdinalIgnoreCase));
            string install=args.FirstOrDefault(a=>a.StartsWith("/install=",StringComparison.OrdinalIgnoreCase));
            if(update!=null || install!=null) {
                Install((update??install).Substring(update!=null ? 8 : 9),!args.Contains("/noshortcuts"),!args.Contains("/noregistry"),update!=null);
                return 0;
            }
            Form form=new Form { Text=Product+" Setup "+Version,Width=640,Height=390,MinimumSize=new Size(520,360),StartPosition=FormStartPosition.CenterScreen,AutoScaleMode=AutoScaleMode.Dpi };
            form.Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            TableLayoutPanel panel=new TableLayoutPanel { Dock=DockStyle.Fill,Padding=new Padding(16),ColumnCount=1,RowCount=7,AutoScroll=true };
            for(int i=0;i<7;i++)panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            string known=KnownLocation();
            RadioButton installMode=new RadioButton { Text="Install a new copy",AutoSize=true,Checked=!Existing(known) };
            RadioButton updateMode=new RadioButton { Text="Update an existing copy (preserve commands, settings and data)",AutoSize=true,Checked=Existing(known) };
            TextBox path=new TextBox { Dock=DockStyle.Top,Text=known };
            Button browse=new Button { Text="Choose installation folder...",AutoSize=true };
            browse.Click+=(s,e)=> { using(var picker=new FolderBrowserDialog { SelectedPath=Directory.Exists(path.Text)?path.Text:"",Description="Select the RudezSuite folder to install or update" }) { if(picker.ShowDialog()==DialogResult.OK) {path.Text=picker.SelectedPath;updateMode.Checked=Existing(path.Text);installMode.Checked=!updateMode.Checked;} } };
            CheckBox shortcuts=new CheckBox { Text="Create or refresh Start Menu and desktop shortcuts",Checked=!updateMode.Checked,AutoSize=true };
            Label status=new Label { AutoSize=true,Text="Update replaces changed application files in place. Close the app and its scripts first. Data and rollback copies are kept.",MaximumSize=new Size(580,0) };
            Button apply=new Button { Text=updateMode.Checked?"Update":"Install",AutoSize=true };
            updateMode.CheckedChanged+=(s,e)=> { apply.Text=updateMode.Checked?"Update":"Install";shortcuts.Checked=!updateMode.Checked; };
            panel.Controls.Add(installMode);panel.Controls.Add(updateMode);panel.Controls.Add(path);panel.Controls.Add(browse);panel.Controls.Add(shortcuts);panel.Controls.Add(status);panel.Controls.Add(apply);form.Controls.Add(panel);
            bool busy=false;form.FormClosing+=(s,e)=> {if(busy)e.Cancel=true;};
            apply.Click+=async(s,e)=> {
                busy=true;apply.Enabled=false;path.Enabled=false;browse.Enabled=false;installMode.Enabled=false;updateMode.Enabled=false;
                bool updating=updateMode.Checked;status.Text=updating?"Updating changed files...":"Installing...";
                try {string target=path.Text;bool links=shortcuts.Checked;string summary=await Task.Run(()=>Install(target,links,true,updating));status.Text=summary;busy=false;MessageBox.Show(summary,Product);form.Close();}
                catch(Exception ex){status.Text=ex.Message;busy=false;apply.Enabled=true;path.Enabled=true;browse.Enabled=true;installMode.Enabled=true;updateMode.Enabled=true;}
            };
            Application.Run(form);return 0;
        } catch(Exception ex) {
            string log=args.FirstOrDefault(a=>a.StartsWith("/log=",StringComparison.OrdinalIgnoreCase));
            if(log!=null)File.WriteAllText(log.Substring(5),ex.ToString());
            if(!quiet)MessageBox.Show(ex.Message,Product);Console.Error.WriteLine(ex);return 1;
        }
    }

    // Preserve mutable files outside data/ too: legacy BullsEye tools keep DBs/config beside scripts.
    static bool UserData(string relative) {
        string value=relative.Replace('\\','/');
        if(new[]{"data/","backups/","extensions/","exports/"}.Any(p=>value.StartsWith(p,StringComparison.OrdinalIgnoreCase)))return true;
        if(value.Equals("workspaces.json",StringComparison.OrdinalIgnoreCase))return true;
        string extension=Path.GetExtension(value).ToLowerInvariant();
        return value.StartsWith("apps/",StringComparison.OrdinalIgnoreCase) && !new[]{".py",".pyw",".ps1",".bat",".cmd",".sh",".js",".mjs",".ts",".rb",".pl",".php",".lua",".vbs",".exe",".dll",".pyd"}.Contains(extension);
    }

    static bool SameFile(string path,ZipArchiveEntry entry) {
        if(!File.Exists(path) || new FileInfo(path).Length!=entry.Length)return false;
        using(var sha=SHA256.Create())using(var current=File.OpenRead(path))using(var source=entry.Open())return sha.ComputeHash(current).SequenceEqual(sha.ComputeHash(source));
    }

    static void CheckRunning(string root) {
        foreach(var process in Process.GetProcesses())try {
            if(process.Id==Process.GetCurrentProcess().Id)continue;
            var module=process.MainModule;if(module==null)continue;string executable=module.FileName;
            if(executable.StartsWith(root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new IOException("Close RudezSuite and its scripts before updating (PID "+process.Id+").");
        } catch(System.ComponentModel.Win32Exception) {} catch(InvalidOperationException) {}
        // Also recognize old portable installations launched using a system Python.
        try {using(var search=new ManagementObjectSearcher("SELECT ProcessId, CommandLine FROM Win32_Process WHERE Name='python.exe' OR Name='pythonw.exe'")) {
            foreach(ManagementObject row in search.Get()) {
                string command=row["CommandLine"] as string;
                if(command!=null && command.IndexOf(root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)>=0)throw new IOException("Close scripts using this installation before updating (PID "+row["ProcessId"]+").");
            }
        }} catch(ManagementException) {} catch(UnauthorizedAccessException) {}
    }

    sealed class Change { public string Destination,Staged,Backup,Relative;public bool Existed; }

    static string Install(string location,bool shortcuts,bool registry,bool update) {
        string root=Path.GetFullPath(location).TrimEnd(Path.DirectorySeparatorChar);
        if(root.Length<5)throw new IOException("Choose an application folder.");
        if(update && !Existing(root))throw new IOException("No RudezSuite installation found in this folder. Choose its existing folder or select Install.");
        if(Directory.Exists(root))CheckRunning(root);
        Directory.CreateDirectory(root);
        string id=DateTime.Now.ToString("yyyyMMdd-HHmmssfff")+"-"+Guid.NewGuid().ToString("N").Substring(0,6);
        string staging=Path.Combine(Path.GetTempPath(),"RZ-"+Guid.NewGuid().ToString("N").Substring(0,8)),recovery=Path.Combine(root,"backups","update-"+id);
        string manifest=Path.Combine(root,".installed-files.txt");
        byte[] oldManifest=File.Exists(manifest)?File.ReadAllBytes(manifest):null;
        HashSet<string> owned=new HashSet<string>(oldManifest==null?new string[0]:File.ReadAllLines(manifest),StringComparer.OrdinalIgnoreCase);
        owned.RemoveWhere(UserData);
        List<Change> changes=new List<Change>();List<Change> applied=new List<Change>();int unchanged=0,preserved=0;
        try {
            Directory.CreateDirectory(staging);
            using(Stream payload=Assembly.GetExecutingAssembly().GetManifestResourceStream("Payload")) {
                if(payload==null)throw new IOException("Installer payload missing.");
                using(var archive=new ZipArchive(payload,ZipArchiveMode.Read))foreach(var entry in archive.Entries) {
                    string destination=Path.GetFullPath(Path.Combine(root,entry.FullName.Replace('/',Path.DirectorySeparatorChar)));
                    if(!destination.StartsWith(root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new IOException("Invalid installer entry.");
                    if(entry.FullName.EndsWith("/"))continue;
                    bool userData=UserData(entry.FullName);
                    if(userData && File.Exists(destination)){preserved++;continue;}
                    if(!userData)owned.Add(entry.FullName);
                    if(SameFile(destination,entry)){unchanged++;continue;}
                    // Fail before replacing anything if a changed destination is locked/read-only.
                    if(File.Exists(destination))using(var check=new FileStream(destination,FileMode.Open,FileAccess.ReadWrite,FileShare.None)){}
                    string staged=Path.Combine(staging,entry.FullName.Replace('/',Path.DirectorySeparatorChar));
                    Directory.CreateDirectory(Path.GetDirectoryName(staged));entry.ExtractToFile(staged,true);
                    changes.Add(new Change {Destination=destination,Staged=staged,Relative=entry.FullName,Backup=Path.Combine(recovery,"files",changes.Count.ToString("D6")+".bak"),Existed=File.Exists(destination)});
                }
            }
            Directory.CreateDirectory(recovery);
            File.WriteAllLines(Path.Combine(recovery,"file-map.txt"),changes.Select(c=>c.Backup+"\t"+c.Relative));
            string data=Path.Combine(root,"data");
            if(Directory.Exists(data))using(var zip=ZipFile.Open(Path.Combine(recovery,"data-before-update.zip"),ZipArchiveMode.Create)) {
                foreach(string file in Directory.GetFiles(data,"*",SearchOption.AllDirectories)) {
                    if(file.IndexOf(Path.DirectorySeparatorChar+"backups"+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)>=0 || file.EndsWith(".log"))continue;
                    zip.CreateEntryFromFile(file,"data/"+file.Substring(data.Length+1));
                }
            }
            if(oldManifest!=null)File.WriteAllBytes(Path.Combine(recovery,"installed-files-before.txt"),oldManifest);
            foreach(Change change in changes) {
                Directory.CreateDirectory(Path.GetDirectoryName(change.Destination));
                if(change.Existed){Directory.CreateDirectory(Path.GetDirectoryName(change.Backup));File.Copy(change.Destination,change.Backup,true);}
                applied.Add(change);File.Copy(change.Staged,change.Destination,true);
            }
            File.WriteAllLines(manifest,owned);
            if(shortcuts)CreateShortcuts(root);
            if(registry)Register(root);
            File.WriteAllLines(Path.Combine(recovery,"update-result.txt"),new[]{"Version: "+Version,"Changed files: "+changes.Count,"Unchanged files: "+unchanged,"Existing data files preserved: "+preserved}.Concat(changes.Select(c=>c.Relative)));
            return (update?"Updated":"Installed")+" RudezSuite "+Version+". Changed "+changes.Count+" files; skipped "+unchanged+" identical files; preserved "+preserved+" data files.\nRecovery copy: "+recovery;
        } catch {
            foreach(Change change in applied.AsEnumerable().Reverse()) {
                if(change.Existed)File.Copy(change.Backup,change.Destination,true);
                else if(File.Exists(change.Destination))File.Delete(change.Destination);
            }
            if(oldManifest!=null)File.WriteAllBytes(manifest,oldManifest);else if(File.Exists(manifest))File.Delete(manifest);
            throw;
        } finally {if(Directory.Exists(staging))Directory.Delete(staging,true);}
    }

    static void Register(string root) {
        using(var key=Registry.CurrentUser.CreateSubKey(Key)) {
            key.SetValue("DisplayName",Product);key.SetValue("DisplayVersion",Version);key.SetValue("DisplayIcon",Path.Combine(root,"assets","rudez-suite.ico"));
            key.SetValue("InstallLocation",root);key.SetValue("UninstallString","\""+Path.Combine(root,"Uninstall.exe")+"\"");key.SetValue("Publisher",Product);key.SetValue("NoModify",1);key.SetValue("NoRepair",1);
        }
    }

    static void CreateShortcuts(string root) {
        Shortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),Product+".lnk"),root);
        string folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu),"Programs",Product);Directory.CreateDirectory(folder);Shortcut(Path.Combine(folder,Product+".lnk"),root);
    }
    static void Shortcut(string file,string root) {
        Type type=Type.GetTypeFromProgID("WScript.Shell");dynamic shell=Activator.CreateInstance(type);dynamic link=shell.CreateShortcut(file);
        link.TargetPath=Path.Combine(root,"RudezSuite.exe");link.WorkingDirectory=root;link.IconLocation=Path.Combine(root,"assets","rudez-suite.ico")+",0";link.Description=Product;link.Save();
    }

    static void Uninstall() {
        string root=AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar),manifest=Path.Combine(root,".installed-files.txt");
        if(!File.Exists(manifest))throw new IOException("Installation manifest missing; no files removed.");
        foreach(string relative in File.ReadAllLines(manifest)) {
            string path=Path.GetFullPath(Path.Combine(root,relative.Replace('/',Path.DirectorySeparatorChar)));
            if(UserData(relative)||!path.StartsWith(root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)||path==Application.ExecutablePath)continue;
            if(File.Exists(path))File.Delete(path);
        }
        File.Delete(manifest);
        foreach(string file in new[]{Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),Product+".lnk"),Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu),"Programs",Product,Product+".lnk")})if(File.Exists(file))File.Delete(file);
        Registry.CurrentUser.DeleteSubKeyTree(Key,false);
        string code="Start-Sleep -Seconds 2; Remove-Item -LiteralPath '"+Application.ExecutablePath.Replace("'","''")+"' -Force";
        Process.Start(new ProcessStartInfo("powershell.exe","-NoProfile -EncodedCommand "+Convert.ToBase64String(Encoding.Unicode.GetBytes(code))){UseShellExecute=false,CreateNoWindow=true});
    }
}
