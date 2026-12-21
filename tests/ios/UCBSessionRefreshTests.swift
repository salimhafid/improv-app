import Foundation
import WebKit

/// Exercise the shipping navigation gate and classifier inside WebKit. Simulated
/// responses keep these checks offline and give each test its own cookie store.
@MainActor
func testUCBSessionRefresh() async throws {
    typealias Page = (status: Int, html: String)
    let login = """
        <main><form class="woocommerce-form-login"><input name="username"><input type="password"></form></main>
        """
    let tickets = """
        <main><div class="ucb-id-card--student" data-name="Test Student"><svg></svg></div>
        <div class="ucb-student-panel" data-panel="upcoming"></div></main>
        """
    var pages: [Page] = []
    var requests: [URLRequest] = []
    let jar = WKWebsiteDataStore.nonPersistent()
    let engine = UCBSession(dataStore: jar) { web, request in
        requests.append(request)
        precondition(!pages.isEmpty, "An unexpected account navigation started")
        let page = pages.removeFirst()
        let response = HTTPURLResponse(url: request.url!, statusCode: page.status, httpVersion: "HTTP/1.1",
                                       headerFields: ["Content-Type": "text/html; charset=utf-8"])!
        // Simulated requests omit the main-frame policy callback that an
        // HTTP load delivers. Supply that response before WebKit renders.
        (web.navigationDelegate as! UCBNavigationGate).receivedMainResponse(response)
        return web.loadSimulatedRequest(request, response: response, responseData: Data(page.html.utf8))
    }

    func expect(_ result: Bool, _ message: String) {
        precondition(result, message)
    }

    // WebKit starts only for an account read, not at launch or for the sheet.
    _ = await engine.hasLoginCookie()
    engine.beginLogin()
    engine.endLogin()
    expect(engine.engine == nil, "the engine web view was created before anything needed it")

    pages = [(200, tickets)]
    guard case .signedIn(let snapshot) = await engine.refresh() else { preconditionFailure("missed student wallet") }
    expect(engine.engine != nil, "an account read uses the engine web view")
    expect(snapshot.name == "Test Student", "missing student identity")
    expect(requests.map(\.url) == [UCBSession.studentTicketsURL], "signed-in read should use one request")

    // The December 2026 student-tickets page: new title and date classes on
    // the reserved card, and no count once the week's allowance is spent.
    let redesigned = """
        <script>document.body.classList.add('logged-in')</script>
        <main><div class="woocommerce-MyAccount-content">You’re enrolled, so you get 2 free shows every week.
        <div class="ucb-student-status is-waiting">You’ve used your free tickets this week</div>
        <div class="ucb-id-card ucb-id-card--student" data-name="Test Student"><svg class="qr-svg qrcode"></svg></div>
        <div class="ucb-student-panel" data-panel="upcoming">
          <article class="ucb-student-claim-item ucb-student-show" data-order="893028">
            <h3 class="ucb-student-show__title">John and Scott: Two Person Improv</h3>
            <div class="ucb-student-claim-when">Wed, Dec 9, 2026 · 7:00 PM EST · NY - 14TH ST. Mainstage</div>
            <button class="ucb-student-release" data-order="893028" data-nonce="fixture">Release</button>
            <svg class="qr-svg qrcode"><path d="M0 0"/></svg>
          </article></div>
        <div class="ucb-student-panel" data-panel="past" hidden>
          <article class="ucb-student-claim-item" data-order="1"><h3 class="ucb-student-show__title">Old</h3></article>
        </div></div></main>
        """
    pages = [(200, redesigned)]
    guard case .signedIn(let wallet) = await engine.refresh() else { preconditionFailure("missed the redesigned wallet") }
    expect(wallet.freeRemaining == 0, "a spent weekly allowance must not read as two free shows")
    expect(wallet.tickets.count == 1, "only upcoming cards are tickets")
    expect(wallet.tickets.first?.title == "John and Scott: Two Person Improv", "missed the redesigned card title")
    expect(wallet.tickets.first?.start == "2026-12-09T19:00:00", "missed the redesigned card showtime")
    expect(wallet.tickets.first?.venueLabel == "NY - 14TH ST. Mainstage", "missed the redesigned card venue")
    expect(wallet.tickets.first?.releaseNonce == "fixture", "missed the release control")
    expect(wallet.tickets.first?.qrSVG.isEmpty == false, "missed the ticket QR")

    requests.removeAll()
    pages = [(200, login), (200, tickets)]
    guard case .unknown = await engine.refresh() else { preconditionFailure("a stale login page signed the user out") }
    expect(requests.map(\.url) == [UCBSession.studentTicketsURL, UCBSession.accountURL], "expected independent confirmation")
    expect(requests.allSatisfy { $0.cachePolicy == .reloadIgnoringLocalCacheData }, "cached pages must not confirm logout")

    pages = [(200, login), (200, login)]
    guard case .signedOut = await engine.refresh() else { preconditionFailure("missed confirmed session expiry") }

    for page in [(503, login), (202, login), (200, "<main>Please wait</main>")] {
        pages = [page]
        guard case .unknown = await engine.refresh() else { preconditionFailure("an inconclusive response changed identity") }
    }

    // Simulate signing in on an event/registration sheet with a synthetic
    // cookie. The account engine and another sheet must use the very same jar.
    let browser = engine.makeAccountBrowserWebView()
    expect(browser.configuration.websiteDataStore === jar, "browser did not share account data")
    let cookie = HTTPCookie(properties: [.name: "wordpress_logged_in_test", .value: "fixture", .domain: "ucbcomedy.com",
                                         .path: "/", .secure: "TRUE", .expires: Date().addingTimeInterval(3600)])!
    await browser.configuration.websiteDataStore.httpCookieStore.setCookie(cookie)
    let remembered = await engine.hasLoginCookie()
    expect(remembered, "engine did not find a login made in a UCB sheet")
    await engine.signOut()
    let afterLogout = await engine.hasLoginCookie()
    expect(!afterLogout, "explicit sign-out left a UCB login cookie")
}

/// Show links come from the feed: the session never loads another site's page,
/// reads a claim off one, or posts from one.
@MainActor
func testUCBSessionStaysOnUCB() async {
    let show = URL(string: "https://www.ucbcomedy.com/event/show/")!
    let claim = "<input type='radio' data-student-claim data-event='7' data-nonce='fixture'>"
    var landing: URL?   // where the next load ends up; nil = it fails
    var navigations = 0
    let engine = UCBSession(dataStore: .nonPersistent()) { web, _ in
        navigations += 1
        guard let landing else {
            (web.navigationDelegate as! UCBNavigationGate).cancel()
            return nil
        }
        return web.loadSimulatedRequest(URLRequest(url: landing), responseHTML: claim)
    }

    for link in ["https://example.org/event/show/", "http://ucbcomedy.com/event/show/",
                 "https://ucbcomedy.com.example.org/event/show/"] {
        let url = URL(string: link)!
        let availability = await engine.claimAvailability(showURL: url)
        let result = await engine.reserve(showURL: url)
        precondition(!availability.available && !result.success, "claimed from \(link)")
    }
    precondition(navigations == 0 && engine.engine == nil, "an untrusted show link was loaded")

    // The account page can't be reached: nothing is posted from a blank page.
    let unreachable = await engine.release(order: "1", nonce: "fixture")
    precondition(navigations == 1 && !unreachable.success && unreachable.message.contains("reach UCB"),
                 "a release went ahead off UCB")

    // A UCB link that redirects elsewhere.
    landing = URL(string: "https://example.org/event/show/")
    let redirected = await engine.claimAvailability(showURL: show)
    precondition(!redirected.available, "a claim was read off another site")
    let refused = await engine.reserve(showURL: show)
    precondition(!refused.success && refused.message.contains("reach UCB"), "a reserve went ahead off UCB")

    landing = show
    let offered = await engine.claimAvailability(showURL: show)
    precondition(offered.available && offered.event == "7", "a claim on www.ucbcomedy.com was missed")
}
