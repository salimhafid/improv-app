import Foundation

/// The notification delegate's routing, without UIKit: what a tapped payload
/// asks for, and that the work UIKit's completion handler rides on always
/// runs on the main thread (calling that handler anywhere else is the crash
/// a notification tap caused through iOS 18).
@main
struct NotificationRouterTests {
    static func check(_ ok: Bool, _ what: String) {
        guard ok else {
            print("FAILED: \(what)")
            exit(1)
        }
    }

    static func main() {
        typealias Route = NotificationRouter.Route
        check(Route(userInfo: ["ticketID": "order-7"]) == .ticket("order-7"), "ticket reminder")
        check(Route(userInfo: ["showID": "ucb_ny/123"]) == .show("ucb_ny/123"), "heart reminder")
        check(Route(userInfo: ["aps": ["alert": "hello"]]) == .none, "unrelated payload")
        check(Route(userInfo: ["ticketID": 7]) == .none, "malformed ticket id")

        let push: [AnyHashable: Any] = [
            "aps": ["alert": ["title": "New class at UCB New York", "body": "Improv 101"]],
            "ck": ["cid": "iCloud.com.salimhafid.UCBShows", "nid": "n1",
                   "qry": ["rid": "alert-20261128-ucb_ny-improv-1a2b3c4d", "sid": "alert/v3/ucb_ny/0123456789abcdef",
                           "dbs": 3, "fo": 1, "zid": "_defaultZone", "zoid": "_defaultOwner"]],
        ]
        guard case .classAlert(let tap) = Route(userInfo: push) else {
            check(false, "class alert payload"); return
        }
        check(tap.recordName == "alert-20261128-ucb_ny-improv-1a2b3c4d", "class alert record name")
        check(tap.subscriptionID == "alert/v3/ucb_ny/0123456789abcdef", "class alert subscription id")
        check(ClassAlertTarget.school(fromSubscriptionID: tap.subscriptionID) == "ucb_ny", "school from the tap")
        // A CloudKit push this app can't read still routes as a class alert,
        // landing on the Classes tab rather than nowhere.
        check(Route(userInfo: ["ck": ["nid": "n2"]]) == .classAlert(ClassAlertTap(recordName: nil, subscriptionID: nil)),
              "unreadable class alert")

        // Already on the main thread: runs before returning.
        var ranInline = false
        NotificationRouter.onMain { ranInline = true }
        check(ranInline, "main-thread work runs at once")

        // From a background thread: hops to the main thread.
        var hopped: Bool?
        DispatchQueue.global().async {
            NotificationRouter.onMain { hopped = Thread.isMainThread }
        }
        let deadline = Date().addingTimeInterval(5)
        while hopped == nil && Date() < deadline {
            RunLoop.main.run(mode: .default, before: Date().addingTimeInterval(0.01))
        }
        check(hopped == true, "background delivery finishes on the main thread")
        print("Notification routing tests passed")
    }
}
