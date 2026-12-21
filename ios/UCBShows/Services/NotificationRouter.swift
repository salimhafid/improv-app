import CloudKit
import Foundation
import UserNotifications

/// A tapped class-alert push, reduced to what finding its class needs: the
/// `ClassAlert` record that fired it, and the subscription that matched
/// (which names the school — see `ClassAlertTarget.school(fromSubscriptionID:)`).
/// Either can be nil when the payload isn't a CloudKit query notification.
struct ClassAlertTap: Equatable {
    let recordName: String?
    let subscriptionID: String?
}

/// Handles taps on ticket, hearted-show and class-alert notifications. Ticket
/// taps route to the wallet (the max-brightness QR one step away); heart
/// reminders (a "showID" payload) to that show in the Tickets tab's I'm-Going
/// list; class-alert taps (CloudKit pushes carrying a "ck" payload) to that
/// class in the Classes tab.
final class NotificationRouter: NSObject, UNUserNotificationCenterDelegate {
    /// Set by the app; invoked on the main actor with the tapped ticket id.
    /// A tap that arrives before this is wired (cold launch from the lock
    /// screen — the delegate is installed in App.init, the closure in .task)
    /// is buffered and delivered on assignment.
    @MainActor var onOpen: (@MainActor (String) -> Void)? {
        didSet {
            if let id = pending, let onOpen { pending = nil; onOpen(id) }
        }
    }
    @MainActor private var pending: String?

    /// Invoked with the tapped heart reminder's show id (buffered like onOpen).
    @MainActor var onOpenShow: (@MainActor (String) -> Void)? {
        didSet {
            if let id = pendingShow, let onOpenShow { pendingShow = nil; onOpenShow(id) }
        }
    }
    @MainActor private var pendingShow: String?

    /// Invoked with a tapped class alert (buffered like onOpen; only the
    /// latest tap is kept — it is the one the user is looking for).
    @MainActor var onClassAlert: (@MainActor (ClassAlertTap) -> Void)? {
        didSet {
            if let tap = pendingClassAlert, let onClassAlert { pendingClassAlert = nil; onClassAlert(tap) }
        }
    }
    @MainActor private var pendingClassAlert: ClassAlertTap?

    /// Refresh the class list on receipt without interrupting the current screen.
    @MainActor var onForegroundClassAlert: (@MainActor () -> Void)?

    // Both delegate methods are the completion-handler form on purpose. With
    // the `async` form the Swift runtime calls UIKit's completion handler
    // from a background thread once the method returns, and through iOS 18
    // UIKit asserts there ("Call must be made on main thread") — the app
    // crashed when a notification was tapped. Here the handler is always
    // called on the main thread, after the tap has been routed.

    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                willPresent notification: UNNotification,
                                withCompletionHandler completionHandler:
                                    @escaping (UNNotificationPresentationOptions) -> Void) {
        let isClassAlert = notification.request.content.userInfo["ck"] != nil
        Self.onMain {
            if isClassAlert { self.onForegroundClassAlert?() }
            // Still surface it if the app is foregrounded — and keep it in
            // Notification Center, so a banner missed mid-scroll isn't gone.
            completionHandler([.banner, .list, .sound])
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let route = Route(userInfo: response.notification.request.content.userInfo)
        Self.onMain {
            self.deliver(route)
            completionHandler()
        }
    }

    /// What a tapped notification asks for, read off its payload before the
    /// hop to the main thread (the payload dictionary is not Sendable).
    enum Route: Equatable {
        case ticket(String), show(String), classAlert(ClassAlertTap), none

        init(userInfo: [AnyHashable: Any]) {
            if let id = userInfo["ticketID"] as? String {
                self = .ticket(id)
            } else if let id = userInfo["showID"] as? String {
                self = .show(id)
            } else if userInfo["ck"] != nil {
                let query = CKNotification(fromRemoteNotificationDictionary: userInfo) as? CKQueryNotification
                self = .classAlert(ClassAlertTap(recordName: query?.recordID?.recordName,
                                                 subscriptionID: query?.subscriptionID))
            } else {
                self = .none
            }
        }
    }

    @MainActor private func deliver(_ route: Route) {
        switch route {
        case .ticket(let id):
            if let onOpen { onOpen(id) } else { pending = id }
        case .show(let id):
            if let onOpenShow { onOpenShow(id) } else { pendingShow = id }
        case .classAlert(let tap):
            if let onClassAlert { onClassAlert(tap) } else { pendingClassAlert = tap }
        case .none:
            break
        }
    }

    /// Run on the main thread: at once when already there (the system
    /// normally delivers on it), otherwise on the next main-queue turn.
    static func onMain(_ work: @escaping @MainActor () -> Void) {
        if Thread.isMainThread {
            MainActor.assumeIsolated(work)
        } else {
            DispatchQueue.main.async { MainActor.assumeIsolated(work) }
        }
    }

    // MARK: Class-alert record lookup

    private static let containerID = "iCloud.com.salimhafid.UCBShows"
    /// A tap is waiting on this. CloudKit's own resource timeout defaults to
    /// seven days, and before iOS 27 `record(for:)` ignores task
    /// cancellation, so the bound has to be the operation's configuration.
    private static let fetchTimeout: TimeInterval = 10

    /// Fetch the tapped alert's `ClassAlert` record from the public database
    /// and resolve `provisional` (same tap id) from it. The push itself only
    /// carries the record and subscription ids: the subscriptions'
    /// notification info is fixed to title/body/sound, and the record schema
    /// is fixed in production, so the record is the one place the class ids
    /// live — and, on per-class records, the class's listing `url`. Any
    /// failure (no record id, offline, timeout, no such record) resolves to
    /// the provisional school with no ids, which the Classes tab treats as
    /// "open the school's folder".
    func resolve(_ tap: ClassAlertTap, provisional: ClassAlertTarget) async -> ClassAlertTarget {
        let unresolved = provisional.resolved(school: nil, classIDs: nil, pushBody: nil)
        guard let name = tap.recordName, !name.isEmpty else { return unresolved }
        // Built per lookup rather than stored: `CKContainer(identifier:)`
        // traps when the build lacks the iCloud entitlement, and as a stored
        // property the router (created in `UCBShowsApp.init`) would take the
        // whole app down with it — see `ClassAlertsStore.database`. Public
        // database reads need no iCloud account.
        let database = CKContainer(identifier: Self.containerID).publicCloudDatabase
        let configuration = CKOperation.Configuration()
        configuration.qualityOfService = .userInitiated
        configuration.timeoutIntervalForRequest = Self.fetchTimeout
        configuration.timeoutIntervalForResource = Self.fetchTimeout
        do {
            let record = try await database.configuredWith(configuration: configuration) { db in
                try await db.record(for: CKRecord.ID(recordName: name))
            }
            return provisional.resolved(school: record["school"] as? String,
                                        classIDs: record["classIDs"] as? String,
                                        pushBody: record["pushBody"] as? String,
                                        url: record["url"] as? String,
                                        alertedAt: record.creationDate)
        } catch {
            return unresolved
        }
    }
}
