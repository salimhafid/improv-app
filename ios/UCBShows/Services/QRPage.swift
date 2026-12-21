import WebKit

/// The page a ticket's QR is rendered from. The SVG is markup saved from UCB's
/// site, so nothing in it may run or reach the network: scripts are off, the
/// content policy blocks every load but inline styles and embedded images, and
/// no website data is shared or kept.
enum QRPage {
    @MainActor
    static func configuration() -> WKWebViewConfiguration {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()
        cfg.defaultWebpagePreferences.allowsContentJavaScript = false
        return cfg
    }

    /// Wrap raw `<svg>…</svg>` markup in a minimal white card so any scanner
    /// sees maximum contrast regardless of the app's theme.
    static func html(for svg: String) -> String {
        """
        <!doctype html><html><head>
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <style>html,body{margin:0;height:100%;background:#fff}
        .wrap{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;padding:3%}
        .wrap svg{width:100%;height:100%;display:block}</style></head>
        <body><div class="wrap">\(svg)</div></body></html>
        """
    }
}
