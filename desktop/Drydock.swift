// A window around the office, and the process that serves it.
//
// This is a wrapper and nothing more. It does not reimplement any part of
// drydock: it finds the `drydock` on this machine, starts `drydock app` on
// a free port, waits for it to answer, and shows it in a WKWebView. Quit
// the window and the server it started goes with it.
//
// Two decisions worth knowing about.
//
// It is deliberately NOT App-Sandboxed. drydock proves its filesystem
// boundary by running `sandbox-exec` itself, and a sandboxed app cannot
// do that - the boundary would be silently lost, which is the one thing
// this product must not do quietly. It also has to read whatever git
// repository somebody points it at, and a sandboxed app can only reach
// what it is granted. So the bundle carries no App Sandbox entitlement
// and runs with the permissions of the person who launched it, the same
// as the command line does.
//
// And it starts the backend rather than bundling one. Whatever `drydock`
// is installed is the one that runs, so upgrading drydock upgrades this,
// and there is never a second copy of the engine that drifts from the
// first.

import AppKit
import WebKit

final class Backend {
    private var task: Process?
    let port: Int

    init() {
        // A port the operating system says is free, asked for by binding
        // zero and reading back what we got. Fixed ports collide with
        // whatever else somebody is running.
        var chosen = 8400
        let probe = socket(AF_INET, SOCK_STREAM, 0)
        if probe >= 0 {
            var addr = sockaddr_in()
            addr.sin_family = sa_family_t(AF_INET)
            addr.sin_port = 0
            addr.sin_addr.s_addr = inet_addr("127.0.0.1")
            let size = socklen_t(MemoryLayout<sockaddr_in>.size)
            let bound = withUnsafePointer(to: &addr) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(probe, $0, size) }
            }
            if bound == 0 {
                var out = sockaddr_in()
                var outSize = socklen_t(MemoryLayout<sockaddr_in>.size)
                let got = withUnsafeMutablePointer(to: &out) {
                    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                        getsockname(probe, $0, &outSize)
                    }
                }
                if got == 0 { chosen = Int(UInt16(bigEndian: out.sin_port)) }
            }
            close(probe)
        }
        port = chosen
    }

    /// The Python and the package directory inside this bundle, if this
    /// is the self-contained build.
    ///
    /// Started as `python3.13 launch.py ...` with PYTHONPATH set, rather
    /// than through a console script. A console script carries an
    /// absolute shebang and a virtual environment's `bin/python` is an
    /// absolute symlink, so either of those works where the bundle was
    /// built and nowhere else - measured, on the first copy.
    static func bundled() -> (python: String, lib: String, launch: String)? {
        guard let resources = Bundle.main.resourceURL?.path else { return nil }
        let python = "\(resources)/python/bin/python3.13"
        let lib = "\(resources)/lib"
        let launch = "\(resources)/launch.py"
        let files = FileManager.default
        guard files.isExecutableFile(atPath: python),
              files.fileExists(atPath: lib),
              files.fileExists(atPath: launch) else { return nil }
        return (python, lib, launch)
    }

    /// Where `drydock` is, or nil. PATH first, because somebody who
    /// installed it with uv has it there; then the two places uv and
    /// Homebrew put things, because a GUI application does not inherit
    /// the PATH a login shell builds.
    static func find() -> String? {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let places = [
            "\(home)/.local/bin/drydock",
            "/opt/homebrew/bin/drydock",
            "/usr/local/bin/drydock",
        ]
        for path in places where FileManager.default.isExecutableFile(atPath: path) {
            return path
        }
        // PATH last and read through a login shell, so it sees what a
        // terminal would.
        let shell = Process()
        shell.executableURL = URL(fileURLWithPath: "/bin/zsh")
        shell.arguments = ["-lc", "command -v drydock"]
        let pipe = Pipe()
        shell.standardOutput = pipe
        shell.standardError = Pipe()
        try? shell.run()
        shell.waitUntilExit()
        let said = String(
            data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8
        )?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return said.isEmpty ? nil : said
    }

    func start(_ binary: String) {
        let run = Process()
        // `--quit-with` so the server ends if this app is force quit or
        // crashes, when `applicationWillTerminate` never runs. Stopping it
        // on the way out is still done below; this is the other half.
        let serve = [
            "app", "--port", String(port),
            "--quit-with", String(ProcessInfo.processInfo.processIdentifier),
        ]
        if let inside = Backend.bundled() {
            run.executableURL = URL(fileURLWithPath: inside.python)
            run.arguments = [inside.launch] + serve
            var env = ProcessInfo.processInfo.environment
            env["PYTHONPATH"] = inside.lib
            // Nothing in the bundle should be shadowed by whatever the
            // person has in their own environment.
            env.removeValue(forKey: "PYTHONHOME")
            run.environment = env
        } else {
            run.executableURL = URL(fileURLWithPath: binary)
            run.arguments = serve
        }
        // Its own session, so a crash here does not leave a server with
        // nothing in front of it.
        run.standardOutput = FileHandle.nullDevice
        run.standardError = FileHandle.nullDevice
        try? run.run()
        task = run
    }

    func stop() {
        guard let task, task.isRunning else { return }
        task.terminate()
        // Give it a moment to close its socket before the app goes.
        for _ in 0..<20 where task.isRunning { usleep(100_000) }
        if task.isRunning { kill(task.processIdentifier, SIGKILL) }
    }

    /// Whether the office is answering yet.
    func answering() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/") else { return false }
        var request = URLRequest(url: url)
        request.timeoutInterval = 1
        var ok = false
        let done = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: request) { _, response, _ in
            ok = (response as? HTTPURLResponse)?.statusCode == 200
            done.signal()
        }.resume()
        _ = done.wait(timeout: .now() + 2)
        return ok
    }
}

final class Delegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let backend = Backend()

    func applicationDidFinishLaunching(_ note: Notification) {
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false
        )
        window.title = "Drydock"
        window.center()
        window.setFrameAutosaveName("DrydockWindow")

        web = WKWebView(frame: window.contentView!.bounds)
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        window.contentView!.addSubview(web)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        // The bundled runtime first: a self-contained build should not
        // quietly use somebody's checkout because it happens to be on
        // PATH, and a thin build has nothing of its own to use.
        let binary = Backend.bundled()?.python ?? Backend.find()
        guard let binary else {
            show(missing: nil)
            return
        }
        show(waiting: true)
        backend.start(binary)

        // Poll off the main thread so the window paints while it waits.
        DispatchQueue.global().async { [weak self] in
            guard let self else { return }
            for _ in 0..<60 {
                if self.backend.answering() {
                    DispatchQueue.main.async {
                        self.web.load(URLRequest(
                            url: URL(string: "http://127.0.0.1:\(self.backend.port)/")!
                        ))
                    }
                    return
                }
                Thread.sleep(forTimeInterval: 0.5)
            }
            DispatchQueue.main.async { self.show(missing: binary) }
        }
    }

    /// The server is this application's, so it goes when the window does.
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ note: Notification) {
        backend.stop()
    }

    private func page(_ body: String) {
        web.loadHTMLString("""
        <html><head><meta charset="utf-8"><style>
        :root { color-scheme: light dark }
        body { font: 14px/1.6 -apple-system, system-ui, sans-serif;
               margin: 0; display: grid; place-items: center; height: 100vh;
               padding: 32px; text-align: center }
        .card { max-width: 520px }
        h1 { font-size: 19px; margin: 0 0 10px }
        code { user-select: all; background: rgba(127,127,127,.16);
               padding: 2px 6px; border-radius: 5px }
        p { opacity: .8 }
        </style></head><body><div class="card">\(body)</div></body></html>
        """, baseURL: nil)
    }

    private func show(waiting: Bool) {
        page("<h1>Starting drydock…</h1><p>This takes a moment the first time.</p>")
    }

    private func show(missing binary: String?) {
        if binary == nil {
            page("""
            <h1>drydock is not installed yet</h1>
            <p>This window is a wrapper around drydock's office. Install the
            command line first, then open this again.</p>
            <p><code>uv tool install git+https://github.com/gyetisken/drydock</code></p>
            """)
        } else {
            page("""
            <h1>drydock did not start</h1>
            <p>Found it at <code>\(binary!)</code> but the office never
            answered on port \(backend.port).</p>
            <p>Run <code>drydock doctor</code> in a terminal to see what this
            machine is missing.</p>
            """)
        }
    }
}

let app = NSApplication.shared
let delegate = Delegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
