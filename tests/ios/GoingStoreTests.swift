import Foundation
import UserNotifications

// The real GoingStore over test doubles for the device services it touches:
// its folder, iCloud and the notification center.
enum AppSupport {
    static let folder = FileManager.default.temporaryDirectory.appendingPathComponent("going-\(UUID().uuidString)")
    static func file(_ name: String) -> URL { folder.appendingPathComponent(name) }
    static func moveAside(_ url: URL) { try? FileManager.default.removeItem(at: url) }
}

@MainActor enum CloudSync {
    nonisolated static let fileDidChange = Notification.Name("test.cloud.fileDidChange")
    static var pushes: [Data] = []
    static func pushFile(_ name: String, _ data: Data) { pushes.append(data) }
}

@MainActor enum NotificationAuth {
    nonisolated static let didGrant = Notification.Name("test.notifications.granted")
    static func ensure() async -> Bool { true }
}

@MainActor final class UNUserNotificationCenter {
    private static let shared = UNUserNotificationCenter()
    static func current() -> UNUserNotificationCenter { shared }
    private(set) var pending: [String: UNNotificationRequest] = [:]
    func add(_ request: UNNotificationRequest) async throws { pending[request.identifier] = request }
    func removePendingNotificationRequests(withIdentifiers ids: [String]) { ids.forEach { pending[$0] = nil } }
}

@main struct GoingStoreTests {
    static func show(_ slug: String, hours: Double) -> Show {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.timeZone = .newYork
        format.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        let fields: [String: Any] = ["title": slug, "slug": slug, "source": "ucb_ny", "city": "New York",
                                     "start": format.string(from: Date().addingTimeInterval(hours * 3600)),
                                     "has_time": true]
        return try! JSONDecoder().decode(Show.self, from: JSONSerialization.data(withJSONObject: fields))
    }

    static func slugs(_ data: Data) -> [String?] { try! JSONDecoder().decode([Show].self, from: data).map(\.slug) }

    @MainActor static func main() async throws {
        try FileManager.default.createDirectory(at: AppSupport.folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: AppSupport.folder) }
        let file = AppSupport.file("going.json")
        let center = UNUserNotificationCenter.current()
        func saveFromElsewhere(_ shows: [Show]) throws { try JSONEncoder().encode(shows).write(to: file) }
        func reminder(_ id: String) -> TimeInterval? {
            (center.pending[id]?.trigger as? UNTimeIntervalNotificationTrigger)?.timeInterval
        }
        // Reminders are scheduled from tasks queued on this actor.
        func settle() async { for _ in 0..<50 { await Task.yield() } }

        // A launch after a hearted show has ended drops it from the list, and
        // must not send this device's list to iCloud.
        let a = show("a", hours: 48), b = show("b", hours: 72)
        try saveFromElsewhere([show("over", hours: -30), a])
        let store = GoingStore()
        precondition(store.shows.map(\.slug) == ["a"], "an ended show leaves the list")
        precondition(CloudSync.pushes.isEmpty, "launching must not push the hearts")
        store.toggle(b)
        precondition(CloudSync.pushes.map(slugs) == [["a", "b"]], "a heart pushes once, without the ended show")
        await settle()
        precondition(abs(reminder(a.id)! - 47 * 3600) < 60 && reminder(b.id) != nil)

        // The feed moves show b ahead of a, and lists one nobody hearted.
        let moved = show("b", hours: 24)
        precondition(moved.id == b.id)
        store.refresh(from: [show("c", hours: 5), moved, show("b", hours: 90)])
        precondition(store.shows == [moved, a], "a changed start is adopted and re-sorted; others stay as they were")
        await settle()
        precondition(abs(reminder(b.id)! - 23 * 3600) < 60, "the reminder follows the new time")
        precondition(center.pending.count == 2)
        precondition(CloudSync.pushes.count == 1, "the feed never pushes")
        let saved = try Data(contentsOf: file)
        precondition(slugs(saved) == ["b", "a"], "...but is saved on this device")

        precondition(GoingStore.refreshed(store.shows, from: [moved, a]) == nil, "an identical feed is no change")
        precondition(GoingStore.refreshed(store.shows, from: []) == nil, "nor is an empty one")

        // Another device's list carries its own older snapshot of b.
        let late = show("d", hours: 100)
        try saveFromElsewhere([b, late])
        NotificationCenter.default.post(name: CloudSync.fileDidChange, object: "going.json")
        precondition(store.shows == [moved, late], "an iCloud list is brought up to the feed")
        await settle()
        precondition(abs(reminder(b.id)! - 23 * 3600) < 60 && reminder(a.id) == nil && reminder(late.id) != nil)

        // Too late to remind anyone: the old reminder must not survive.
        store.refresh(from: [show("b", hours: 0.5)])
        await settle()
        precondition(reminder(b.id) == nil, "a show moved to within the hour loses its old reminder")
        precondition(CloudSync.pushes.count == 1)
        print("I'm Going list, feed updates and iCloud tests passed")
    }
}
