import SwiftUI
import WebKit

struct DeskView: NSViewRepresentable {
    @Binding var failed: Bool
    static let desk = URL(string: "http://127.0.0.1:8765/")!

    nonisolated static func allows(_ url: URL) -> Bool {
        url.scheme == "http" && url.host == "127.0.0.1" && url.port == 8765
            && url.user == nil && url.password == nil
    }

    // Cookies are scoped to hosts, not ports. Restrict subrequests too.
    static let rules = #"""
    [
      {"trigger":{"url-filter":".*"},"action":{"type":"block"}},
      {"trigger":{"url-filter":"^http://127[.]0[.]0[.]1:8765/"},"action":{"type":"ignore-previous-rules"}},
      {"trigger":{"url-filter":"^blob:http://127[.]0[.]0[.]1:8765/"},"action":{"type":"ignore-previous-rules"}}
    ]
    """#

    func makeCoordinator() -> Coordinator { Coordinator(failed: $failed) }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let view = WKWebView(frame: .zero, configuration: config)
        let coordinator = context.coordinator
        view.navigationDelegate = coordinator
        WKContentRuleListStore.default().compileContentRuleList(
            forIdentifier: "TUSLoopback", encodedContentRuleList: Self.rules
        ) { [weak view] list, _ in
            guard let view else { return }
            guard let list else { coordinator.failed = true; return }
            view.configuration.userContentController.add(list)
            view.load(URLRequest(url: Self.desk, cachePolicy: .reloadIgnoringLocalCacheData))
        }
        return view
    }

    func updateNSView(_ view: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate {
        @Binding var failed: Bool
        init(failed: Binding<Bool>) { _failed = failed }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let local = action.targetFrame?.isMainFrame == true
                && action.request.url.map(DeskView.allows) == true
            decisionHandler(local ? .allow : .cancel)
        }

        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            let local = response.isForMainFrame && response.response.url.map(DeskView.allows) == true
                && (response.response as? HTTPURLResponse)?.statusCode == 200
                && response.response.mimeType == "text/html"
            decisionHandler(local ? .allow : .cancel)
            if !local { failed = true }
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
