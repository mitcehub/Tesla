using System;
using System.IO;
using System.Text;

namespace TeslaRootSSH;

// 生成车机侧用的 fixip.sh：把 fixip.template.sh 里的 __PC_IPS__ / __PC_MAC__
// 换成选定网卡的 IP / MAC。Windows 版此前漏了这一步（macOS 由 make_fixip.py 做），
// 导致 agent_server.py 读不到 fixip.sh → 车机 GET /fixip.sh 404，隧道建立不起来。
public static class Fixip
{
    public static string TemplatePath => Path.Combine(Backend.ScriptsDir, "fixip.template.sh");
    public static string OutputPath => Path.Combine(Backend.ScriptsDir, "fixip.sh");

    public static bool Ensure(string ips, string mac, out string err)
    {
        err = "";
        try
        {
            if (!File.Exists(TemplatePath)) { err = "缺少模板 " + TemplatePath; return false; }
            if (string.IsNullOrWhiteSpace(ips)) ips = ServiceMgr.LocalIps();
            if (string.IsNullOrWhiteSpace(ips)) { err = "没有可用的局域网 IP（检查电脑网络连接）"; return false; }

            var tpl = File.ReadAllText(TemplatePath, Encoding.UTF8);
            var txt = tpl.Replace("__PC_IPS__", ips).Replace("__PC_MAC__", mac ?? "");
            // 车机 /bin/sh 不吃 CRLF：统一成 LF；不写 BOM（带 BOM 的 #!/bin/sh 会报 not found）
            txt = txt.Replace("\r\n", "\n").Replace("\r", "\n");
            File.WriteAllText(OutputPath, txt, new UTF8Encoding(false));
            return true;
        }
        catch (Exception ex) { err = ex.Message; return false; }
    }
}
