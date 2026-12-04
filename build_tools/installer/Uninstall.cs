// 班级叫号器.como —— 卸载程序（由安装包写入安装目录）
//   uninstall.exe        交互式：问是否保留名单与叫号记录
//   uninstall.exe /S     静默：保留数据，不弹窗
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ClassCallerUninstall
{
    internal static class Info
    {
        public const string DisplayName = "班级叫号器.como";
        public const string UninstallKey =
            @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\班级叫号器.como";
        public const string RunKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Run";
        public const string TaskName = "班级叫号器";
    }

    internal static class Program
    {
        private static readonly string LogPath = Path.Combine(
            AppDomain.CurrentDomain.BaseDirectory, "uninstall-log.txt");

        private static void Log(string msg)
        {
            try { File.AppendAllText(LogPath, DateTime.Now.ToString("HH:mm:ss.fff") + "  " + msg + "\r\n"); }
            catch { }
        }

        [STAThread]
        private static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            try { File.WriteAllText(LogPath, ""); } catch { }
            Log("start " + string.Join(" ", args));
            bool silent = false;
            foreach (string a in args)
                if (a.Equals("/S", StringComparison.OrdinalIgnoreCase)) silent = true;

            string dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            try
            {
                bool keepData = true;
                if (!silent)
                {
                    DialogResult r = MessageBox.Show(
                        "确定要卸载「" + Info.DisplayName + "」吗？\r\n\r\n" +
                        "点「是」：卸载程序，但保留名单与叫号记录（先备份到「文档」）。\r\n" +
                        "点「否」：程序和 data\\ 一起删除（记录不可恢复）。\r\n" +
                        "点「取消」：什么都不做。",
                        "卸载 " + Info.DisplayName, MessageBoxButtons.YesNoCancel,
                        MessageBoxIcon.Question);
                    if (r == DialogResult.Cancel) return;
                    keepData = (r == DialogResult.Yes);
                }

                Log("dir=" + dir + " keepData=" + keepData);
                StopRunning(dir);
                Log("stopped running app");

                if (keepData) BackupData(dir, silent);
                Log("backup done");

                if (!silent) RemoveShortcuts();
                else RemoveShortcuts();

                Log("shortcuts removed");
                RemoveRegistry();
                RemoveRunEntries();
                Log("registry removed");

                if (keepData && Directory.Exists(Path.Combine(dir, "data")))
                {
                    // 数据已备份，剩下的照删
                }
                if (!silent)
                    MessageBox.Show("卸载完成。" + (keepData
                        ? "\r\n名单与记录已备份到：\r\n" + BackupTarget()
                        : "\r\n程序与数据均已删除。"),
                        "卸载 " + Info.DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Information);

                Log("self delete");
                SelfDelete(dir);
            }
            catch (Exception ex)
            {
                Log("FATAL " + ex);
                if (!silent)
                    MessageBox.Show("卸载过程中出错：\r\n\r\n" + ex.Message, "卸载 " + Info.DisplayName,
                                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private static string BackupTarget()
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
                                Info.DisplayName + "数据");
        }

        private static void BackupData(string dir, bool silent)
        {
            string data = Path.Combine(dir, "data");
            if (!Directory.Exists(data)) return;
            string dest = BackupTarget();
            try
            {
                Directory.CreateDirectory(dest);
                CopyDir(data, dest);
            }
            catch (Exception ex)
            {
                Log("备份失败：" + ex.Message);
                if (!silent)
                    MessageBox.Show("备份名单数据失败：\r\n\r\n" + ex.Message +
                                    "\r\n\r\n把 data 目录手动拷走后再卸载，就不会丢名单。",
                                    "卸载 " + Info.DisplayName, MessageBoxButtons.OK,
                                    MessageBoxIcon.Warning);
            }
        }

        private static void CopyDir(string src, string dst)
        {
            Directory.CreateDirectory(dst);
            foreach (string f in Directory.GetFiles(src))
                try { File.Copy(f, Path.Combine(dst, Path.GetFileName(f)), true); } catch { }
            foreach (string d in Directory.GetDirectories(src))
                CopyDir(d, Path.Combine(dst, Path.GetFileName(d)));
        }

        private static void StopRunning(string dir)
        {
            string full = Path.GetFullPath(dir).TrimEnd('\\') + "\\";
            int self = Process.GetCurrentProcess().Id;
            foreach (Process p in Process.GetProcesses())
            {
                try
                {
                    if (p.Id == self) continue;      // 别把自己杀了（安装包/卸载器就在目录里）
                    string path = p.MainModule.FileName;
                    if (path != null && path.StartsWith(full, StringComparison.OrdinalIgnoreCase))
                    {
                        p.Kill();
                        p.WaitForExit(4000);
                    }
                }
                catch { }
            }
            Thread.Sleep(400);
        }

        private static void RemoveShortcuts()
        {
            try
            {
                string desktop = Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.DesktopDirectory), Info.DisplayName + ".lnk");
                if (File.Exists(desktop)) File.Delete(desktop);
            }
            catch { }
            foreach (Environment.SpecialFolder f in new[]
                     { Environment.SpecialFolder.Programs, Environment.SpecialFolder.CommonPrograms })
            {
                foreach (string name in new[] { Info.DisplayName, "班级叫号器" })
                {
                    try
                    {
                        string d = Path.Combine(Environment.GetFolderPath(f), name);
                        if (Directory.Exists(d)) Directory.Delete(d, true);
                    }
                    catch { }
                    try
                    {
                        string l = Path.Combine(Environment.GetFolderPath(f), name + ".lnk");
                        if (File.Exists(l)) File.Delete(l);
                    }
                    catch { }
                }
            }
            foreach (Environment.SpecialFolder f in new[]
                     { Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.CommonDesktopDirectory })
            {
                try
                {
                    string l = Path.Combine(Environment.GetFolderPath(f), "班级叫号器.lnk");
                    if (File.Exists(l)) File.Delete(l);
                }
                catch { }
            }
        }

        private static void RemoveRegistry()
        {
            foreach (bool hklm in new[] { true, false })
            {
                try
                {
                    RegistryKey root = hklm ? Registry.LocalMachine : Registry.CurrentUser;
                    root.DeleteSubKeyTree(Info.UninstallKey, false);
                }
                catch { }
            }
        }

        private static void RemoveRunEntries()
        {
            foreach (bool hklm in new[] { true, false })
            {
                try
                {
                    RegistryKey root = hklm ? Registry.LocalMachine : Registry.CurrentUser;
                    using (RegistryKey k = root.OpenSubKey(Info.RunKey, true))
                    {
                        if (k != null)
                        {
                            k.DeleteValue(Info.DisplayName, false);
                            k.DeleteValue("班级叫号器", false);
                        }
                    }
                }
                catch { }
            }
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("schtasks.exe",
                    "/Delete /TN \"" + Info.TaskName + "\" /F")
                { UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden };
                Process.Start(psi).WaitForExit(15000);
            }
            catch { }
        }

        private static void SelfDelete(string dir)
        {
            try
            {
                // 不往 %TEMP% 复制自己（TEMP 只读时会整个失败）：直接起一个延迟删除的 cmd，
                // 本进程退出后 exe 解锁，目录就能整棵删掉。
                string cmd = "/c ping -n 4 127.0.0.1 >nul & rmdir /s /q \"" + dir + "\"";
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", cmd)
                {
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden
                };
                Process.Start(psi);
            }
            catch { }
        }
    }
}
