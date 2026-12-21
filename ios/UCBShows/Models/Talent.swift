import Foundation

/// Top-level payload returned by the `/talent.json` endpoint.
struct TalentPayload: Decodable {
    let generatedAt: String?
    let count: Int?
    let people: [TalentPerson]

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case count
        case people
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        generatedAt = try c.decodeIfPresent(String.self, forKey: .generatedAt)
        count = try c.decodeIfPresent(Int.self, forKey: .count)
        // Element-lossy: one malformed person never aborts the directory.
        people = try c.decode(Lossy<TalentPerson>.self, forKey: .people).elements
    }
}

/// One person in the UCB talent directory (NY performers / DCM / teachers).
/// Decoding is defensive, matching the show/class models.
struct TalentPerson: Decodable, Identifiable, Hashable {
    let name: String
    let slug: String
    let urlString: String?
    let imageString: String?
    let groups: [String]
    let bio: String

    enum CodingKeys: String, CodingKey {
        case name, slug, groups, bio
        case urlString = "url"
        case imageString = "image"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        // `try?` + `Lossy`: a wrong-typed value or one bad group drops that
        // field, never the whole person.
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        slug = (try? c.decodeIfPresent(String.self, forKey: .slug)) ?? ""
        urlString = try? c.decodeIfPresent(String.self, forKey: .urlString)
        imageString = try? c.decodeIfPresent(String.self, forKey: .imageString)
        groups = (try? c.decodeIfPresent(Lossy<String>.self, forKey: .groups))?.elements ?? []
        bio = (try? c.decodeIfPresent(String.self, forKey: .bio)) ?? ""
    }

    var id: String { slug }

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

    /// The one city tag shown in the UI. LA membership wins (matches the
    /// directory's mutually exclusive city filters); everyone else — NY
    /// roster, DCM talent, teachers — reads as New York.
    var cityLabel: String {
        groups.contains("la") ? "LA" : "New York"
    }

    /// The shows whose cast includes this person, soonest first: an exact slug
    /// match when the show has structured cast, a name match (`key` is their
    /// `nameKey`) otherwise. Names have to be parsed out of the description by
    /// regex, so a text shared by a run of performances is read once. Slow all
    /// the same at feed scale; call it off the main actor.
    static func shows(in shows: [Show], featuring slug: String, nameKey key: String) -> [Show] {
        struct Billing: Hashable { let description, excerpt, cast: String }
        var verdicts: [Billing: Bool] = [:]
        func billed(_ show: Show) -> Bool {
            show.castEntries.contains { $0.slug == slug || nameKey($0.name) == key }
        }
        return shows
            .filter { show in
                guard show.castList.isEmpty else { return billed(show) }
                let text = Billing(description: show.fullDescription, excerpt: show.excerpt, cast: show.cast)
                if let known = verdicts[text] { return known }
                let verdict = billed(show)
                verdicts[text] = verdict
                return verdict
            }
            .sorted { ($0.startDate ?? .distantFuture) < ($1.startDate ?? .distantFuture) }
    }

    /// Latin letters `diacriticInsensitive` folding leaves alone (they carry
    /// no combining mark). Without this the `[^a-z0-9 ]` strip below would
    /// turn "Søren" into "sren", and a cast line typed as "Soren" would miss.
    private static let latinFolds: [Character: String] = [
        "ø": "o", "ł": "l", "ß": "ss", "æ": "ae", "œ": "oe", "đ": "d", "ð": "d", "þ": "th",
    ]

    /// Normalized key for matching cast-line names to directory entries:
    /// lowercased, diacritic-folded, parentheticals ("(AB)") and punctuation
    /// dropped, whitespace collapsed.
    static func nameKey(_ raw: String) -> String {
        var t = raw.folding(options: .diacriticInsensitive, locale: .current).lowercased()
        if t.contains(where: { latinFolds[$0] != nil }) {
            t = t.map { latinFolds[$0] ?? String($0) }.joined()
        }
        t = t.replacingOccurrences(of: #"\s*\([^)]*\)"#, with: "", options: .regularExpression)
        t = t.replacingOccurrences(of: #"[^a-z0-9 ]"#, with: "", options: .regularExpression)
        return t.split(separator: " ").joined(separator: " ")
    }
}
