import Foundation
import WebKit

/// Markup saved from UCB's page must not run when its QR is rendered.
@MainActor
func testQRPage() async throws {
    let svg = "<svg id='qr' onload=\"document.title = 'ran'\"><path style='fill:#000' d='M0 0h9v9z'/></svg>"

    func ran(_ html: String, _ configuration: WKWebViewConfiguration) async throws -> Bool {
        let web = WKWebView(frame: CGRect(x: 0, y: 0, width: 100, height: 100), configuration: configuration)
        web.loadHTMLString(html, baseURL: nil)
        let deadline = ContinuousClock.now + .seconds(10)
        while ContinuousClock.now < deadline {
            let ready = try? await web.evaluateJavaScript("!!document.querySelector('#qr path') && document.readyState === 'complete'")
            if ready as? Bool == true {
                return try await web.evaluateJavaScript("document.title") as? String == "ran"
            }
            try await Task.sleep(for: .milliseconds(15))
        }
        preconditionFailure("the QR page never loaded")
    }

    let plain = { let c = WKWebViewConfiguration(); c.websiteDataStore = .nonPersistent(); return c }
    let bare = "<!doctype html><html><body>\(svg)</body></html>"
    let control = try await ran(bare, plain())
    precondition(control, "the handler must run in an ordinary page, or this test proves nothing")
    let withScriptsOff = try await ran(bare, QRPage.configuration())
    precondition(!withScriptsOff, "the QR web view ran page script")
    let withPolicy = try await ran(QRPage.html(for: svg), plain())
    precondition(!withPolicy, "the QR page's content policy let a handler run")
    precondition(!QRPage.configuration().websiteDataStore.isPersistent, "the QR web view keeps website data")
}
