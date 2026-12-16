import AppKit
import Foundation
import WebKit

@MainActor
final class BrainHUDDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate {
    private var window: NSWindow?
    private var webView: WKWebView?
    private var serverProcess: Process?
    private let port: UInt16 = 8795
    private var lastPowerMode: String = ""

    func applicationDidFinishLaunching(_ notification: Notification) {
        ensureServerRunning()

        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let w = min(1280.0, screen.width * 0.86)
        let h = min(780.0, screen.height * 0.86)
        let frame = NSRect(x: screen.midX - w / 2, y: screen.midY - h / 2, width: w, height: h)

        let win = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        win.title = "ZEROUONE // NEURAL HUD"
        win.titleVisibility = .hidden
        win.titlebarAppearsTransparent = true
        win.backgroundColor = NSColor(red: 0.016, green: 0.020, blue: 0.039, alpha: 1.0)
        win.appearance = NSAppearance(named: .darkAqua)
        win.minSize = NSSize(width: 420, height: 540)
        win.delegate = self

        let cfg = WKWebViewConfiguration()
        let wv = WKWebView(frame: win.contentView?.bounds ?? frame, configuration: cfg)
        wv.autoresizingMask = [.width, .height]
        wv.navigationDelegate = self
        wv.setValue(false, forKey: "drawsBackground")
        win.contentView = wv
        win.makeKeyAndOrderFront(nil)

        self.window = win
        self.webView = wv
        NSApp.activate(ignoringOtherApps: true)

        loadWhenReady(attempts: 25)
    }

    private func loadWhenReady(attempts: Int) {
        if isPortOpen(port) {
            if let url = URL(string: "http://127.0.0.1:\(port)/") {
                webView?.load(URLRequest(url: url))
            }
            return
        }
        guard attempts > 0 else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { [weak self] in
            self?.loadWhenReady(attempts: attempts - 1)
        }
    }

    private func syncPowerMode(force: Bool = false) {
        let mode: String
        if let win = window, !win.isMiniaturized, win.occlusionState.contains(.visible) {
            mode = NSApp.isActive ? "active" : "bg"
        } else {
            mode = "paused"
        }
        if !force && mode == lastPowerMode { return }
        lastPowerMode = mode
        let js = "window.__hudSetPowerMode && window.__hudSetPowerMode('\(mode)');"
        webView?.evaluateJavaScript(js, completionHandler: nil)
    }

    func windowDidChangeOcclusionState(_ notification: Notification) {
        syncPowerMode()
    }

    func windowDidMiniaturize(_ notification: Notification) {
        syncPowerMode()
    }

    func windowDidDeminiaturize(_ notification: Notification) {
        syncPowerMode()
    }

    func applicationDidResignActive(_ notification: Notification) {
        syncPowerMode()
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        syncPowerMode()
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        syncPowerMode(force: true)
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let proc = serverProcess, proc.isRunning {
            proc.terminate()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    private func isPortOpen(_ port: UInt16) -> Bool {
        let sock = socket(AF_INET, SOCK_STREAM, 0)
        guard sock >= 0 else { return false }
        defer { close(sock) }
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        inet_pton(AF_INET, "127.0.0.1", &addr.sin_addr)
        let res = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(sock, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return res == 0
    }

    private func ensureServerRunning() {
        if isPortOpen(port) { return }
        let base = "\(NSHomeDirectory())/Автоматизация/agent-hud"
        let py = "\(NSHomeDirectory())/Автоматизация/serato-cues/.venv/bin/python"
        let script = "\(base)/hud_server.py"
        let logDir = "\(base)/logs"
        try? FileManager.default.createDirectory(atPath: logDir, withIntermediateDirectories: true)
        let logPath = "\(logDir)/hud.log"
        if !FileManager.default.fileExists(atPath: logPath) {
            FileManager.default.createFile(atPath: logPath, contents: nil)
        }
        let fh = FileHandle(forWritingAtPath: logPath)
        _ = try? fh?.seekToEnd()

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: py)
        let ppid = String(ProcessInfo.processInfo.processIdentifier)
        proc.arguments = [script, "--port", "\(port)", "--parent-pid", ppid]
        proc.currentDirectoryURL = URL(fileURLWithPath: base)
        proc.standardOutput = fh
        proc.standardError = fh
        try? proc.run()
        self.serverProcess = proc
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let delegate = BrainHUDDelegate()
    app.delegate = delegate
    app.run()
}
