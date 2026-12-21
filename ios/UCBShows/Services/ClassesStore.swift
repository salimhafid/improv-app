import Foundation
import Observation

/// A subject sub-group inside a school folder.
struct SubjectGroup: Identifiable, Equatable {
    let id: String
    let title: String
    let classes: [ClassItem]
}

/// One school's folder in the Classes tab.
struct SchoolFolder: Identifiable, Equatable {
    let id: String
    let name: String
    let count: Int
    let sourceNotice: String?
    let subjects: [SubjectGroup]
}

/// The full school-folder layout for the Classes tab: every school in the
/// selection's cities, picked theaters first.
///
/// `Equatable` (and the memo behind it) is load-bearing for more than speed:
/// rebuilding meant fresh array buffers every body evaluation, which never
/// match SwiftUI's cheap diff, so every card and row re-rendered on every
/// keystroke and every expand.
struct SchoolFolderLayout: Equatable {
    let selected: [SchoolFolder]
    /// Cheap stable value for `.animation(value:)`: changes exactly when the
    /// folder set or its order changes, never on expand/collapse.
    let orderKey: String
}

/// Where a tapped class-alert notification should land in the Classes tab.
/// Built by the app from the push (see `NotificationRouter`), consumed — and
/// cleared — by `ClassesView`. Foundation-only so the logic harness can drive
/// it.
struct ClassAlertTarget: Equatable {
    /// One per tap, so tapping the same alert twice is two requests to open
    /// it, and a late record fetch can tell whether its tap is still the one
    /// on screen.
    let id: UUID
    /// Watcher school id (== class source id, e.g. "ucb_ny"), when known.
    var school: String?
    /// Feed ids from the record's `classIDs` (`ClassItem.rawID`, e.g.
    /// "ucb_ny/43407"). Exactly one = a per-class alert; several = a
    /// flood-summary alert; none = unknown.
    var classIDs: [String]
    /// True from the tap until the alert's record has been fetched. Without
    /// it the view could not tell "ids not known yet" from "an alert naming no
    /// class", and would consume the tap before the record arrived.
    var isProvisional: Bool
    /// The class's listing page on the school's website (the record's `url`),
    /// opened in the in-app browser when the class hasn't reached the feed.
    /// Nil for flood summaries and records written before the field existed.
    var url: URL?

    init(id: UUID = UUID(), school: String?, classIDs: [String] = [],
         isProvisional: Bool = false, url: URL? = nil) {
        self.id = id
        self.school = school
        self.classIDs = classIDs
        self.isProvisional = isProvisional
        self.url = url
    }

    /// Where the schools list their classes, subdomains included.
    private static let listingHosts = [
        "ucbcomedy.com", "magnettheater.com", "crowdwork.com", "secondcity.com",
        "wgimprovschool.com", "brooklyncc.com",
    ]

    /// The record's `url` field as something the in-app browser can open:
    /// trimmed, http/https on one of `listingHosts`, since a tap opens it
    /// unasked. Anything else (missing, empty, another scheme or site, not a
    /// URL) is nil.
    static func listingURL(_ field: String?) -> URL? {
        guard let text = field?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty,
              let url = URL(string: text), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = url.host?.lowercased(),
              listingHosts.contains(where: { host == $0 || host.hasSuffix(".\($0)") }) else { return nil }
        return url
    }

    /// The school a class-alert subscription id names: "alert/v3/<school>/
    /// <digest>" and "alert/v2/<school>/<category>" (categorized schools),
    /// "alert/<school>/all" (school-wide). Anything else is nil. The push
    /// carries the subscription id for free, so this is what the app shows
    /// while the alert's record is still being fetched — and all it has if
    /// that fetch fails.
    static func school(fromSubscriptionID id: String?) -> String? {
        guard let id else { return nil }
        let parts = id.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        guard parts.first == "alert" else { return nil }
        if parts.count == 4, parts[1] == "v2" || parts[1] == "v3", !parts[2].isEmpty {
            return parts[2]
        }
        if parts.count == 3, parts[2] == "all", !parts[1].isEmpty {
            return parts[1]
        }
        return nil
    }

    /// This tap, resolved from its `ClassAlert` record's fields (nil = field
    /// missing, or the fetch failed). Keeps the tap's `id`; the record's
    /// school wins over the one inferred from the subscription id;
    /// `classIDs` is the record's comma-separated list, trimmed, empty
    /// entries dropped; `url` is the record's listing link (see `listingURL`).
    func resolved(school recordSchool: String?, classIDs field: String?,
                  url urlField: String? = nil) -> ClassAlertTarget {
        let trimmedSchool = recordSchool?.trimmingCharacters(in: .whitespacesAndNewlines)
        let ids = (field ?? "").split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return ClassAlertTarget(
            id: id,
            school: trimmedSchool.flatMap { $0.isEmpty ? nil : $0 } ?? school,
            classIDs: ids,
            isProvisional: false,
            url: Self.listingURL(urlField))
    }
}

/// Single source of truth for the Classes tab: loads the `/classes.json` feed,
/// caches it for offline, and exposes filtered + city-grouped output. Mirrors
/// `ShowsStore` for the class data type.
@MainActor
@Observable
final class ClassesStore {
    var phase: FeedLoader<ClassesPayload>.Phase { loader.phase }
    private(set) var allClasses: [ClassItem] = []
    private(set) var lastUpdated: Date?
    private(set) var sourcesInfo: [SourceInfo] = []

    private let loader: FeedLoader<ClassesPayload>

    /// Memo for `schoolFolders`, which is called from inside `ClassesView.body`.
    /// `@ObservationIgnored` is LOAD-BEARING: an observed write during body
    /// evaluation would invalidate the view that just read it — an endless
    /// re-render loop. Single-entry, which is safe only because `ClassesView`
    /// is the sole caller; a second view calling it with a different key in the
    /// same frame would thrash the cache to a 0% hit rate.
    @ObservationIgnored private var layoutCache: (key: LayoutKey, layout: SchoolFolderLayout)?

    /// Bumped on every feed apply. Deliberately NOT `@ObservationIgnored`:
    /// reading it in `schoolFolders` is what registers the view's dependency on
    /// the feed on the cache-hit path, where `allClasses` is never touched. Only
    /// ever written from `apply`, never during body evaluation.
    private var feedVersion = 0

    /// Diagnostic: how many times the layout was actually rebuilt, i.e. the
    /// memo's miss count. Read by the offline logic harness.
    @ObservationIgnored private(set) var layoutBuildCount = 0

    private struct LayoutKey: Equatable {
        let theaters: Set<String>
        /// Already normalized (see `normalizedQuery`).
        let query: String
        let version: Int
    }

    init(service: FeedService<ClassesPayload> = .classes) {
        self.loader = FeedLoader(service)
    }

    /// Check on launch, foreground, and while the app is open. The feed is
    /// published twice a day, so most checks find nothing new.
    func refreshIfStale(maxAge: TimeInterval = 1800) async {
        await loader.refreshIfStale(maxAge: maxAge, apply: apply)
    }

    /// A user action or class alert revalidates even a recently checked feed.
    func refresh(force: Bool = true) async {
        await loader.refresh(force: force, apply: apply)
    }

    // MARK: Class alerts

    @ObservationIgnored private var publishFollow: Task<Void, Never>?
    /// Injectable so the offline logic harness needn't wait minutes.
    @ObservationIgnored var sleep: (Duration) async throws -> Void = { try await Task.sleep(for: $0) }

    /// Bring an alerted class into the list without a pull. Alerts go out once
    /// the feed naming the class is live, but an edge server can hold the older
    /// copy a little longer, so look again after a pause. `delays` are
    /// successive waits. Stops early once `target`'s class is listed or, with
    /// no target, once a newer publish has arrived. Several alerts can come
    /// from one run: a new call replaces the one in progress.
    @discardableResult
    func followPublish(until target: ClassAlertTarget? = nil,
                       delays: [Duration] = [.zero, .seconds(120)]) -> Task<Void, Never> {
        publishFollow?.cancel()
        let shown = lastUpdated
        let follow = Task {
            for delay in delays {
                do { try await sleep(delay) } catch { return }
                await refresh()
                if Task.isCancelled { return }
                if let target { if item(for: target) != nil { return } }
                else if lastUpdated != shown { return }
            }
        }
        publishFollow = follow
        return follow
    }

    /// The class a tapped alert names, when it names exactly ONE that is in
    /// the feed. A flood-summary alert (several ids) or an unknown one (none)
    /// is nil — the caller opens the school's folder instead. Records written
    /// before alert ids became feed ids carried bare UCB EventIDs ("43407"),
    /// so a bare id with a known school also tries "<school>/<id>".
    func item(for target: ClassAlertTarget) -> ClassItem? {
        guard target.classIDs.count == 1, let id = target.classIDs.first else { return nil }
        return item(id: id, school: target.school)
    }

    /// The classes a tapped alert is about, wherever its school is — the
    /// theater selection doesn't come into it. The ones it names that are in
    /// the feed, else all of its school's; empty when there are neither. The
    /// record's id list is length-capped, so this can be fewer than the alert
    /// announced.
    func classes(for target: ClassAlertTarget) -> [ClassItem] {
        var seen = Set<String>()
        let named = target.classIDs.compactMap { item(id: $0, school: target.school) }
            .filter { seen.insert($0.id).inserted }
        return Self.dateSorted(named.isEmpty ? allClasses.filter { $0.source == target.school } : named)
    }

    private func item(id: String, school: String?) -> ClassItem? {
        if let hit = allClasses.first(where: { $0.rawID == id }) { return hit }
        var qualifiedID = id
        if !id.contains("/"), let school, !school.isEmpty {
            qualifiedID = "\(school)/\(id)"
            if let hit = allClasses.first(where: { $0.rawID == qualifiedID }) { return hit }
        }
        if let school, !SourceCatalog.isUCB(school) { return nil }
        return relocatedUCBClass(qualifiedID)
    }

    /// A class page opened from a cached snapshot must also follow a campus
    /// correction if its first network refresh arrives after navigation.
    func currentItem(for snapshot: ClassItem) -> ClassItem? {
        if let exact = allClasses.first(where: { $0.id == snapshot.id }) { return exact }
        guard SourceCatalog.isUCB(snapshot.source) else { return nil }
        return relocatedUCBClass(snapshot.rawID)
    }

    /// Arlo assigned a numeric EventID across UCB campuses. The replacement
    /// catalog corrects some campus labels while preserving that EventID.
    private func relocatedUCBClass(_ qualifiedID: String) -> ClassItem? {
        let parts = qualifiedID.split(separator: "/", maxSplits: 1, omittingEmptySubsequences: false)
        guard parts.count == 2, SourceCatalog.isUCB(String(parts[0])) else { return nil }
        let eventID = parts[1]
        guard !eventID.isEmpty, eventID.allSatisfy({ $0.isASCII && $0.isNumber }) else { return nil }
        let matches = allClasses.filter {
            SourceCatalog.isUCB($0.source) && $0.rawID == "\($0.source)/\(eventID)"
        }
        return matches.count == 1 ? matches[0] : nil
    }

    /// The single write path for class data — both loaders above go through it,
    /// as does the offline logic harness (which has no network and no bundle
    /// cache to load from).
    func apply(_ payload: ClassesPayload) {
        let generated = payload.generatedAt.flatMap(DateUtils.parseTimestamp)
        // An edge server can answer with an older publish than the one already
        // shown; taking it would make a new class vanish again until that
        // server caught up.
        if let generated, let lastUpdated, generated < lastUpdated { return }
        allClasses = payload.classes
        lastUpdated = generated
        sourcesInfo = payload.sources ?? []
        feedVersion &+= 1
        layoutCache = nil
    }

    var updatedLabel: String? {
        lastUpdated.map { DateUtils.relativeUpdated($0) }
    }

    // MARK: Filtering

    /// Fold + trim + lowercase, to match `ClassItem.searchHay`. Hoisted out of
    /// `filtered` so the memo key and the match can share one normalization.
    static func normalizedQuery(_ text: String) -> String {
        SearchText.normalized(text)
    }

    /// Classes matching the search text within the selection's cities (see
    /// `classScope` — the Classes tab browses city-wide, not theater-by-theater).
    func filtered(theaters: Set<String>, searchText: String = "") -> [ClassItem] {
        filtered(theaters: theaters, normalized: Self.normalizedQuery(searchText))
    }

    private func filtered(theaters: Set<String>, normalized query: String) -> [ClassItem] {
        let scope = SourceCatalog.classScope(for: theaters)
        let needle = Array(query.utf8)   // once, not once per item
        return allClasses.filter { matches($0, needle: needle, theaters: scope) }
    }

    private func matches(_ item: ClassItem, needle: [UInt8], theaters: Set<String>) -> Bool {
        if !theaters.isEmpty, !theaters.contains(item.source) { return false }
        if !needle.isEmpty, !Self.containsBytes(item.searchBytes, needle) { return false }
        return true
    }

    /// Plain substring scan over pre-folded UTF-8 — see `SearchText.contains`,
    /// which `ShowsStore` shares. Kept as a named entry point here so the logic
    /// harness can assert the parity through the store it guards.
    static func containsBytes(_ hay: [UInt8], _ needle: [UInt8]) -> Bool {
        SearchText.contains(hay, needle)
    }

    // MARK: Core curriculum

    private static func dateSorted(_ group: [ClassItem]) -> [ClassItem] {
        group.sorted { lhs, rhs in
            let ld = lhs.startDate ?? .distantFuture
            let rd = rhs.startDate ?? .distantFuture
            if ld != rd { return ld < rd }
            return lhs.title < rhs.title
        }
    }

    private static func coreSorted(_ core: [(rank: Int, item: ClassItem)]) -> [ClassItem] {
        core.sorted { lhs, rhs in
            if lhs.rank != rhs.rank { return lhs.rank < rhs.rank }
            let ld = lhs.item.startDate ?? .distantFuture
            let rd = rhs.item.startDate ?? .distantFuture
            if ld != rd { return ld < rd }
            return lhs.item.title < rhs.item.title
        }.map(\.item)
    }

    // MARK: School Folders

    /// Every school in the selection's cities gets a top-level folder. Within
    /// each city the picked theaters lead, so the sidebar choice still sits on
    /// top. Folders open on tap only — the list lands fully collapsed so all of
    /// the city's schools are visible at once.
    /// Called from inside `ClassesView.body`, so it is memoized on
    /// (theaters, query, feed). A rebuild is ~0.2 ms and, worse, hands back
    /// freshly allocated buffers that defeat SwiftUI's diff; the cache turns
    /// every expand, collapse and scroll-triggered re-evaluation into a
    /// comparison.
    func schoolFolders(theaters: Set<String>, searchText: String = "") -> SchoolFolderLayout {
        let key = LayoutKey(theaters: theaters,
                            query: Self.normalizedQuery(searchText),
                            version: feedVersion)
        if let cached = layoutCache, cached.key == key { return cached.layout }
        let layout = buildSchoolFolders(theaters: theaters, query: key.query)
        layoutCache = (key, layout)
        return layout
    }

    private func buildSchoolFolders(theaters: Set<String>, query: String) -> SchoolFolderLayout {
        layoutBuildCount &+= 1
        let items = filtered(theaters: theaters, normalized: query)
        let scope = SourceCatalog.classScope(for: theaters)
        let bySource = Dictionary(grouping: items, by: \.source)

        let inScope = SourceCatalog.all.filter { scope.isEmpty || scope.contains($0.id) }
        // Two filters rather than a sort: Swift's sort isn't documented stable,
        // and catalog order within a city has to survive.
        let order = City.allCases.flatMap { city -> [SourceCatalogEntry] in
            let entries = inScope.filter { $0.city == city }
            return entries.filter { theaters.contains($0.id) }
                 + entries.filter { !theaters.contains($0.id) }
        }

        let folders: [SchoolFolder] = order.compactMap { entry in
            let classes = bySource[entry.id] ?? []
            // A theater the user explicitly picked keeps its folder even with
            // no classes: Logan Square and The Playground have shows but zero
            // classes in the feed, so picking them in the sidebar used to make
            // the chosen theater silently vanish from this list. Suppressed
            // during a search, where an empty result is self-explanatory.
            let picked = theaters.contains(entry.id)
            let notice = sourceNotice(for: entry.id)
            guard !classes.isEmpty || (query.isEmpty && (picked || notice != nil)) else { return nil }
            return SchoolFolder(id: entry.id, name: entry.name, count: classes.count,
                                sourceNotice: notice, subjects: Self.subjectGroups(from: classes, source: entry.id))
        }
        return SchoolFolderLayout(selected: folders,
                                  orderKey: folders.map(\.id).joined(separator: "|"))
    }

    /// A fresh aggregate can contain an older snapshot for one school. The
    /// source's scrape timestamp identifies the listings the user can see.
    private func sourceNotice(for school: String) -> String? {
        guard let source = sourcesInfo.first(where: { $0.id == school }),
              source.stale || !source.ok || source.error?.isEmpty == false else { return nil }
        guard source.count > 0 else { return "Class listings temporarily unavailable" }
        if let date = source.scrapedAt {
            return "Showing saved listings from \(date.formatted(date: .abbreviated, time: .shortened))"
        }
        return "Showing saved listings"
    }

    /// Improv Core and Sketch Core lead, then the fixed subject order. Each
    /// class appears once; core courses sort by rank then date, the rest by
    /// date. Internal so the logic harness can drive it directly.
    static func subjectGroups(from classes: [ClassItem], source: String) -> [SubjectGroup] {
        let classified = classes.map {
            (course: ClassCurriculum.course(source: $0.source, title: $0.title, level: $0.level), item: $0)
        }
        let rest = classified.filter { $0.course == nil }.map(\.item)

        var groups: [SubjectGroup] = []
        for curriculum in ClassCurriculum.allCases {
            let core = classified.compactMap { entry -> (rank: Int, item: ClassItem)? in
                guard let course = entry.course, course.curriculum == curriculum else { return nil }
                return (course.rank, entry.item)
            }
            guard !core.isEmpty else { continue }
            groups.append(SubjectGroup(
                id: "\(source)/\(curriculum.rawValue)", title: curriculum.title,
                classes: coreSorted(core)))
        }

        let bySubject = Dictionary(grouping: rest, by: \.subject)
        for subject in ClassItem.subjectOrder {
            guard let group = bySubject[subject], !group.isEmpty else { continue }
            groups.append(SubjectGroup(
                id: "\(source)/\(subject)", title: subject,
                classes: dateSorted(group)))
        }
        return groups
    }
}
