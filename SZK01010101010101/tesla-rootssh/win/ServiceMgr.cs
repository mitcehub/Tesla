using System;
using System.Diagnostics;
using System.IO;
using System.Security.Principal;
using System.Collections.Generic;
using System.Text;

namespace TeslaRootSSH;

public static class ServiceMgr
{
    public static Process? Agent, Rev;
    private static readonly object _logLock = new();

    public static bool IsAdmin()
    {
        try
        {
            using var id = WindowsIdentity.GetCurrent();
            var p = new WindowsPrincipal(id);
            return p.IsInRole(WindowsBuiltInRole.Administrator);
        }
        catch { return false; }
    }

    public static string LocalIps()
    {
        var ips = new System.Collections.Generic.List<string>();
        foreach (var ni in System.Net.NetworkInformation.NetworkInterface.GetAllNetworkInterfaces())
        {
            if (ni.OperationalStatus != System.Net.NetworkInformation.OperationalStatus.Up) continue;
            if (ni.NetworkInterfaceType == System.Net.NetworkInformation.NetworkInterfaceType.Loopback) continue;
            foreach (var ua in ni.GetIPProperties().UnicastAddresses)
                if (ua.Address.AddressFamily == System.Net.Sockets.AddressFamily.InterNetwork)
                {
                    var s = ua.Address.ToString();
                    if (!s.StartsWith("169.254")) ips.Add(s);
                }
        }
        return string.Join(" ", ips);
    }

    public static void Start(out string msg) => Start(out msg, null, null);

    // ips / mac：选定的网卡（PageHome 传进来）；为空时用本机全部局域网 IP。
    // 启动 HTTP 之前先生成 fixip.sh——车机 GET /fixip.sh 时 agent_server 才读得到。
    public static void Start(out string msg, string? ips, string? mac)
    {
        Stop();
        if (!File.Exists(Backend.PythonExe)) { msg = "找不到内嵌 python：" + Backend.PythonExe; return; }
        try
        {
            if (!Fixip.Ensure(ips ?? "", mac ?? "", out var ferr))
            {
                msg = "生成 fixip.sh 失败：" + ferr;
                return;
            }
            Agent = Launch("agent_server.py", "agent.out");
            Rev = Launch("rev_ssh_server.py", "rev.out");
            msg = "后台服务已启动（fixip.sh 已生成）：HTTP 8000 / 反向 SSH 2222";
        }
        catch (Exception ex) { msg = "启动失败：" + ex.Message; }
    }

    private static Process Launch(string script, string logName)
    {
        var logPath = Path.Combine(Backend.ScriptsDir, logName);
        var psi = new ProcessStartInfo
        {
            FileName = Backend.PythonExe,
            Arguments = "\"" + Path.Combine(Backend.ScriptsDir, script) + "\"",
            WorkingDirectory = Backend.ScriptsDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        psi.EnvironmentVariables["PYTHONUTF8"] = "1";
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        try { File.WriteAllText(logPath, $"=== {DateTime.Now:yyyy-MM-dd HH:mm:ss} start {script} (python={Backend.PythonExe}) ===\r\n"); } catch { }
        var p = new Process { StartInfo = psi };
        p.OutputDataReceived += (s, e) => { if (e.Data != null) AppendLog(logPath, e.Data); };
        p.ErrorDataReceived += (s, e) => { if (e.Data != null) AppendLog(logPath, e.Data); };
        p.Start();
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
        return p;
    }

    private static void AppendLog(string path, string line)
    {
        try { lock (_logLock) File.AppendAllText(path, line + "\r\n", Encoding.UTF8); } catch { }
    }

    // 调试概要：本地 IP、三个端口监听状态、python 路径是否存在
    public static string DiagSummary()
    {
        var sb = new StringBuilder();
        sb.AppendLine($"本地 IP：{LocalIps()}");
        var ps = ListeningPorts();
        sb.AppendLine($"HTTP 8000：{(ps.Contains(8000) ? "监听中 ✓" : "未监听 ✗")}    "
                      + $"反向 SSH 2222：{(ps.Contains(2222) ? "监听中 ✓" : "未监听 ✗")}    "
                      + $"车机隧道 2200：{(ps.Contains(2200) ? "已连接 ✓" : "未连接 ✗")}");
        sb.AppendLine($"python：{Backend.PythonExe}  存在={(File.Exists(Backend.PythonExe) ? "是" : "否")}    "
                      + $"scripts：{Backend.ScriptsDir}");
        return sb.ToString();
    }

    public static void Stop()
    {
        try { Agent?.Kill(true); } catch { }
        try { Rev?.Kill(true); } catch { }
        Agent = null; Rev = null;
        // 句柄之外的孤儿：上次运行留下的 python 还占着 8000/2222（重启程序后
        // Agent/Rev 为 null，Kill 不到）——只杀自己启动的两个进程永远清不掉它们。
        foreach (var (port, pid) in Listeners())
        {
            if (port != 8000 && port != 2222) continue;
            try
            {
                using var p = Process.GetProcessById(pid);
                if (!p.ProcessName.StartsWith("python", StringComparison.OrdinalIgnoreCase)) continue;
                // 只杀自己内嵌的那份 python（Backend.PythonExe）：用户本机别的 Python 服务
                // 恰好占着 :8000 时不能误杀。拿不到可执行路径（权限等）就跳过不杀。
                string exe;
                try { exe = p.MainModule?.FileName ?? ""; }
                catch { continue; }
                if (string.IsNullOrEmpty(exe)) continue;
                string want = Path.GetFullPath(Backend.PythonExe);
                if (!string.Equals(Path.GetFullPath(exe), want, StringComparison.OrdinalIgnoreCase))
                    continue;
                p.Kill(true);
            }
            catch { }
        }
        // 等端口真的释放（最多 1.5s），否则退出后紧刷的状态还是「已连通」
        for (int i = 0; i < 15; i++)
        {
            var lp = ListeningPorts();
            if (!lp.Contains(8000) && !lp.Contains(2222)) break;
            System.Threading.Thread.Sleep(100);
        }
    }

    // 以管理员身份重启自身（UAC 由用户确认）
    public static void RelaunchElevated()
    {
        var psi = new ProcessStartInfo
        {
            FileName = Environment.ProcessPath!,
            UseShellExecute = true,
            Verb = "runas",
            WorkingDirectory = AppContext.BaseDirectory
        };
        Process.Start(psi);
        System.Windows.Forms.Application.Exit();
    }

    // 本机所有 TCP LISTENING 的 (端口, PID)。按本地地址串精确取端口号——
    // 不能用 findstr :2200：那是子串匹配，:22000（Syncthing 等）会被当成 2200，
    // 状态栏就一直显示「隧道已连通」、点停止服务也不变。
    private static IEnumerable<(int port, int pid)> Listeners()
    {
        var (_, o) = Backend.RunShell("netstat -ano");
        foreach (var raw in o.Split('\n'))
        {
            var f = raw.Trim().Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            if (f.Length < 5) continue;
            if (!string.Equals(f[0], "TCP", StringComparison.OrdinalIgnoreCase)) continue;
            if (!string.Equals(f[3], "LISTENING", StringComparison.OrdinalIgnoreCase)) continue;
            int c = f[1].LastIndexOf(':');
            if (c < 0 || !int.TryParse(f[1].Substring(c + 1), out var port)) continue;
            if (!int.TryParse(f[4], out var pid)) continue;
            yield return (port, pid);
        }
    }

    public static HashSet<int> ListeningPorts()
    {
        var s = new HashSet<int>();
        foreach (var (port, _) in Listeners()) s.Add(port);
        return s;
    }

    public static bool PortUp(int port) => ListeningPorts().Contains(port);
}
