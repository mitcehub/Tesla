using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Text;
using System.Windows.Forms;

namespace TeslaRootSSH;

// 调试日志窗口：把反向 SSH / HTTP 两个后端的日志尾部 + 端口状态集中展示，
// 用于排查「车机隧道 2200 一直未连接」。能一眼看出：
//   · 车机有没有来拉过 fixip.sh（agent_srv.log 里有没有 GET /fixip.sh <- <车机IP>）
//   · 车机有没有反连 2222、认证过没过、隧道转发有没有被接受（rev_ssh.log）
//   · 后端崩溃/traceback（rev.out / agent.out）
internal static class DebugLog
{
    public static void Show(IWin32Window owner)
    {
        var f = new Form
        {
            Text = "调试日志 · 反向 SSH 隧道诊断",
            Size = new Size(940, 720),
            StartPosition = FormStartPosition.CenterParent,
            BackColor = Ui.Bg,
            ForeColor = Color.White,
            MinimizeBox = false
        };

        var top = new Panel { Dock = DockStyle.Top, Height = 92, BackColor = Ui.Bg };
        var info = new Label
        {
            Location = new Point(12, 8),
            Size = new Size(900, 44),
            ForeColor = Color.Gainsboro,
            Font = new Font("Consolas", 9F)
        };
        var btnRef = Ui.Btn("刷新", 80); btnRef.Location = new Point(12, 56);
        var btnOpen = Ui.Btn("打开日志文件夹", 140); btnOpen.Location = new Point(100, 56);
        var hint = Ui.Sub1("提示：车机没拉过 fixip.sh = U 盘触发/网络没通；拉过但没反连 2222 = 防火墙或 IP 不对；反连了但认证 ok=False = 密钥不符。");
        hint.Location = new Point(250, 62);
        top.Controls.Add(info); top.Controls.Add(btnRef); top.Controls.Add(btnOpen); top.Controls.Add(hint);

        var tb = new TextBox
        {
            Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, Dock = DockStyle.Fill,
            BackColor = Color.FromArgb(20, 20, 22), ForeColor = Color.Gainsboro,
            Font = new Font("Consolas", 9F), WordWrap = false, BorderStyle = BorderStyle.FixedSingle
        };

        void Refresh2()
        {
            try { info.Text = ServiceMgr.DiagSummary(); } catch (Exception e) { info.Text = "诊断失败：" + e.Message; }
            try
            {
                tb.Text = ReadTails();
                tb.SelectionStart = tb.TextLength;
                tb.ScrollToCaret();
            }
            catch (Exception e) { tb.Text = "读取日志失败：" + e.Message; }
        }

        btnRef.Click += (s, e) => Refresh2();
        btnOpen.Click += (s, e) =>
        {
            try { System.Diagnostics.Process.Start("explorer.exe", "\"" + Backend.ScriptsDir + "\""); }
            catch (Exception ex) { MessageBox.Show("打开失败：" + ex.Message); }
        };

        var timer = new System.Windows.Forms.Timer { Interval = 2000 };
        timer.Tick += (s, e) => Refresh2();
        timer.Start();
        f.FormClosed += (s, e) =>
        {
            timer.Stop();
            timer.Dispose();
            info.Font.Dispose();
            tb.Font.Dispose();
        };

        f.Controls.Add(tb);
        f.Controls.Add(top);
        Refresh2();
        try { f.ShowDialog(owner); }
        finally { f.Dispose(); }
    }

    private static string ReadTails()
    {
        var sb = new StringBuilder();
        sb.AppendLine("========== 反向 SSH 服务日志 rev_ssh.log（车机是否反连 / 认证 / 隧道建立）==========");
        sb.Append(Tail(Path.Combine(Backend.ScriptsDir, "rev_ssh.log"), 300));
        sb.AppendLine();
        sb.AppendLine("========== HTTP 服务日志 agent_srv.log（车机是否来拉过 fixip.sh）==========");
        sb.Append(Tail(Path.Combine(Backend.ScriptsDir, "agent_srv.log"), 300));
        sb.AppendLine();
        sb.AppendLine("========== 后端进程输出 rev.out / agent.out（崩溃 / traceback）==========");
        sb.Append("--- rev.out ---\r\n"); sb.Append(Tail(Path.Combine(Backend.ScriptsDir, "rev.out"), 120));
        sb.Append("--- agent.out ---\r\n"); sb.Append(Tail(Path.Combine(Backend.ScriptsDir, "agent.out"), 120));
        return sb.ToString();
    }

    // 用 FileShare.ReadWrite 打开，避免与后端同时写日志冲突
    private static string Tail(string path, int lines)
    {
        try
        {
            if (!File.Exists(path)) return "（无此文件：" + Path.GetFileName(path) + "）\r\n";
            var all = new List<string>();
            using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var sr = new StreamReader(fs, Encoding.UTF8))
            {
                string? l;
                while ((l = sr.ReadLine()) != null) all.Add(l);
            }
            if (all.Count == 0) return "（空）\r\n";
            int start = Math.Max(0, all.Count - lines);
            var sb = new StringBuilder();
            for (int i = start; i < all.Count; i++) sb.AppendLine(all[i]);
            return sb.ToString();
        }
        catch (Exception e) { return "（读取失败：" + e.Message + "）\r\n"; }
    }
}
