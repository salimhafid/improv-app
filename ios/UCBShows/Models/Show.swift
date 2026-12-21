import Foundation

/// Top-level payload of the shows feed, in either published form. Arrays decode
/// element-lossily: one malformed show or source row drops that row, never
/// the whole feed.
///
/// `shows.json` repeats everything on every performance. `shows-v2.json` lists
/// what a run's performances share once, under `productions`; each show names
/// its production by position (`p`) and carries only its own fields, which
/// win. Both decode to the same shows, and the on-disk cache may hold either.
struct ShowsPayload: Decodable {
    let generatedAt: String?
    let count: Int?
    let sources: [SourceInfo]?
    let shows: [Show]

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case count
        case sources
        case productions
        case shows
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        generatedAt = try c.decodeIfPresent(String.self, forKey: .generatedAt)
        count = try c.decodeIfPresent(Int.self, forKey: .count)
        sources = (try c.decodeIfPresent(Lossy<SourceInfo>.self, forKey: .sources))?.elements
        if c.contains(.productions) {
            shows = try Self.performances(
                of: c.decode([Production].self, forKey: .productions).map(\.shared),
                in: c.nestedUnkeyedContainer(forKey: .shows))
        } else {
            shows = try c.decode(Lossy<Show>.self, forKey: .shows).elements
        }
    }

    /// Never fails, so a malformed production keeps its place in the list and
    /// can't shift the positions the shows refer to.
    private struct Production: Decodable {
        let shared: Show?
        init(from decoder: Decoder) { shared = try? Show(from: decoder) }
    }

    /// A show pointing at no production fails the whole payload rather than
    /// dropping out quietly: the file is broken, and `FeedService` can still
    /// read the other form.
    private static func performances(of productions: [Show?],
                                     in rows: UnkeyedDecodingContainer) throws -> [Show] {
        var rows = rows
        var out: [Show] = []
        out.reserveCapacity(rows.count ?? 0)
        while !rows.isAtEnd {
            // Unlike a failed nested container, this always moves on a row.
            guard let c = try? rows.superDecoder().container(keyedBy: Show.CodingKeys.self) else { continue }
            guard let p = try? c.decode(Int.self, forKey: .production),
                  productions.indices.contains(p), let shared = productions[p] else {
                throw DecodingError.dataCorrupted(.init(
                    codingPath: rows.codingPath, debugDescription: "A show names no production"))
            }
            out.append(Show(from: c, production: shared))
        }
        return out
    }
}

/// One performer (or billed team) in a show's structured cast, straight from
/// the show page's /people/ profile links. `slug` keys into the talent
/// directory for exact matching.
struct CastMember: Codable, Hashable {
    let name: String
    let slug: String?

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        slug = try c.decodeIfPresent(String.self, forKey: .slug)
    }

    init(name: String, slug: String?) {
        self.name = name
        self.slug = slug
    }
}

/// A single upcoming show. Decoding is defensive: the scrapers can emit
/// `null`/empty for `start`, `end`, `image`, or `post_id`, and a regression can
/// mistype any field, so every field is optional-with-default and never aborts
/// decoding.
struct Show: Codable, Identifiable, Hashable {
    let postID: Int?
    let title: String
    let urlString: String?
    let slug: String?
    let dateRaw: String
    let start: String?
    let end: String?
    let hasTime: Bool
    let venue: String
    let venues: [String]
    let isLivestream: Bool
    let comedyTypes: [String]
    let imageString: String?
    let excerpt: String
    /// Full plain-text description scraped from the show's detail page / feed.
    /// Empty when the source provides only a short excerpt.
    let fullDescription: String
    /// Cast / lineup line (e.g. "Featuring: …"), best-effort and source-dependent.
    let cast: String
    /// Structured cast (names + talent-directory slugs) from the show page's
    /// profile links; empty when the page has none.
    let castList: [CastMember]
    let isFree: Bool
    let source: String
    let org: String
    let city: String

    // Derived once at decode time and stored: parsing dates / folding search
    // text on every access made each feed sort/filter re-run DateFormatter
    // work per show — a measured main-actor stall at feed scale.
    let startDate: Date?
    let endDate: Date?
    /// `yyyy-MM-dd` bucket key in venue-local time for grouping; "tba" when undated.
    let dayKey: String
    /// Pre-folded lowercase haystack for search matching.
    let searchHay: String
    /// UTF-8 bytes of `searchHay`. `String.contains` does Unicode
    /// canonical-equivalence matching with no early exit, so a *miss* scans the
    /// whole haystack — the same defect measured at 3.4 ms per keystroke over
    /// one city's classes, and the shows feed is an order of magnitude larger.
    /// Both sides are already folded and lowercased, so a byte compare is the
    /// same predicate far cheaper (see `SearchText.contains`).
    let searchBytes: [UInt8]

    enum CodingKeys: String, CodingKey {
        case postID = "post_id"
        case title
        case urlString = "url"
        case slug
        case dateRaw = "date_raw"
        case start
        case end
        case hasTime = "has_time"
        case venue
        case venues
        case isLivestream = "is_livestream"
        case comedyTypes = "comedy_types"
        case imageString = "image"
        case excerpt
        case fullDescription = "description"
        case cast
        case castList = "cast_members"
        case isFree = "is_free"
        case source
        case org
        case city
        /// Position of the show's production; only in `shows-v2.json`.
        case production = "p"
    }

    init(from decoder: Decoder) throws {
        self.init(from: try decoder.container(keyedBy: CodingKeys.self), production: nil)
    }

    /// `production` supplies every field the row itself doesn't carry.
    init(from c: KeyedDecodingContainer<CodingKeys>, production: Show?) {
        func field<T>(_ key: CodingKeys, _ shared: T?, _ own: @autoclosure () -> T) -> T {
            if let shared, !c.contains(key) { return shared }
            return own()
        }
        // `try?` throughout, and `Lossy` for the inner arrays: a wrong-typed
        // value or one bad element drops that field to its default, never the
        // whole row (the payload's `Lossy<Show>` would silently discard it).
        postID = field(.postID, production?.postID, try? c.decodeIfPresent(Int.self, forKey: .postID))
        title = field(.title, production?.title,
                      (try? c.decodeIfPresent(String.self, forKey: .title)) ?? "Untitled show")
        urlString = field(.urlString, production?.urlString,
                          Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .urlString)))
        slug = field(.slug, production?.slug, Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .slug)))
        dateRaw = field(.dateRaw, production?.dateRaw,
                        (try? c.decodeIfPresent(String.self, forKey: .dateRaw)) ?? "")
        start = field(.start, production?.start, Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .start)))
        end = field(.end, production?.end, Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .end)))
        hasTime = field(.hasTime, production?.hasTime,
                        (try? c.decodeIfPresent(Bool.self, forKey: .hasTime)) ?? false)
        venue = field(.venue, production?.venue, (try? c.decodeIfPresent(String.self, forKey: .venue)) ?? "")
        venues = field(.venues, production?.venues,
                       (try? c.decodeIfPresent(Lossy<String>.self, forKey: .venues))?.elements ?? [])
        isLivestream = field(.isLivestream, production?.isLivestream,
                             (try? c.decodeIfPresent(Bool.self, forKey: .isLivestream)) ?? false)
        comedyTypes = field(.comedyTypes, production?.comedyTypes,
                            (try? c.decodeIfPresent(Lossy<String>.self, forKey: .comedyTypes))?.elements ?? [])
        imageString = field(.imageString, production?.imageString,
                            Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .imageString)))
        excerpt = field(.excerpt, production?.excerpt,
                        (try? c.decodeIfPresent(String.self, forKey: .excerpt)) ?? "")
        fullDescription = field(.fullDescription, production?.fullDescription,
                                (try? c.decodeIfPresent(String.self, forKey: .fullDescription)) ?? "")
        cast = field(.cast, production?.cast, (try? c.decodeIfPresent(String.self, forKey: .cast)) ?? "")
        castList = field(.castList, production?.castList,
                         ((try? c.decodeIfPresent(Lossy<CastMember>.self, forKey: .castList))?.elements ?? [])
                             .filter { !$0.name.isEmpty })
        isFree = field(.isFree, production?.isFree, (try? c.decodeIfPresent(Bool.self, forKey: .isFree)) ?? false)
        // An empty string is the scrapers' own "unset" (`make_show` starts
        // from ""), so it takes the same fallback as an absent key.
        source = field(.source, production?.source,
                       Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .source)) ?? "ucb_ny")
        org = field(.org, production?.org,
                    Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .org)) ?? "UCB")
        city = field(.city, production?.city,
                     Self.nonEmpty(try? c.decodeIfPresent(String.self, forKey: .city)) ?? "New York")

        let tz = City(rawValue: city)?.timeZone ?? .newYork
        startDate = start.flatMap { DateUtils.parse($0, in: tz) }
        endDate = end.flatMap { DateUtils.parse($0, in: tz) }
        dayKey = startDate.map { DateUtils.dayKey($0, in: tz) } ?? "tba"
        if let production, !c.contains(.title), !c.contains(.excerpt), !c.contains(.comedyTypes) {
            searchHay = production.searchHay
            searchBytes = production.searchBytes
        } else {
            searchHay = (title + " " + excerpt + " " + comedyTypes.joined(separator: " "))
                .folding(options: .diacriticInsensitive, locale: .current).lowercased()
            searchBytes = Array(searchHay.utf8)
        }
    }

    private static func nonEmpty(_ s: String?) -> String? {
        guard let s, !s.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        return s
    }

    /// Encodable so saved ("I'm Going") shows persist as full objects and stay
    /// renderable even after they drop out of the live feed.
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encodeIfPresent(postID, forKey: .postID)
        try c.encode(title, forKey: .title)
        try c.encodeIfPresent(urlString, forKey: .urlString)
        try c.encodeIfPresent(slug, forKey: .slug)
        try c.encode(dateRaw, forKey: .dateRaw)
        try c.encodeIfPresent(start, forKey: .start)
        try c.encodeIfPresent(end, forKey: .end)
        try c.encode(hasTime, forKey: .hasTime)
        try c.encode(venue, forKey: .venue)
        try c.encode(venues, forKey: .venues)
        try c.encode(isLivestream, forKey: .isLivestream)
        try c.encode(comedyTypes, forKey: .comedyTypes)
        try c.encodeIfPresent(imageString, forKey: .imageString)
        try c.encode(excerpt, forKey: .excerpt)
        try c.encode(fullDescription, forKey: .fullDescription)
        try c.encode(cast, forKey: .cast)
        try c.encode(castList, forKey: .castList)
        try c.encode(isFree, forKey: .isFree)
        try c.encode(source, forKey: .source)
        try c.encode(org, forKey: .org)
        try c.encode(city, forKey: .city)
    }
}

// MARK: - Stable identity & derived display values

extension Show {
    /// Stable identity for diffing/`Identifiable`. Source-prefixed so ids are
    /// unique across sources (e.g. Magnet's numeric /show/ ids vs Annoyance's
    /// numeric ThunderTix ids). Falls back through slug → url → post id → title.
    var id: String {
        let raw = slug ?? urlString ?? postID.map(String.init) ?? title
        return source.isEmpty ? raw : "\(source)/\(raw)"
    }

    var url: URL? {
        guard let urlString, let u = URL(string: urlString),
              u.scheme == "http" || u.scheme == "https" else { return nil }
        return u
    }

    var imageURL: URL? {
        guard let imageString, let u = URL(string: imageString),
              u.scheme == "http" || u.scheme == "https" else { return nil }
        return u
    }

    /// The venue's timezone, from the show's city (feed start values are
    /// timezone-naive venue-local times).
    var cityTimeZone: TimeZone {
        City(rawValue: city)?.timeZone ?? .newYork
    }

    var isMultiDay: Bool {
        guard let endDate, let startDate else { return false }
        return !DateUtils.calendar(in: cityTimeZone).isDate(endDate, inSameDayAs: startDate)
    }

    /// Short time shown on cards, e.g. "7:00 PM". Multi-day → "Multiple days";
    /// falls back to formatting the parsed start when `dateRaw` has no time, and
    /// only claims "Time TBA" when no time is known at all.
    var timeLabel: String {
        if let t = Self.extractTime(from: dateRaw) { return t }
        if isMultiDay { return "Multiple days" }
        if hasTime, let startDate { return DateUtils.timeString(startDate, in: cityTimeZone) }
        return "Time TBA"
    }

    private static func extractTime(from raw: String) -> String? {
        // Trailing word boundary: "10:00 amazing" is not "10:00 AM".
        guard let range = raw.range(of: #"\d{1,2}:\d{2}\s*[AaPp][Mm]\b"#, options: .regularExpression)
        else { return nil }
        return raw[range].uppercased().replacingOccurrences(of: "  ", with: " ")
    }

    var primaryType: String? { comedyTypes.first }

    /// A "Featuring:/Cast:/Lineup:" label, used to pull the lineup out of the
    /// description into its own section. Word-anchored so "podcast:" doesn't
    /// split a description.
    private static let castLabel = #"\b(?:featuring|cast|line\s*-?up)\s*:\s*"#

    /// Splits the detail copy into the body blurb and the cast list, pulling a
    /// trailing "Featuring: …" clause out of the description so the lineup renders
    /// as a distinct Cast section instead of trailing the blurb. Prefers the
    /// separately-scraped `cast` field for the names when present.
    private var detailParts: (body: String, cast: String) {
        let full = fullDescription.trimmingCharacters(in: .whitespacesAndNewlines)
        let source = full.isEmpty ? excerpt : full
        let field = Self.stripCastLabel(cast)
        if let r = source.range(of: Self.castLabel,
                                options: [.regularExpression, .caseInsensitive]) {
            let body = String(source[..<r.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
            // The cast is only the label's own paragraph — descriptions keep
            // their paragraph breaks now, and copy after the lineup (ticket
            // prices etc.) belongs to the body, not the Cast section.
            var lines = source[r.upperBound...].components(separatedBy: "\n")
                .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }[...]
            var inline = lines.popFirst() ?? ""
            lines = lines.drop(while: \.isEmpty)
            // Two teams billed over three lines: "Reunion Tour", "&", "Mom's World".
            if lines.first == "&" {
                lines = lines.dropFirst().drop(while: \.isEmpty)
                if let second = lines.popFirst() { inline += " & " + second }
            }
            // The rule that usually closes the lineup would be left dangling.
            let rest = lines.drop { $0.allSatisfy { "-–—".contains($0) } }
                .joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            return ([body, rest].filter { !$0.isEmpty }.joined(separator: "\n\n"),
                    field.isEmpty ? inline : field)
        }
        return (source, field)
    }

    /// Body copy for the detail page — the description with only the
    /// "Featuring: …" lineup removed (it's shown separately). Falls back to the excerpt.
    var detailText: String { detailParts.body }

    /// The lineup for the dedicated Cast section. Empty when unknown.
    var castLine: String { detailParts.cast }

    var hasCast: Bool { !detailParts.cast.isEmpty }

    /// Cast entries for display/matching: the structured list (names +
    /// directory slugs) when the show page provided profile links, otherwise
    /// names parsed out of the cast text line with nil slugs.
    var castEntries: [CastMember] {
        if !castList.isEmpty { return castList }
        return castMembers.map { CastMember(name: $0, slug: nil) }
    }

    /// Individual performer names split out of the cast line ("A, B & C" /
    /// "A, B, and C" → ["A", "B", "C"]). Parenthetical credits — "Connor
    /// Ratliff (Dead Eyes, The Marvelous Mrs. Maisel)" — are dropped before
    /// splitting so their inner commas don't shred the name. Best-effort;
    /// entries that don't look like names (too long/short) are dropped.
    /// Used as a fallback when the page had no structured cast links.
    var castMembers: [String] {
        let line = castLine
        guard !line.isEmpty else { return [] }
        let unified = line
            .replacingOccurrences(of: #"\([^)]*\)"#, with: "", options: .regularExpression)
            .replacingOccurrences(of: #"\s*&\s*"#, with: ", ", options: .regularExpression)
            .replacingOccurrences(of: #",?\s+and\s+"#, with: ", ", options: .regularExpression)
        var seen = Set<String>()
        return unified.split(separator: ",").compactMap { piece in
            let name = piece.trimmingCharacters(in: .whitespacesAndNewlines)
                .trimmingCharacters(in: CharacterSet(charactersIn: ".!"))
            guard name.count >= 3, name.count <= 50, seen.insert(name).inserted else { return nil }
            return name
        }
    }

    private static func stripCastLabel(_ s: String) -> String {
        var t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        if let r = t.range(of: "^" + castLabel,
                           options: [.regularExpression, .caseInsensitive]) {
            t.removeSubrange(r)
        }
        return t.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Short source label for card/detail badges, e.g. "UCB · NYC".
    var sourceLabel: String {
        let cityShort = City(rawValue: city)?.short ?? city
        return cityShort.isEmpty ? org : "\(org) · \(cityShort)"
    }

    /// UCB's city/building tag: "NY - 14TH ST. " / "NY – 14th St. " / "LA - ",
    /// either dash, any case. Anchored at the start so a venue that merely
    /// contains one of the tags is left alone.
    private static let venuePrefix = #"^\s*(?:NY|LA)\s*[-–]\s*(?:14TH ST\.?\s*)?"#

    /// Strips scraper boilerplate from a raw venue name for feed rows and the
    /// venue picker (ideally the scraper drops it upstream). The same rule as
    /// `Ticket.cleanVenue`, which covers tickets and passes, so a feed row and
    /// its ticket print one name.
    static func cleanVenueName(_ raw: String) -> String {
        raw.replacingOccurrences(of: venuePrefix, with: "",
                                 options: [.regularExpression, .caseInsensitive])
            .trimmingCharacters(in: .whitespaces)
    }

    /// Compact venue label for rows, e.g. "Mainstage" / "Upstairs", or
    /// "Livestream" for a venue-less stream.
    var shortVenue: String {
        if venue.isEmpty { return isLivestream ? "Livestream" : "" }
        return Self.cleanVenueName(venue)
    }
}
