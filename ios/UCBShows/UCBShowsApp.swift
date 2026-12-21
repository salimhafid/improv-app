import SwiftUI
import UIKit
import UserNotifications

/// The one thing SwiftUI's App lifecycle doesn't surface: whether APNs
/// registration actually succeeded. Class alerts are CloudKit pushes, so a
/// silent registration failure is indistinguishable from "notifications don't
/// work" — which is precisely how it presented. Nothing else lives here.
final class PushRegistrationDelegate: NSObject, UIApplicationDelegate {
    static let didRegister = Notification.Name("PushRegistration.didRegister")
    /// Object is the underlying `Error`.
    static let didFail = Notification.Name("PushRegistration.didFail")

    func application(_ application: UIApplication,
                     didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        NotificationCenter.default.post(name: Self.didRegister, object: nil)
    }

    func application(_ application: UIApplication,
                     didFailToRegisterForRemoteNotificationsWithError error: Error) {
        NotificationCenter.default.post(name: Self.didFail, object: error)
    }
}

@main
struct UCBShowsApp: App {
    @UIApplicationDelegateAdaptor(PushRegistrationDelegate.self) private var pushDelegate
    @State private var store: ShowsStore
    @State private var classesStore: ClassesStore
    @State private var going: GoingStore
    @State private var talent: TalentStore
    @State private var app: AppState
    @State private var account: UCBAccountStore
    @State private var tickets: TicketStore
    @State private var classAlerts: ClassAlertsStore
    @State private var classAlertsAccess: ClassAlertsAccess
    @Environment(\.scenePhase) private var scenePhase
    private let notifications = NotificationRouter()

    init() {
        // iCloud mirror first — a fresh install adopts the cloud copy of
        // settings/tickets, so every store below must read AFTER this.
        CloudSync.bootstrap()
        // Generous persistent cache so poster images load instantly on relaunch
        // (AsyncImage uses URLSession.shared → URLCache.shared).
        URLCache.shared = URLCache(memoryCapacity: 32 * 1024 * 1024,
                                   diskCapacity: 256 * 1024 * 1024)
        // Must be set BEFORE launch finishes or a notification tap that
        // cold-starts the app is dropped (the router buffers the tap until
        // onOpen is wired below).
        UNUserNotificationCenter.current().delegate = notifications
        _store = State(initialValue: ShowsStore())
        _classesStore = State(initialValue: ClassesStore())
        _going = State(initialValue: GoingStore())
        _talent = State(initialValue: TalentStore())
        _app = State(initialValue: AppState())
        _account = State(initialValue: UCBAccountStore())
        _tickets = State(initialValue: TicketStore())
        _classAlerts = State(initialValue: ClassAlertsStore())
        _classAlertsAccess = State(initialValue: ClassAlertsAccess())
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(store)
                .environment(classesStore)
                .environment(going)
                .environment(talent)
                .environment(app)
                .environment(account)
                .environment(tickets)
                .environment(classAlerts)
                .environment(classAlertsAccess)
                .tint(Theme.accent)
                .task {
                    // Wire the ticket feature once, then restore any UCB session
                    // with a SINGLE account read shared into the ticket store.
                    tickets.account = account
                    // One reminder per show: the ticket store tells the heart
                    // store which shows it already covers.
                    tickets.going = going
                    // The only source of show identity for a ticket the user
                    // already holds (bought on ucbtheatre.com, or restored from
                    // iCloud) — that identity is the dedupe key behind "exactly
                    // one reminder per show". The feed usually lands later, so
                    // `onChange` below closes the join from the other side.
                    tickets.shows = store
                    notifications.onOpen = { id in
                        app.openTicketID = id
                        app.activeTab = 1
                    }
                    notifications.onOpenShow = { id in
                        app.openShowID = id
                        app.activeTab = 1
                    }
                    notifications.onForegroundClassAlert = {
                        // The push beats the feed publish it triggers by up
                        // to a minute, so look now and twice more.
                        Task {
                            for delay in [0, 30, 60] {
                                try? await Task.sleep(for: .seconds(delay))
                                await classesStore.refresh(uncached: true)
                            }
                        }
                    }
                    notifications.onClassAlert = { tap in
                        app.activeTab = 2
                        // The push names only the record and the subscription.
                        // Show the school straight away (the subscription id
                        // says which), then swap in the record's class ids —
                        // unless a newer tap has taken over meanwhile.
                        let provisional = ClassAlertTarget(
                            school: ClassAlertTarget.school(fromSubscriptionID: tap.subscriptionID),
                            isProvisional: true)
                        app.classAlertTarget = provisional
                        Task {
                            let resolved = await notifications.resolve(tap, provisional: provisional)
                            if app.classAlertTarget?.id == provisional.id {
                                app.classAlertTarget = resolved
                            }
                        }
                    }
                    #if DEBUG
                    // Replays a class-alert tap without a push (simulator
                    // banners are hard to hit), exercising the record fetch,
                    // class lookup and navigation. See UITestSupport.
                    let env = ProcessInfo.processInfo.environment
                    if let record = env["UITEST_CLASS_ALERT_RECORD"] {
                        notifications.onClassAlert?(ClassAlertTap(
                            recordName: record, subscriptionID: env["UITEST_CLASS_ALERT_SUB"]))
                    }
                    // The same tap already resolved, with no CloudKit: what
                    // the record fetch above hands over, built from the
                    // environment (class ids, listing url, school).
                    if let ids = env["UITEST_CLASS_ALERT_IDS"] {
                        app.activeTab = 2
                        app.classAlertTarget = ClassAlertTarget(school: env["UITEST_CLASS_ALERT_SCHOOL"])
                            .resolved(school: nil, classIDs: ids, pushBody: nil,
                                      url: env["UITEST_CLASS_ALERT_URL"], alertedAt: Date())
                    }
                    #endif
                    // The class-alert purchase gate, wired before arming so the
                    // launch reconcile already consults it (undecided holds the
                    // reconcile rather than guessing) and every answer it
                    // reaches queues one. Unstructured: entitlements,
                    // AppTransaction, the remote config and the product are
                    // round trips the session restore must not wait on.
                    classAlerts.access = classAlertsAccess
                    classAlertsAccess.onStateChange = { classAlerts.accessChanged() }
                    Task { await classAlertsAccess.start() }
                    // Class alerts arrive as CloudKit pushes, so they need an
                    // APNs registration + a subscription reconcile on EVERY
                    // launch — the device token rotates, prefs can arrive from
                    // iCloud without this device ever flipping the switch, and
                    // a reconcile that failed offline has to get another go.
                    // Never prompts; see `armIfNeeded` for the asking path.
                    // Deliberately unstructured: the reconcile is a CloudKit
                    // round trip, and the session restore below must not queue
                    // behind it.
                    Task { await classAlerts.armOnLaunch() }
                    #if DEBUG
                    print("UCBShowsApp task: fakeTickets=\(DebugFixtures.fakeTickets) args=\(ProcessInfo.processInfo.arguments.count)")
                    // Invariant for any early return here: leave `account.phase`
                    // resolved. A stranded `.checking` is a permanent
                    // "Updating…" chip with no sign-out button. This one is
                    // safe — `DebugFixtures.seed` calls `debugForceSignedIn`.
                    if DebugFixtures.fakeTickets {
                        DebugFixtures.seed(account: account, tickets: tickets)
                        if DebugFixtures.stuckRestoring { account.debugForceChecking() }
                        return
                    }
                    if DebugFixtures.stuckRestoring {
                        account.debugForceChecking()
                        return
                    }
                    #endif
                    await account.restoreOnLaunch()
                }
                // Same-count feed updates can resolve previously unmatched tickets.
                .onChange(of: store.feedVersion) { _, _ in
                    tickets.backfillShowJoins()
                }
                // Periodic ticket/QR refresh: every foreground (throttled to
                // one sync per 5 minutes) keeps the locally stored QR current.
                .onChange(of: scenePhase) { _, phase in
                    guard phase == .active else { return }
                    Task {
                        if account.isSignedIn {
                            await tickets.syncIfStale()
                        } else {
                            // Protected data may have been unavailable at launch.
                            await account.restoreOnLaunch()
                        }
                    }
                    // Covers a device token rotating and permission granted in
                    // Settings while we were backgrounded. Idempotent.
                    Task { await classAlerts.armOnLaunch() }
                    // A refund, an Ask to Buy approval or a flipped TestFlight
                    // flag lands here; a changed answer queues its reconcile.
                    Task { await classAlertsAccess.refresh() }
                }
        }
    }
}
