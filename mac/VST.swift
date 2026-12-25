// VST – Fenster-Programm: startet den Server in ~/video-tr und zeigt ihn in einem eigenen Fenster.
// Bauen und installieren: bash ~/video-tr/mac/bauen.sh
import Cocoa
import WebKit
import UniformTypeIdentifiers

// ---------- Texte: [Deutsch, Türkisch, Englisch] ----------
let sprachen = ["de", "tr", "en"]
var sprache = UserDefaults.standard.string(forKey: "sprache")
    ?? Locale.preferredLanguages.map { String($0.prefix(2)) }.first { sprachen.contains($0) } ?? "de"
let texte: [String: [String]] = [
    "startet": ["Die App wird gestartet …", "Uygulama başlatılıyor …", "The app is starting …"],
    "fehlt": ["Die App ist in diesem Benutzerkonto noch nicht eingerichtet.", "Uygulama bu kullanıcı hesabında henüz kurulmamış.", "The app is not set up in this user account yet."],
    "fehltInfo": ["Bitte zuerst die Installation ausführen. Erwartet wird der Ordner ", "Lütfen önce kurulumu çalıştır. Beklenen klasör: ", "Please run the installation first. Expected folder: "],
    "startFehler": ["Die App konnte nicht starten.", "Uygulama başlatılamadı.", "The app could not start."],
    "mehrDazu": ["Mehr dazu steht in ", "Ayrıntılar burada: ", "Find out more in "],
    "speichernFehler": ["Das Speichern hat nicht geklappt.", "Kaydetme başarısız oldu.", "Saving didn't work."],
    "arbeit": ["Es wird gerade ein Video bearbeitet.", "Şu anda bir video işleniyor.", "A video is being processed right now."],
    "arbeitInfo": ["Die Arbeit kann ohne Fenster weiterlaufen. Beim nächsten Öffnen siehst du den Stand.", "İşlem pencere olmadan da devam edebilir. Bir sonraki açılışta durumu görürsün.", "The work can continue without a window. You'll see the progress the next time you open the app."],
    "weiter": ["Im Hintergrund weiterarbeiten", "Arka planda devam et", "Keep working in the background"],
    "stopp": ["Arbeit abbrechen und beenden", "İşlemi iptal et ve kapat", "Cancel the work and quit"],
    "abbrechen": ["Abbrechen", "Vazgeç", "Cancel"], "ok": ["OK", "Tamam", "OK"],
    "ueber": ["Über VST", "VST Hakkında", "About VST"],
    "ausblenden": ["VST ausblenden", "VST'yi Gizle", "Hide VST"],
    "beenden": ["VST beenden", "VST'den Çık", "Quit VST"],
    "bearbeiten": ["Bearbeiten", "Düzen", "Edit"],
    "rueckgaengig": ["Widerrufen", "Geri Al", "Undo"], "wiederholen": ["Wiederholen", "Yinele", "Redo"],
    "ausschneiden": ["Ausschneiden", "Kes", "Cut"], "kopieren": ["Kopieren", "Kopyala", "Copy"],
    "einsetzen": ["Einsetzen", "Yapıştır", "Paste"], "alles": ["Alles auswählen", "Tümünü Seç", "Select All"],
    "darstellung": ["Darstellung", "Görünüm", "View"], "neuLaden": ["Neu laden", "Yeniden Yükle", "Reload"],
    "vollbild": ["Vollbild ein/aus", "Tam Ekranı Aç/Kapat", "Toggle Full Screen"],
    "fenster": ["Fenster", "Pencere", "Window"], "minimieren": ["Im Dock ablegen", "Küçült", "Minimize"],
    "schliessen": ["Schließen", "Kapat", "Close"],
]
func t(_ key: String) -> String { texte[key]![sprachen.firstIndex(of: sprache) ?? 0] }

// ---------- Ordner und Adresse (Port je Benutzer wie in common.py) ----------
let umgebung = ProcessInfo.processInfo.environment
// bauen.sh traegt den Ordner ein, in dem es liegt
let root = (Bundle.main.object(forInfoDictionaryKey: "VSTOrdner") as? String).map { URL(fileURLWithPath: $0) }
    ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("video-tr")
let port = Int(umgebung["VIDEOTR_PORT"] ?? "") ?? 8765 + max(Int(getuid()) - 501, 0) % 1000
let adresse = URL(string: "http://127.0.0.1:\(port)/")!

final class App: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate,
                 WKDownloadDelegate, WKScriptMessageHandler {
    var fenster: NSWindow!, web: WKWebView!
    var ziele: [ObjectIdentifier: URL] = [:]
    var fertig = false, fragt = false
    let netz: URLSession = { let c = URLSessionConfiguration.ephemeral
        c.connectionProxyDictionary = [:]; c.timeoutIntervalForRequest = 5; return URLSession(configuration: c) }()

    // ---- Start
    func applicationDidFinishLaunching(_ n: Notification) {
        menue()
        let c = WKWebViewConfiguration()
        c.preferences.isElementFullscreenEnabled = true
        c.userContentController.add(self, name: "beendet")
        c.userContentController.add(self, name: "sprache")
        c.userContentController.addUserScript(WKUserScript(source: """
            (() => { const f = window.fetch; window.fetch = async (...a) => { const r = await f(...a);
              if (String(a[0]).endsWith('/api/quit') && r.ok) webkit.messageHandlers.beendet.postMessage(1);
              return r; };
              const s = () => webkit.messageHandlers.sprache.postMessage(document.documentElement.lang);
              new MutationObserver(s).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
              addEventListener('DOMContentLoaded', s); })();
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1280, height: 860), configuration: c)
        web.navigationDelegate = self; web.uiDelegate = self
        fenster = NSWindow(contentRect: web.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                           backing: .buffered, defer: false)
        fenster.title = "VST"; fenster.contentView = web; fenster.delegate = self
        fenster.isReleasedWhenClosed = false; fenster.minSize = NSSize(width: 640, height: 480)
        fenster.center(); fenster.setFrameAutosaveName("fenster")
        fenster.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        web.loadHTMLString("<meta charset=utf-8><meta name=color-scheme content='light dark'><body style='font:17px system-ui;display:grid;place-items:center;height:95vh'>" + t("startet"), baseURL: nil)
        Task { await starten() }
    }

    func lebt() async -> Bool {
        guard let (d, _) = try? await netz.data(from: adresse.appendingPathComponent("api/ping")) else { return false }
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any])?["app"] as? String == "video-tr"
    }

    @MainActor func starten() async {
        if !(await lebt()) {
            let python = root.appendingPathComponent("env-app/bin/python")
            guard FileManager.default.isExecutableFile(atPath: python.path) else {
                return ende(t("fehlt"), t("fehltInfo") + root.path) }
            let log = root.appendingPathComponent("app.log")
            FileManager.default.createFile(atPath: log.path, contents: nil)
            let p = Process()
            p.executableURL = python; p.arguments = ["server.py"]
            p.currentDirectoryURL = root.appendingPathComponent("app")
            p.environment = umgebung.merging(["PYTHONUTF8": "1"]) { $1 }
            p.standardInput = FileHandle.nullDevice
            let h = (try? FileHandle(forWritingTo: log)) ?? .nullDevice
            p.standardOutput = h; p.standardError = h
            do { try p.run() } catch { return ende(t("startFehler"), error.localizedDescription) }
            var da = false
            for _ in 0..<240 where !da {
                try? await Task.sleep(nanoseconds: 250_000_000)
                da = await lebt()
                if !da && !p.isRunning { break }
            }
            guard da else { return ende(t("startFehler"), t("mehrDazu") + log.path) }
        }
        web.load(URLRequest(url: adresse))
    }

    func ende(_ text: String, _ info: String) {
        _ = frage(text, info, [t("ok")], .critical); fertig = true; NSApp.terminate(nil)
    }

    /// Zeigt einen Dialog und gibt die Nummer des gedrueckten Knopfs zurueck.
    func frage(_ text: String, _ info: String, _ knoepfe: [String], _ art: NSAlert.Style = .informational) -> Int {
        let a = NSAlert(); a.alertStyle = art; a.messageText = text; a.informativeText = info
        knoepfe.forEach { a.addButton(withTitle: $0) }
        if knoepfe.count > 1 { a.buttons.last!.keyEquivalent = "\u{1b}" }
        return a.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
    }

    // ---- Beenden
    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }
    func windowShouldClose(_ w: NSWindow) -> Bool { NSApp.terminate(nil); return false }
    func applicationShouldTerminate(_ s: NSApplication) -> NSApplication.TerminateReply {
        if fertig { return .terminateNow }
        if fragt { return .terminateCancel }
        fragt = true
        Task { @MainActor in
            let ja = await darfBeenden()
            fragt = false; if ja { fertig = true; NSApp.terminate(nil) }
        }
        return .terminateCancel
    }

    @MainActor func darfBeenden() async -> Bool {
        _ = try? await web.callAsyncJavaScript("if (typeof flush === 'function') await flush()", contentWorld: .page)
        guard let (d, _) = try? await netz.data(from: adresse.appendingPathComponent("api/projects")) else { return true }
        let liste = (try? JSONSerialization.jsonObject(with: d)) as? [[String: Any]] ?? []
        if liste.contains(where: { ["wartet", "laeuft", "upload"].contains($0["status"] as? String ?? "") }) {
            switch frage(t("arbeit"), t("arbeitInfo"), [t("weiter"), t("stopp"), t("abbrechen")]) {
            case 0: return true            // Server laeuft ohne Fenster weiter
            case 1: break
            default: return false
            }
        }
        var r = URLRequest(url: adresse.appendingPathComponent("api/quit"))
        r.httpMethod = "POST"; r.setValue("1", forHTTPHeaderField: "X-VideoTR")
        _ = try? await netz.data(for: r)
        return true
    }

    // ---- Nachrichten von der Seite
    func userContentController(_ u: WKUserContentController, didReceive m: WKScriptMessage) {
        if m.name == "beendet" { fertig = true; NSApp.terminate(nil) }
        if m.name == "sprache", let s = m.body as? String, sprachen.contains(s), s != sprache || NSApp.mainMenu == nil {
            sprache = s
            UserDefaults.standard.set(s, forKey: "sprache")
            UserDefaults.standard.set([s], forKey: "AppleLanguages")   // Datei-Dialoge, ab dem naechsten Start
            menue()
        }
    }
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
                 completionHandler done: @escaping () -> Void) { _ = frage(m, "", [t("ok")]); done() }
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
                 completionHandler done: @escaping (Bool) -> Void) { done(frage(m, "", [t("ok"), t("abbrechen")]) == 0) }
    func webView(_ w: WKWebView, runOpenPanelWith o: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo,
                 completionHandler done: @escaping ([URL]?) -> Void) {
        let p = NSOpenPanel()
        p.allowsMultipleSelection = o.allowsMultipleSelection; p.canChooseDirectories = false
        p.beginSheetModal(for: fenster) { done($0 == .OK ? p.urls : nil) }
    }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { w.load(URLRequest(url: adresse)) }

    // ---- Links und Downloads
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction,
                 decisionHandler done: @escaping (WKNavigationActionPolicy) -> Void) {
        if a.shouldPerformDownload { return done(.download) }
        if let u = a.request.url, ["http", "https"].contains(u.scheme), u.host != adresse.host {
            if a.navigationType == .linkActivated { NSWorkspace.shared.open(u) }
            return done(.cancel)
        }
        done(.allow)
    }
    func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse,
                 decisionHandler done: @escaping (WKNavigationResponsePolicy) -> Void) {
        let kopf = (r.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        done(kopf.hasPrefix("attachment") || !r.canShowMIMEType ? .download : .allow)
    }
    func webView(_ w: WKWebView, navigationAction a: WKNavigationAction, didBecome d: WKDownload) { d.delegate = self }
    func webView(_ w: WKWebView, navigationResponse r: WKNavigationResponse, didBecome d: WKDownload) { d.delegate = self }
    func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename name: String,
                  completionHandler done: @escaping (URL?) -> Void) {
        let p = NSSavePanel()
        p.nameFieldStringValue = name
        p.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        p.beginSheetModal(for: fenster) { antwort in
            guard antwort == .OK, let u = p.url else { return done(nil) }
            try? FileManager.default.removeItem(at: u)      // Ersetzen wurde im Dialog bestaetigt
            self.ziele[ObjectIdentifier(d)] = u
            done(u)
        }
    }
    func downloadDidFinish(_ d: WKDownload) {
        if let u = ziele.removeValue(forKey: ObjectIdentifier(d)) { NSWorkspace.shared.activateFileViewerSelecting([u]) }
    }
    func download(_ d: WKDownload, didFailWithError e: Error, resumeData: Data?) {
        // Ohne Ziel hat man im Dialog selbst abgebrochen
        if ziele.removeValue(forKey: ObjectIdentifier(d)) != nil {
            _ = frage(t("speichernFehler"), e.localizedDescription, [t("ok")], .warning) }
    }

    // ---- Menue
    @objc func neuLaden() { web.load(URLRequest(url: adresse)) }
    func menue() {
        let haupt = NSMenu()
        func neu(_ titel: String, _ punkte: [(String, String, String)]) -> NSMenu {
            let m = NSMenu(title: titel)
            for (key, aktion, taste) in punkte {
                if key.isEmpty { m.addItem(.separator()); continue }
                let i = m.addItem(withTitle: t(key), action: Selector(aktion), keyEquivalent: taste)
                if aktion == "neuLaden" { i.target = self }
                if aktion == "toggleFullScreen:" { i.keyEquivalentModifierMask = [.command, .control] }
            }
            let i = NSMenuItem(); i.submenu = m; haupt.addItem(i); return m
        }
        _ = neu("VST", [("ueber", "orderFrontStandardAboutPanel:", ""), ("", "", ""), ("ausblenden", "hide:", "h"),
                        ("", "", ""), ("beenden", "terminate:", "q")])
        _ = neu(t("bearbeiten"), [("rueckgaengig", "undo:", "z"), ("wiederholen", "redo:", "Z"), ("", "", ""),
                                  ("ausschneiden", "cut:", "x"), ("kopieren", "copy:", "c"),
                                  ("einsetzen", "paste:", "v"), ("alles", "selectAll:", "a")])
        _ = neu(t("darstellung"), [("neuLaden", "neuLaden", "r"), ("vollbild", "toggleFullScreen:", "f")])
        let f = neu(t("fenster"), [("minimieren", "performMiniaturize:", "m"), ("schliessen", "performClose:", "w")])
        NSApp.mainMenu = haupt; NSApp.windowsMenu = f
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = App()
app.delegate = delegate
app.run()
