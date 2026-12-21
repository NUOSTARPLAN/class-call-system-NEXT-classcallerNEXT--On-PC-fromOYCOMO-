// 班级叫号器.como —— Windows 安装程序（C# / WinForms，csc.exe 编译，无需 NSIS）
// 用法：
//   Setup.exe                  普通安装（向导 5 步）
//   Setup.exe /S [/D=目录]      静默安装（不建向导、不启动程序）
//   Setup.exe /X=目录           只解压到指定目录（测试用，不写快捷方式/注册表）
//   Setup.exe /TEST            测试模式：装到用户目录、写 HKCU、不要求管理员
//
// 目录结构：ROOT 这层可写（OTA 要建版本目录）、data\ 递归可写，
//           python\ 与 ROOT\<版本号>（版本号取自 version.json）只读，权限收口在版本目录的 acl.py 里；
//           覆盖安装只保留当前版本 + 最近一个旧版本目录。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ClassCallerSetup
{
    internal static class Info
    {
        public const string DisplayName = "班级叫号器.como";
        public const string DirName = "班级叫号器";
        // 版本号以 payload 里的 version.json 为准（打包时 build_exe_step2.py 按它命名版本目录），
        // 读不到时才退回下面这个兜底常量。
        public static readonly string Version = LoadVersion();
        private const string FallbackVersion = "2.0.37";
        public const string Publisher = "OYCOMO";
        public const string Url = "https://github.com/NUOSTARPLAN/class-call-system-NEXT-classcallerNEXT--On-PC-fromOYCOMO-";
        public const string UninstallKey =
            @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\班级叫号器.como";
        public const string RunKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Run";
        public const string TaskName = "班级叫号器";
        public const string PayloadRes = "payload.zip";
        public const string UninstRes = "uninstall.exe";
        public const string LicenseEntry = "LICENSE-中文全文译文.txt";

        private static string LoadVersion()
        {
            try
            {
                string v = Installer.JsonVersion(Installer.ReadEntryText("version.json"));
                if (!string.IsNullOrEmpty(v)) return v;
            }
            catch { }
            return FallbackVersion;
        }
    }

    internal static class Program
    {
        public static readonly string LogPath = Path.Combine(
            Path.GetDirectoryName(Application.ExecutablePath), "setup-log.txt");

        public static void Log(string msg)
        {
            try
            {
                File.AppendAllText(LogPath,
                    DateTime.Now.ToString("HH:mm:ss.fff") + "  " + msg + "\r\n", Encoding.UTF8);
            }
            catch { }
        }

        [STAThread]
        private static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try { File.WriteAllText(LogPath, ""); } catch { }
            Log("start, args=" + string.Join(" ", args));

            bool silent = false, test = false;
            string dir = null, extractOnly = null;
            foreach (string a in args)
            {
                string up = a.ToUpperInvariant();
                if (up == "/S" || up == "-S") silent = true;
                else if (up == "/TEST") test = true;
                else if (up.StartsWith("/D=")) dir = a.Substring(3).Trim('"');
                else if (up.StartsWith("/X=")) extractOnly = a.Substring(3).Trim('"');
            }

            string defaultDir = test
                ? Path.Combine(Path.Combine(Environment.GetFolderPath(
                      Environment.SpecialFolder.LocalApplicationData), "Programs"), Info.DirName)
                : Path.Combine(Path.Combine(Environment.GetFolderPath(
                      Environment.SpecialFolder.ProgramFiles), ""), Info.DirName);
            if (dir == null) dir = defaultDir;

            try
            {
                if (extractOnly != null)
                {
                    Installer.ExtractPayload(extractOnly, delegate (int pct, string msg) { });
                    Installer.VerifyFiles(extractOnly);
                    return;
                }
                if (silent)
                {
                    Log("silent install -> " + dir + " test=" + test);
                    Installer.Install(dir, null, true, test, false);   // 静默安装默认建桌面快捷方式
                    Log("silent install done");
                    return;
                }
                Application.Run(new SetupForm(dir, test));
            }
            catch (Exception ex)
            {
                Log("FATAL " + ex);
                if (!silent)
                    MessageBox.Show("安装失败：\r\n\r\n" + ex.Message + "\r\n\r\n日志：" +
                                    LogPath, Info.DisplayName,
                                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                Environment.ExitCode = 1;
            }
        }
    }

    internal static class Installer
    {
        public static string ExistingInstallDir()
        {
            foreach (bool hklm in new[] { true, false })
            {
                try
                {
                    using (RegistryKey root = hklm ? Registry.LocalMachine : Registry.CurrentUser)
                    using (RegistryKey k = root.OpenSubKey(Info.UninstallKey))
                    {
                        if (k != null)
                        {
                            string v = k.GetValue("InstallLocation") as string;
                            if (!string.IsNullOrEmpty(v) && Directory.Exists(v)) return v;
                        }
                    }
                }
                catch { }
            }
            return null;
        }

        public static void StopRunning(string dir)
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
            Thread.Sleep(300);
        }

        public static Stream Res(string name)
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            return asm.GetManifestResourceStream(name);
        }

        public static string ReadEntryText(string entryName)
        {
            using (Stream s = Res(Info.PayloadRes))
            using (ZipArchive zip = new ZipArchive(s, ZipArchiveMode.Read))
            {
                ZipArchiveEntry e = zip.GetEntry(entryName);
                if (e == null) return "";
                using (StreamReader r = new StreamReader(e.Open(), Encoding.UTF8, true))
                    return r.ReadToEnd();
            }
        }

        /// <summary>解压内置 payload.zip 到目标目录，回调 (百分比, 说明)。</summary>
        public static void ExtractPayload(string dir, Action<int, string> report)
        {
            Directory.CreateDirectory(dir);
            long total = 0, done = 0;
            using (Stream s = Res(Info.PayloadRes))
            using (ZipArchive zip = new ZipArchive(s, ZipArchiveMode.Read))
            {
                foreach (ZipArchiveEntry e in zip.Entries) total += e.Length;
                if (report != null) report(0, "准备解压（共 " + (total / 1048576) + " MB）…");
                int lastPct = -1;
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    string rel = e.FullName.Replace('/', '\\');
                    string target = Path.Combine(dir, rel);
                    if (e.FullName.EndsWith("/"))
                    {
                        Directory.CreateDirectory(target);
                        continue;
                    }
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    using (Stream input = e.Open())
                    using (FileStream output = new FileStream(target, FileMode.Create,
                                                              FileAccess.Write, FileShare.None))
                    {
                        byte[] buf = new byte[262144];
                        int n;
                        while ((n = input.Read(buf, 0, buf.Length)) > 0)
                        {
                            output.Write(buf, 0, n);
                            done += n;
                            if (report != null && total > 0)
                            {
                                int pct = (int)(done * 100 / total);
                                if (pct != lastPct)
                                {
                                    lastPct = pct;
                                    report(pct, "正在解压：" + rel);
                                }
                            }
                        }
                    }
                    try { File.SetLastWriteTime(target, e.LastWriteTime.DateTime); } catch { }
                }
            }
            if (report != null) report(100, "解压完成");
        }

        /// <summary>校验文件，返回版本号目录名（如 2.0.37）。</summary>
        public static string VerifyFiles(string dir)
        {
            string[] need = { @"python\pythonw.exe", @"start.py", @"version.json" };
            foreach (string rel in need)
            {
                if (!File.Exists(Path.Combine(dir, rel)))
                    throw new IOException("安装失败：缺少文件 " + rel);
            }
            string ver = FindVersionDir(dir);
            if (ver == null)
                throw new IOException("安装失败：缺少文件 <版本号>\\app.py");
            Program.Log("verify ok, version dir=" + ver);
            return ver;
        }

        /// <summary>形如 2.0.37 的目录名（data、python 这些不算）。</summary>
        public static bool IsVersionName(string name)
        {
            if (string.IsNullOrEmpty(name)) return false;
            if (name.Split('.').Length != 3) return false;
            Version v;
            return Version.TryParse(name, out v);
        }

        public static int CompareVersion(string a, string b)
        {
            Version va, vb;
            bool oka = Version.TryParse(a, out va), okb = Version.TryParse(b, out vb);
            if (oka && okb) return va.CompareTo(vb);
            if (oka != okb) return oka ? 1 : -1;
            return string.CompareOrdinal(a, b);
        }

        /// <summary>从 version.json 文本里取 "version" 字段（够用就行，不引 JSON 库）。</summary>
        public static string JsonVersion(string json)
        {
            if (string.IsNullOrEmpty(json)) return null;
            Match m = Regex.Match(json, "\"version\"\\s*:\\s*\"([^\"]+)\"");
            return m.Success ? m.Groups[1].Value.Trim() : null;
        }

        /// <summary>读 ROOT\version.json 里的版本号，读不到返回 null。</summary>
        public static string ReadVersionFile(string dir)
        {
            try
            {
                string p = Path.Combine(dir, "version.json");
                if (!File.Exists(p)) return null;
                return JsonVersion(File.ReadAllText(p, Encoding.UTF8));
            }
            catch { return null; }
        }

        /// <summary>ROOT 下的代码目录：先按 version.json 取，取不到就退回扫带 app.py 的目录（版本高的优先）。</summary>
        public static string FindVersionDir(string dir)
        {
            string ver = ReadVersionFile(dir);
            if (!string.IsNullOrEmpty(ver) &&
                File.Exists(Path.Combine(Path.Combine(dir, ver), "app.py")))
                return ver;
            List<string> found = new List<string>();
            try
            {
                foreach (string d in Directory.GetDirectories(dir))
                    if (File.Exists(Path.Combine(d, "app.py"))) found.Add(Path.GetFileName(d));
            }
            catch { }
            found.Sort(delegate (string a, string b) { return CompareVersion(b, a); });
            return found.Count > 0 ? found[0] : null;
        }

        public static void WriteUninstaller(string dir)
        {
            using (Stream s = Res(Info.UninstRes))
            using (FileStream f = new FileStream(Path.Combine(dir, "uninstall.exe"),
                                             FileMode.Create, FileAccess.Write))
                s.CopyTo(f);
        }

        public static void RunHidden(string exe, string args)
        {
            RunHidden(exe, args, 120000);
        }

        public static void RunHidden(string exe, string args, int timeoutMs)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo(exe, args);
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                using (Process p = Process.Start(psi)) p.WaitForExit(timeoutMs);
            }
            catch { }
        }

        /// <summary>用安装目录里的便携 python 跑一段 -c 代码，输出（stdout+stderr）写进日志并返回。</summary>
        public static string RunPython(string py, string script, string[] args, string workDir, int timeoutMs)
        {
            try
            {
                StringBuilder cmd = new StringBuilder();
                cmd.Append("-c \"").Append(script).Append('"');
                foreach (string a in args) cmd.Append(" \"").Append(a).Append('"');
                ProcessStartInfo psi = new ProcessStartInfo(py, cmd.ToString());
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;
                psi.StandardOutputEncoding = Encoding.UTF8;
                psi.StandardErrorEncoding = Encoding.UTF8;
                if (!string.IsNullOrEmpty(workDir)) psi.WorkingDirectory = workDir;
                // 便携运行时只认自己的目录，别让外面的环境变量串进来
                try { psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"; } catch { }
                try { psi.EnvironmentVariables.Remove("PYTHONHOME"); } catch { }
                try { psi.EnvironmentVariables.Remove("PYTHONPATH"); } catch { }
                string so, se;
                using (Process p = Process.Start(psi))
                {
                    so = p.StandardOutput.ReadToEnd();
                    se = p.StandardError.ReadToEnd();
                    if (!p.WaitForExit(timeoutMs))
                    {
                        try { p.Kill(); } catch { }
                        se += "\r\n（超时 " + (timeoutMs / 1000) + " 秒，已强制结束）";
                    }
                }
                string all = (so + se).Trim();
                Program.Log("[python] " + all.Replace("\r\n", "\r\n[python] "));
                return all;
            }
            catch (Exception ex)
            {
                Program.Log("[python] 调用失败：" + ex.Message);
                return null;
            }
        }

        /// <summary>权限收口：ROOT 可写、data\ 递归可写、python\ 与版本目录只读。
        /// 具体 icacls 参数在版本目录的 acl.py（harden_install）里，这里只负责调它；失败只记日志、不阻断安装。</summary>
        public static void HardenAcl(string dir, string verDir)
        {
            string py = Path.Combine(dir, @"python\python.exe");
            if (!File.Exists(py)) { Program.Log("权限收口跳过：未找到 " + py); return; }
            string root = Path.GetFullPath(dir).TrimEnd('\\');
            string code = Path.Combine(root, verDir).TrimEnd('\\');
            if (!File.Exists(Path.Combine(code, "acl.py")))
            {
                Program.Log("权限收口跳过：版本目录里没有 acl.py（" + code + "）");
                return;
            }
            string script =
                "import sys;sys.path.insert(0,sys.argv[1]);import acl;" +
                "r=acl.harden_install(sys.argv[2]);" +
                "print('\\n'.join(['%s %s %s' % (t[0], 'OK' if t[1] else 'FAIL', str(t[2])[:160]) for t in r]))";
            Program.Log("权限收口：" + code);
            string output = RunPython(py, script, new string[] { code, root }, root, 300000);
            if (output == null) { Program.Log("警告：权限收口没跑起来（详见上方日志）"); return; }
            if (output.IndexOf("FAIL", StringComparison.OrdinalIgnoreCase) >= 0)
                Program.Log("警告：部分目录权限收口失败（详见上方 [python] 输出）");
            else if (output.IndexOf("OK", StringComparison.OrdinalIgnoreCase) < 0)
                Program.Log("警告：权限收口没有返回结果：" + output);
        }

        /// <summary>安装后自检：代码目录不该被普通用户写（期望 False）；True 记一条警告。</summary>
        public static void SelfCheckAcl(string dir, string verDir)
        {
            string py = Path.Combine(dir, @"python\python.exe");
            if (!File.Exists(py)) return;
            string root = Path.GetFullPath(dir).TrimEnd('\\');
            string code = Path.Combine(root, verDir).TrimEnd('\\');
            string script =
                "import sys;sys.path.insert(0,sys.argv[1]);import acl;" +
                "print('RESULT=' + str(acl.users_can_write(sys.argv[2])))";
            string output = RunPython(py, script, new string[] { code, code }, root, 120000);
            string val = "未知";
            if (output != null)
            {
                int i = output.IndexOf("RESULT=", StringComparison.Ordinal);
                if (i >= 0)
                {
                    val = output.Substring(i + 7).Trim();
                    int nl = val.IndexOfAny(new char[] { '\r', '\n' });
                    if (nl >= 0) val = val.Substring(0, nl);
                }
            }
            if (val == "True")
                Program.Log("警告：代码目录仍可被普通用户写入（建议手动检查权限）：" + code);
            else
                Program.Log("自检 users_can_write(" + verDir + ")=" + val + "（期望 False）");
        }

        /// <summary>清理完旧版本后，把留下的每个版本目录（当前 + 回滚）都收窄成只读。</summary>
        public static void HardenAllVersions(string dir)
        {
            string py = Path.Combine(dir, @"python\python.exe");
            string verDir = FindVersionDir(dir);              // acl.py 就在版本目录里
            if (!File.Exists(py) || verDir == null) return;
            string root = Path.GetFullPath(dir).TrimEnd('\\');
            string code = Path.Combine(root, verDir).TrimEnd('\\');
            string script =
                "import sys,os,re;sys.path.insert(0,sys.argv[1]);import acl;" +
                "r=[(n,acl.harden(os.path.join(sys.argv[2],n))[0]) for n in sorted(os.listdir(sys.argv[2])) " +
                "if re.match(r'^\\d+\\.\\d+\\.\\d+$',n) and os.path.isfile(os.path.join(sys.argv[2],n,'app.py'))];" +
                "print('版本目录收窄：' + ' '.join('%s=%s' % (n, 'OK' if ok else 'FAIL') for n, ok in r))";
            Program.Log("版本目录收窄：" + root);
            RunPython(py, script, new string[] { code, root }, root, 300000);
        }

        /// <summary>升级安装前，把上次收窄过的代码目录恢复成继承权限；否则覆盖 python\ 和旧版本目录里的文件会被拒绝。</summary>
        public static void RelieveForUpgrade(string dir)
        {
            try
            {
                List<string> targets = new List<string>();
                string pyDir = Path.Combine(dir, "python");
                if (Directory.Exists(pyDir)) targets.Add(pyDir);
                foreach (string d in Directory.GetDirectories(dir))
                    if (IsVersionName(Path.GetFileName(d))) targets.Add(d);
                foreach (string t in targets)
                {
                    Program.Log("升级前放开继承：" + t);
                    RunHidden("icacls.exe", "\"" + t + "\" /reset /T /C /Q", 600000);
                }
            }
            catch (Exception ex) { Program.Log("升级前准备失败（忽略）：" + ex.Message); }
        }

        /// <summary>旧版本目录保留策略：最多留 2 个（当前版本 + 版本号最近的一个旧版本），更早的删掉。</summary>
        public static void CleanupOldVersions(string dir, string current)
        {
            try
            {
                List<string> vers = new List<string>();
                foreach (string d in Directory.GetDirectories(dir))
                {
                    string name = Path.GetFileName(d);
                    if (!IsVersionName(name)) continue;                       // data、python 等不是版本目录
                    if (!File.Exists(Path.Combine(d, "app.py"))) continue;    // 不像版本目录，别乱删
                    vers.Add(name);
                }
                vers.Sort(CompareVersion);                                    // 升序
                Program.Log("旧版本清理：当前 " + current + "，已装 " +
                            string.Join(" ", vers.ToArray()));
                string rollback = null;
                for (int i = vers.Count - 1; i >= 0; i--)                     // 最近的一个旧版本（比当前小）
                {
                    if (vers[i] == current) continue;
                    if (CompareVersion(vers[i], current) < 0) { rollback = vers[i]; break; }
                }
                if (rollback == null)                                          // 当前已经是最旧的：留版本号最大的那个
                    for (int i = vers.Count - 1; i >= 0; i--)
                        if (vers[i] != current) { rollback = vers[i]; break; }
                foreach (string v in vers)
                {
                    if (v == current || v == rollback) continue;
                    Program.Log("旧版本清理：删除 " + v);
                    RemoveDirTree(Path.Combine(dir, v));
                }
                Program.Log("旧版本清理完成：保留 " + current +
                            (rollback != null ? " + " + rollback : "（无旧版本）"));
            }
            catch (Exception ex) { Program.Log("旧版本清理失败（忽略）：" + ex.Message); }
        }

        /// <summary>删一棵目录树：先还原继承权限（旧版本目录被收窄成只读了），再整棵删。</summary>
        public static void RemoveDirTree(string path)
        {
            try
            {
                RunHidden("icacls.exe", "\"" + path + "\" /reset /T /C /Q", 600000);
                Directory.Delete(path, true);
                return;
            }
            catch (Exception ex) { Program.Log("删除目录失败：" + path + " " + ex.Message); }
            try
            {
                ClearReadOnly(path);
                Directory.Delete(path, true);
            }
            catch (Exception ex) { Program.Log("删除目录仍然失败（忽略）：" + path + " " + ex.Message); }
        }

        private static void ClearReadOnly(string dir)
        {
            try
            {
                foreach (string f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories))
                    try { File.SetAttributes(f, FileAttributes.Normal); } catch { }
                foreach (string d in Directory.GetDirectories(dir, "*", SearchOption.AllDirectories))
                    try { File.SetAttributes(d, FileAttributes.Directory); } catch { }
                try { File.SetAttributes(dir, FileAttributes.Directory); } catch { }
            }
            catch { }
        }

        public static void MakeShortcut(string lnk, string target, string args,
                                        string workdir, string icon, string desc)
        {
            Type t = Type.GetTypeFromProgID("WScript.Shell");
            object shell = Activator.CreateInstance(t);
            object link = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod,
                                         null, shell, new object[] { lnk });
            Type lt = link.GetType();
            Action<string, object> set = delegate (string name, object val)
            {
                lt.InvokeMember(name, BindingFlags.SetProperty, null, link, new object[] { val });
            };
            set("TargetPath", target);
            set("Arguments", args);
            set("WorkingDirectory", workdir);
            set("Description", desc);
            if (!string.IsNullOrEmpty(icon)) set("IconLocation", icon + ",0");
            lt.InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
            System.Runtime.InteropServices.Marshal.ReleaseComObject(link);
            System.Runtime.InteropServices.Marshal.ReleaseComObject(shell);
        }

        public static void WriteRegistry(string dir, bool test)
        {
            try { WriteRegistryInner(dir, test); }
            catch (Exception ex)
            {
                // 没有权限写注册表时不要让整个安装失败：程序照装，只是少了
                // 「控制面板 → 卸载程序」里的入口（安装目录里的 uninstall.exe 仍然可用）
                Program.Log("写注册表失败（忽略）：" + ex.Message);
            }
        }

        private static void WriteRegistryInner(string dir, bool test)
        {
            RegistryKey root = test ? Registry.CurrentUser : Registry.LocalMachine;
            using (RegistryKey k = root.CreateSubKey(Info.UninstallKey))
            {
                string ver = ReadVersionFile(dir);
                if (string.IsNullOrEmpty(ver)) ver = Info.Version;
                string icon = Path.Combine(dir, @"data\icon.ico");
                string verDir = FindVersionDir(dir);
                if (!File.Exists(icon) && verDir != null)
                    icon = Path.Combine(Path.Combine(dir, verDir), @"static\favicon.ico");
                k.SetValue("DisplayName", Info.DisplayName);
                k.SetValue("DisplayVersion", ver);
                k.SetValue("Publisher", Info.Publisher);
                k.SetValue("InstallLocation", dir);
                k.SetValue("DisplayIcon", icon + ",0");
                k.SetValue("UninstallString", "\"" + Path.Combine(dir, "uninstall.exe") + "\"");
                k.SetValue("QuietUninstallString",
                           "\"" + Path.Combine(dir, "uninstall.exe") + "\" /S");
                k.SetValue("InstallDate", DateTime.Now.ToString("yyyyMMdd"));
                k.SetValue("URLInfoAbout", Info.Url);
                k.SetValue("Comments", "开源免费 · MIT License");
                k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                try
                {
                    long size = DirSize(dir) / 1024;
                    k.SetValue("EstimatedSize", (int)Math.Min(size, int.MaxValue),
                               RegistryValueKind.DWord);
                }
                catch { }
            }
        }

        public static long DirSize(string dir)
        {
            long sum = 0;
            try
            {
                foreach (string f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories))
                    try { sum += new FileInfo(f).Length; } catch { }
            }
            catch { }
            return sum;
        }

        /// <summary>完整安装流程。report 为 null 表示静默。</summary>
        public static void Install(string dir, Action<int, string> report,
                                   bool desktopShortcut, bool test, bool launch)
        {
            dir = Path.GetFullPath(dir);
            Program.Log("install dir=" + dir);
            if (report != null) report(0, "关闭正在运行的旧版本…");
            StopRunning(dir);

            // 覆盖已有安装：上次把 python\ 和各版本目录收窄成只读了，不放开就写不进去
            if (File.Exists(Path.Combine(dir, "version.json")))
            {
                if (report != null) report(0, "准备覆盖旧版本文件…");
                Program.Log("stage: relax old acl");
                RelieveForUpgrade(dir);
            }

            Program.Log("stage: extract");
            ExtractPayload(dir, report);
            Program.Log("stage: uninstaller");
            if (report != null) report(100, "写入卸载程序…");
            WriteUninstaller(dir);
            string verDir = VerifyFiles(dir);                 // 版本号目录名，如 2.0.37

            // 数据目录骨架 + 图标（快捷方式和「控制面板」都用它）
            Directory.CreateDirectory(Path.Combine(dir, "data"));
            Directory.CreateDirectory(Path.Combine(dir, "data", "update"));
            string ico = Path.Combine(dir, @"data\icon.ico");
            string srcIco = Path.Combine(Path.Combine(dir, verDir), @"static\favicon.ico");
            if (!File.Exists(ico) && File.Exists(srcIco))
                try { File.Copy(srcIco, ico); } catch { }

            if (report != null) report(100, "设置目录权限（代码只读、data 可写）…");
            HardenAcl(dir, verDir);
            Program.Log("stage: harden acl");
            SelfCheckAcl(dir, verDir);

            if (report != null) report(100, "整理旧版本目录…");
            CleanupOldVersions(dir, verDir);
            Program.Log("stage: old versions cleaned");
            HardenAllVersions(dir);

            if (report != null) report(100, "创建快捷方式…");
            string pyw = Path.Combine(dir, @"python\pythonw.exe");
            string start = Path.Combine(dir, "start.py");
            string icoPath = File.Exists(ico) ? ico : srcIco;
            if (test || desktopShortcut)
            {
                try
                {
                    MakeShortcut(Path.Combine(Environment.GetFolderPath(
                                     Environment.SpecialFolder.DesktopDirectory),
                                 Info.DisplayName + ".lnk"),
                                 pyw, "\"" + start + "\"", dir, icoPath, Info.DisplayName);
                }
                catch (Exception ex) { Program.Log("桌面快捷方式失败：" + ex.Message); }
            }
            try
            {
                string sm = Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.Programs), Info.DisplayName);
                Directory.CreateDirectory(sm);
                MakeShortcut(Path.Combine(sm, Info.DisplayName + ".lnk"),
                             pyw, "\"" + start + "\"", dir, icoPath, Info.DisplayName);
                MakeShortcut(Path.Combine(sm, "使用说明.lnk"),
                             Path.Combine(dir, "使用说明.txt"), "", dir, "", "使用说明");
                MakeShortcut(Path.Combine(sm, "卸载 " + Info.DisplayName + ".lnk"),
                             Path.Combine(dir, "uninstall.exe"), "", dir, icoPath,
                             "卸载 " + Info.DisplayName);
            }
            catch (Exception ex) { Program.Log("开始菜单快捷方式失败：" + ex.Message); }

            if (report != null) report(100, "写入卸载信息…");
            Program.Log("stage: shortcuts done");
            WriteRegistry(dir, test);
            Program.Log("stage: registry done");

            if (report != null) report(100, "完成");
            if (launch)
            {
                try
                {
                    Process.Start(new ProcessStartInfo(pyw, "\"" + start + "\"")
                    { WorkingDirectory = dir, UseShellExecute = false });
                }
                catch { }
            }
        }
    }

    /// <summary>五步向导：欢迎 → 许可 → 目录 → 安装 → 完成。</summary>
    internal class SetupForm : Form
    {
        private readonly string _installDir;
        private readonly bool _test;
        private readonly Panel[] _pages = new Panel[5];
        private int _step;
        private Button _back, _next, _cancel;
        private RichTextBox _license;
        private TextBox _dirBox;
        private CheckBox _desktop;
        private ProgressBar _bar;
        private Label _status;
        private CheckBox _launch;
        private volatile bool _working;
        private bool _done;
        private Exception _error;

        public SetupForm(string dir, bool test)
        {
            _installDir = dir;
            _test = test;
            Text = Info.DisplayName + " 安装程序";
            ClientSize = new Size(660, 470);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Microsoft YaHei UI", 9F);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            for (int i = 0; i < 5; i++)
            {
                _pages[i] = new Panel { Dock = DockStyle.Fill, Visible = false };
                Controls.Add(_pages[i]);
            }
            BuildButtons();
            AcceptButton = _next;
            CancelButton = _cancel;
            BuildWelcome();
            BuildLicense();
            BuildDirectory();
            BuildProgress();
            BuildFinish();
            ShowStep(0);
        }

        private void BuildButtons()
        {
            Panel footer = new Panel { Dock = DockStyle.Bottom, Height = 56, BackColor = Color.FromArgb(246, 247, 249) };
            Controls.Add(footer);
            footer.BringToFront();

            _back = new Button { Text = "< 上一步", Location = new Point(348, 14), Size = new Size(92, 28) };
            _next = new Button { Text = "下一步 >", Location = new Point(448, 14), Size = new Size(100, 28) };
            _cancel = new Button { Text = "取消", Location = new Point(556, 14), Size = new Size(88, 28) };
            _back.Click += delegate { ShowStep(_step - 1); };
            _next.Click += delegate { OnNext(); };
            _cancel.Click += delegate { Close(); };
            footer.Controls.AddRange(new Control[] { _back, _next, _cancel });
        }

        private Label Title(string text)
        {
            return new Label
            {
                Text = text,
                Font = new Font("Microsoft YaHei UI", 14F, FontStyle.Bold),
                ForeColor = Color.FromArgb(20, 40, 80),
                AutoSize = true,
                Location = new Point(28, 24)
            };
        }

        private void BuildWelcome()
        {
            Panel p = _pages[0];
            p.Controls.Add(Title("欢迎安装 " + Info.DisplayName));
            TextBox t = new TextBox
            {
                Multiline = true,
                ReadOnly = true,
                BorderStyle = BorderStyle.None,
                BackColor = Color.White,
                ScrollBars = ScrollBars.Vertical,
                Location = new Point(30, 74),
                Size = new Size(596, 320)
            };
            StringBuilder sb = new StringBuilder();
            sb.AppendLine("版本 " + Info.Version + "　·　开源免费　·　MIT License");
            sb.AppendLine();
            sb.AppendLine("安装程序将把「班级叫号器」装到本机，并创建桌面 / 开始菜单快捷方式，");
            sb.AppendLine("同时在「控制面板 → 卸载程序」里注册卸载入口。");
            sb.AppendLine();
            sb.AppendLine("包含内容：");
            sb.AppendLine("　· 叫号主程序（登录、名单、叫号、统计、监控、公网隧道、OTA 更新）");
            sb.AppendLine("　· 插件系统与内置插件（随机点名、叫号统计、静默时段、叫号推送、倒计时）");
            sb.AppendLine("　· 界面主题（原生样式 + 晨白 · Office Light）");
            sb.AppendLine("　· 课程表悬浮窗小工具（coursetable.bat）");
            sb.AppendLine("　· 便携 Python 运行时（约 230 MB，无需另装 Python）");
            sb.AppendLine();
            string old = Installer.ExistingInstallDir();
            if (old != null)
            {
                sb.AppendLine("检测到已安装：" + old);
                sb.AppendLine("继续安装将覆盖程序文件，data/ 里的名单与记录原样保留。");
            }
            else
            {
                sb.AppendLine("继续之前请关闭正在运行的旧版本，安装程序也会自动结束它。");
            }
            t.Text = sb.ToString();
            p.Controls.Add(t);
        }

        private void BuildLicense()
        {
            Panel p = _pages[1];
            p.Controls.Add(Title("许可协议"));
            Label hint = new Label
            {
                Text = "请阅读下面的 GNU GPL v3 中文全文译文，滚动到底部后「下一步」才可用。",
                Location = new Point(30, 66),
                AutoSize = true,
                ForeColor = Color.FromArgb(90, 96, 110)
            };
            p.Controls.Add(hint);
            _license = new RichTextBox
            {
                Location = new Point(30, 96),
                Size = new Size(596, 300),
                ReadOnly = true,
                BorderStyle = BorderStyle.FixedSingle,
                ScrollBars = RichTextBoxScrollBars.Vertical,
                Font = new Font("Consolas", 9F)
            };
            string text;
            try { text = Installer.ReadEntryText(Info.LicenseEntry); }
            catch { text = "（未能读取许可协议文本，请到安装目录查看 LICENSE-中文全文译文.txt）"; }
            _license.Text = text;
            _license.VScroll += delegate { UpdateNext(); };
            _license.TextChanged += delegate { UpdateNext(); };
            p.Controls.Add(_license);
        }

        private bool LicenseRead()
        {
            if (_license.TextLength < 200) return true;
            int idx = _license.GetCharIndexFromPosition(
                new Point(4, Math.Max(4, _license.ClientSize.Height - 6)));
            return idx >= _license.TextLength - 30;
        }

        private void BuildDirectory()
        {
            Panel p = _pages[2];
            p.Controls.Add(Title("选择安装位置"));
            Label l = new Label
            {
                Text = "将「班级叫号器」安装到下面的文件夹：",
                Location = new Point(30, 72),
                AutoSize = true
            };
            p.Controls.Add(l);
            _dirBox = new TextBox
            {
                Location = new Point(30, 98),
                Size = new Size(500, 26),
                Text = _installDir
            };
            p.Controls.Add(_dirBox);
            Button browse = new Button { Text = "浏览…", Location = new Point(538, 97), Size = new Size(88, 27) };
            browse.Click += delegate
            {
                using (FolderBrowserDialog f = new FolderBrowserDialog())
                {
                    f.Description = "选择安装位置";
                    f.SelectedPath = _dirBox.Text;
                    if (f.ShowDialog(this) == DialogResult.OK)
                        _dirBox.Text = Path.Combine(f.SelectedPath, Info.DirName);
                }
            };
            p.Controls.Add(browse);
            _desktop = new CheckBox
            {
                Text = "创建桌面快捷方式",
                Checked = true,
                Location = new Point(30, 140),
                AutoSize = true
            };
            p.Controls.Add(_desktop);
            TextBox note = new TextBox
            {
                Multiline = true,
                ReadOnly = true,
                BorderStyle = BorderStyle.None,
                BackColor = Color.White,
                Location = new Point(30, 176),
                Size = new Size(596, 190)
            };
            note.Text = "说明：\r\n" +
                        "　· 需要约 300 MB 磁盘空间（含便携 Python 运行时）。\r\n" +
                        "　· 名单、配置、日志保存在安装目录下的 data\\，升级重装不会清空。\r\n" +
                        "　· 安装会给 data\\ 目录授予「普通用户可写」权限，\r\n" +
                        "　　 这样不用每次都用管理员身份运行程序；python\\ 与版本目录只读，\r\n" +
                        "　　 防止普通用户替换程序文件后提权。\r\n" +
                        "　· 覆盖安装时只保留两个版本目录（当前版本 + 上一个），更早的自动清理。\r\n" +
                        "　· 卸载在「控制面板 → 卸载程序」里点「" + Info.DisplayName + "」，\r\n" +
                        "　　 卸载时会问是否保留名单与叫号记录。";
            p.Controls.Add(note);
        }

        private void BuildProgress()
        {
            Panel p = _pages[3];
            p.Controls.Add(Title("正在安装"));
            _bar = new ProgressBar
            {
                Location = new Point(30, 96),
                Size = new Size(596, 22),
                Minimum = 0,
                Maximum = 100
            };
            p.Controls.Add(_bar);
            _status = new Label
            {
                Location = new Point(30, 130),
                Size = new Size(596, 44),
                Text = "准备中…",
                ForeColor = Color.FromArgb(60, 70, 90)
            };
            p.Controls.Add(_status);
        }

        private void BuildFinish()
        {
            Panel p = _pages[4];
            p.Controls.Add(Title("安装完成"));
            Label l = new Label
            {
                Text = "「" + Info.DisplayName + "」已安装到：\r\n" + _installDir +
                       "\r\n\r\n桌面 / 开始菜单里都有快捷方式，控制面板 → 卸载程序里可卸载。",
                Location = new Point(30, 78),
                Size = new Size(596, 120)
            };
            p.Controls.Add(l);
            _launch = new CheckBox
            {
                Text = "立即启动 " + Info.DisplayName,
                Checked = true,
                Location = new Point(30, 210),
                AutoSize = true
            };
            p.Controls.Add(_launch);
        }

        private void ShowStep(int step)
        {
            if (step < 0) return;
            _step = step;
            for (int i = 0; i < _pages.Length; i++) _pages[i].Visible = (i == step);
            _back.Enabled = step > 0 && step < 3;
            _cancel.Enabled = step < 3;
            if (step == 4) _next.Text = "完成";
            else if (step == 3) _next.Text = "安装中…";
            else _next.Text = "下一步 >";
            if (step == 4) _back.Enabled = false;
            UpdateNext();
        }

        private void UpdateNext()
        {
            if (_step == 1) _next.Enabled = LicenseRead();
            else if (_step == 4) _next.Enabled = true;     // 「完成」永远可点
            else _next.Enabled = _step < 3;
        }

        private void OnNext()
        {
            if (_step == 0) { ShowStep(1); return; }
            if (_step == 1)
            {
                if (!LicenseRead()) { MessageBox.Show(this, "请先把许可协议滚动到底部。"); return; }
                ShowStep(2);
                return;
            }
            if (_step == 2)
            {
                string dir = _dirBox.Text.Trim().Trim('"');
                if (dir.Length == 0) { MessageBox.Show(this, "请填写安装位置。"); return; }
                try { dir = Path.GetFullPath(dir); }
                catch { MessageBox.Show(this, "安装路径不合法。"); return; }
                ShowStep(3);
                StartInstall(dir, _desktop.Checked);
                return;
            }
            if (_step == 4)
            {
                if (_launch.Checked) LaunchApp();
                Close();
            }
        }

        private void StartInstall(string dir, bool desktop)
        {
            _working = true;
            Thread t = new Thread(delegate ()
            {
                try
                {
                    Installer.Install(dir, delegate (int pct, string msg)
                    {
                        try
                        {
                            BeginInvoke((MethodInvoker)delegate
                            {
                                if (pct >= 0 && pct <= 100) _bar.Value = pct;
                                if (!string.IsNullOrEmpty(msg)) _status.Text = msg;
                            });
                        }
                        catch { }
                    }, desktop, _test, false);
                }
                catch (Exception ex) { _error = ex; }
                finally
                {
                    _working = false;
                    try
                    {
                        BeginInvoke((MethodInvoker)delegate
                        {
                            if (_error != null)
                            {
                                MessageBox.Show(this, "安装失败：\r\n\r\n" + _error.Message,
                                                Info.DisplayName, MessageBoxButtons.OK,
                                                MessageBoxIcon.Error);
                                ShowStep(2);
                            }
                            else
                            {
                                _done = true;
                                _bar.Value = 100;
                                ShowStep(4);
                            }
                        });
                    }
                    catch { }
                }
            });
            t.IsBackground = true;
            t.Start();
        }

        private void LaunchApp()
        {
            try
            {
                string dir = _dirBox.Text.Trim();
                Process.Start(new ProcessStartInfo(Path.Combine(dir, @"python\pythonw.exe"),
                                                   "\"" + Path.Combine(dir, "start.py") + "\"")
                { WorkingDirectory = dir, UseShellExecute = false });
            }
            catch { }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (_working && !_done)
            {
                if (MessageBox.Show(this, "安装还没完成，确定要退出吗？", Info.DisplayName,
                                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
                {
                    e.Cancel = true;
                    return;
                }
            }
            base.OnFormClosing(e);
        }
    }
}
