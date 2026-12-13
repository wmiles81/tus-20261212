import SwiftUI
import WebKit

struct DeskView: NSViewRepresentable {
    @Binding var failed: Bool
    let origin: URL
    nonisolated static let desk = URL(string: "http://127.0.0.1:8765/")!

    nonisolated static func allows(_ url: URL) -> Bool {
        url.scheme == "http" && url.host == "127.0.0.1" && url.port == 8765
            && url.user == nil && url.password == nil
    }

    // Match the service's DNS-only configuration. Never interpret pasted text as a search or path.
    nonisolated static func privateOrigin(_ text: String) -> URL? {
        let pattern = #"\Ahttps://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::[1-9][0-9]{0,4})?/?\z"#
        guard text.count <= 268, text.range(of: pattern, options: .regularExpression) != nil,
              let url = URL(string: text), let host = url.host, host.count <= 253,
              !host.hasSuffix(".localhost"), (1...65535).contains(url.port ?? 443) else { return nil }
        let port = url.port ?? 443
        return URL(string: "https://" + host + (port == 443 ? "" : ":\(port)") + "/")
    }

    nonisolated static func allows(_ url: URL, enrolledOrigin: URL) -> Bool {
        guard let approved = privateOrigin(enrolledOrigin.absoluteString) else { return false }
        return url.scheme == "https" && url.host == approved.host && (url.port ?? 443) == (approved.port ?? 443)
            && url.user == nil && url.password == nil
    }

    // Cookies are scoped to hosts, not ports. Restrict subrequests too.
    nonisolated static func rules(for origin: URL) -> String? {
        guard origin == desk || privateOrigin(origin.absoluteString) == origin else { return nil }
        let prefix = origin.absoluteString.replacingOccurrences(of: ".", with: "[.]")
        return """
        [
          {"trigger":{"url-filter":".*"},"action":{"type":"block"}},
          {"trigger":{"url-filter":"^\(prefix)"},"action":{"type":"ignore-previous-rules"}},
          {"trigger":{"url-filter":"^blob:\(prefix)"},"action":{"type":"ignore-previous-rules"}}
        ]
        """
    }

    func makeCoordinator() -> Coordinator { Coordinator(failed: $failed, origin: origin) }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let view = WKWebView(frame: .zero, configuration: config)
        context.coordinator.load(view)
        return view
    }

    func updateNSView(_ view: WKWebView, context: Context) {}

    class Coordinator: NSObject, WKNavigationDelegate {
        @Binding var failed: Bool
        let origin: URL
        init(failed: Binding<Bool>, origin: URL) {
            _failed = failed
            self.origin = origin
        }

        func load(_ view: WKWebView) {
            view.navigationDelegate = self
            guard let rules = DeskView.rules(for: origin) else { failed = true; return }
            WKContentRuleListStore.default().compileContentRuleList(
                forIdentifier: "TUSDesk", encodedContentRuleList: rules
            ) { [weak view, weak self] list, _ in
                guard let view, let self else { return }
                guard let list else { self.failed = true; return }
                view.configuration.userContentController.add(list)
                view.load(URLRequest(url: self.origin, cachePolicy: .reloadIgnoringLocalCacheData))
            }
        }

        private func permits(_ url: URL) -> Bool {
            origin == DeskView.desk ? DeskView.allows(url) : DeskView.allows(url, enrolledOrigin: origin)
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let allowed = action.targetFrame?.isMainFrame == true && action.request.url.map(permits) == true
            decisionHandler(allowed ? .allow : .cancel)
            if !allowed && action.targetFrame?.isMainFrame == true { failed = true }
        }

        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            let allowed = response.isForMainFrame && response.response.url.map(permits) == true
                && (response.response as? HTTPURLResponse)?.statusCode == 200
                && response.response.mimeType == "text/html"
            decisionHandler(allowed ? .allow : .cancel)
            if !allowed { failed = true }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                     withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { failed = true }
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { failed = true }
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { failed = true }
    }
}
