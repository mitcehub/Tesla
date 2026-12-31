import SwiftUI
import AppKit
import Foundation

// MARK: - 资源路径
enum Paths {
    static var scriptsDir: String { Bundle.main.resourcePath.map { $0 + "/scripts" } ?? "" }
    static let python = "/usr/bin/python3"
    static var vendor: String { scriptsDir + "/_vendor" }
    static var sshKey: String { scriptsDir + "/ssh/id_tesla" }
}

// MARK: - 数据模型
struct NicInfo: Decodable, Identifiable {
    let name: String; let ip: String; let mac: String
    var id: String { name }
    var label: String { "\(name) | \(ip) | \(mac.isEmpty ? "--" : mac)" }
}

struct DiskInfo: Decodable, Identifiable {
    let device: String
    let model: String?
    let sectors: Int?
    let size_gb: Double?
    let bps: Int?
    let lba: Int?
    var id: String { device }
    var label: String {
        let m = model ?? "外接盘"
        let gb = size_gb.map { String(format: "%.1f GB", $0) } ?? "?"
        let sec = sectors.map { "\($0) 扇区" } ?? "?"
        return "\(device) | \(m) | \(gb) | \(sec)"
    }
}

struct CfgItem: Decodable, Identifiable {
    let key: String; let kind: String; let module: String; let desc: String
    let def: String; let current: String; let initial: String?
    let changed: Bool; let editable: Bool
    let liveMissing: Bool?; let source: String?
    var id: String { key }
    var isLiveMissing: Bool { liveMissing == true }
    enum CodingKeys: String, CodingKey {
        case key, kind, module, desc, current, initial, changed, editable, source
        case def = "default"
        case liveMissing = "live_missing"
    }
}

struct CfgDump: Decodable {
    let tunnel: Bool; let offline: Bool
    let total: Int; let editable: Int; let changed: Int
    let liveMissing: Int?
    let items: [CfgItem]
    enum CodingKeys: String, CodingKey {
        case tunnel, offline, total, editable, changed, items
        case liveMissing = "live_missing"
    }
}

struct FileEntry: Decodable, Identifiable {
    let name: String; let path: String; let isDir: Bool
    let size: Int; let mode: String; let mtime: String?
    var id: String { path }
}

// MARK: - 后端
@MainActor
final class Backend: ObservableObject {
    // 服务状态
    @Published var httpUp = false
    @Published var sshUp = false
    @Published var tunnelUp = false
    @Published var servicesRunning = false
    @Published var statusLine = "未启动"
    @Published var logs = "（暂无日志）"

    // 网卡 / 磁盘
    @Published var nics: [NicInfo] = []
    @Published var selectedNic = ""
    @Published var disks: [DiskInfo] = []
    @Published var selectedDisk = ""
    @Published var usbMsg = ""
    @Published var busy = false

    // 300.12 LVM 触发链（整盘 128 MiB，会清空 U 盘）
    @Published var lvmMsg = ""
    @Published var lvmBusy = false
    /// 车机芯片：amd（Ryzen，默认）/ atom（Intel MCU2）——两者 LVM 元数据 pe 调参不同
    @Published var lvmChip = "amd"

    // 配置页
    @Published var cfg: CfgDump?
    @Published var cfgLoading = false
    @Published var cfgMsg = ""

    // 自定义命令
    @Published var cmdOutput = "（等待命令）"
    @Published var cmdHistory: [String] = []

    // 文件管理
    @Published var files: [FileEntry] = []
    @Published var filePath = "/"
    @Published var fileMsg = ""
    @Published var fileText = ""

    // 远程哨兵回放（mcu-mods）
    @Published var mcuStatus: [String: Any] = [:]
    @Published var mcuMsg = "点「读取现状」查看车机当前补丁 / xpin / 标志文件状态"
    @Published var mcuBusy = false
    @Published var mcuLocateMsg = ""

    // 车机库补丁组（car_patch.py：vent / theater / drivemodes / otahide / summon / fsd / noelon）
    @Published var cgList: [[String: Any]] = []
    @Published var cgStatus: [String: Any] = [:]
    @Published var cgMsg = "点「读取现状」查看各组补丁状态"
    @Published var cgBusy = false
    @Published var cgPicked = ""

    // SR 显示增强（sr_enhance.py：libApVizGodot + ap_visualization.zip）
    @Published var srStatus: [String: Any] = [:]
    @Published var srMsg = "点「读取现状」查看 SR 增强状态"
    @Published var srBusy = false
    @Published var srSide = 2          // 路口鸟瞰门限：0 关 / 2 / 3

    // EAP 无模块（eap_mod.py：sdv VAPI_autopilot=2 + keepalive + 开机自启）
    @Published var eapStatus: [String: Any] = [:]
    @Published var eapMsg = "点「读取现状」查看 EAP keepalive 状态"
    @Published var eapBusy = false

    // 车机重启后一键恢复（restore.py）
    @Published var restoreMsg = "点「查看记录」看已安装补丁记录"
    @Published var restoreBusy = false

    private var agentProc: Process?
    private var revProc: Process?

    // MARK: 执行
    nonisolated static func run(_ cmd: String, env: [String: String]? = nil) -> (Int32, String) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", cmd]
        if let env = env {
            var e = ProcessInfo.processInfo.environment
            for (k, v) in env { e[k] = v }
            p.environment = e
        }
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        do { try p.run() } catch { return (1, "run error: \(error)") }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return (p.terminationStatus, String(data: data, encoding: .utf8) ?? "")
    }

    nonisolated static func runAsync(_ cmd: String, env: [String: String]? = nil) async -> (Int32, String) {
        await withCheckedContinuation { cont in
            DispatchQueue.global(qos: .userInitiated).async {
                cont.resume(returning: Backend.run(cmd, env: env))
            }
        }
    }

    nonisolated static func q(_ s: String) -> String {
        "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }

    /// AppleScript 的字符串字面量必须用双引号，且内部反斜杠与双引号要转义。
    /// 直接把 shell 的单引号形式塞进 `do shell script ...` 会报 -2741 语法错误。
    nonisolated static func osaq(_ s: String) -> String {
        "\"" + s.replacingOccurrences(of: "\\", with: "\\\\")
                  .replacingOccurrences(of: "\"", with: "\\\"") + "\""
    }

    /// 把 make_usb.py 的 JSON 结果转成用户能直接看懂的提示。
    /// 关键：不要把整段 JSON 塞进界面（会被截断，恰好丢掉最有用的字段）。
    nonisolated static func friendly(_ o: String) -> String {
        guard let s = o.range(of: "{"),
              let d = String(o[s.lowerBound...]).data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            return String(o.suffix(300))
        }
        let msg = (j["msg"] as? String) ?? ""
        let log = (j["diag_log"] as? String) ?? ""
        var out = msg.isEmpty ? "写盘失败（未返回原因）" : msg
        if let euid = j["euid"] as? Int { out += "\n（进程 euid=\(euid)）" }
        if !log.isEmpty { out += "\n诊断日志：\(log)" }
        return out
    }

    /// lvm_usb.py --inspect 的 JSON → 一行可读的判读。
    /// 最关键的是 ran：LBA 131329 首字节 'L' = 越界写命中过（加载器跑过）。
    nonisolated static func lvmFriendly(_ o: String) -> String {
        guard let s = o.range(of: "{"),
              let d = String(o[s.lowerBound...]).data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            return String(o.suffix(300))
        }
        let chip = (j["chip"] as? String) ?? ""
        let hosts = (j["hosts"] as? String) ?? ""
        var out = "设备 \((j["model"] as? String) ?? "?")  \(j["size_gb"] ?? "?") GB"
        if j["is_lvm_boot"] as? Bool == true {
            out += "\n✅ LVM 触发盘，芯片 \(chip.isEmpty ? "?" : chip)"
        } else {
            out += "\n❌ 不是 300.12 的 LVM 触发盘（blob 的 sha256 不匹配任何芯片）"
        }
        if j["has_agent"] as? Bool == true { out += "；131072 有 root 代理" }
        if hosts.isEmpty { out += "；REV_HOSTS 为空" } else { out += "；REV_HOSTS=\(hosts)" }
        if j["ran"] as? Bool == true {
            out += "\n✅ 车机跑过这个盘（LBA 131329 = 0x4C）——越界写命中了 cmd->filter"
        } else if let m = j["marker_byte"] as? Int {
            out += String(format: "\n⚠️ 车机没跑过这个盘（LBA 131329 = 0x%02X，不是 0x4C）"
                          + "——芯片/pe 不匹配，或 udev 没起 pvscan；看 esp32/README.md 的分段判读", m)
        }
        return out
    }

    func pyScript(_ name: String, _ args: [String] = []) async -> (Int32, String) {
        let a = args.map(Backend.q).joined(separator: " ")
        let cmd = "cd \(Backend.q(Paths.scriptsDir)) && \(Paths.python) \(Backend.q(name)) \(a)"
        return await Backend.runAsync(cmd, env: ["PYTHONPATH": Paths.vendor])
    }

    // MARK: 服务
    private func launch(_ script: String) -> Process? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: Paths.python)
        p.arguments = [Paths.scriptsDir + "/" + script]
        p.currentDirectoryURL = URL(fileURLWithPath: Paths.scriptsDir)
        var env = ProcessInfo.processInfo.environment
        env["PYTHONPATH"] = Paths.vendor
        p.environment = env
        let logPath = Paths.scriptsDir + "/" + script + ".out"
        FileManager.default.createFile(atPath: logPath, contents: nil)
        if let fh = FileHandle(forWritingAtPath: logPath) {
            p.standardOutput = fh; p.standardError = fh
        }
        do { try p.run(); return p } catch { return nil }
    }

    func startServices(silent: Bool = false) async {
        guard !Paths.scriptsDir.isEmpty else { statusLine = "资源缺失"; return }
        statusLine = "启动中…"
        stopServices(quiet: true)
        _ = await pyScript("make_fixip.py", ["--nics", selectedNic])
        agentProc = launch("agent_server.py")
        revProc = launch("rev_ssh_server.py")
        servicesRunning = true
        statusLine = "后台服务已就绪：HTTP 8000 / 反向 SSH 2222"
        refreshStatus()
    }

    func stopServices(quiet: Bool = false) {
        agentProc?.terminate(); agentProc = nil
        revProc?.terminate(); revProc = nil
        _ = Backend.run("pkill -f agent_server.py; pkill -f rev_ssh_server.py")
        servicesRunning = false
        if !quiet { statusLine = "已停止后台服务" }
        refreshStatus()
    }

    func refreshStatus() {
        let (_, o1) = Backend.run("lsof -nP -iTCP:8000 -sTCP:LISTEN 2>/dev/null | grep -c Python")
        httpUp = (Int(o1.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0) > 0
        let (_, o2) = Backend.run("lsof -nP -iTCP:2222 -sTCP:LISTEN 2>/dev/null | grep -c Python")
        sshUp = (Int(o2.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0) > 0
        let (rc3, _) = Backend.run("nc -z -G 1 127.0.0.1 2200 2>/dev/null")
        tunnelUp = (rc3 == 0)
    }
}

extension Backend {
    // MARK: 网卡 / 磁盘
    func refreshNics() async {
        let (rc, o) = await pyScript("netinfo.py", ["--json"])
        guard rc == 0, let d = o.data(using: .utf8),
              let arr = try? JSONDecoder().decode([NicInfo].self, from: d) else { return }
        nics = arr
        if selectedNic.isEmpty || !arr.contains(where: { $0.ip == selectedNic }) {
            selectedNic = arr.first(where: { $0.ip == arr.first?.ip })?.ip ?? (arr.first?.ip ?? "")
        }
    }

    func refreshDisks() async {
        let (rc, o) = await pyScript("make_usb.py", ["--info"])
        guard rc == 0, let d = o.data(using: .utf8),
              let arr = try? JSONDecoder().decode([DiskInfo].self, from: d) else { return }
        disks = arr
        if !arr.contains(where: { $0.device == selectedDisk }) {
            selectedDisk = arr.first?.device ?? ""
        }
    }

    // MARK: 一键制作 U 盘并启动 SSH
    func createUSB() async {
        guard !selectedDisk.isEmpty else { usbMsg = "⚠️ 先选择 U 盘（点“刷新 U 盘”）"; return }
        let ip = selectedNic.isEmpty ? (nics.first?.ip ?? "") : selectedNic
        guard !ip.isEmpty else { usbMsg = "⚠️ 未探测到电脑 IP，请检查网络"; return }
        busy = true
        usbMsg = "① 准备后台服务…"
        await startServices(silent: true)
        usbMsg = "② 只写末 512 字节到 \(selectedDisk)，请输入系统密码…"
        // 用 App 自身二进制写盘（不是 python）：TCC 的授权归属是真正执行 open() 的进程，
        // 走 python 时归属 python3.13，用户在「完全磁盘访问」里给 RootSSH.app 勾选不生效。
        let exe = Bundle.main.executablePath ?? Paths.scriptsDir + "/../MacOS/RootSSH"
        let inner = "\(Backend.q(exe)) --write-tail \(Backend.q(selectedDisk)) \(Backend.q(ip))"
        let osa = "do shell script \(Backend.osaq(inner)) with administrator privileges"
        let (rc, o) = Backend.run("osascript -e \(Backend.q(osa))")
        busy = false
        if o.contains("-128") { usbMsg = "已取消写入。"; return }
        if rc == 0 && o.contains("\"ok\": true") {
            usbMsg = "✅ 制作成功：只写末 512 字节，未清空 U 盘。插到车机 USB 口，等 3~5 秒再拔掉。"
        } else {
            usbMsg = "❌ 制作失败：\n\(Backend.friendly(o))"
        }
    }

    func inspectDisk() async {
        guard !selectedDisk.isEmpty else { usbMsg = "⚠️ 先选择 U 盘"; return }
        let py = "\(Paths.python) \(Backend.q(Paths.scriptsDir + "/make_usb.py")) --inspect \(Backend.q(selectedDisk))"
        let script = "cd \(Backend.q(Paths.scriptsDir)) && " + py
        let osa = "do shell script \(Backend.osaq(script)) with administrator privileges"
        let (_, o) = Backend.run("osascript -e \(Backend.q(osa))")
        usbMsg = "扇区检查：\n" + o
    }

    func restoreDisk() async {
        guard !selectedDisk.isEmpty else { usbMsg = "⚠️ 先选择 U 盘"; return }
        let py = "\(Paths.python) \(Backend.q(Paths.scriptsDir + "/make_usb.py")) --restore \(Backend.q(selectedDisk))"
        let script = "cd \(Backend.q(Paths.scriptsDir)) && " + py
        let osa = "do shell script \(Backend.osaq(script)) with administrator privileges"
        let (_, o) = Backend.run("osascript -e \(Backend.q(osa))")
        usbMsg = "恢复原扇区：\n" + o
    }

    // MARK: 300.12（LVM 触发链，整盘 128 MiB，会清空 U 盘）
    /// ① 用当前选中的网卡 IP 生成 128 MiB LVM 镜像（lvm_usb.py --build，含 REV_HOSTS）
    /// ② 以 App 自身身份 osascript 提权整盘写入（TCC 归属同 createUSB）。
    func createLVMUSB() async {
        guard !selectedDisk.isEmpty else { lvmMsg = "⚠️ 先选择 U 盘（点“刷新 U 盘”）"; return }
        let ip = selectedNic.isEmpty ? (nics.first?.ip ?? "") : selectedNic
        guard !ip.isEmpty else { lvmMsg = "⚠️ 未探测到电脑 IP，请检查网络"; return }
        lvmBusy = true
        lvmMsg = "① 准备后台服务（HTTP 8000 / 反向 SSH 2222）…"
        // 和 200.x 的「一键制作」一样先起服务：root 代理会来 HTTP 8000 拉 fixip.sh（EAP 开机自启用它），
        // 隧道也要靠本机的 rev_ssh_server 2222 接车机反连。
        await startServices(silent: true)
        lvmMsg = "② 生成 128 MiB LVM 镜像（REV_HOSTS=\(ip)）…"
        // 选中的网卡 IP 排最前（revwatch 先试它），其余 IP 依次兜底
        var ipArgs = [ip]
        for n in nics where !n.ip.isEmpty && !ipArgs.contains(n.ip) { ipArgs.append(n.ip) }
        let (brc, bo) = await pyScript("lvm_usb.py", ["--build", "--ips", ipArgs.joined(separator: " "),
                                                     "--chip", lvmChip])
        guard brc == 0, let bd = bo.data(using: .utf8),
              let bj = try? JSONSerialization.jsonObject(with: bd) as? [String: Any],
              let img = bj["path"] as? String else {
            lvmBusy = false
            lvmMsg = "❌ 生成镜像失败：\n\(bo)"
            return
        }
        lvmMsg = "③ 整盘写入 128 MiB 到 \(selectedDisk)（会清空该 U 盘），请输入系统密码…"
        let exe = Bundle.main.executablePath ?? Paths.scriptsDir + "/../MacOS/RootSSH"
        let inner = "\(Backend.q(exe)) --write-lvm \(Backend.q(selectedDisk)) \(Backend.q(img))"
        let osa = "do shell script \(Backend.osaq(inner)) with administrator privileges"
        let (rc, o) = Backend.run("osascript -e \(Backend.q(osa))")
        lvmBusy = false
        if o.contains("-128") { lvmMsg = "已取消写入。"; return }
        if rc == 0 && o.contains("\"ok\": true") {
            lvmMsg = "✅ 300.12 LVM 触发盘制作成功：整盘 128 MiB，会清空 U 盘原有数据。"
                  + "\n插到车机 USB 口，等 5~10 秒再拔掉。"
        } else {
            lvmMsg = "❌ LVM 写盘失败：\n\(Backend.friendly(o))"
        }
    }

    func inspectLVM() async {
        guard !selectedDisk.isEmpty else { lvmMsg = "⚠️ 先选择 U 盘"; return }
        let (_, o) = await pyScript("lvm_usb.py", ["--inspect", selectedDisk])
        lvmMsg = "LVM 盘检查：\n" + Backend.lvmFriendly(o)
    }

    // MARK: Root SSH
    func openRootSSH() {
        let inner = "ssh -i \(Paths.sshKey) -p 2200 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null root@127.0.0.1"
        let esc = inner.replacingOccurrences(of: "\"", with: "\\\"")
        let osa = "tell application \"Terminal\" to do script \"\(esc)\"\ntell application \"Terminal\" to activate"
        _ = Backend.run("osascript -e \(Backend.q(osa))")
    }

    // MARK: 日志
    func refreshLogs() {
        let (_, o) = Backend.run("cd \(Backend.q(Paths.scriptsDir)) && tail -n 40 rev_ssh_server.py.out agent_server.py.out rev_ssh.log agent_srv.log 2>/dev/null")
        logs = o.isEmpty ? "（暂无日志）" : o
    }

    // MARK: 车机配置开关
    func loadConfig() async {
        cfgLoading = true; cfgMsg = "正在读取内置配置表 / 车机当前值…"
        let (rc, o) = await pyScript("car_config.py", ["--dump"])
        cfgLoading = false
        guard rc == 0, let d = o.data(using: .utf8),
              let dump = try? JSONDecoder().decode(CfgDump.self, from: d) else {
            cfgMsg = "读取失败"; return
        }
        cfg = dump
        cfgMsg = dump.offline ? "离线：内置配置表已载入（写入需隧道连通）" : "已从车机读取当前值"
        if dump.offline {
            cfgMsg = "离线：内置配置表已载入，隧道连通后自动读取车机当前值"
        } else {
            cfgMsg = "已读取车机当前值（共 \(dump.total) 项，可改 \(dump.editable)）"
            if let lm = dump.liveMissing, lm > 0 {
                cfgMsg += "；本构建缺少 \(lm) 个 catalog 键（当前显示为默认值）"
            }
        }
    }

    func writeConfig(_ key: String, _ value: String) async {
        cfgMsg = "写入 \(key) = \(value) …"
        let (rc, o) = await pyScript("car_config.py", ["--write", key, value])
        guard rc == 0, let d = o.data(using: .utf8),
              let r = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            cfgMsg = "写入失败"; return
        }
        if (r["ok"] as? Bool) == true {
            cfgMsg = "✅ \(key) 已写入并回读校验通过"
        } else {
            cfgMsg = "❌ 写入未生效：\(r["msg"] as? String ?? "sdv 返回异常")"
        }
        await loadConfig()
    }

    func restoreConfig(_ key: String) async {
        cfgMsg = "还原 \(key) 初读值…"
        let (rc, o) = await pyScript("car_config.py", ["--restore", key])
        if rc == 0 { cfgMsg = "已还原 \(key)" }
        _ = o
        await loadConfig()
    }

    func exportConfig(dest: String) async {
        let (rc, o) = await pyScript("car_config.py", ["--export", dest])
        _ = o
        cfgMsg = rc == 0 ? "已导出到：\(dest)" : "导出失败"
    }
}

extension Backend {
    // 车机上执行（经反向 SSH 隧道 2200）
    func ssh(_ inner: String) async -> (Int32, String) {
        let s = "cd \(Backend.q(Paths.scriptsDir)) && ssh -i ssh/id_tesla -p 2200 " +
                "-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=6 " +
                "root@127.0.0.1 \(Backend.q(inner))"
        return await Backend.runAsync(s)
    }

    // MARK: 自定义命令
    func runRemote(_ cmd: String) async {
        let c = cmd.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !c.isEmpty else { return }
        if !cmdHistory.contains(c) { cmdHistory.insert(c, at: 0) }
        let (rc, o) = await ssh(c)
        let tag = rc != 0 ? "\n[exit \(rc)]" : ""
        cmdOutput += "\n\n$ \(c)\n\(o)\(tag)"
    }

    // MARK: 文件管理
    func listFiles(_ path: String) async {
        filePath = path
        let inner = "cd \(Backend.q(path)) 2>/dev/null && for f in * .*; do " +
            "case \"$f\" in .|..) continue;; esac; [ -e \"$f\" ] || continue; " +
            "if [ -d \"$f\" ]; then t=d; else t=f; fi; " +
            "sz=$(wc -c <\"$f\" 2>/dev/null); echo \"$t|$sz|$f\"; done"
        let (rc, o) = await ssh(inner)
        guard rc == 0 else { fileMsg = "无法进入 \(path)"; files = []; return }
        var out: [FileEntry] = []
        var p = path
        if !p.hasSuffix("/") { p += "/" }
        for line in o.split(separator: "\n") {
            let parts = line.split(separator: "|", maxSplits: 2, omittingEmptySubsequences: false)
            guard parts.count == 3 else { continue }
            let isDir = parts[0] == "d"
            let sz = Int(parts[1].trimmingCharacters(in: .whitespaces)) ?? 0
            let name = String(parts[2])
            if name.isEmpty { continue }
            out.append(FileEntry(name: name, path: p + name, isDir: isDir, size: sz, mode: "", mtime: nil))
        }
        out.sort { ($0.isDir ? 0 : 1, $0.name) < ($1.isDir ? 0 : 1, $1.name) }
        files = out
        fileMsg = "\(path)（\(out.count) 项）"
    }

    func readFile(_ path: String) async {
        let (rc, o) = await ssh("stat -c '%s' \(Backend.q(path)) 2>/dev/null; echo __CUT__; cat \(Backend.q(path))")
        if rc != 0 { fileMsg = "读取失败"; return }
        let segs = o.components(separatedBy: "__CUT__")
        let head = (segs.first ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let size = Int(head.split(separator: "\n").last.map(String.init) ?? "") ?? 0
        var body = segs.count > 1 ? segs[1] : ""
        if body.hasPrefix("\n") { body.removeFirst() }
        if size > 2_000_000 { fileMsg = "文件超过 2 MB，请用导出"; return }
        fileText = body
        fileMsg = "已打开 \(path)"
    }

    func saveFile(_ path: String) async {
        let b64 = Data(fileText.utf8).base64EncodedString()
        let (rc, o) = await ssh("cp -f \(Backend.q(path)) \(Backend.q(path + ".bak")) 2>/dev/null; echo \(Backend.q(b64)) | base64 -d > \(Backend.q(path))")
        fileMsg = rc == 0 ? "已保存（原文件备份为 .bak）" : "保存失败：\(o)"
    }

    func exportFile(_ path: String) async {
        let (rc, o) = await ssh("base64 \(Backend.q(path)) 2>/dev/null")
        guard rc == 0 else { fileMsg = "导出失败"; return }
        let b64 = o.replacingOccurrences(of: "\n", with: "")
        guard let data = Data(base64Encoded: b64) else { fileMsg = "导出解码失败"; return }
        let name = (path as NSString).lastPathComponent
        let dest = NSHomeDirectory() + "/Desktop/" + name
        try? data.write(to: URL(fileURLWithPath: dest))
        fileMsg = "已导出到：\(dest)"
    }

    func uploadFile(localPath: String, remoteDir: String) async {
        guard let data = try? Data(contentsOf: URL(fileURLWithPath: localPath)) else { fileMsg = "读取本地文件失败"; return }
        let b64 = data.base64EncodedString()
        let name = (localPath as NSString).lastPathComponent
        var dir = remoteDir; if !dir.hasSuffix("/") { dir += "/" }
        let (rc, _) = await ssh("echo \(Backend.q(b64)) | base64 -d > \(Backend.q(dir + name))")
        fileMsg = rc == 0 ? "已上传到 \(dir + name)" : "上传失败"
        await listFiles(remoteDir)
    }
}

// MARK: - 远程哨兵回放（mcu-mods）
extension Backend {
    /// 把 mcu_mod.py 的 JSON 结果转成一段可读文本（步骤 / 校验 / 提示）。
    nonisolated static func mcuFriendly(_ o: String) -> String {
        guard let s = o.range(of: "{"),
              let d = String(o[s.lowerBound...]).data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            return String(o.suffix(400))
        }
        var out = (j["msg"] as? String) ?? ""
        if let steps = j["steps"] as? [[String: Any]] {
            for st in steps {
                let mark = (st["ok"] as? Bool) == true ? "✅" : "❌"
                let name = (st["step"] as? String) ?? ""
                let det = (st["detail"] as? String) ?? ""
                out += "\n\(mark) \(name)"
                if !det.isEmpty { out += "  — \(det)" }
            }
        }
        if let checks = j["checks"] as? [[String: Any]] {
            for c in checks {
                let ok = (c["ok"] as? Bool) == true
                out += "\n\(ok ? "✅" : "❌") 补丁#\(c["id"] as? Int ?? 0) 期望 \(c["expect"] as? String ?? "") 实得 \(c["got"] as? String ?? "")"
            }
        }
        if let missing = j["missing"] as? [String], !missing.isEmpty {
            out += "\n⚠️ " + missing.joined(separator: "；")
        }
        if let groups = j["groups"] as? [String: Any] {
            for gid in groups.keys.sorted() {
                guard let g = groups[gid] as? [String: Any],
                      let sk = g["skipped"] as? [[String: Any]], !sk.isEmpty else { continue }
                var order: [String] = []
                var counts: [String: Int] = [:]
                for x in sk {
                    let sub = (x["sub"] as? String) ?? ""
                    if sub.isEmpty { continue }
                    if counts[sub] == nil { order.append(sub); counts[sub] = 0 }
                    counts[sub, default: 0] += 1
                }
                let subs = order.map { s -> String in
                    let n = counts[s] ?? 1
                    return n > 1 ? "\(s) ×\(n)" : s
                }
                let line = "⚠️ \(gid) 安全跳过 \(sk.count) 项" + (subs.isEmpty ? "" : "：" + subs.joined(separator: "；"))
                out += (out.isEmpty ? "" : "\n") + line
            }
        }
        return out.isEmpty ? "（未返回内容）" : out
    }

    func mcuRefresh() async {
        mcuBusy = true
        defer { mcuBusy = false }
        let (rc, o) = await pyScript("mcu_mod.py", ["--status"])
        guard rc == 0, let d = o.data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            mcuMsg = "读取现状失败"; mcuStatus = [:]; return
        }
        mcuStatus = j
        mcuMsg = Backend.mcuFriendly(o)
    }

    func mcuApply() async {
        mcuBusy = true; mcuMsg = "正在打补丁并重启 QtCarServer / qtcar，约 40 秒…"
        defer { mcuBusy = false }
        let (rc, o) = await pyScript("mcu_mod.py", ["--apply"])
        _ = rc
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    func mcuRevert() async {
        mcuBusy = true; mcuMsg = "正在回滚…"
        defer { mcuBusy = false }
        let (_, o) = await pyScript("mcu_mod.py", ["--revert"])
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    /// 实时画面（Live Camera）：hermes-livestream 去 factory 门控 + 摄像头 DataValue。
    func mcuLive() async {
        mcuBusy = true; mcuMsg = "正在开启实时画面（hermes-livestream 去厂测门控）…"
        defer { mcuBusy = false }
        let (_, o) = await pyScript("mcu_mod.py", ["--live"])
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    func mcuLiveRevert() async {
        mcuBusy = true; mcuMsg = "正在回滚实时画面…"
        defer { mcuBusy = false }
        let (_, o) = await pyScript("mcu_mod.py", ["--live-revert"])
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    /// 摄像头能力全放开（三库按符号名打 10 个 VehicleUtils 能力函数）。
    func mcuWebcamFull() async {
        mcuBusy = true; mcuMsg = "正在按符号名放开三库能力函数并重启，约 30~60 秒…"
        defer { mcuBusy = false }
        let (_, o) = await pyScript("mcu_mod.py", ["--webcam-full"])
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    func mcuWebcamFullRevert() async {
        mcuBusy = true; mcuMsg = "正在回滚摄像头全放开…"
        defer { mcuBusy = false }
        let (_, o) = await pyScript("mcu_mod.py", ["--webcam-full-revert"])
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    /// 开摄像头不闪灯：headlightTimerTick 入口短路（31 c0 c3），只关「开摄像头那一下」的闪灯。
    func mcuNoflash() async {
        mcuBusy = true; mcuMsg = "正在关掉开摄像头时的闪灯（短路 headlightTimerTick 入口）…"
        defer { mcuBusy = false }
        let (_, o) = await pyScript("mcu_mod.py", ["--noflash"])
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    func mcuNoflashRevert() async {
        mcuBusy = true; mcuMsg = "正在回滚不闪灯…"
        defer { mcuBusy = false }
        let (_, o) = await pyScript("mcu_mod.py", ["--noflash-revert"])
        let result = Backend.mcuFriendly(o)
        await mcuRefresh()
        mcuMsg = result
    }

    // MARK: EAP（eap_mod.py）
    func eapRefresh() async {
        eapBusy = true; defer { eapBusy = false }
        let (rc, o) = await pyScript("eap_mod.py", ["--status"])
        guard rc == 0, let d = o.data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            eapMsg = "读取 EAP 状态失败"; eapStatus = [:]; return
        }
        eapStatus = j
        eapMsg = Backend.mcuFriendly(o)
    }

    func eapApply() async {
        eapBusy = true; eapMsg = "正在启用 EAP（写 sdv + 起 keepalive + 挂开机自启）…"
        defer { eapBusy = false }
        let (_, o) = await pyScript("eap_mod.py", ["--apply"])
        let result = Backend.mcuFriendly(o)
        await eapRefresh()
        eapMsg = result
    }

    func eapRevert() async {
        eapBusy = true; eapMsg = "正在停用 EAP keepalive 并还原…"
        defer { eapBusy = false }
        let (_, o) = await pyScript("eap_mod.py", ["--revert"])
        let result = Backend.mcuFriendly(o)
        await eapRefresh()
        eapMsg = result
    }

    // MARK: 一键恢复（restore.py）
    func restoreShow() async {
        restoreBusy = true; defer { restoreBusy = false }
        let (_, o) = await pyScript("restore.py", ["--status"])
        restoreMsg = o.isEmpty ? "（无输出）" : o
    }

    func restoreRun() async {
        restoreBusy = true; restoreMsg = "正在按记录重放已装补丁…"
        defer { restoreBusy = false }
        let (_, o) = await pyScript("restore.py", ["--restore"])
        restoreMsg = Backend.mcuFriendly(o)
        await mcuRefresh()
        await cgRefresh()
        await srRefresh()
        await eapRefresh()
    }

    /// 拉车机上的 QtCarServer 到本机并重新定位补丁偏移（换固件后用）。
    func mcuLocate() async {
        mcuBusy = true; mcuLocateMsg = "正在从车机拉取 QtCarServer 并定位偏移…"
        defer { mcuBusy = false }
        let (rc, o) = await pyScript("mcu_mod.py", ["--locate"])
        _ = rc
        guard let s = o.range(of: "{"),
              let d = String(o[s.lowerBound...]).data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            mcuLocateMsg = String(o.suffix(300)); return
        }
        guard (j["ok"] as? Bool) == true else {
            mcuLocateMsg = "定位失败：\(j["msg"] as? String ?? "未知原因")"; return
        }
        var out = "来源：\(j["source"] as? String ?? "?")"
        if let note = j["note"] as? String, !note.isEmpty { out += "（\(note)）" }
        if let ps = j["patches"] as? [[String: Any]] {
            for p in ps {
                let off = p["offset"] as? Int ?? 0
                out += "\n#\(p["id"] as? Int ?? 0) \(p["what"] as? String ?? "")"
                out += String(format: "  偏移 0x%X  %@ → %@", off,
                              p["old"] as? String ?? "", p["new"] as? String ?? "")
            }
        }
        mcuLocateMsg = out
    }
}

// MARK: - 库补丁组（vent / theater / drivemodes / otahide / summon / fsd / noelon）
extension Backend {
    /// --list：组清单（id / title / desc / kind）
    func cgLoadList() async {
        let (_, o) = await pyScript("car_patch.py", ["--list"])
        guard let s = o.range(of: "{"),
              let d = String(o[s.lowerBound...]).data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
              let gs = j["groups"] as? [[String: Any]] else { return }
        cgList = gs
    }

    func cgRefresh() async {
        cgBusy = true
        defer { cgBusy = false }
        if cgList.isEmpty { await cgLoadList() }
        let (_, o) = await pyScript("car_patch.py", ["--status"])
        guard let s = o.range(of: "{"),
              let d = String(o[s.lowerBound...]).data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            cgMsg = "读取补丁组状态失败"; cgStatus = [:]; return
        }
        cgStatus = j
        cgMsg = Backend.cgFriendly(o)
    }

    func cgApply(_ id: String) async {
        cgBusy = true; cgMsg = "正在启用 \(id)（打补丁 + bind-mount + 重启服务）…"
        defer { cgBusy = false }
        let (_, o) = await pyScript("car_patch.py", ["--apply", "--id", id])
        let result = Backend.cgFriendly(o)
        await cgRefresh()
        cgMsg = result
    }

    func cgRevert(_ id: String) async {
        cgBusy = true; cgMsg = "正在回滚 \(id)…"
        defer { cgBusy = false }
        let (_, o) = await pyScript("car_patch.py", ["--revert", "--id", id])
        let result = Backend.cgFriendly(o)
        await cgRefresh()
        cgMsg = result
    }

    /// car_patch.py 的结果文本：msg + steps + checks + missing（与 mcuFriendly 同构）。
    nonisolated static func cgFriendly(_ o: String) -> String {
        return mcuFriendly(o)
    }

    /// 从 cgStatus 取某组状态：off / on / staged / partial / unknown
    func cgState(_ id: String) -> String {
        let gs = (cgStatus["groups"] as? [String: Any]) ?? [:]
        let g = (gs[id] as? [String: Any]) ?? [:]
        return (g["state"] as? String) ?? "unknown"
    }
}

// MARK: - SR 显示增强（libApVizGodot + ap_visualization.zip）
extension Backend {
    func srRefresh() async {
        srBusy = true
        defer { srBusy = false }
        let (_, o) = await pyScript("sr_enhance.py", ["--status"])
        guard let s = o.range(of: "{"),
              let d = String(o[s.lowerBound...]).data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            srMsg = "读取 SR 状态失败"; srStatus = [:]; return
        }
        srStatus = j
        srMsg = Backend.mcuFriendly(o)
    }

    func srApply() async {
        srBusy = true
        srMsg = "正在车机上原地构建（读 ELF 头 + zip 条目，回传约几十 KB）…通常 20~40 秒"
        defer { srBusy = false }
        let (_, o) = await pyScript("sr_enhance.py", ["--apply", "--side", String(srSide)])
        let result = Backend.mcuFriendly(o)
        await srRefresh()
        srMsg = result
    }

    func srRevert() async {
        srBusy = true; srMsg = "正在回滚 SR 增强…"
        defer { srBusy = false }
        let (_, o) = await pyScript("sr_enhance.py", ["--revert"])
        let result = Backend.mcuFriendly(o)
        await srRefresh()
        srMsg = result
    }
}

// MARK: - 页签
enum Page: String, CaseIterable, Identifiable {
    case home, config, cmd, files, ai, mcu
    var id: String { rawValue }
    var title: String {
        switch self {
        case .home:   return "U 盘 / SSH 通道"
        case .config: return "车机配置开关"
        case .cmd:    return "自定义命令"
        case .files:  return "文件管理"
        case .ai:     return "AI 帮改"
        case .mcu:    return "车机补丁"
        }
    }
    var num: String {
        switch self {
        case .home: return "①"; case .config: return "②"; case .cmd: return "③"
        case .files: return "④"; case .ai: return "⑤"; case .mcu: return "⑥"
        }
    }
    var icon: String {
        switch self {
        case .home:   return "externaldrive.connected.to.line.below"
        case .config: return "switch.2"
        case .cmd:    return "terminal"
        case .files:  return "folder"
        case .ai:     return "sparkles"
        case .mcu:    return "video.badge.checkmark"
        }
    }
}

struct ContentView: View {
    @StateObject private var backend = Backend()
    @State private var page: Page? = Page(rawValue: ProcessInfo.processInfo.environment["ROOTSSH_PAGE"] ?? "") ?? .home

    var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(Page.allCases) { p in
                    Button { page = p } label: {
                        HStack(spacing: 8) {
                            Image(systemName: p.icon).frame(width: 20)
                            Text("\(p.num) \(p.title)")
                            Spacer()
                        }
                        .padding(.vertical, 7).padding(.horizontal, 12)
                        .background(page == p ? Color.accentColor.opacity(0.16) : Color.clear)
                        .contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
                Spacer()
                VStack(alignment: .leading, spacing: 2) {
                    Text("Tesla 一键 Root + SSH 通道").font(.caption).bold()
                    Text("macOS 移植版 · 无卡密").font(.caption2).foregroundStyle(.secondary)
                }.padding(12)
            }
            .padding(.top, 10)
            .frame(width: 216)
            .background(Color(nsColor: .windowBackgroundColor))
            Divider()
            Group {
                switch page ?? .home {
                case .home:   HomeView(backend: backend)
                case .config: ConfigView(backend: backend)
                case .cmd:    CmdView(backend: backend)
                case .files:  FilesView(backend: backend)
                case .ai:     AIView(backend: backend)
                case .mcu:    MCUView(backend: backend)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(minWidth: 1080, minHeight: 700)
        .onAppear {
            backend.refreshStatus()
            Task { await backend.refreshNics(); await backend.refreshDisks() }
            Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { _ in
                Task { @MainActor in backend.refreshStatus() }
            }
        }
    }
}

// MARK: - ① U 盘 / SSH 通道
struct HomeView: View {
    @ObservedObject var backend: Backend
    @State private var timer: Timer?

    private var curNic: NicInfo? { backend.nics.first { $0.ip == backend.selectedNic } }
    private var curDisk: DiskInfo? { backend.disks.first { $0.device == backend.selectedDisk } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Tesla 一键 Root + SSH 通道").font(.largeTitle).bold()
                    Text("一键制作 U 盘触发盘、启动 HTTP + 反向 SSH；SSH 连通后自动读取车机配置表并生成可改开关。")
                        .font(.subheadline).foregroundStyle(.secondary)
                }

                GroupBox {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text("网卡").frame(width: 44, alignment: .leading)
                            Picker("", selection: $backend.selectedNic) {
                                if backend.nics.isEmpty { Text("未检测到网卡").tag("") }
                                ForEach(backend.nics) { n in Text(n.label).tag(n.ip) }
                            }.labelsHidden()
                            Button("刷新") { Task { await backend.refreshNics() } }
                        }
                        Text("电脑 IP：\(curNic?.ip ?? "—")    MAC：\(curNic?.mac ?? "—")    （自动尝试全部 IP）")
                            .font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
                    }.padding(4)
                } label: { Label("1. 电脑网络（车机必须和电脑在同一个 Wi-Fi）", systemImage: "wifi") }

                GroupBox {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text("U 盘").frame(width: 44, alignment: .leading)
                            Picker("", selection: $backend.selectedDisk) {
                                if backend.disks.isEmpty { Text("未检测到外接盘").tag("") }
                                ForEach(backend.disks) { d in Text(d.label).tag(d.device) }
                            }.labelsHidden()
                            Button("刷新 U 盘") { Task { await backend.refreshDisks() } }
                        }
                        Text("目标 LBA = \(curDisk?.lba.map(String.init) ?? "—")（总扇区 \(curDisk?.sectors.map(String.init) ?? "—") - 2，扇区 \(curDisk?.bps.map(String.init) ?? "512") 字节），只写末尾 512 字节，不会清空文件")
                            .font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
                        HStack(spacing: 10) {
                            Button("扇区检查") { Task { await backend.inspectDisk() } }
                            Button("恢复 U 盘原扇区") { Task { await backend.restoreDisk() } }
                        }
                    }.padding(4)
                } label: { Label("2. 专用 U 盘（只写末尾 N-2 扇区，不会清空现有文件）", systemImage: "sdcard") }

                GroupBox {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("2026.26.300.12 车机走 LVM 触发链（B_66030 恶意 PV 元数据 → LBA0 加载器 → LBA 131072 root 代理），"
                             + "与上面 200.x 的 REMOVE_CMD 末扇区链是两条独立的路。")
                            .font(.caption).foregroundStyle(.secondary)
                        Text("整盘写入 128 MiB 镜像，会清空该 U 盘的原有文件（专用 U 盘，≥ 128 MiB）。"
                             + "镜像里的 REV_HOSTS 用当前选中的网卡 IP（换 Wi-Fi 要重做）。")
                            .font(.caption).foregroundStyle(.secondary)
                        HStack(spacing: 8) {
                            Text("车机芯片").font(.caption).foregroundStyle(.secondary)
                            Picker("", selection: $backend.lvmChip) {
                                Text("AMD（Ryzen）").tag("amd")
                                Text("Atom（Intel MCU2）").tag("atom")
                            }.labelsHidden().frame(width: 170)
                            Text("选错芯片 = pvscan 读完元数据就退出（不执行加载器）")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        HStack(spacing: 10) {
                            Button {
                                Task { await backend.createLVMUSB() }
                            } label: { Label("制作 300.12 LVM 触发盘（整盘写）", systemImage: "externaldrive.badge.plus").frame(minWidth: 220) }
                            .buttonStyle(.borderedProminent).controlSize(.large)
                            .disabled(backend.lvmBusy || backend.selectedDisk.isEmpty || backend.busy)
                            Button("LVM 盘检查") { Task { await backend.inspectLVM() } }.controlSize(.large)
                            if backend.lvmBusy { ProgressView().controlSize(.small) }
                        }
                        if !backend.lvmMsg.isEmpty {
                            Text(backend.lvmMsg).font(.callout).foregroundStyle(.secondary)
                                .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }.padding(4)
                } label: { Label("2b. 300.12 车机：LVM 触发盘（整盘 128 MiB，会清空 U 盘）", systemImage: "internaldrive") }

                GroupBox {
                    VStack(alignment: .leading, spacing: 10) {
                        HStack(spacing: 10) {
                            Button {
                                Task { await backend.createUSB() }
                            } label: { Label("一键制作 U 盘并启动 SSH", systemImage: "bolt.fill").frame(minWidth: 180) }
                            .buttonStyle(.borderedProminent).controlSize(.large)
                            .disabled(backend.busy || backend.selectedDisk.isEmpty)

                            Button("只启动 SSH 通道") { Task { await backend.startServices() } }
                                .controlSize(.large)
                            Button("进入 Root SSH") { backend.openRootSSH() }
                                .controlSize(.large).disabled(!backend.tunnelUp)
                            Button("检查状态") { backend.refreshStatus() }.controlSize(.large)
                        }
                        HStack(spacing: 8) {
                            Button(role: .destructive) { backend.stopServices() } label: { Text("停止后台服务") }
                            Text(statusText).font(.callout)
                        }.padding(.top, 2)
                        if backend.busy { ProgressView().controlSize(.small) }
                        if !backend.usbMsg.isEmpty {
                            Text(backend.usbMsg).font(.callout).foregroundStyle(.secondary)
                                .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                        }
                        Text("日志").font(.caption).foregroundStyle(.secondary)
                        ScrollView {
                            Text(backend.logs).font(.system(.caption, design: .monospaced))
                                .frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled).padding(8)
                        }
                        .frame(height: 210)
                        .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
                    }.padding(4)
                } label: { Label("3. 一键操作", systemImage: "gearshape.2") }

                Text("用法：插好专用 U 盘 → 点「一键制作」→ 把 U 盘插到车机等 3~5 秒再拔掉 → 通道连通后自动读取配置。电脑和车机必须在同一个可互通的 Wi-Fi；换 Wi-Fi 后要重新制作一次 U 盘。"
                     + "300.12 车机：点 2b 区「制作 300.12 LVM 触发盘（整盘写）」（会清空 U 盘），插车机等 5~10 秒再拔。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            .padding(22)
        }
        .onAppear {
            backend.refreshLogs()
            timer = Timer.scheduledTimer(withTimeInterval: 1.8, repeats: true) { _ in
                Task { @MainActor in backend.refreshLogs() }
            }
        }
        .onDisappear { timer?.invalidate() }
    }

    private var statusText: String {
        "HTTP 8000：\(backend.httpUp ? "正常" : "未启动")   |   反向 SSH 2222：\(backend.sshUp ? "正常" : "未启动")   |   车机隧道 2200：\(backend.tunnelUp ? "已连通" : "未连接")"
    }
}

// MARK: - ② 车机配置开关
struct ConfigView: View {
    @ObservedObject var backend: Backend
    @State private var search = ""
    @State private var kindFilter = "全部大类"
    @State private var moduleFilter = "全部模块"
    @State private var editableOnly = true
    @State private var liveMonitor = false
    @State private var selectedKey: String?
    @State private var timer: Timer?

    private var items: [CfgItem] { backend.cfg?.items ?? [] }
    private var kinds: [String] { ["全部大类"] + Array(Set(items.map { $0.kind })).sorted() }
    private var modules: [String] { ["全部模块"] + Array(Set(items.map { $0.module })).sorted() }
    private var filtered: [CfgItem] {
        items.filter { it in
            (kindFilter == "全部大类" || it.kind == kindFilter) &&
            (moduleFilter == "全部模块" || it.module == moduleFilter) &&
            (!editableOnly || it.editable) &&
            (search.isEmpty || it.key.localizedCaseInsensitiveContains(search)
             || it.desc.contains(search) || it.module.contains(search))
        }
    }
    private var selectedItem: CfgItem? { items.first { $0.key == selectedKey } }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("车机配置开关").font(.largeTitle).bold()
            Text("SSH 通道连通后自动读取车机全量配置表并生成可改开关。")
                .font(.subheadline).foregroundStyle(.secondary)

            // 工具条
            HStack(spacing: 10) {
                Text("搜索").foregroundStyle(.secondary)
                TextField("键名 / 中文说明 / 模块", text: $search)
                    .textFieldStyle(.roundedBorder).frame(width: 220)
                Picker("", selection: $kindFilter) { ForEach(kinds, id: \.self) { Text($0) } }
                    .labelsHidden().frame(width: 120)
                Picker("", selection: $moduleFilter) { ForEach(modules, id: \.self) { Text($0) } }
                    .labelsHidden().frame(width: 140)
                Toggle("只看可改", isOn: $editableOnly)
                Toggle("实时监听", isOn: $liveMonitor)
                Spacer()
                Button { Task { await backend.loadConfig() } } label: { Label("重新读取", systemImage: "arrow.clockwise") }
            }

            // 状态行
            HStack {
                Text(backend.cfgMsg.isEmpty ? "离线：内置配置表已载入，SSH 通道连通后自动读取车机当前值" : backend.cfgMsg)
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
                if let c = backend.cfg {
                    Text("显示 \(filtered.count)/\(c.total)   |   可改 \(c.editable)   |   已改 \(c.changed)"
                         + ((c.liveMissing ?? 0) > 0 ? "   |   本构建无 \(c.liveMissing ?? 0)" : ""))
                        .font(.caption).bold()
                }
                if backend.cfgLoading { ProgressView().controlSize(.small) }
            }

            // 表格
            Table(filtered, selection: $selectedKey) {
                TableColumn("可改") { it in Text(it.editable ? "是" : "否").foregroundStyle(it.editable ? .primary : .secondary) }.width(44)
                TableColumn("原始键名") { it in Text(it.key).font(.system(.caption, design: .monospaced)) }.width(min: 240, ideal: 300)
                TableColumn("当前值") { it in
                    Text(it.isLiveMissing ? "默认值" : valText(it.current))
                        .foregroundStyle(it.isLiveMissing ? .secondary : valColor(it.current))
                        .help(it.isLiveMissing ? "本构建 ldvs 无此键，当前显示的是 catalog 默认值" : "")
                }.width(80)
                TableColumn("中文说明") { it in Text(it.desc) }
                TableColumn("模块") { it in Text(it.module).foregroundStyle(.secondary) }.width(90)
            }
            .frame(minHeight: 260)

            // 选中项操作区
            GroupBox {
                if let it = selectedItem {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(it.key).font(.headline).textSelection(.enabled)
                        Text("[\(it.kind) / \(it.module)] \(it.desc)")
                            .font(.callout).foregroundStyle(.secondary)
                        HStack(spacing: 20) {
                            Text(it.isLiveMissing ? "车机当前值：本构建无此键（默认 \(valText(it.current))）"
                                                  : "车机当前值：\(valText(it.current))").font(.callout)
                            Text("初读值：\(it.initial.map(valText) ?? "尚未读取车机")").font(.callout).foregroundStyle(.secondary)
                            if it.changed { Text("已改动").font(.caption).foregroundStyle(.orange) }
                        }
                        if it.isLiveMissing {
                            Text("⚠️ 本构建的 ldvs 里没有此键（如 fsd-cn 缺失键）：当前显示的是 catalog 默认值，并非车机实测值，写入可能无效。")
                                .font(.caption).foregroundStyle(.orange)
                        }
                        HStack(spacing: 10) {
                            Button { Task { await backend.writeConfig(it.key, "true") } }
                                label: { Text("✓ 已打开 (true)").frame(minWidth: 110) }
                                .buttonStyle(.borderedProminent).tint(it.current.lowercased() == "true" ? .green : .gray)
                            Button { Task { await backend.writeConfig(it.key, "false") } }
                                label: { Text("关闭 (false)").frame(minWidth: 110) }
                                .buttonStyle(.borderedProminent).tint(it.current.lowercased() == "false" ? .red : .gray)
                            Spacer()
                        }
                        HStack(spacing: 10) {
                            Button("还原此项初读值") { Task { await backend.restoreConfig(it.key) } }
                                .disabled(it.initial == nil)
                            Button("一键还原初读值") { Task { await restoreAll() } }
                            Button("导出当前表") { exportTable() }
                        }
                        Text("改动前自动记录旧值，初读值保存在 backups；部分派生开关重启后可能自动恢复。")
                            .font(.caption).foregroundStyle(.secondary)
                    }.padding(6).frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    Text("选中上方任意一项，即可改开关 / 还原 / 导出。")
                        .foregroundStyle(.secondary).padding(10)
                }
            }

            if !backend.cfgMsg.isEmpty {
                Text(backend.cfgMsg).font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(20)
        .onAppear {
            if backend.cfg == nil { Task { await backend.loadConfig() } }
            timer = Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { _ in
                Task { @MainActor in
                    if liveMonitor, backend.tunnelUp { await backend.loadConfig() }
                }
            }
        }
        .onDisappear { timer?.invalidate() }
    }

    private func restoreAll() async {
        guard let c = backend.cfg else { return }
        for it in c.items where it.changed {
            await backend.restoreConfig(it.key)
        }
        await backend.loadConfig()
    }

    private func exportTable() {
        let p = NSSavePanel()
        p.nameFieldStringValue = "车机配置表.csv"
        p.directoryURL = URL(fileURLWithPath: NSHomeDirectory() + "/Desktop")
        if p.runModal() == .OK, let url = p.url {
            Task { await backend.exportConfig(dest: url.path) }
        }
    }

    private func valText(_ v: String) -> String {
        let l = v.lowercased()
        if l == "true" || l == "1" { return "开 (true)" }
        if l == "false" || l == "0" { return "关 (false)" }
        return v
    }
    private func valColor(_ v: String) -> Color {
        let l = v.lowercased()
        if l == "true" || l == "1" { return .green }
        if l == "false" || l == "0" { return .secondary }
        return .primary
    }
}

// onKeyPress 是 macOS 14+ API；低系统（13）上退化为无上下键历史但不影响输入
struct CmdHistoryKeys: ViewModifier {
    @Binding var input: String
    @Binding var hi: Int
    let history: [String]

    @ViewBuilder
    func body(content: Content) -> some View {
        if #available(macOS 14.0, *) {
            content
                .onKeyPress(.upArrow) {
                    if hi < history.count { hi += 1; input = history[hi - 1] }
                    return .handled
                }
                .onKeyPress(.downArrow) {
                    if hi > 1 { hi -= 1; input = history[hi - 1] } else { hi = 0; input = "" }
                    return .handled
                }
        } else {
            content
        }
    }
}

// MARK: - ③ 自定义命令
struct CmdView: View {
    @ObservedObject var backend: Backend
    @State private var input = ""
    @State private var hi = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("自定义命令").font(.largeTitle).bold()
            Text("输入任意单行 Linux 命令，按 Enter 或点「发送 (Enter)」，通过 SSH 在车机上执行，输出/报错实时显示。")
                .font(.subheadline).foregroundStyle(.secondary)
            HStack(spacing: 8) {
                Text("快捷填入：").foregroundStyle(.secondary)
                Button("系统信息") { input = "cat /proc/version" }
                Button("磁盘空间") { input = "df" }
                Button("内存信息") { input = "cat /proc/meminfo" }
                Button("配置表") { input = "/usr/local/bin/ldvs | head -n 30" }
                Spacer()
                Button("停止") { backend.cmdOutput += "\n[已请求停止]" }.disabled(!backend.tunnelUp)
            }
            HStack(spacing: 8) {
                TextField("输入车机命令，如：cat /proc/version", text: $input)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { send() }
                    .modifier(CmdHistoryKeys(input: $input, hi: $hi, history: backend.cmdHistory))
                Button { send() } label: { Label("发送 (Enter)", systemImage: "paperplane.fill") }
                    .buttonStyle(.borderedProminent)
                    .disabled(input.isEmpty || !backend.tunnelUp)
            }
            ScrollView {
                Text(backend.cmdOutput).font(.system(.caption, design: .monospaced))
                    .frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled).padding(8)
            }
            .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
        }
        .padding(20)
    }

    private func send() {
        let c = input; input = ""; hi = 0
        Task { await backend.runRemote(c) }
    }
}

// MARK: - ④ 文件管理
struct FilesView: View {
    @ObservedObject var backend: Backend
    @State private var pathField = "/home/tesla"
    @State private var selID: String?

    private var selectedFile: FileEntry? { backend.files.first { $0.path == selID } }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("文件管理").font(.largeTitle).bold()
            Text("浏览 / 编辑 / 导出 / 上传车机文件（需隧道连通）。保存前自动生成 .bak 备份。")
                .font(.subheadline).foregroundStyle(.secondary)
            HStack(spacing: 8) {
                Button("↑ 上一级") { up() }
                Button("刷新") { Task { await backend.listFiles(backend.filePath) } }
                TextField("路径，如 /home/tesla", text: $pathField)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { Task { await backend.listFiles(pathField) } }
                Button("前往") { Task { await backend.listFiles(pathField) } }
            }
            HStack(spacing: 8) {
                Text("常用：").foregroundStyle(.secondary)
                ForEach(["/", "/home/tesla", "/etc", "/usr/local/bin", "/tmp"], id: \.self) { p in
                    Button(p) { pathField = p; Task { await backend.listFiles(p) } }.controlSize(.small)
                }
                Spacer()
                Button("导出选中") {
                    if let f = selectedFile, !f.isDir { Task { await backend.exportFile(f.path) } }
                }.disabled((selectedFile?.isDir ?? true))
                Button("上传文件…") { upload() }
            }
            Text(backend.fileMsg).font(.caption).foregroundStyle(.secondary)
            HSplitView {
                List(backend.files, selection: $selID) { f in
                    Label(f.isDir ? f.name : f.name, systemImage: f.isDir ? "folder" : "doc.text")
                        .onTapGesture(count: 2) { open(f) }
                        .tag(f.path)
                }
                .frame(minWidth: 260, idealWidth: 300)
                VStack(spacing: 0) {
                    HStack {
                        Text(selectedFile?.name ?? "（双击左侧文件打开 / 文件夹进入）").font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        Button("保存") {
                            if let f = selectedFile, !f.isDir { Task { await backend.saveFile(f.path) } }
                        }.disabled(selectedFile == nil || (selectedFile?.isDir ?? true))
                            .controlSize(.small)
                    }.padding(6)
                    Divider()
                    TextEditor(text: $backend.fileText)
                        .font(.system(.body, design: .monospaced))
                }
                .frame(minWidth: 420)
            }
        }
        .padding(20)
        .onAppear { Task { await backend.listFiles(pathField) } }
    }

    private func up() {
        let par = (backend.filePath as NSString).deletingLastPathComponent
        let np = par.isEmpty ? "/" : par
        pathField = np
        Task { await backend.listFiles(np) }
    }
    private func open(_ f: FileEntry) {
        if f.isDir { pathField = f.path; Task { await backend.listFiles(f.path) } }
        else { Task { await backend.readFile(f.path) } }
    }
    private func upload() {
        let p = NSOpenPanel(); p.allowsMultipleSelection = false
        if p.runModal() == .OK, let u = p.url {
            Task { await backend.uploadFile(localPath: u.path, remoteDir: backend.filePath) }
        }
    }
}

// MARK: - ⑤ AI 帮改
struct AIView: View {
    @ObservedObject var backend: Backend
    @AppStorage("ai_base") private var base = "https://你的中转/v1"
    @AppStorage("ai_key") private var key = ""
    @AppStorage("ai_model") private var model = ""
    @State private var req = ""
    @State private var candidates: [CfgItem] = []
    @State private var picked = Set<String>()
    @State private var msg = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("AI 帮改").font(.largeTitle).bold()
                Text("用你自己的 OpenAI 兼容 API 中转。AI 只从内置候选里选可改项，写入仍走车机 sdv，并回读校验；车机离线时不能写入。")
                    .font(.subheadline).foregroundStyle(.secondary)

                GroupBox {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack { Text("中转地址").frame(width: 66, alignment: .leading)
                            TextField("https://你的中转/v1", text: $base).textFieldStyle(.roundedBorder) }
                        HStack { Text("API Key").frame(width: 66, alignment: .leading)
                            TextField("sk-...", text: $key).textFieldStyle(.roundedBorder) }
                        HStack { Text("模型").frame(width: 66, alignment: .leading)
                            TextField("自动 / 不填", text: $model).textFieldStyle(.roundedBorder) }
                        HStack(spacing: 8) {
                            Button("自动检测模型和推理等级") { test() }
                            Button("测试连接") { test() }
                            Button("填入示例") {
                                base = "https://你的中转/v1"; key = "sk-填你自己的"; model = ""
                                msg = "示例仅用于看界面，请换成真实配置"
                            }
                            Spacer()
                        }
                    }.padding(6)
                } label: { Label("API 配置（只保存在本机，不打包进 EXE，不上传）", systemImage: "key") }

                HStack(spacing: 8) {
                    Text("需求").frame(width: 44, alignment: .leading)
                    TextField("例如：打开摄像头实时查看 / 把语言改成英文", text: $req)
                        .textFieldStyle(.roundedBorder).onSubmit { match() }
                    Button("匹配候选") { match() }.buttonStyle(.borderedProminent)
                }
                HStack(spacing: 8) {
                    Text("快捷：").foregroundStyle(.secondary)
                    Button("摄像头实时查看") { req = "摄像头实时查看"; match() }
                    Button("改成英文") { req = "把语言改成英文"; match() }
                    Button("语音助手") { req = "语音助手"; match() }
                }
                if !msg.isEmpty { Text(msg).font(.caption).foregroundStyle(.secondary) }

                if !candidates.isEmpty {
                    Text("匹配到 \(candidates.count) 个候选（勾选后点确认写入）").font(.callout).bold()
                    ScrollView {
                        VStack(alignment: .leading, spacing: 6) {
                            ForEach(candidates) { it in
                                HStack {
                                    Toggle("", isOn: Binding(
                                        get: { picked.contains(it.key) },
                                        set: { on in if on { picked.insert(it.key) } else { picked.remove(it.key) } }))
                                        .labelsHidden()
                                    VStack(alignment: .leading, spacing: 1) {
                                        Text(it.key).font(.system(.caption, design: .monospaced))
                                        Text(it.desc).font(.caption).foregroundStyle(.secondary)
                                    }
                                    Spacer()
                                    Text(it.isLiveMissing ? "本构建无此键（默认值）" : it.current)
                                        .font(.caption).foregroundStyle(.secondary)
                                }.padding(4)
                            }
                        }
                    }.frame(maxHeight: 220)
                    Button("确认写入（\(picked.count) 项）") {
                        let ks = Array(picked)
                        Task {
                            for k in ks { await backend.writeConfig(k, "true") }
                            msg = "已写入 \(ks.count) 项"
                        }
                    }.buttonStyle(.borderedProminent).disabled(picked.isEmpty || !backend.tunnelUp)
                }
            }.padding(20)
        }
        .onAppear { if backend.cfg == nil { Task { await backend.loadConfig() } } }
    }

    private func match() {
        let q = req.trimmingCharacters(in: .whitespaces)
        if q.isEmpty { return }
        let words = q.lowercased().split(whereSeparator: { " ，,;；/、".contains($0) }).map(String.init)
        let items = backend.cfg?.items ?? []
        candidates = items.filter { it in
            let hay = (it.key + " " + it.desc + " " + it.module).lowercased()
            if words.contains(where: { w in !w.isEmpty && hay.contains(w) }) { return true }
            if q.contains("摄像头") && it.key.lowercased().contains("camera") { return true }
            if q.contains("语音") && it.desc.contains("语音") { return true }
            if q.contains("召唤") && it.desc.contains("召唤") { return true }
            return false
        }
        picked = Set(candidates.prefix(3).map { $0.key })
        msg = "匹配到 \(candidates.count) 个候选"
    }

    private func test() {
        let u = base.hasSuffix("/") ? base + "models" : base + "/models"
        guard let url = URL(string: u) else { msg = "中转地址无效"; return }
        var r = URLRequest(url: url)
        r.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        Task {
            do {
                let (data, resp) = try await URLSession.shared.data(for: r)
                let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
                await MainActor.run { msg = code == 200 ? "连接成功（返回 \(data.count) 字节）" : "HTTP \(code)" }
            } catch {
                await MainActor.run { msg = "连接失败：\(error.localizedDescription)" }
            }
        }
    }
}

// MARK: - ⑥ 车机补丁（哨兵回放 / 库补丁组 / SR 显示增强）
struct MCUView: View {
    @ObservedObject var backend: Backend

    private var flags: [String: Any] { (backend.mcuStatus["flags"] as? [String: Any]) ?? [:] }
    private var raw: [String: String] {
        (backend.mcuStatus["raw"] as? [String: Any])?.compactMapValues { $0 as? String } ?? [:]
    }
    private var cgGroups: [String: Any] {
        (backend.cgStatus["groups"] as? [String: Any]) ?? [:]
    }
    private var srFlags: [String: Any] {
        (backend.srStatus["flags"] as? [String: Any]) ?? [:]
    }

    private func chip(_ on: Bool, _ title: String) -> some View {
        Text((on ? "● " : "○ ") + title)
            .font(.caption).padding(.horizontal, 8).padding(.vertical, 4)
            .background((on ? Color.green : Color.secondary).opacity(0.14),
                        in: Capsule())
            .foregroundStyle(on ? Color.green : Color.secondary)
    }

    /// 组状态 → 中文标签
    private func stateText(_ s: String) -> String {
        switch s {
        case "on": return "已启用"
        case "off": return "未启用"
        case "staged": return "已打补丁未挂载"
        case "partial": return "部分"
        default: return "未知"
        }
    }

    private func stateColor(_ s: String) -> Color {
        switch s {
        case "on": return .green
        case "staged": return .orange
        case "partial": return .orange
        default: return .secondary
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("车机补丁").font(.largeTitle).bold()
                Text("都是「改车机自带的二进制 / 库 → bind-mount 覆盖 → 重启服务」，"
                     + "不改 /usr 原件，车机重启后失效需重跑。前置：① 页已完成 U 盘 Root，"
                     + "SSH 隧道（:2200）连通。")
                    .font(.subheadline).foregroundStyle(.secondary)

                // ───────────────────────── A. 哨兵回放
                GroupBox {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("原理：QtCarServer 与 libQtCarGUI 里各有一份 hasMobileDashcamViewer / "
                             + "mobileDashcamViewerEnabled，硬编码「CN → false」；patch 七处字节并绕过 xpin。"
                             + "GUI 那份不动的话，DashCamManager::remoteFeaturesChanged() 会 clearSentinel "
                             + "把标志文件删掉（标志文件过一会儿变灰 → App 看不了远程视频）。"
                             + "实时哨兵另去 hermes-livestream 的 is-factory-gated 门控，"
                             + "并把 hasWebcamFeature 置真、GUI_mobileCameraAccessEnabled 置 true。"
                             + "「不闪灯」：WebcamCommandHandler::headlightTimerTick 入口 3 字节换成 "
                             + "xor eax,eax; ret（按符号名定位，跟本区共用 QtCarServer 副本）——"
                             + "只关开摄像头那一下的闪灯，接近灯 / 回家照明 / 远光 / 转向灯原厂不动。"
                             + "（参考 981773252/tesla-cn-live-camera-mod）")
                            .font(.caption).foregroundStyle(.secondary)

                        HStack(spacing: 8) {
                            chip(flags["xpin_off"] as? Bool ?? false, "xpin 已关")
                            chip(flags["patched_bin"] as? Bool ?? false, "补丁文件在")
                            chip(flags["bind_mounted"] as? Bool ?? false, "已 bind-mount")
                            chip(flags["flag_file"] as? Bool ?? false, "标志文件")
                            chip(flags["gui_guarded"] as? Bool ?? false, "GUI 守卫")
                            chip(flags["live_ready"] as? Bool ?? false, "实时哨兵")
                            chip(flags["webcam_full_ready"] as? Bool ?? false, "能力全放开")
                            chip(flags["noflash_ready"] as? Bool ?? false, "不闪灯")
                            Spacer()
                            Button { Task { await backend.mcuRefresh() } } label: {
                                Label("读取现状", systemImage: "arrow.clockwise")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)
                        }

                        HStack(spacing: 10) {
                            Button { Task { await backend.mcuApply() } } label: {
                                Label("一键启用", systemImage: "play.circle.fill")
                            }.buttonStyle(.borderedProminent)
                             .disabled(backend.mcuBusy || !backend.tunnelUp)

                            Button { Task { await backend.mcuRevert() } } label: {
                                Label("回滚", systemImage: "arrow.uturn.backward")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            Button { Task { await backend.mcuLocate() } } label: {
                                Label("定位偏移（换固件后用）", systemImage: "scope")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            Button { Task { await backend.mcuLive() } } label: {
                                Label("实时哨兵", systemImage: "livephoto.video")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            Button { Task { await backend.mcuLiveRevert() } } label: {
                                Label("回滚实时", systemImage: "livephoto.slash")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            Button { Task { await backend.mcuWebcamFull() } } label: {
                                Label("能力全放开", systemImage: "video.badge.checkmark")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            Button { Task { await backend.mcuWebcamFullRevert() } } label: {
                                Label("回滚全放开", systemImage: "video.badge.ellipsis")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            if backend.mcuBusy { ProgressView().controlSize(.small) }
                            Spacer()
                        }

                        HStack(spacing: 10) {
                            Button { Task { await backend.mcuNoflash() } } label: {
                                Label("不闪灯", systemImage: "light.beacon.max")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            Button { Task { await backend.mcuNoflashRevert() } } label: {
                                Label("回滚不闪灯", systemImage: "light.beacon.max.fill")
                            }.disabled(backend.mcuBusy || !backend.tunnelUp)

                            Text("headlightTimerTick 入口 3 字节换 31 c0 c3（xor eax,eax; ret，按符号名定位）——"
                                 + "只关开摄像头那一下的闪灯；接近灯 / 回家照明 / 远光 / 转向灯原厂不动。")
                                .font(.caption2).foregroundStyle(.secondary)
                            Spacer()
                        }

                        if !backend.mcuLocateMsg.isEmpty {
                            Text(backend.mcuLocateMsg)
                                .font(.system(.caption, design: .monospaced))
                                .textSelection(.enabled).padding(8)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .background(Color(nsColor: .textBackgroundColor),
                                            in: RoundedRectangle(cornerRadius: 6))
                        }

                        ScrollView {
                            Text(backend.mcuMsg)
                                .font(.system(.caption, design: .monospaced))
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                        }
                        .frame(height: 110)
                        .background(Color(nsColor: .textBackgroundColor),
                                    in: RoundedRectangle(cornerRadius: 8))

                        if !raw.isEmpty {
                            VStack(alignment: .leading, spacing: 2) {
                                Text("原始状态").font(.caption).bold()
                                ScrollView {
                                    VStack(alignment: .leading, spacing: 2) {
                                        ForEach(raw.keys.sorted(), id: \.self) { k in
                                            Text("\(k) = \(raw[k] ?? "")")
                                                .font(.system(.caption2, design: .monospaced))
                                                .textSelection(.enabled)
                                        }
                                    }.frame(maxWidth: .infinity, alignment: .leading).padding(8)
                                }
                                .frame(height: 90)
                                .background(Color(nsColor: .textBackgroundColor),
                                            in: RoundedRectangle(cornerRadius: 8))
                            }
                        }
                    }.padding(6)
                } label: { Label("A. 行车记录仪远程回放（QtCarServer）", systemImage: "video") }

                // ───────────────────────── B. 库补丁组
                GroupBox {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("六组共用 /home/tesla/car-menu/libGUI.patch 等副本（偏移互不重叠，各自启用 / 回滚互不影响）；"
                             + "每次下发都是绝对目标字节并先核对原版字节，不符即中止；"
                             + "fsd-cn 下无法 100% 确认的条目会安全跳过并在结果中明确列出。")
                            .font(.caption).foregroundStyle(.secondary)

                        HStack {
                            Button { Task { await backend.cgRefresh() } } label: {
                                Label("读取现状", systemImage: "arrow.clockwise")
                            }.disabled(backend.cgBusy || !backend.tunnelUp)
                            if backend.cgBusy { ProgressView().controlSize(.small) }
                            Spacer()
                        }

                        if backend.cgList.isEmpty {
                            Text("（组清单还没读到，点「读取现状」）")
                                .font(.caption).foregroundStyle(.secondary)
                        } else {
                            ForEach(backend.cgList.indices, id: \.self) { i in
                                let g = backend.cgList[i]
                                let id = (g["id"] as? String) ?? ""
                                let st = backend.cgState(id)
                                HStack(alignment: .top, spacing: 8) {
                                    Circle().fill(stateColor(st)).frame(width: 8, height: 8)
                                        .padding(.top, 5)
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text((g["title"] as? String) ?? id)
                                            .font(.callout).bold()
                                        Text((g["desc"] as? String) ?? "")
                                            .font(.caption2).foregroundStyle(.secondary)
                                            .fixedSize(horizontal: false, vertical: true)
                                    }
                                    Spacer()
                                    Text(stateText(st)).font(.caption)
                                        .foregroundStyle(stateColor(st))
                                    Button("启用") {
                                        backend.cgPicked = id
                                        Task { await backend.cgApply(id) }
                                    }.disabled(backend.cgBusy || !backend.tunnelUp || st == "on")
                                    Button("回滚") {
                                        backend.cgPicked = id
                                        Task { await backend.cgRevert(id) }
                                    }.disabled(backend.cgBusy || !backend.tunnelUp || st == "off")
                                }
                                .padding(.vertical, 4)
                                Divider()
                            }
                        }

                        ScrollView {
                            Text(backend.cgMsg)
                                .font(.system(.caption, design: .monospaced))
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                        }
                        .frame(height: 130)
                        .background(Color(nsColor: .textBackgroundColor),
                                    in: RoundedRectangle(cornerRadius: 8))
                    }.padding(6)
                } label: { Label("B. 库补丁组（GUI / VAPI / Utils + 服务桩）",
                                 systemImage: "wrench.and.screwdriver") }

                // ───────────────────────── C. SR 显示增强
                GroupBox {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("原理：libApVizGodot 打 18 处 dd 补丁 + 10 处 hook + 注入 lane_smooth 代码页"
                             + "（车道灰底稳定、标线平滑淡入淡出），资源包 ap_visualization.zip "
                             + "改 shader 与三套配色（Type 4 横线修正）。上游只发脚本不发产物，"
                             + "所以在车机上原地构建（只回传几十 KB，不搬 155 MB 资源包）。"
                             + "构建全程 apviz 照常跑，仅最后换挂载那几秒是停的。"
                             + "路口鸟瞰：原构建另打 3 块代码（0x141b10 决策块 + 两处跳板），"
                             + "左右车道数之和 ≥ 门限且停止线距离 0~25 m 时切 SR 鸟瞰视角（pose 0x13）；"
                             + "fsd-cn 构建没有对应站点，启用时自动安全跳过路口鸟瞰（junc_supported=false），"
                             + "其余 SR 增强照常生效。")
                            .font(.caption).foregroundStyle(.secondary)

                        HStack(spacing: 8) {
                            chip(srFlags["md_lib"] as? Bool ?? false, "lib 已挂载")
                            chip(srFlags["md_zip"] as? Bool ?? false, "zip 已挂载")
                            chip(srFlags["svc"] as? Bool ?? false, "apviz 运行中")
                            chip(srFlags["xpin_off"] as? Bool ?? false, "xpin 已关")
                            chip(srFlags["junc"] as? Bool ?? false,
                                 (srFlags["junc_supported"] as? Bool ?? true) ? "路口鸟瞰" : "路口鸟瞰（本构建跳过）")
                            Spacer()
                            Button { Task { await backend.srRefresh() } } label: {
                                Label("读取现状", systemImage: "arrow.clockwise")
                            }.disabled(backend.srBusy || !backend.tunnelUp)
                        }

                        if !(srFlags["junc_supported"] as? Bool ?? true) {
                            Text("当前构建不支持路口鸟瞰：启用 SR 增强时会自动安全跳过该部分，"
                                 + "只应用 18 处补丁 / hook / 代码页与资源包；路口鸟瞰门限选择不会生效。")
                                .font(.caption).foregroundStyle(.orange)
                        }

                        Picker("路口鸟瞰门限（左右车道数之和）", selection: $backend.srSide) {
                            Text("关闭").tag(0)
                            Text("≥ 2 条").tag(2)
                            Text("≥ 3 条").tag(3)
                        }
                        .pickerStyle(.segmented).frame(maxWidth: 420)
                        .disabled(!(srFlags["junc_supported"] as? Bool ?? true))
                        .help("左右车道数之和达到该值、且停止线距离在 0~25 m 时，自动切 SR 鸟瞰视角")

                        HStack(spacing: 10) {
                            Button { Task { await backend.srApply() } } label: {
                                Label("一键启用 SR 增强", systemImage: "play.circle.fill")
                            }.buttonStyle(.borderedProminent)
                             .disabled(backend.srBusy || !backend.tunnelUp)

                            Button { Task { await backend.srRevert() } } label: {
                                Label("回滚到原版", systemImage: "arrow.uturn.backward")
                            }.disabled(backend.srBusy || !backend.tunnelUp)

                            if backend.srBusy { ProgressView().controlSize(.small) }
                            Spacer()
                        }

                        ScrollView {
                            Text(backend.srMsg)
                                .font(.system(.caption, design: .monospaced))
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                        }
                        .frame(height: 110)
                        .background(Color(nsColor: .textBackgroundColor),
                                    in: RoundedRectangle(cornerRadius: 8))
                    }.padding(6)
                } label: { Label("C. SR 显示增强（libApVizGodot + ap_visualization）",
                                 systemImage: "road.lanes") }

                // ───────────────────────── D. EAP 无模块
                let eflags = (backend.eapStatus["flags"] as? [String: Any]) ?? [:]
                GroupBox {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("原理：不碰证书/.so，只把 VAPI_autopilot 写 Enhanced 并保持一组 EAP FEATURE_* 开关；"
                             + "常驻 keepalive 每 5 秒核对写回，开机自启挂在 /home/tesla/fixip.sh 末尾。"
                             + "刻意不碰 FSD 专属开关（实测会 DAS_autopilotState=Unavailable）。")
                            .font(.caption).foregroundStyle(.secondary)

                        HStack(spacing: 8) {
                            chip(eflags["eap_running"] as? Bool ?? false, "keepalive 运行中")
                            chip(eflags["eap_enhanced"] as? Bool ?? false, "VAPI Enhanced")
                            chip(eflags["eap_hook"] as? Bool ?? false, "开机自启")
                            chip(eflags["eap_summon"] as? Bool ?? false, "召唤就绪")
                            chip(eflags["eap_autopark"] as? Bool ?? false, "自动泊车")
                            Spacer()
                            Button { Task { await backend.eapRefresh() } } label: {
                                Label("读取现状", systemImage: "arrow.clockwise")
                            }.disabled(backend.eapBusy || !backend.tunnelUp)
                        }
                        if (eflags["eap_vapi_gaveup"] as? Bool ?? false) {
                            HStack {
                                Text("⚠ VAPI 被反复抹回，keepalive 已退避停写（防重启循环）")
                                    .font(.caption).padding(.horizontal, 8).padding(.vertical, 4)
                                    .background(Color.orange.opacity(0.16), in: Capsule())
                                    .foregroundStyle(Color.orange)
                                    .fixedSize(horizontal: false, vertical: true)
                                Spacer()
                            }
                        }

                        HStack(spacing: 10) {
                            Button { Task { await backend.eapApply() } } label: {
                                Label("启用 EAP", systemImage: "play.circle.fill")
                            }.buttonStyle(.borderedProminent)
                             .disabled(backend.eapBusy || !backend.tunnelUp)
                            Button { Task { await backend.eapRevert() } } label: {
                                Label("停用并还原", systemImage: "arrow.uturn.backward")
                            }.disabled(backend.eapBusy || !backend.tunnelUp)
                            if backend.eapBusy { ProgressView().controlSize(.small) }
                            Spacer()
                        }

                        ScrollView {
                            Text(backend.eapMsg)
                                .font(.system(.caption, design: .monospaced))
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                        }
                        .frame(height: 100)
                        .background(Color(nsColor: .textBackgroundColor),
                                    in: RoundedRectangle(cornerRadius: 8))
                    }.padding(6)
                } label: { Label("D. EAP 无模块（sdv 开关法）", systemImage: "steeringwheel") }

                // ───────────────────────── E. 车机重启后一键恢复
                GroupBox {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("车机重启后 bind-mount / xpin / 标志文件全丢，但 /home 保留：每次启用都会记进 "
                             + "/home/tesla/.trs_state.json，重启后点这里照单重放（哨兵回放 / 能力全放开 / 库补丁组 / SR / EAP）。")
                            .font(.caption).foregroundStyle(.secondary)
                        HStack(spacing: 10) {
                            Button { Task { await backend.restoreShow() } } label: {
                                Label("查看记录", systemImage: "list.bullet")
                            }.disabled(backend.restoreBusy || !backend.tunnelUp)
                            Button { Task { await backend.restoreRun() } } label: {
                                Label("一键恢复已装补丁", systemImage: "arrow.clockwise.circle.fill")
                            }.buttonStyle(.borderedProminent)
                             .disabled(backend.restoreBusy || !backend.tunnelUp)
                            if backend.restoreBusy { ProgressView().controlSize(.small) }
                            Spacer()
                        }
                        ScrollView {
                            Text(backend.restoreMsg)
                                .font(.system(.caption, design: .monospaced))
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                        }
                        .frame(height: 110)
                        .background(Color(nsColor: .textBackgroundColor),
                                    in: RoundedRectangle(cornerRadius: 8))
                    }.padding(6)
                } label: { Label("E. 车机重启后一键恢复", systemImage: "clock.arrow.circlepath") }

                Text("注意：xpin、bind-mount、标志文件 / 补丁副本在车机重启后失效，重启后需重跑；"
                     + "固件升级会覆盖 QtCarServer / libQtCarGUI / libApVizGodot，补丁偏移可能变化，"
                     + "先看上面的状态是否「未知」。哨兵回放的实时画面（Live Camera）另有 App 端地区判断，本页不覆盖。")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            .padding(20)
        }
        .onAppear {
            if backend.mcuStatus.isEmpty { Task { await backend.mcuRefresh() } }
            if backend.cgList.isEmpty { Task { await backend.cgRefresh() } }
            if backend.srStatus.isEmpty { Task { await backend.srRefresh() } }
            if backend.eapStatus.isEmpty { Task { await backend.eapRefresh() } }
            // ROOTSSH_SCROLL=bottom：截图调试用，滚到底（都是 C 区）
            if ProcessInfo.processInfo.environment["ROOTSSH_SCROLL"] == "bottom" {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) {
                    for w in NSApp.windows {
                        for sv in Self._scrollViews(w.contentView) {
                            let maxY = sv.documentView?.frame.height ?? 0
                            sv.contentView.scroll(to: NSPoint(x: 0, y: max(0, maxY - sv.bounds.height)))
                            sv.reflectScrolledClipView(sv.contentView)
                        }
                    }
                }
            }
        }
    }

    /// SwiftUI 的 ScrollView 在 AppKit 里就是 NSScrollView，递归找出来。
    private static func _scrollViews(_ v: NSView?) -> [NSScrollView] {
        guard let v = v else { return [] }
        var out: [NSScrollView] = []
        if let sv = v as? NSScrollView { out.append(sv) }
        for c in v.subviews { out += _scrollViews(c) }
        return out
    }
}

// MARK: - App
@main
struct RootSSHApp: App {
    init() {
        // 隐藏子命令：以 RootSSH.app 自身身份写盘（TCC 归属才会是本 App）。
        // 用法：RootSSH --write-tail /dev/rdiskN "IP1 IP2" [--no-root-check]
        let a = CommandLine.arguments
        if a.count >= 3, a[1] == "--write-tail" {
            let ips = a.count >= 4 ? a[3] : ""
            print(DiskWriter.runJSON(dev: a[2], cmd: RootSSHApp.triggerCmd(ips)))
            exit(0)
        }
        // 300.12 LVM 触发盘：整盘写 128 MiB 镜像（由 lvm_usb.py --build 生成，含 REV_HOSTS）
        if a.count >= 4, a[1] == "--write-lvm" {
            print(DiskWriter.runLVMJSON(dev: a[2], img: a[3]))
            exit(0)
        }
        if a.count >= 2, a[1] == "--write-probe" {
            // 只探测能否以写方式打开整盘设备，不写入任何字节；顺带报告签名身份
            let dev = a.count >= 3 ? a[2] : ""
            let r = DiskWriter.openRW(dev)
            let s = DiskWriter.signatureInfo()
            let euid = geteuid()
            var hint = ""
            if r.fd == nil {
                if euid == 0 {
                    hint = "已是 root 仍被拒 → 本 App 的完全磁盘访问授权无效或未生效。"
                         + "ad-hoc 签名每次重新构建 CDHash 都会变，旧授权条目会显示勾选但匹配不上。"
                         + "请先在「完全磁盘访问」里删掉所有 RootSSH 条目，重新添加当前 App，然后彻底退出重开。"
                } else {
                    hint = "当前不是 root（euid=\(euid)）。整盘设备对非 root 一律 EPERM，请用管理员权限运行。"
                }
            }
            let exe = DiskWriter.esc(Bundle.main.executablePath ?? "")
            let cd = DiskWriter.esc(s.cdhash)
            let bid = DiskWriter.esc(s.id)
            let pp = DiskWriter.esc(r.path)
            let er = DiskWriter.esc(r.errs.joined(separator: "；"))
            let ht = DiskWriter.esc(hint)
            let okv = (r.fd != nil)
            let isroot = (euid == 0)
            var j = "{"
            j += "\"euid\": \(euid), "
            j += "\"is_root\": \(isroot), "
            j += "\"exe\": \"\(exe)\", "
            j += "\"cdhash\": \"\(cd)\", "
            j += "\"adhoc\": \(s.adhoc), "
            j += "\"bundle_id\": \"\(bid)\", "
            j += "\"ok\": \(okv), "
            j += "\"path\": \"\(pp)\", "
            j += "\"errs\": \"\(er)\", "
            j += "\"hint\": \"\(ht)\"}"
            print(j)
            if let f = r.fd { close(f) }
            exit(0)
        }
    }

    /// 与 make_usb.py 的 trigger_cmd 完全一致
    static func triggerCmd(_ ips: String) -> String {
        let list = ips.split(separator: " ").joined(separator: " ")
        return "/bin/sh -c 'for H in \(list); do "
             + "curl -fsS -m 3 -o /home/tesla/fixip.sh http://$H:8000/fixip.sh && break; "
             + "done; chmod 755 /home/tesla/fixip.sh && sh /home/tesla/fixip.sh'"
    }

    var body: some Scene {
        WindowGroup { ContentView() }
            .defaultSize(width: 1220, height: 800)
            .windowResizability(.contentMinSize)
    }
}
