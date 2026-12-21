import Foundation
import Observation

/// Fetches a JSON feed and keeps a local "last-good" copy so a tab shows content
/// instantly on launch and survives being offline. One generic replaces the
/// three near-identical per-feed services.
///
/// Application Support (not Caches) persists across launches and isn't purged
/// under storage pressure, so the app always opens with the last data.
struct FeedService<Payload: Decodable> {
    enum FeedError: LocalizedError {
        case badResponse(Int)
        var errorDescription: String? {
            switch self {
            case .badResponse(let code): return "The server responded with an error (\(code))."
            }
        }
    }

    private let feedURL: URL
    /// The same feed in its older form, for when `feedURL` is not published or
    /// this version can't read it.
    private let fallbackURL: URL?
    let cacheName: String
    private let cacheURL: URL
    private let session: URLSession

    init(feed: URL, fallbackFeed: URL? = nil, cacheName: String, session: URLSession = .shared) {
        self.feedURL = feed
        self.fallbackURL = fallbackFeed
        self.cacheName = cacheName
        self.cacheURL = AppSupport.file(cacheName)
        self.session = session
    }

    /// Fetch fresh data and refresh the on-disk cache. The default protocol
    /// cache policy lets URLSession honor the feed's ETag/max-age — an
    /// unchanged feed costs a ~0-byte 304 revalidation instead of a
    /// re-download — but inside the host's max-age window it also answers
    /// straight out of `URLCache`, offline included. Explicit refreshes pass
    /// `.reloadRevalidatingCacheData` so they always reach the server.
    ///
    /// Nil means unchanged: the bytes already on disk came back, and
    /// `holdsPayload` says the caller has that payload, so there is nothing to
    /// decode, write or apply. Without it they are always decoded: the file
    /// may be one this version failed to read.
    func fetchRemote(policy: URLRequest.CachePolicy = .useProtocolCachePolicy,
                     holdsPayload: Bool = false) async throws -> Payload? {
        guard let fallbackURL else { return try await fetch(feedURL, policy, holdsPayload) }
        do {
            return try await fetch(feedURL, policy, holdsPayload)
        } catch FeedError.badResponse(404) {
        } catch is DecodingError {
        }
        // Any other failure (offline, a server error) would only fail twice.
        return try await fetch(fallbackURL, policy, holdsPayload)
    }

    private func fetch(_ url: URL, _ policy: URLRequest.CachePolicy, _ holdsPayload: Bool) async throws -> Payload? {
        var request = URLRequest(url: url)
        request.cachePolicy = policy
        request.timeoutInterval = 20
        let (data, response) = try await session.data(for: request)
        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            throw FeedError.badResponse(http.statusCode)
        }
        if holdsPayload, let cached = try? Data(contentsOf: cacheURL), cached == data { return nil }
        let payload = try JSONDecoder().decode(Payload.self, from: data)
        try Task.checkCancellation()
        try? data.write(to: cacheURL, options: .atomic)   // best-effort last-good cache
        return payload
    }

    /// Last-good payload from disk, if any.
    func cachedPayload() -> Payload? {
        guard let data = try? Data(contentsOf: cacheURL) else { return nil }
        return try? JSONDecoder().decode(Payload.self, from: data)
    }
}

/// One refresh at a time per feed, including its disk-cache read and write.
@MainActor
@Observable
final class FeedLoader<Payload: Decodable & Sendable> {
    enum Phase: Equatable {
        case loading, loaded, offline, failed(String)
    }

    private(set) var phase: Phase = .loading
    private let service: FeedService<Payload>
    @ObservationIgnored private var checkedDisk = false
    @ObservationIgnored private var hasPayload = false
    @ObservationIgnored private var lastFetched: Date? {
        didSet { if let fetchedKey { UserDefaults.standard.set(lastFetched, forKey: fetchedKey) } }
    }
    private let fetchedKey: String?
    @ObservationIgnored private var inFlight: Freshness?
    @ObservationIgnored private var waiters: [CheckedContinuation<Bool, Never>] = []

    /// `remembersFetch` keeps the time of the last successful fetch across
    /// launches, for a feed checked less often than the app is opened.
    init(_ service: FeedService<Payload>, remembersFetch: Bool = false) {
        self.service = service
        fetchedKey = remembersFetch ? "lastFetched/\(service.cacheName)" : nil
        if let fetchedKey { lastFetched = UserDefaults.standard.object(forKey: fetchedKey) as? Date }
    }

    static func isStale(lastFetched: Date?, now: Date, maxAge: TimeInterval) -> Bool {
        guard let lastFetched else { return true }
        let age = now.timeIntervalSince(lastFetched)
        return age > maxAge || age < 0
    }

    func refreshIfStale(maxAge: TimeInterval, apply: @escaping (Payload) -> Void) async {
        guard !Task.isCancelled else { return }
        // Navigation can cancel one view while another still needs this feed.
        await Task {
            // A remembered fetch still leaves the disk copy to be read.
            guard !checkedDisk || Self.isStale(lastFetched: lastFetched, now: Date(), maxAge: maxAge) else { return }
            await refresh(force: false, maxAge: maxAge, apply: apply)
        }.value
    }

    /// How current a refresh has to be, weakest first: whatever the HTTP
    /// cache allows, or revalidated with the server.
    private enum Freshness: Int, Comparable {
        case automatic, revalidated
        static func < (a: Freshness, b: Freshness) -> Bool { a.rawValue < b.rawValue }
    }

    /// `force` is for a caller that must reach the server (a pull or an
    /// alert). With `maxAge`, a saved copy fetched that recently is enough.
    func refresh(force: Bool, maxAge: TimeInterval? = nil, apply: (Payload) -> Void) async {
        let wanted: Freshness = force ? .revalidated : .automatic
        // Share equivalent requests. A pull or alert arriving during a weaker
        // check still needs its own, after the first request has finished.
        while let running = inFlight {
            let finished = await withCheckedContinuation { waiters.append($0) }
            if finished && running >= wanted { return }
        }
        guard !Task.isCancelled else { return }
        let policy: URLRequest.CachePolicy = force ? .reloadRevalidatingCacheData : .useProtocolCachePolicy
        inFlight = wanted
        var finished = false
        defer {
            inFlight = nil
            let waiting = waiters
            waiters.removeAll()
            for waiter in waiting { waiter.resume(returning: finished) }
        }
        if !checkedDisk {
            let service = self.service
            let cached = await Task.detached(priority: .userInitiated) { service.cachedPayload() }.value
            guard !Task.isCancelled else { return }
            checkedDisk = true
            if let cached {
                apply(cached)
                hasPayload = true
                phase = .loaded
            }
        }
        if let maxAge, hasPayload, !Self.isStale(lastFetched: lastFetched, now: Date(), maxAge: maxAge) {
            finished = true
            return
        }
        do {
            // No cancellation check once this returns: a new payload is on disk
            // by then, and skipping `apply` would leave the old one on screen
            // while every later fetch found the file unchanged.
            if let payload = try await service.fetchRemote(policy: policy, holdsPayload: hasPayload) {
                apply(payload)
                hasPayload = true
            }
            lastFetched = Date()
            if phase != .loaded { phase = .loaded }
        } catch {
            guard !Task.isCancelled, !(error is CancellationError),
                  (error as? URLError)?.code != .cancelled else { return }
            lastFetched = nil
            phase = hasPayload ? .offline : .failed(error.localizedDescription)
        }
        finished = true
    }
}

/// Where the app's static files live: the three feeds and app-config.json.
/// An address on the app's own domain, so the files can move to another host
/// without stranding installed copies. Today it is GitHub Pages serving the
/// `docs/` folder of the `improv-app` repository, rebuilt twice a day.
/// (Through 1.9.1 the app read raw.githubusercontent.com directly; when that
/// repository was disabled, every installed copy lost its feeds.)
enum FeedHost {
    static let base = URL(string: "https://salimhafid.com/improv-app/")!
    static func file(_ name: String) -> URL { base.appendingPathComponent(name) }
}

extension FeedService where Payload == ShowsPayload {
    static var shows: FeedService {
        FeedService(feed: FeedHost.file("shows-v2.json"), fallbackFeed: FeedHost.file("shows.json"),
                    cacheName: "shows.cache.json")
    }
}
extension FeedService where Payload == ClassesPayload {
    static var classes: FeedService {
        FeedService(feed: FeedHost.file("classes.json"), cacheName: "classes.cache.json")
    }
}
extension FeedService where Payload == TalentPayload {
    static var talent: FeedService { FeedService(feed: FeedHost.file("talent.json"), cacheName: "talent.cache.json") }
}
