using System;
using System.Collections.Generic;
using System.Drawing;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace TeslaRootSSH;

internal static class PageMcu
{
    // 组 id → (标题, 说明, 行控件)
    private sealed class GroupRow
    {
        public string Id = "", Title = "", Desc = "";
        public Label Dot = null!, State = null!;
        public Button Apply = null!, Revert = null!;
        public Panel Row = null!;
    }

    public static Control Build()
    {
        var root = new Panel { Dock = DockStyle.Fill, BackColor = Ui.Bg, AutoScroll = true };
        int y = 16;
        void Add(Control c) => root.Controls.Add(c);

        var h1 = Ui.H1("车机补丁"); h1.Location = new Point(20, y); Add(h1); y += 36;
        var sub = Ui.Sub1("都是「改车机自带的二进制 / 库 → bind-mount 覆盖 → 重启服务」，"
                        + "不改 /usr 原件，车机重启后失效需重跑。");
        sub.Location = new Point(20, y); Add(sub); y += 24;
        var sub2 = Ui.Sub1("前置：① 页已完成 U 盘 Root，SSH 隧道（:2200）连通。");
        sub2.Location = new Point(20, y); Add(sub2); y += 30;

        // ═══════════════ A. 哨兵回放 ═══════════════
        var ga = MakeGroup("A. 行车记录仪远程回放（QtCarServer）", ref y); Add(ga);
        var pa = new Panel { Location = new Point(8, 20), Width = 1060, Height = 330 };
        ga.Controls.Add(pa);
        // 多了一行「不闪灯」按钮 → 按内容撑开（MakeGroup 固定 330 高会截掉输出框）
        ga.Height = 20 + pa.Height + 12;
        y += (ga.Height - 330);

        var subA = Ui.Sub1("原理：QtCarServer 与 libQtCarGUI 里各有一份 hasMobileDashcamViewer / "
                         + "mobileDashcamViewerEnabled，硬编码「CN → false」；patch 七处字节并绕过 xpin。"
                         + "GUI 那份不动的话，DashCamManager::remoteFeaturesChanged() 会 clearSentinel 把标志文件删掉"
                         + "（标志文件过一会儿变灰 → App 看不了远程视频）。");
        subA.Location = new Point(0, 0); subA.MaximumSize = new Size(1040, 0); pa.Controls.Add(subA);

        var chipXpin = Chip("xpin 已关", 0, 26); pa.Controls.Add(chipXpin);
        var chipBin = Chip("补丁文件在", 110, 26); pa.Controls.Add(chipBin);
        var chipMount = Chip("已 bind-mount", 220, 26); pa.Controls.Add(chipMount);
        var chipFlag = Chip("标志文件", 350, 26); pa.Controls.Add(chipFlag);
        var chipGui = Chip("GUI 守卫", 450, 26); pa.Controls.Add(chipGui);
        var chipLive = Chip("实时哨兵", 540, 26); pa.Controls.Add(chipLive);
        var chipNf = Chip("不闪灯", 630, 26); pa.Controls.Add(chipNf);
        var chipWf = Chip("能力全放开", 710, 26); pa.Controls.Add(chipWf);
        var liveInfo = Ui.Sub1(""); liveInfo.Location = new Point(820, 30); pa.Controls.Add(liveInfo);
        var bLive = Ui.Btn("实时哨兵", 90); bLive.Location = new Point(500, 66); pa.Controls.Add(bLive);
        var bLiveRevert = Ui.Btn("回滚实时", 90); bLiveRevert.Location = new Point(596, 66); pa.Controls.Add(bLiveRevert);
        var bWf = Ui.Primary("能力全放开", 100); bWf.Location = new Point(700, 66); pa.Controls.Add(bWf);
        var bWfRevert = Ui.Btn("回滚全放开", 100); bWfRevert.Location = new Point(808, 66); pa.Controls.Add(bWfRevert);

        var bStatus = Ui.Btn("读取现状", 100); bStatus.Location = new Point(0, 66); pa.Controls.Add(bStatus);
        var bApply = Ui.Primary("一键启用", 100); bApply.Location = new Point(108, 66); pa.Controls.Add(bApply);
        var bRevert = Ui.Btn("回滚", 80); bRevert.Location = new Point(216, 66); pa.Controls.Add(bRevert);
        var bLocate = Ui.Btn("定位偏移（换固件后用）", 190); bLocate.Location = new Point(304, 66); pa.Controls.Add(bLocate);

        // 第二行：不闪灯（headlightTimerTick 入口短路，跟 A 区 / 能力全放开共用 QtCarServer 副本）
        var bNf = Ui.Btn("不闪灯", 90); bNf.Location = new Point(0, 100); pa.Controls.Add(bNf);
        var bNfRevert = Ui.Btn("回滚不闪灯", 100); bNfRevert.Location = new Point(96, 100); pa.Controls.Add(bNfRevert);
        var nfHint = Ui.Sub1("headlightTimerTick 入口 3 字节换 31 c0 c3（xor eax,eax; ret，按符号名定位）——"
                           + "只关开摄像头那一下的闪灯；接近灯 / 回家照明 / 远光 / 转向灯原厂不动。");
        nfHint.Location = new Point(300, 106); nfHint.MaximumSize = new Size(740, 0); pa.Controls.Add(nfHint);
        var spin = Spin(202, 108); pa.Controls.Add(spin);

        var locateBox = OutBox(new Point(0, 138), 1044, 78, false); pa.Controls.Add(locateBox);
        var output = OutBox(new Point(0, 224), 1044, 90, true); pa.Controls.Add(output);

        // ═══════════════ B. 库补丁组 ═══════════════
        var groupList = LoadGroups();
        var gb = MakeGroup("B. 库补丁组（GUI / VAPI / Utils + 服务桩）", ref y); Add(gb);
        var pb = new Panel { Location = new Point(8, 20), Width = 1060, Height = 200 };
        gb.Controls.Add(pb);

        var subB = Ui.Sub1("六组共用 /home/tesla/car-menu/libGUI.patch 等副本（偏移互不重叠，各自启用 / 回滚互不影响）；"
                         + "每次下发都是绝对目标字节并先核对原版字节，不符即中止；"
                         + "fsd-cn 下无法 100% 确认的条目安全跳过并在结果中列出。");
        subB.Location = new Point(0, 0); subB.MaximumSize = new Size(1040, 0); pb.Controls.Add(subB);
        int subBH = subB.PreferredHeight;
        int bStatusY = subBH + 8;

        var bCgStatus = Ui.Btn("读取现状", 100); bCgStatus.Location = new Point(0, bStatusY); pb.Controls.Add(bCgStatus);
        var cgSpin = Spin(112, bStatusY + 8); pb.Controls.Add(cgSpin);

        var rows = new List<GroupRow>();
        int ry = bStatusY + 40;
        foreach (var (id, title, desc) in groupList)
        {
            var row = new GroupRow { Id = id, Title = title, Desc = desc };
            row.Row = new Panel { Location = new Point(0, ry), Width = 1044, Height = 70 };

            row.Dot = new Label
            {
                Text = "●", AutoSize = true, Font = new Font("Microsoft YaHei UI", 10F),
                ForeColor = Ui.Sub, Location = new Point(0, 6)
            };
            row.Row.Controls.Add(row.Dot);

            var t = new Label
            {
                Text = title, AutoSize = true, ForeColor = Ui.Fg,
                Font = new Font("Microsoft YaHei UI", 9.5F, FontStyle.Bold), Location = new Point(18, 2)
            };
            row.Row.Controls.Add(t);

            var d = new Label
            {
                Text = desc, AutoSize = true, ForeColor = Ui.Sub,
                Font = new Font("Microsoft YaHei UI", 8.5F), Location = new Point(18, 24),
                MaximumSize = new Size(760, 0)
            };
            row.Row.Controls.Add(d);
            // 长文案折行时按实际 PreferredHeight 撑开行高，避免末行贴近/压住分割线
            int rh = Math.Max(70, 24 + d.PreferredHeight + 10);
            row.Row.Height = rh;

            row.State = new Label
            {
                Text = "未知", AutoSize = true, ForeColor = Ui.Sub,
                Font = new Font("Microsoft YaHei UI", 9F), Location = new Point(800, 6)
            };
            row.Row.Controls.Add(row.State);

            row.Apply = Ui.Btn("启用", 60); row.Apply.Location = new Point(880, 2); row.Row.Controls.Add(row.Apply);
            row.Revert = Ui.Btn("回滚", 60); row.Revert.Location = new Point(946, 2); row.Row.Controls.Add(row.Revert);

            var sep = new Panel
            {
                Location = new Point(0, rh - 4), Width = 1044, Height = 1,
                BackColor = Color.FromArgb(52, 54, 60)
            };
            row.Row.Controls.Add(sep);

            pb.Controls.Add(row.Row);
            rows.Add(row);
            ry += rh + 4;
        }

        var cgOut = OutBox(new Point(0, ry + 6), 1044, 130, true);
        pb.Controls.Add(cgOut);
        // 文案行数 + 组数决定实际高度，动态撑开避免纵向遮挡
        pb.Height = ry + 6 + 130 + 14;
        gb.Height = 20 + pb.Height + 12;
        y += (gb.Height - 330);

        // ═══════════════ C. SR 显示增强 ═══════════════
        var gc = MakeGroup("C. SR 显示增强（libApVizGodot + ap_visualization）", ref y); Add(gc);
        var pc = new Panel { Location = new Point(8, 20), Width = 1060, Height = 360 };
        gc.Controls.Add(pc);

        var subC = Ui.Sub1("原理：libApVizGodot 打 18 处 dd 补丁 + 10 处 hook + 注入 lane_smooth 代码页（车道灰底稳定、"
                         + "标线平滑淡入淡出），ap_visualization.zip 改 shader 与三套配色（Type 4 横线修正）。"
                         + "在车机上原地构建（只回传 ELF 头 8 KB + zip 条目，几十 KB），apviz 全程照常跑，"
                         + "仅最后换挂载那几秒是停的。路口鸟瞰：原构建另打 3 块代码（0x141b10 决策块 + 两处跳板）；"
                          + "fsd-cn 构建自动安全跳过路口鸟瞰（junc_supported=false），其余 SR 增强照常生效。");
        subC.Location = new Point(0, 0); subC.MaximumSize = new Size(1040, 0); pc.Controls.Add(subC);
        int cTop = subC.PreferredHeight + 8;

        var sLib = Chip("lib 已挂载", 0, cTop); pc.Controls.Add(sLib);
        var sZip = Chip("zip 已挂载", 110, cTop); pc.Controls.Add(sZip);
        var sSvc = Chip("apviz 运行中", 220, cTop); pc.Controls.Add(sSvc);
        var sXpin = Chip("xpin 已关", 340, cTop); pc.Controls.Add(sXpin);
        var sJunc = Chip("路口鸟瞰", 460, cTop); pc.Controls.Add(sJunc);

        int cRowY = cTop + 30;
        var sideLabel = Ui.Text("路口鸟瞰门限"); sideLabel.Location = new Point(0, cRowY); pc.Controls.Add(sideLabel);
        var sideBox = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 130,
            Location = new Point(110, cRowY - 3), BackColor = Color.FromArgb(58, 60, 66), ForeColor = Color.White,
            FlatStyle = FlatStyle.Flat };
        sideBox.Items.AddRange(new object[] { "关闭", "≥ 2 条", "≥ 3 条" });
        sideBox.SelectedIndex = 1;
        pc.Controls.Add(sideBox);
        var sideHint = Ui.Sub1("左右车道数之和达该值、且停止线距离 0~25 m 时自动切 SR 鸟瞰视角（pose 0x13）");
        sideHint.Location = new Point(260, cRowY); sideHint.MaximumSize = new Size(780, 0); pc.Controls.Add(sideHint);
        const string sideHintDefault = "左右车道数之和达该值、且停止线距离 0~25 m 时自动切 SR 鸟瞰视角（pose 0x13）";

        // 预留两行提示高度，避免 sideHint 换行后遮挡按钮
        int cBtnY = cRowY + 42;
        var bSrRefresh = Ui.Btn("读取现状", 100); bSrRefresh.Location = new Point(0, cBtnY); pc.Controls.Add(bSrRefresh);
        var bSrApply = Ui.Primary("一键启用 SR 增强", 150); bSrApply.Location = new Point(108, cBtnY); pc.Controls.Add(bSrApply);
        var bSrRevert = Ui.Btn("回滚到原版", 110); bSrRevert.Location = new Point(266, cBtnY); pc.Controls.Add(bSrRevert);
        var cSpin = Spin(386, cBtnY + 8); pc.Controls.Add(cSpin);

        var srOut = OutBox(new Point(0, cBtnY + 42), 1044, 120, true); pc.Controls.Add(srOut);
        pc.Height = cBtnY + 42 + 120 + 12;
        gc.Height = 20 + pc.Height + 12;
        y += (gc.Height - 330);

        // ═══════════════ D. EAP 无模块（sdv 开关法） ═══════════════
        var gd = MakeGroup("D. EAP 无模块（sdv 开关法）", ref y); Add(gd);
        var pd = new Panel { Location = new Point(8, 20), Width = 1060, Height = 240 };
        gd.Controls.Add(pd);

        var subD = Ui.Sub1("原理：不碰证书/.so，只把 VAPI_autopilot 写 Enhanced 并保持一组 EAP FEATURE_* 开关；"
                         + "常驻 keepalive 每 5 秒核对写回（网关上报会回落 Basic），开机自启挂在 /home/tesla/fixip.sh 末尾。"
                         + "刻意不碰 FSD 专属开关（实测会 DAS_autopilotState=Unavailable）。");
        subD.Location = new Point(0, 0); subD.MaximumSize = new Size(1040, 0); pd.Controls.Add(subD);

        var dKa = Chip("keepalive 运行中", 0, 40); pd.Controls.Add(dKa);
        var dVapi = Chip("VAPI Enhanced", 150, 40); pd.Controls.Add(dVapi);
        var dHook = Chip("开机自启", 290, 40); pd.Controls.Add(dHook);
        var dSummon = Chip("召唤就绪", 390, 40); pd.Controls.Add(dSummon);
        var dAutopark = Chip("自动泊车", 500, 40); pd.Controls.Add(dAutopark);
        var dGaveup = Chip("VAPI 被抹回·已停写", 610, 40); pd.Controls.Add(dGaveup); dGaveup.Visible = false;

        var bEapRefresh = Ui.Btn("读取现状", 100); bEapRefresh.Location = new Point(0, 78); pd.Controls.Add(bEapRefresh);
        var bEapApply = Ui.Primary("启用 EAP", 110); bEapApply.Location = new Point(108, 78); pd.Controls.Add(bEapApply);
        var bEapRevert = Ui.Btn("停用并还原", 110); bEapRevert.Location = new Point(226, 78); pd.Controls.Add(bEapRevert);
        var eSpin = Spin(346, 86); pd.Controls.Add(eSpin);
        var eapOut = OutBox(new Point(0, 120), 1044, 100, true); pd.Controls.Add(eapOut);

        // ═══════════════ E. 车机重启后一键恢复 ═══════════════
        var ge = MakeGroup("E. 车机重启后一键恢复", ref y); Add(ge);
        var pe = new Panel { Location = new Point(8, 20), Width = 1060, Height = 210 };
        ge.Controls.Add(pe);

        var subE = Ui.Sub1("车机重启后 bind-mount / xpin / 标志文件全丢，但 /home 保留：本页每次启用都会记进 "
                         + "/home/tesla/.trs_state.json，重启后点这里照单重放（哨兵回放 / 能力全放开 / 库补丁组 / SR / EAP）。");
        subE.Location = new Point(0, 0); subE.MaximumSize = new Size(1040, 0); pe.Controls.Add(subE);

        var bRestoreStat = Ui.Btn("查看记录", 100); bRestoreStat.Location = new Point(0, 48); pe.Controls.Add(bRestoreStat);
        var bRestore = Ui.Primary("一键恢复已装补丁", 170); bRestore.Location = new Point(108, 48); pe.Controls.Add(bRestore);
        var rSpin = Spin(290, 56); pe.Controls.Add(rSpin);
        var restoreOut = OutBox(new Point(0, 88), 1044, 110, true); pe.Controls.Add(restoreOut);

        // ═══════════════ 底部说明 ═══════════════
        y += 8;
        var note = Ui.Sub1("注意：xpin、bind-mount、标志文件 / 补丁副本在车机重启后失效，重启后需重跑；"
                         + "固件升级会覆盖 QtCarServer / libQtCarGUI / libApVizGodot，补丁偏移可能变化，"
                         + "状态会显示「未知」。哨兵回放的实时画面（Live Camera）另有 App 端地区判断，本页不覆盖。");
        note.Location = new Point(20, y); Add(note);
        note.MaximumSize = new Size(1040, 0);

        // ═══════════════ 行为 ═══════════════
        void SetBusy(Button[] bs, Label sp, bool b)
        {
            foreach (var x in bs) x.Enabled = !b;
            sp.Text = b ? "执行中…" : "";
        }

        static void Show(TextBox tb, string s) => tb.Text = s.Replace("\r\n", "\n").Replace("\n", "\r\n");

        var bsA = new[] { bStatus, bApply, bRevert, bLocate, bLive, bLiveRevert, bWf, bWfRevert, bNf, bNfRevert };
        var bsB = new[] { bCgStatus };
        var bsC = new[] { bSrRefresh, bSrApply, bSrRevert };
        var bsD = new[] { bEapRefresh, bEapApply, bEapRevert };
        var bsE = new[] { bRestoreStat, bRestore };

        // ── D. EAP
        async Task<string> RunEap(string arg, string busyText, bool updateOutput = true, int timeoutMs = 120000)
        {
            SetBusy(bsD, eSpin, true);
            if (updateOutput) Show(eapOut, busyText);
            var (rc, o) = await Task.Run(() => Backend.RunPython("eap_mod.py", arg, timeoutMs));
            string text = rc != 0 && o.Length > 0 && !o.Contains("{") ? o : Friendly(o);
            if (updateOutput) Show(eapOut, text);
            if (arg == "--status")
            {
                var fl = Flags(o);
                if (fl != null)
                {
                    ChipSet(dKa, "keepalive 运行中", fl.GetValueOrDefault("eap_running"));
                    ChipSet(dVapi, "VAPI Enhanced", fl.GetValueOrDefault("eap_enhanced"));
                    ChipSet(dHook, "开机自启", fl.GetValueOrDefault("eap_hook"));
                    ChipSet(dSummon, "召唤就绪", fl.GetValueOrDefault("eap_summon"));
                    ChipSet(dAutopark, "自动泊车", fl.GetValueOrDefault("eap_autopark"));
                    bool gaveup = fl.GetValueOrDefault("eap_vapi_gaveup");
                    dGaveup.Visible = gaveup;
                    if (gaveup)
                    {
                        dGaveup.Text = "⚠ VAPI 被抹回·已停写（防重启循环）";
                        dGaveup.ForeColor = Color.FromArgb(230, 160, 60);
                        dGaveup.BackColor = Color.FromArgb(60, 46, 30);
                    }
                }
            }
            SetBusy(bsD, eSpin, false);
            return text;
        }

        bEapRefresh.Click += async (s, e) => await RunEap("--status", "正在读取 EAP 状态…");
        bEapApply.Click += async (s, e) =>
        {
            string res = await RunEap("--apply", "正在启用 EAP（写 sdv + 起 keepalive + 挂开机自启）…", true, 300000);
            await RunEap("--status", "刷新状态…", false);
            Show(eapOut, res);
        };
        bEapRevert.Click += async (s, e) =>
        {
            if (MessageBox.Show("确认停用 EAP keepalive 并还原原始开关值？", "回滚确认",
                    MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
            string res = await RunEap("--revert", "正在停用并还原…", true, 300000);
            await RunEap("--status", "刷新状态…", false);
            Show(eapOut, res);
        };

        // ── E. 一键恢复
        async Task RunRestore(string arg, string busyText, int timeoutMs = 120000)
        {
            SetBusy(bsE, rSpin, true);
            Show(restoreOut, busyText);
            var (rc, o) = await Task.Run(() => Backend.RunPython("restore.py", arg, timeoutMs));
            _ = rc;
            Show(restoreOut, arg == "--status" ? RestoreText(o) : Friendly(o));
            SetBusy(bsE, rSpin, false);
        }

        // ── A
        async Task<string> RunA(string arg, string busyText, bool updateOutput = true, int timeoutMs = 120000)
        {
            SetBusy(bsA, spin, true);
            if (updateOutput) Show(output, busyText);
            var (rc, o) = await Task.Run(() => Backend.RunPython("mcu_mod.py", arg, timeoutMs));
            string text = rc != 0 && o.Length > 0 && !o.Contains("{") ? o : Friendly(o);
            if (updateOutput) Show(output, text);
            if (arg == "--status")
            {
                var flags = Flags(o);
                if (flags != null)
                {
                    ChipSet(chipXpin, "xpin 已关", flags.GetValueOrDefault("xpin_off"));
                    ChipSet(chipBin, "补丁文件在", flags.GetValueOrDefault("patched_bin"));
                    ChipSet(chipMount, "已 bind-mount", flags.GetValueOrDefault("bind_mounted"));
                    ChipSet(chipFlag, "标志文件", flags.GetValueOrDefault("flag_file"));
                    ChipSet(chipGui, "GUI 守卫", flags.GetValueOrDefault("gui_guarded"));
                    ChipSet(chipLive, "实时哨兵", flags.GetValueOrDefault("live_ready"));
                    ChipSet(chipNf, "不闪灯", flags.GetValueOrDefault("noflash_ready"));
                    ChipSet(chipWf, "能力全放开", flags.GetValueOrDefault("webcam_full_ready"));

                    // 实时哨兵未就绪时，直接标出是哪一半没满足（run 未去门控挂载 / 摄像头开关没打开）
                    bool gated = flags.GetValueOrDefault("live_gated_off");
                    bool cam = flags.GetValueOrDefault("live_cam_dv");
                    bool ready = flags.GetValueOrDefault("live_ready");
                    if (ready)
                    {
                        liveInfo.Text = "";
                    }
                    else
                    {
                        liveInfo.Text = $"run 挂载:{(gated ? "是" : "否")}  摄像头开关:{(cam ? "是" : "否")}";
                        liveInfo.ForeColor = Color.FromArgb(230, 160, 60);
                        if (updateOutput)
                        {
                            Show(output, output.Text + "\r\n\r\n实时哨兵未就绪：" + (gated
                                ? "hermes-livestream run 已挂载，但 GUI_mobileCameraAccessEnabled 没读到 true，重试点「实时哨兵」。"
                                : "hermes-livestream run 还没去门控挂载 —— 点「实时哨兵」或「一键启用」（成功后会自动刷新状态）。"));
                        }
                    }
                }
            }
            SetBusy(bsA, spin, false);
            return text;
        }

        bStatus.Click += async (s, e) => await RunA("--status", "正在读取车机状态…");
        bApply.Click += async (s, e) =>
        {
            string res = await RunA("--apply", "正在打补丁并重启 QtCarServer / qtcar，约 40 秒…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bRevert.Click += async (s, e) =>
        {
            if (MessageBox.Show("确认回滚哨兵回放？将还原 GUI 补丁、卸载 bind-mount、删除补丁与标志文件、恢复 xpin 并重启用原版。",
                    "回滚确认", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
            string res = await RunA("--revert", "正在回滚…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bLive.Click += async (s, e) =>
        {
            string res = await RunA("--live", "正在开启实时画面（hermes-livestream 去门控）…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bLiveRevert.Click += async (s, e) =>
        {
            string res = await RunA("--live-revert", "正在回滚实时画面…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bWf.Click += async (s, e) =>
        {
            string res = await RunA("--webcam-full", "正在按符号名放开三库能力函数并重启，约 30~60 秒…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bWfRevert.Click += async (s, e) =>
        {
            if (MessageBox.Show("确认回滚「能力全放开」？将卸载三库挂载、删副本、恢复 xpin 并重启原版。",
                    "回滚确认", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
            string res = await RunA("--webcam-full-revert", "正在回滚全放开…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bNf.Click += async (s, e) =>
        {
            string res = await RunA("--noflash", "正在短路 headlightTimerTick 入口并重启 QtCarServer…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bNfRevert.Click += async (s, e) =>
        {
            if (MessageBox.Show("确认回滚「不闪灯」？将把 headlightTimerTick 入口还原成原厂字节（A 区 / 能力全放开 还在用时保留副本）。",
                    "回滚确认", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
            string res = await RunA("--noflash-revert", "正在回滚不闪灯…", true, 300000);
            await RunA("--status", "刷新状态…", false);
            Show(output, res);
        };
        bLocate.Click += async (s, e) =>
        {
            SetBusy(bsA, spin, true);
            locateBox.Visible = true;
            Show(locateBox, "正在从车机拉取 QtCarServer 并定位偏移…");
            var (rc, o) = await Task.Run(() => Backend.RunPython("mcu_mod.py", "--locate", 300000));
            _ = rc;
            Show(locateBox, LocateText(o));
            SetBusy(bsA, spin, false);
        };

        // ── B（组清单优先从 car_patch.py --list 加载，状态/结果由 JSON 回填）
        void ApplyRowState(string id, string state)
        {
            foreach (var r in rows)
            {
                if (r.Id != id) continue;
                r.State.Text = StateText(state);
                r.State.ForeColor = StateColor(state);
                r.Dot.ForeColor = StateColor(state);
                r.Apply.Enabled = state != "on";
                r.Revert.Enabled = state != "off";
            }
        }

        async Task RefreshCg(bool updateOutput = true)
        {
            SetBusy(bsB, cgSpin, true);
            if (updateOutput) Show(cgOut, "正在读取各组补丁状态…");
            var (rc, o) = await Task.Run(() => Backend.RunPython("car_patch.py", "--status"));
            _ = rc;
            if (updateOutput) Show(cgOut, Friendly(o));
            var groups = GroupStates(o);
            if (groups != null)
                foreach (var kv in groups) ApplyRowState(kv.Key, kv.Value);
            SetBusy(bsB, cgSpin, false);
        }

        bCgStatus.Click += async (s, e) => await RefreshCg(true);

        foreach (var r in rows)
        {
            var row = r;
            row.Apply.Click += async (s, e) =>
            {
                SetBusy(bsB, cgSpin, true);
                Show(cgOut, "正在启用 " + row.Title + "（打补丁 + bind-mount + 重启服务）…");
                var (rc, o) = await Task.Run(() => Backend.RunPython("car_patch.py", "--apply --id " + row.Id, 300000));
                string res = rc != 0 && o.Length > 0 && !o.Contains("{") ? o : Friendly(o);
                Show(cgOut, res);
                await RefreshCg(false);
                Show(cgOut, res);
            };
            row.Revert.Click += async (s, e) =>
            {
                if (MessageBox.Show("确认回滚「" + row.Title + "」？将还原本组补丁字节，若没有其它组在用就卸挂载并删副本。",
                        "回滚确认", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
                SetBusy(bsB, cgSpin, true);
                Show(cgOut, "正在回滚 " + row.Title + "…");
                var (rc, o) = await Task.Run(() => Backend.RunPython("car_patch.py", "--revert --id " + row.Id, 300000));
                string res = rc != 0 && o.Length > 0 && !o.Contains("{") ? o : Friendly(o);
                Show(cgOut, res);
                await RefreshCg(false);
                Show(cgOut, res);
            };
        }

        // ── C
        async Task RefreshSr(bool updateOutput = true)
        {
            SetBusy(bsC, cSpin, true);
            if (updateOutput) Show(srOut, "正在读取 SR 增强状态…");
            var (rc, o) = await Task.Run(() => Backend.RunPython("sr_enhance.py", "--status"));
            _ = rc;
            if (updateOutput) Show(srOut, Friendly(o));
            var flags = Flags(o);
            if (flags != null)
            {
                ChipSet(sLib, "lib 已挂载", flags.GetValueOrDefault("md_lib"));
                ChipSet(sZip, "zip 已挂载", flags.GetValueOrDefault("md_zip"));
                ChipSet(sSvc, "apviz 运行中", flags.GetValueOrDefault("svc"));
                ChipSet(sXpin, "xpin 已关", flags.GetValueOrDefault("xpin_off"));
                // 缺键默认 true，与 macOS 的 `?? true` 一致
                bool juncSupported = !flags.TryGetValue("junc_supported", out var js) || js;
                sideBox.Enabled = juncSupported;
                if (juncSupported)
                {
                    ChipSet(sJunc, "路口鸟瞰", flags.GetValueOrDefault("junc"));
                    sideHint.Text = sideHintDefault;
                }
                else
                {
                    sJunc.Text = "○ 路口鸟瞰（本构建跳过）";
                    sJunc.ForeColor = Ui.Sub;
                    sJunc.BackColor = Color.FromArgb(44, 45, 49);
                    sideHint.Text = "当前构建不支持路口鸟瞰：启用 SR 增强时会自动安全跳过该部分，不影响其余 SR 增强，门限选择不生效";
                }
            }
            SetBusy(bsC, cSpin, false);
        }

        bSrRefresh.Click += async (s, e) => await RefreshSr(true);
        bSrApply.Click += async (s, e) =>
        {
            SetBusy(bsC, cSpin, true);
            Show(srOut, "正在车机上原地构建（读 ELF 头 + zip 条目，回传约几十 KB）…通常 20~40 秒");
            int side = sideBox.SelectedIndex;   // 0 关闭 / 1 → 2 / 2 → 3
            side = side == 0 ? 0 : side + 1;
            var (rc, o) = await Task.Run(() => Backend.RunPython("sr_enhance.py", "--apply --side " + side, 300000));
            string res = rc != 0 && o.Length > 0 && !o.Contains("{") ? o : Friendly(o);
            Show(srOut, res);
            await RefreshSr(false);
            Show(srOut, res);
        };
        bSrRevert.Click += async (s, e) =>
        {
            if (MessageBox.Show("确认回滚 SR 增强？将卸挂载、删副本并重启 apviz，车机回到原版 SR 显示。",
                    "回滚确认", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
            SetBusy(bsC, cSpin, true);
            Show(srOut, "正在回滚 SR 增强…");
            var (rc, o) = await Task.Run(() => Backend.RunPython("sr_enhance.py", "--revert", 300000));
            string res = rc != 0 && o.Length > 0 && !o.Contains("{") ? o : Friendly(o);
            Show(srOut, res);
            await RefreshSr(false);
            Show(srOut, res);
        };

        bRestoreStat.Click += async (s, e) => await RunRestore("--status", "正在读取已安装记录…");
        bRestore.Click += async (s, e) =>
        {
            await RunRestore("--restore", "正在按记录重放已装补丁（bind-mount / 库补丁 / SR / EAP）…", 300000);
            await RunA("--status", "刷新状态…");
            await RefreshCg(true);
            await RefreshSr(true);
            await RunEap("--status", "刷新状态…");
        };

        return root;
    }

    private static List<(string id, string title, string desc)> LoadGroups()
    {
        try
        {
            var (rc, o) = Backend.RunPython("car_patch.py", "--list", 10000);
            if (rc == 0 && !string.IsNullOrWhiteSpace(o))
            {
                int i = o.IndexOf('{');
                if (i >= 0)
                {
                    using var doc = JsonDocument.Parse(o.Substring(i));
                    if (doc.RootElement.TryGetProperty("groups", out var gs)
                        && gs.ValueKind == JsonValueKind.Array)
                    {
                        var list = new List<(string, string, string)>();
                        foreach (var g in gs.EnumerateArray())
                        {
                            string id = g.TryGetProperty("id", out var v1) ? v1.GetString() ?? "" : "";
                            string title = g.TryGetProperty("title", out var v2) ? v2.GetString() ?? "" : "";
                            string desc = g.TryGetProperty("desc", out var v3) ? v3.GetString() ?? "" : "";
                            if (id != "") list.Add((id, title, desc));
                        }
                        if (list.Count > 0) return list;
                    }
                }
            }
        }
        catch { }
        return new List<(string, string, string)>(GroupSeed());
    }

    /// 组清单回退（与 car_patch.py --list 一致）
    private static IEnumerable<(string id, string title, string desc)> GroupSeed()
    {
        yield return ("vent", "副驾出风关闭 / 车辆欢迎动画",
            "把 VehicleUtils::supportsVentShutoff() 改成恒 true，中国区也能关副驾出风；supportsVehicleIntro() 仅原版构建可用（fsd-cn 已无该符号，安全跳过，不影响出风关闭）。");
        yield return ("theater", "剧场 / 全档位视频 / 剧场全屏 / 个性喇叭",
            "放开剧场可点与全档位视频播放、挡内剧场全屏按钮（符号定位，双构建通用）；Boombox 9 处双构建适配（fsd-cn 对应 ExternalSpeakerSettings / ExternalSoundDropdown 内站点，跳转距离按该构建布局修正）。");
        yield return ("drivemodes", "加速模式 / 牵引力控制 / TLSSC / 自动换挡 / AP 限速 / USS 十区",
            "牵引力滑块 / TLSSC（GUI+VAPI）/ 自动换挡（GUI+VAPI）/ AP 限速 / USS 十区（符号/双构建表适配）；加速模式 4 处双构建适配，TLSSC 国家批准在 fsd-cn 为显式国家比较（无 1 字节位图），改 isStopsApprovedCountryCode 恒 true 覆盖 CN；USS 十区改回 RUBBERBAND_status 在 fsd-cn 原厂已满足，安全跳过。");
        yield return ("otahide", "关闭 OTA / 屏蔽更新弹窗与图标",
            "canUpdate 恒返回 0（挡住倒计时与 gostaged）；fsd-cn 4 处按 .dynsym 符号重定位，原版后 3 处为函数内站点（ScheduleStatusBarItem::updateAvailableChanged / SoftwareUpdateStatusItem::updateIcon / SoftwareUpdateManager::gearChanged）。");
        yield return ("summon", "智能召唤距离限值 1000m / 配置变化不自动重启",
            "readDasSmartSummonMessage 把 Travel/Proximity 限值固定 1000.0f；配置变化触发器恒真，改配置不再重启 QtCar 进程（双构建适配：fsd-cn 为 SSE 指令流，按原厂反汇编定位两处 float 写入与 Utils quit 调用站点）。");
        yield return ("fsd", "FSD 控制权 / FSD 全能力放开",
            "VehicleUtils / DasUtils 共 12 个 FSD 相关判定恒 true（GUI + VAPI 各 12 处，共 24 处）：FSD 控制权、批准区域、FSD 应用、允许 FSD 控制、允许自动启用 FSD、驻车启动 FSD、FSD 面板启动、驻车启动偏好、FSD 目的地行为、DAS 驻车启动、DAS 全自动驾驶、DAS 全自动驾驶启用。");
        yield return ("noelon", "禁用后台服务 / 封堵远程执行面",
            "把车机上实际存在的后台 / 日志 / 直播服务（原版 17 个，fsd-cn 16 个，缺 data-upload-manager）的 run 换成 sleep 桩，并改写 odin 三个网络脚本的参数名，让远程执行链失效。");
    }

    private static string StateText(string s) => s switch
    {
        "on" => "已启用",
        "off" => "未启用",
        "staged" => "已打补丁未挂载",
        "partial" => "部分",
        _ => "未知"
    };

    private static Color StateColor(string s) => s switch
    {
        "on" => Ui.Accent,
        "staged" => Color.FromArgb(230, 160, 60),
        "partial" => Color.FromArgb(230, 160, 60),
        _ => Ui.Sub
    };

    private static Dictionary<string, bool>? Flags(string raw)
    {
        int i = raw.IndexOf('{');
        if (i < 0) return null;
        try
        {
            using var doc = JsonDocument.Parse(raw.Substring(i));
            if (!doc.RootElement.TryGetProperty("flags", out var f)
                || f.ValueKind != JsonValueKind.Object) return null;
            var d = new Dictionary<string, bool>();
            foreach (var p in f.EnumerateObject())
                d[p.Name] = p.Value.ValueKind == JsonValueKind.True;
            return d;
        }
        catch { return null; }
    }

    /// 取 "groups": { id: { state: "on|off|staged|partial|unknown" } }
    private static Dictionary<string, string>? GroupStates(string raw)
    {
        int i = raw.IndexOf('{');
        if (i < 0) return null;
        try
        {
            using var doc = JsonDocument.Parse(raw.Substring(i));
            if (!doc.RootElement.TryGetProperty("groups", out var g)
                || g.ValueKind != JsonValueKind.Object) return null;
            var outd = new Dictionary<string, string>();
            foreach (var p in g.EnumerateObject())
            {
                string st = "unknown";
                if (p.Value.TryGetProperty("state", out var s)
                    && s.ValueKind == JsonValueKind.String)
                    st = s.GetString() ?? "unknown";
                outd[p.Name] = st;
            }
            return outd;
        }
        catch { return null; }
    }

    private static GroupBox MakeGroup(string title, ref int y)
    {
        var box = new GroupBox
        {
            Text = title, Location = new Point(20, y), Width = 1080, Height = 330,
            ForeColor = Ui.Sub, Font = new Font("Microsoft YaHei UI", 9F)
        };
        y += 338;
        return box;
    }

    private static TextBox OutBox(Point at, int w, int h, bool fill) => new()
    {
        Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both,
        Location = at, Width = w, Height = h, Visible = fill,
        BackColor = Color.FromArgb(20, 20, 22), ForeColor = Color.Gainsboro,
        Font = new Font("Consolas", 9F), WordWrap = false,
        Text = fill ? "点「读取现状」查看车机当前状态" : ""
    };

    private static Label Spin(int x, int y) => new()
    {
        Text = "", AutoSize = true, ForeColor = Ui.Accent, Location = new Point(x, y)
    };

    private static Label Chip(string text, int x, int y)
    {
        var l = new Label
        {
            AutoSize = true, Font = new Font("Microsoft YaHei UI", 9F),
            Padding = new Padding(6, 3, 6, 3), Location = new Point(x, y),
            ForeColor = Ui.Sub, BackColor = Color.FromArgb(44, 45, 49)
        };
        l.Text = text;
        return l;
    }

    private static void ChipSet(Label l, string text, bool on)
    {
        l.Text = (on ? "● " : "○ ") + text;
        l.ForeColor = on ? Ui.Accent : Ui.Sub;
        l.BackColor = on ? Color.FromArgb(34, 60, 46) : Color.FromArgb(44, 45, 49);
    }

    // 把 car_patch / sr_enhance / mcu_mod 的 JSON 转成可读文本（与 macOS 的 mcuFriendly 对齐）
    private static string Friendly(string raw)
    {
        int i = raw.IndexOf('{');
        if (i < 0) return raw.Length > 400 ? raw.Substring(raw.Length - 400) : raw;
        try
        {
            using var doc = JsonDocument.Parse(raw.Substring(i));
            var r = doc.RootElement;
            var sb = new System.Text.StringBuilder();
            if (r.TryGetProperty("msg", out var m) && m.ValueKind == JsonValueKind.String)
                sb.Append(m.GetString());
            if (r.TryGetProperty("steps", out var steps) && steps.ValueKind == JsonValueKind.Array)
            {
                foreach (var st in steps.EnumerateArray())
                {
                    bool ok = st.TryGetProperty("ok", out var okv) && okv.ValueKind == JsonValueKind.True;
                    string name = st.TryGetProperty("step", out var sn) ? sn.GetString() ?? "" : "";
                    string det = st.TryGetProperty("detail", out var sd) ? sd.GetString() ?? "" : "";
                    sb.Append('\n').Append(ok ? "✅ " : "❌ ").Append(name);
                    if (det != "") sb.Append("  — ").Append(det);
                }
            }
            if (r.TryGetProperty("checks", out var checks) && checks.ValueKind == JsonValueKind.Array)
            {
                foreach (var c in checks.EnumerateArray())
                {
                    bool ok = c.TryGetProperty("ok", out var okv) && okv.ValueKind == JsonValueKind.True;
                    sb.Append('\n').Append(ok ? "✅ " : "❌ ").Append("补丁#");
                    sb.Append(c.TryGetProperty("id", out var id) ? id.GetInt32() : 0);
                    sb.Append(" 期望 ").Append(c.TryGetProperty("expect", out var ex) ? ex.GetString() : "");
                    sb.Append(" 实得 ").Append(c.TryGetProperty("got", out var gt) ? gt.GetString() : "");
                }
            }
            if (r.TryGetProperty("missing", out var miss) && miss.ValueKind == JsonValueKind.Array)
            {
                var items = new List<string>();
                foreach (var x in miss.EnumerateArray()) items.Add(x.GetString() ?? "");
                if (items.Count > 0) sb.Append("\n⚠️ ").Append(string.Join("；", items));
            }
            if (r.TryGetProperty("groups", out var groups) && groups.ValueKind == JsonValueKind.Object)
            {
                foreach (var gp in groups.EnumerateObject())
                {
                    if (gp.Value.ValueKind != JsonValueKind.Object
                        || !gp.Value.TryGetProperty("skipped", out var sk)
                        || sk.ValueKind != JsonValueKind.Array) continue;
                    var subs = new List<string>();
                    foreach (var x in sk.EnumerateArray())
                    {
                        string sub = x.TryGetProperty("sub", out var sv) ? sv.GetString() ?? "" : "";
                        if (sub != "") subs.Add(sub);
                    }
                    if (subs.Count == 0) continue;
                    var order = new List<string>();
                    var counts = new Dictionary<string, int>();
                    foreach (var s in subs)
                    {
                        if (!counts.ContainsKey(s)) { order.Add(s); counts[s] = 0; }
                        counts[s]++;
                    }
                    var merged = new List<string>();
                    foreach (var s in order) merged.Add(counts[s] > 1 ? s + " ×" + counts[s] : s);
                    if (sb.Length > 0) sb.Append('\n');
                    sb.Append("⚠️ ").Append(gp.Name).Append(" 安全跳过 ").Append(subs.Count).Append(" 项");
                    sb.Append("：").Append(string.Join("；", merged));
                }
            }
            var outText = sb.ToString();
            return outText == "" ? "（未返回内容）" : outText;
        }
        catch { return raw.Length > 400 ? raw.Substring(raw.Length - 400) : raw; }
    }

    private static string RestoreText(string raw)
    {
        int i = raw.IndexOf('{');
        if (i < 0) return raw;
        try
        {
            using var doc = JsonDocument.Parse(raw.Substring(i));
            var r = doc.RootElement;
            if (!r.TryGetProperty("state", out var st) || st.ValueKind != JsonValueKind.Object)
                return Friendly(raw);
            var sb = new System.Text.StringBuilder();
            bool mcu = st.TryGetProperty("mcu", out var v1) && v1.ValueKind == JsonValueKind.True;
            bool wf = st.TryGetProperty("webcam_full", out var v2) && v2.ValueKind == JsonValueKind.True;
            bool live = st.TryGetProperty("live", out var v3) && v3.ValueKind == JsonValueKind.True;
            bool eap = st.TryGetProperty("eap", out var v4) && v4.ValueKind == JsonValueKind.True;
            bool nf = st.TryGetProperty("noflash", out var v5) && v5.ValueKind == JsonValueKind.True;
            sb.Append("哨兵回放：").Append(mcu ? "已记录" : "—");
            sb.Append("   能力全放开：").Append(wf ? "已记录" : "—");
            sb.Append("   不闪灯：").Append(nf ? "已记录" : "—");
            sb.Append("   实时哨兵：").Append(live ? "已记录" : "—");
            sb.Append("   EAP：").Append(eap ? "已记录" : "—").AppendLine();
            if (st.TryGetProperty("groups", out var g) && g.ValueKind == JsonValueKind.Array)
            {
                var gs = new List<string>();
                foreach (var x in g.EnumerateArray()) gs.Add(x.GetString() ?? "");
                sb.Append("库补丁组：").AppendLine(gs.Count == 0 ? "（无）" : string.Join(", ", gs));
            }
            int sr = st.TryGetProperty("sr", out var sv) && sv.ValueKind == JsonValueKind.Number ? sv.GetInt32() : 0;
            sb.Append("SR 增强：").Append(sr > 0 ? "门限 ≥ " + sr + " 条" : "未记录");
            return sb.ToString();
        }
        catch { return Friendly(raw); }
    }

    private static string LocateText(string raw)
    {
        int i = raw.IndexOf('{');
        if (i < 0) return raw;
        try
        {
            using var doc = JsonDocument.Parse(raw.Substring(i));
            var r = doc.RootElement;
            bool ok = r.TryGetProperty("ok", out var okv) && okv.ValueKind == JsonValueKind.True;
            if (!ok)
                return "定位失败：" + (r.TryGetProperty("msg", out var m) ? m.GetString() : "未知原因");
            var sb = new System.Text.StringBuilder();
            sb.Append("来源：").Append(r.TryGetProperty("source", out var src) ? src.GetString() : "?");
            if (r.TryGetProperty("note", out var nt) && nt.ValueKind == JsonValueKind.String
                && !string.IsNullOrEmpty(nt.GetString()))
                sb.Append("（").Append(nt.GetString()).Append("）");
            if (r.TryGetProperty("patches", out var ps) && ps.ValueKind == JsonValueKind.Array)
            {
                foreach (var p in ps.EnumerateArray())
                {
                    sb.Append("\r\n#").Append(p.TryGetProperty("id", out var id) ? id.GetInt32() : 0);
                    sb.Append(' ').Append(p.TryGetProperty("what", out var w) ? w.GetString() : "");
                    sb.AppendFormat("  偏移 {0} (0x{0:X})  {1} → {2}",
                        p.TryGetProperty("offset", out var off) ? off.GetInt32() : 0,
                        p.TryGetProperty("old", out var od) ? od.GetString() : "",
                        p.TryGetProperty("new", out var nw) ? nw.GetString() : "");
                }
            }
            return sb.ToString();
        }
        catch { return raw; }
    }
}
