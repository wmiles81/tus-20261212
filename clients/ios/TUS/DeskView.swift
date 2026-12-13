import SwiftUI
import WebKit

struct DeskView: View {
    let origin: URL
    @State private var failed = false

    var body: some View {
        if failed {
            ContentUnavailableView {
                Label("Desk unavailable", systemImage: "lock")
            } description: {
                Text("Check the private connection and address. Review history for any unconfirmed action.")
            } actions: {
                Button("Reconnect") { failed = false }
            }
        } else {
            DeskBrowser(origin: origin, failed: $failed)
        }
    }
}

// Return only the status. The page retains both proof and session data.
// A rejection can only uncover a cleared pairing form, never the old workspace.
let refreshScript = """
    // didFinish can precede execution of deferred Desk modules on a cold launch.
    const deadline = performance.now() + 10000;
    while (!document.hidden && typeof window.TUS?.resume !== "function") {
        if (performance.now() >= deadline) return 0;
        await new Promise(resolve => setTimeout(resolve, 50));
    }
    if (document.hidden) return 0;
    await window.TUS.resume(null);
    const proof = localStorage.getItem("tus-proof");
    const response = await fetch("/api/session", {
        headers: proof ? {"X-TUS-Proof": proof} : {},
        mode: "same-origin", credentials: "same-origin", redirect: "error",
        cache: "no-store", signal: AbortSignal.timeout(10000)
    });
    const status = response.status;
    if (document.hidden || document.documentElement.hasAttribute("data-suspended")) return 0;
    if (status === 200 && !document.querySelector("#session").hidden) return status;
    if ((status === 401 || status === 403) && !document.querySelector("#pair").hidden &&
        document.querySelector("#session").hidden && !document.querySelector("#workspace").hasChildNodes())
        return status;
    return 0;
    """

// A native full-screen player can be presented in another window above the Desk.
@MainActor
final class SceneCover {
    private(set) var window: UIWindow?

    func show(over scene: UIWindowScene) {
        if window?.windowScene === scene { return }
        hide()
        let mask = UIWindow(windowScene: scene)
        let controller = UIViewController()
        controller.view.backgroundColor = .systemBackground
        controller.view.accessibilityViewIsModal = true
        controller.view.isAccessibilityElement = true
        controller.view.accessibilityLabel = "Checking Desk access"
        mask.rootViewController = controller
        mask.isOpaque = true
        mask.backgroundColor = .systemBackground
        let highest = scene.windows.map { $0.windowLevel.rawValue }.max() ?? 0
        mask.windowLevel = UIWindow.Level(rawValue: max(highest, UIWindow.Level.alert.rawValue) + 1)
        mask.isHidden = false
        window = mask
    }

    func hide() {
        window?.isHidden = true
        window = nil
    }
}

private struct DeskBrowser: UIViewRepresentable {
    let origin: URL
    @Binding var failed: Bool

    func makeCoordinator() -> Coordinator { Coordinator(origin: origin, failed: $failed) }

    func makeUIView(context: Context) -> UIView {
        let host = UIView()
        let coordinator = context.coordinator
        let web = coordinator.web
        let shield = coordinator.shield
        for child in [web, shield] {
            child.frame = host.bounds
            child.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            host.addSubview(child)
        }
        coordinator.host = host
        coordinator.start()
        return host
    }

    func updateUIView(_ host: UIView, context: Context) {}

    static func dismantleUIView(_ host: UIView, coordinator: Coordinator) {
        coordinator.cover()
        let mask = coordinator.sceneCover
        coordinator.web.closeAllMediaPresentations { mask.hide() }
        coordinator.web.stopLoading()
        NotificationCenter.default.removeObserver(coordinator)
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate {
        let origin: URL
        @Binding var failed: Bool
        let web: WKWebView
        let shield = UIView()
        weak var host: UIView?
        private weak var lastScene: UIWindowScene?
        let sceneCover = SceneCover()
        private var ready = false
        private var generation = 0

        init(origin: URL, failed: Binding<Bool>) {
            self.origin = origin
            _failed = failed
            let config = WKWebViewConfiguration()
            config.websiteDataStore = WKWebsiteDataStore(forIdentifier: profileID(origin))
            config.preferences.javaScriptCanOpenWindowsAutomatically = false
            config.allowsInlineMediaPlayback = true
            config.allowsPictureInPictureMediaPlayback = false
            config.allowsAirPlayForMediaPlayback = false
            web = WKWebView(frame: .zero, configuration: config)
            super.init()
            web.navigationDelegate = self
            web.allowsLinkPreview = false
            shield.backgroundColor = .systemBackground
            shield.isAccessibilityElement = true
            shield.accessibilityLabel = "Checking Desk access"
            let spinner = UIActivityIndicatorView(style: .large)
            spinner.center = CGPoint(x: shield.bounds.midX, y: shield.bounds.midY)
            spinner.autoresizingMask = [.flexibleLeftMargin, .flexibleRightMargin, .flexibleTopMargin, .flexibleBottomMargin]
            shield.addSubview(spinner)
            spinner.startAnimating()
            web.accessibilityElementsHidden = true
            let center = NotificationCenter.default
            center.addObserver(self, selector: #selector(sceneChanged), name: UIScene.willDeactivateNotification, object: nil)
            center.addObserver(self, selector: #selector(sceneChanged), name: UIScene.didActivateNotification, object: nil)
        }

        func start() {
            Task { [weak self, origin] in
                guard let rules = resourceRules(origin) else { self?.failed = true; return }
                do {
                    let list = try await WKContentRuleListStore.default().compileContentRuleList(
                        forIdentifier: profileID(origin).uuidString, encodedContentRuleList: rules)
                    guard let list, let web = self?.web else { self?.failed = true; return }
                    // Coltrane sends no-store for every response. Drop any leftover web caches
                    // before opening the profile, retaining only enrollment and DOM storage.
                    let caches: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache,
                                               WKWebsiteDataTypeFetchCache, WKWebsiteDataTypeServiceWorkerRegistrations]
                    await web.configuration.websiteDataStore.removeData(ofTypes: caches, modifiedSince: .distantPast)
                    guard self != nil else { return }
                    web.configuration.userContentController.add(list)
                    web.load(URLRequest(url: origin, cachePolicy: .reloadIgnoringLocalCacheData))
                } catch { self?.failed = true }
            }
        }

        @objc private func sceneChanged(_ event: Notification) {
            guard let scene = event.object as? UIScene, scene === (host?.window?.windowScene ?? lastScene) else { return }
            if event.name == UIScene.willDeactivateNotification { cover() } else { refresh() }
        }

        private var active: Bool { host?.window?.windowScene?.activationState == .foregroundActive }

        func cover() {
            generation += 1
            if ready, let scene = host?.window?.windowScene ?? lastScene { sceneCover.show(over: scene) }
            shield.isHidden = false
            web.accessibilityElementsHidden = true
            web.isUserInteractionEnabled = false
            web.endEditing(true)
            web.evaluateJavaScript("window.TUS?.suspend()")
            web.closeAllMediaPresentations(completionHandler: nil)
        }

        private func refresh() {
            guard ready, active else { return }
            lastScene = host?.window?.windowScene
            generation += 1
            let attempt = generation
            Task { [weak self, web] in
                // Wait for the native player to exit before checking or revealing any page.
                await web.closeAllMediaPresentations()
                guard self?.generation == attempt, self?.active == true else { return }
                let result = try? await web.callAsyncJavaScript(refreshScript, arguments: [:], in: nil, contentWorld: .page)
                guard let self, attempt == self.generation, self.active else { return }
                let status = result as? Int ?? 0
                guard canReveal(active: self.active, sessionStatus: status) || status == 401 || status == 403 else {
                    self.failed = true
                    return
                }
                self.web.accessibilityElementsHidden = false
                self.web.isUserInteractionEnabled = true
                self.shield.isHidden = true
                self.sceneCover.hide()
            }
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            ready = true
            refresh()
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let safe = action.targetFrame?.isMainFrame == true && action.request.url.map {
                allows($0, origin: origin) && $0.path == "/" && $0.query == nil
            } == true && action.request.httpMethod == "GET"
            decisionHandler(safe ? .allow : .cancel)
            if !safe && action.targetFrame?.isMainFrame == true { failed = true }
        }

        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            let safe = response.isForMainFrame && response.response.url.map {
                allows($0, origin: origin) && $0.path == "/" && $0.query == nil
            } == true && (response.response as? HTTPURLResponse)?.statusCode == 200
                && response.response.mimeType == "text/html"
            decisionHandler(safe ? .allow : .cancel)
            if !safe { failed = true }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            failed = true
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            failed = true
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { failed = true }
    }
}
