// Standalone logic tests for the pure Swift layer (models, date utils, section
// building). Compiled straight against the app sources — no Xcode test target.
// The compile line (which app files are in, in what order) lives in
// run_tests.sh at the repo root; run that rather than copying it here.
import Foundation

var failures = 0

func check(_ condition: Bool, _ label: String) {
    if condition { print("ok   \(label)") } else { failures += 1; print("FAIL \(label)") }
}

func checkEqual<T: Equatable>(_ got: T, _ want: T, _ label: String) {
    if got == want { print("ok   \(label)") } else {
        failures += 1
        print("FAIL \(label): got \(got), want \(want)")
    }
}

// MARK: fixtures

/// The harness clock: 2026-07-31 12:00 in New York (11:00 Chicago, 09:00 LA).
/// Every dated fixture below is in August 2026, so it stays "upcoming" no
/// matter when the suite runs, and nothing here can straddle a real midnight.
let fixedNow = DateUtils.parseTimestamp("2026-07-31T16:00:00+00:00")!

func classItem(_ fields: [String: Any]) -> ClassItem {
    let data = try! JSONSerialization.data(withJSONObject: fields)
    return try! JSONDecoder().decode(ClassItem.self, from: data)
}

func show(_ fields: [String: Any]) -> Show {
    let data = try! JSONSerialization.data(withJSONObject: fields)
    return try! JSONDecoder().decode(Show.self, from: data)
}

func talentPerson(_ fields: [String: Any]) -> TalentPerson {
    let data = try! JSONSerialization.data(withJSONObject: fields)
    return try! JSONDecoder().decode(TalentPerson.self, from: data)
}

func ucbClass(_ title: String, source: String = "ucb_ny", level: String = "",
              start: String? = nil) -> ClassItem {
    var f: [String: Any] = ["title": title, "source": source, "level": level,
                            "city": source == "ucb_la" ? "Los Angeles" : "New York",
                            "org": "UCB"]
    if let start { f["start"] = start }
    return classItem(f)
}

/// A shows store with the persisted filters ignored and the clock pinned.
@MainActor
func showsStore() -> ShowsStore {
    let store = ShowsStore()
    store.filters = Filters()   // ignore anything a previous run persisted
    store.now = { fixedNow }
    return store
}

// MARK: tests

func testClassCurriculum() {
    for source in ["ucb_ny", "ucb_la", "ucb_online"] {
        for (rank, number) in [101, 201, 301, 401].enumerated() {
            checkEqual(ClassCurriculum.course(source: source, title: "Improv \(number)"),
                       .init(curriculum: .improvCore, rank: rank), "\(source) improv \(number) rank")
        }
        for (rank, number) in [101, 201, 301].enumerated() {
            checkEqual(ClassCurriculum.course(source: source, title: "Sketch \(number)"),
                       .init(curriculum: .sketchCore, rank: rank), "\(source) sketch \(number) rank")
        }
    }
    for number in 1...4 {
        checkEqual(ClassCurriculum.course(source: "brooklyn_cc", title:
                   "[Sep-Oct] Improv Level \(number): Long Forms w/ Andy Junk (Tuesday)"),
                   .init(curriculum: .improvCore, rank: number - 1), "BCC season-tagged improv \(number)")
    }
    for number in 1...2 {
        checkEqual(ClassCurriculum.course(source: "brooklyn_cc", title:
                   "[Aug-Oct] [Virtual] Sketch: Level \(number) w/ Devin Bockrath (Monday)"),
                   .init(curriculum: .sketchCore, rank: number - 1), "BCC repeated tags sketch \(number)")
    }
    checkEqual(ClassCurriculum.course(source: "ucb_online", title: "ONLINE Sketch 101"),
               .init(curriculum: .sketchCore, rank: 0), "online title prefix without level fallback")
    checkEqual(ClassCurriculum.course(source: "ucb_ny", title: "  iMpRoV  201: Intensive"),
               .init(curriculum: .improvCore, rank: 1), "core prefix ignores case and spacing")
    checkEqual(ClassCurriculum.course(source: "ucb_ny", title: "Improv 101 Drop-In",
                                     level: "Improv Workshops & Drop-Ins"),
               .init(curriculum: .improvCore, rank: 0), "numbered drop-in stays with core course")
    checkEqual(ClassCurriculum.course(source: "ucb_ny", title: "Renamed course",
                                     level: "Improv 201: The Game of the Scene"),
               .init(curriculum: .improvCore, rank: 1), "canonical level supports renamed course")
    for title in ["Musical Improv 101", "ONLINE Musical Improv 101", "Advanced Study Improv",
                  "Advanced Sketch 101", "Sketch 999", "Sketch 401", "Improv 1010", "Improv 101A",
                  "Improv 0101"] {
        checkEqual(ClassCurriculum.course(source: "ucb_ny", title: title, level: "Improv 101"), nil,
                   "explicit non-core title defeats misleading level: \(title)")
    }
    for title in ["Musical Improv Level 1", "Sketch: Level 3", "Improv Level 5", "Improv Level 11",
                  "Improv 101", "Drop-In Intro to BCC Improv", "Workshop for Improv Level 1 graduates"] {
        checkEqual(ClassCurriculum.course(source: "brooklyn_cc", title: "[Aug-Oct] \(title)"), nil,
                   "BCC non-core course stays out: \(title)")
    }
    checkEqual(ClassCurriculum.course(source: "ucb_ny", title: "Improv Drop-In"), nil,
               "unnumbered drop-in stays outside core")
    for source in ["magnet", "second_city", "io_chicago", "ucb_unknown", ""] {
        checkEqual(ClassCurriculum.course(source: source, title: "Improv 101", level: "Sketch 101"), nil,
                   "core curriculum is source-scoped: \(source)")
    }
}

@MainActor
func testSubjectGroups() {
    // Both core curricula lead, ordered by level with a start-date tiebreak.
    let items = [
        ucbClass("Character 101", level: "Character", start: "2026-08-01T19:00:00"),
        ucbClass("Improv 201", level: "Improv 201: The Game of the Scene", start: "2026-08-05T19:00:00"),
        ucbClass("Improv 101", level: "Improv 101: Improv Basics", start: "2026-09-01T19:00:00"),
        ucbClass("Improv 101", level: "Improv 101: Improv Basics", start: "2026-08-01T19:00:00"),
        ucbClass("Sketch 301", level: "Sketch 301", start: "2026-08-01T19:00:00"),
        ucbClass("Sketch 101", level: "Sketch 101", start: "2026-09-01T19:00:00"),
        ucbClass("Sketch from Improv", level: "Featured Programs"),
    ]
    let groups = ClassesStore.subjectGroups(from: items, source: "ucb_ny")
    checkEqual(groups.map(\.id), ["ucb_ny/improv_core", "ucb_ny/sketch_core",
                                  "ucb_ny/Sketch & Writing", "ucb_ny/Acting & Character"],
               "both core groups pinned first, ids scoped to the school")
    let core = groups[0]
    checkEqual(core.title, "Improv Core", "improv core group title")
    checkEqual(core.classes.map(\.title), ["Improv 101", "Improv 101", "Improv 201"],
               "core ordered 101→401")
    check(core.classes[0].start == "2026-08-01T19:00:00", "same rank ordered by date")
    checkEqual(groups[1].title, "Sketch Core", "sketch core group title")
    checkEqual(groups[1].classes.map(\.title), ["Sketch 101", "Sketch 301"],
               "sketch core rank takes precedence over date")
    checkEqual(groups.flatMap(\.classes).count, items.count, "every UCB class appears in exactly one group")
    checkEqual(groups[2].classes.map(\.title), ["Sketch from Improv"],
               "core sketches are removed from the ordinary sketch bucket")

    let nonUCB = [classItem(["title": "Improv 101", "source": "magnet", "level": "Improv",
                             "city": "New York"])]
    checkEqual(ClassesStore.subjectGroups(from: nonUCB, source: "magnet").map(\.id),
               ["magnet/Improv"], "other schools retain their existing subject groups")

    let bccTitles = ["[Aug-Oct] Sketch: Level 2 w/ Teacher", "[Aug-Oct] Improv Level 4: Long Forms",
                     "[Aug-Oct] Musical Improv Level 1: Structure", "[Aug-Oct] Improv Level 1: Intro",
                     "[Aug-Oct] Sketch: Level 1 w/ Teacher", "Drop-In Intro to BCC Improv"]
    let bcc = bccTitles.enumerated().map { index, title in
        classItem(["id": String(index), "source": "brooklyn_cc", "title": title, "city": "New York"])
    }
    let bccGroups = ClassesStore.subjectGroups(from: bcc, source: "brooklyn_cc")
    checkEqual(bccGroups.map(\.title), ["Improv Core", "Sketch Core", "Musical Improv", "Workshops & Drop-Ins"],
               "BCC splits improv and sketch core ahead of remaining subjects")
    checkEqual(bccGroups[0].classes.map(\.title), [bccTitles[3], bccTitles[1]], "BCC improv level order")
    checkEqual(bccGroups[1].classes.map(\.title), [bccTitles[4], bccTitles[0]], "BCC sketch level order")
    checkEqual(bccGroups.flatMap(\.classes).map(\.id).sorted(), bcc.map(\.id).sorted(),
               "BCC core and remaining buckets neither duplicate nor lose any class")

    let prerequisites = classItem(["source": "ucb_ny", "title": "Advanced Scene Workshop",
                                  "description": "Prerequisites: Improv 101 and Sketch 101."])
    checkEqual(ClassesStore.subjectGroups(from: [prerequisites], source: "ucb_ny").map(\.title),
               ["Workshops & Drop-Ins"], "description prerequisites cannot promote a course to core")

    // Subject buckets come out in the catalog's fixed order, not input order.
    let mixed = [
        classItem(["title": "Clown One", "source": "brooklyn_cc", "level": "Clown", "city": "New York"]),
        classItem(["title": "Sketch Writing Intensive", "source": "brooklyn_cc", "level": "Sketch", "city": "New York"]),
        classItem(["title": "Musical Improv 101", "source": "brooklyn_cc", "level": "Musical", "city": "New York"]),
        classItem(["title": "House Team Improv", "source": "brooklyn_cc", "level": "Improv", "city": "New York"]),
    ]
    checkEqual(ClassesStore.subjectGroups(from: mixed, source: "brooklyn_cc").map(\.title),
               ["Improv", "Musical Improv", "Sketch & Writing", "Clowning"],
               "subject buckets in fixed order regardless of input order")

    // Within a non-core bucket: date ascending, undated last, title tiebreak.
    let dated = [
        classItem(["title": "Someday Workshop", "source": "magnet", "level": "Improv", "city": "New York"]),
        classItem(["title": "September Jam", "source": "magnet", "level": "Improv",
                   "city": "New York", "start": "2026-09-10T19:00:00"]),
        classItem(["title": "August Jam", "source": "magnet", "level": "Improv",
                   "city": "New York", "start": "2026-08-20T19:00:00"]),
    ]
    checkEqual(ClassesStore.subjectGroups(from: dated, source: "magnet").first?.classes.map(\.title),
               ["August Jam", "September Jam", "Someday Workshop"],
               "non-core bucket sorted by date, undated last")
}

func testSubjectClassification() {
    let subject = { (title: String) in ClassItem.classifySubject(level: "", title: title) }
    // Whole-word matching: "jam" used to match "James" and file iO's core
    // classes under Workshops (real titles from the live feed).
    checkEqual(subject("iO Improv Level 4 with James Dugan"), "Improv", "\"jam\" does not match James")
    checkEqual(subject("iO Improv Level 5 with Dani James"), "Improv", "…nor a James surname")
    checkEqual(classItem(["title": "Improv Level 4 with James Dugan", "source": "io_chicago",
                          "level": "Improv", "city": "Chicago"]).subject, "Improv",
               "the decoded item files the same way")
    checkEqual(subject("Thursday Night Jam"), "Workshops & Drop-Ins", "a real jam still lands in workshops")
    checkEqual(subject("Drop-In Improv"), "Workshops & Drop-Ins", "hyphenated drop-in")
    checkEqual(subject("Drop In Improv"), "Workshops & Drop-Ins", "spaced drop in")
    checkEqual(subject("Stand-Up 101"), "Stand-Up", "hyphenated stand-up")
    checkEqual(subject("Standup Basics"), "Stand-Up", "one-word standup")
    checkEqual(subject("On-Camera Acting"), "Acting & Character", "on-camera")
    checkEqual(subject("Clowning Intensive"), "Clowning", "stem match, and rule order beats 'intensive'")
    checkEqual(subject("Storytellers Lab"), "Storytelling", "stem match on storytell*")
    checkEqual(subject("Improv for Teens"), "Teens & Youth", "plural keyword")
    checkEqual(subject("Youngblood Sketch Show"), "Sketch & Writing", "'young' does not match Youngblood")
    checkEqual(subject("Podcasting Workshop"), "Workshops & Drop-Ins", "a whole-word keyword still matches")
}

func testClassScope() {
    checkEqual(SourceCatalog.classScope(for: ["ucb_ny"]).sorted(),
               ["brooklyn_cc", "magnet", "ucb_ny", "ucb_online", "wgis_ny"],
               "one NY theater scopes classes to every NY school, plus UCB Online for a UCB pick")
    check(SourceCatalog.classScope(for: ["ucb_la"]).contains("ucb_online"),
          "UCB LA brings UCB Online along too")
    check(!SourceCatalog.classScope(for: ["magnet"]).contains("ucb_online"),
          "a non-UCB pick in the same city does not")
    let mixed = SourceCatalog.classScope(for: ["ucb_ny", "annoyance"])
    check(mixed.contains("magnet") && mixed.contains("second_city"),
          "a cross-city pick spans both cities")
    check(!mixed.contains("ucb_la"), "an unpicked city stays out of scope")
    check(SourceCatalog.classScope(for: []).isEmpty,
          "empty selection keeps its no-scoping meaning")
    checkEqual(SourceCatalog.classScope(for: ["nope"]), ["nope"],
               "an unknown id stays alone — it must never widen to everything")
}

@MainActor
func testOnlinePseudoCity() {
    checkEqual(City.allCases.last, .online, "Online sorts after every real city")
    check(!SourceCatalog.byCity.contains { $0.city == .online },
          "the theater sidebar has no Online section")
    check(!SourceCatalog.showIDs.contains("ucb_online"), "UCB Online is never a shows theater")
    checkEqual(SourceCatalog.entry("ucb_online")?.city, .online, "the catalog knows UCB Online")
    check(SourceCatalog.isUCB("ucb_ny") && SourceCatalog.isUCB("ucb_la") && SourceCatalog.isUCB("ucb_online"),
          "isUCB covers all three UCB schools")
    check(!SourceCatalog.isUCB("magnet") && !SourceCatalog.isUCB(""), "…and nothing else")

    // Online classes are scheduled by the New York office: Eastern wall clock.
    let online = classItem(["title": "Improv 201", "source": "ucb_online", "city": "Online",
                            "org": "UCB", "start": "2026-08-14T19:00:00"])
    if let d = online.startDate {
        checkEqual(DateUtils.calendar(in: City.newYork.timeZone).component(.hour, from: d), 19,
                   "an Online class reads in Eastern time")
    } else { check(false, "online startDate parsed") }

    // Picking a UCB campus surfaces the Online folder — last, after the
    // city's schools; a non-UCB pick in the same city does not.
    let store = ClassesStore()
    store.apply(classesPayload([
        ["title": "Improv 101", "source": "ucb_ny", "city": "New York", "org": "UCB"],
        ["title": "Level One", "source": "magnet", "city": "New York", "org": "Magnet Theater"],
        ["title": "Improv 201", "source": "ucb_online", "city": "Online", "org": "UCB"],
    ]))
    let ucb = store.schoolFolders(theaters: ["ucb_ny"]).selected.map(\.id)
    checkEqual(ucb.first, "ucb_ny", "the picked campus leads")
    checkEqual(ucb.last, "ucb_online", "UCB Online folders last, under its own pseudo-city")
    check(!store.schoolFolders(theaters: ["magnet"]).selected.contains { $0.id == "ucb_online" },
          "a Magnet pick does not surface UCB Online")
    checkEqual(store.filtered(theaters: ["ucb_la"]).map(\.title), ["Improv 201"],
               "UCB LA scopes in the Online classes and nothing from New York")
}

func testClassItemDecoding() {
    let minimal = classItem([:])
    checkEqual(minimal.title, "Untitled class", "defensive title default")
    check(minimal.urlString == nil, "empty url -> nil")
    check(!minimal.isFull, "isFull defaults false")

    let c = classItem(["id": "44580", "source": "second_city", "city": "Chicago",
                       "start": "2026-08-29T12:00:00"])
    checkEqual(c.id, "second_city/44580", "id is source-prefixed")
    if let d = c.startDate {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "America/Chicago")!
        checkEqual(cal.component(.hour, from: d), 12, "start parsed in the class's own city zone")
    } else { check(false, "startDate parsed") }

    let js = classItem(["url": "javascript:alert(1)", "image": "data:text/html,x"])
    check(js.url == nil && js.imageURL == nil, "non-http urls rejected")

    // Field-lenient: a wrong-typed value drops that field, not the row.
    let odd = classItem(["title": "Odd", "source": "magnet", "id": 44580, "is_full": "yes",
                         "instructor": NSNull()])
    checkEqual(odd.rawID, "", "a numeric id drops to the default")
    check(!odd.isFull, "a string is_full drops to false")
    checkEqual(odd.instructor, "", "a null instructor drops to empty")

    // Location: the feed's one-line "where it meets".
    checkEqual(classItem(["location": "UCB Training Center, 242 E 14th St, New York"]).location,
               "UCB Training Center, 242 E 14th St, New York", "location decodes as published")
    checkEqual(classItem(["location": "Online"]).location, "Online", "an online class says Online")
    checkEqual(classItem(["title": "Old feed"]).location, "", "a feed without location -> empty")
    checkEqual(classItem(["location": ""]).location, "", "an empty location stays empty")
    checkEqual(classItem(["location": "  \n"]).location, "", "a blank location -> empty")
    let oddPlace = classItem(["title": "Odd place", "location": ["room": "B"]])
    checkEqual(oddPlace.location, "", "a wrong-typed location drops to empty")
    checkEqual(oddPlace.title, "Odd place", "...and keeps the row")
    checkEqual(classItem(["location": 14]).location, "", "a numeric location drops to empty")
    checkEqual(classItem(["location": NSNull()]).location, "", "a null location drops to empty")
}

func testShowDecodingAndDayKey() {
    let ny = show(["title": "Harold Night", "source": "ucb_ny", "city": "New York",
                   "start": "2026-08-01T23:30:00", "has_time": true])
    let chi = show(["title": "Late Jam", "source": "io_chicago", "city": "Chicago",
                    "start": "2026-08-01T23:30:00", "has_time": true])
    checkEqual(ny.dayKey, "2026-08-01", "NY late show buckets on its local day")
    checkEqual(chi.dayKey, "2026-08-01", "Chicago late show buckets on its local day")
    check(ny.startDate != chi.startDate, "same wall-clock in different cities is a different instant")
}

func testFieldLenientShowDecoding() {
    // One wrong-typed value or one bad array element used to throw out of
    // init(from:) and the payload's Lossy silently dropped the whole show.
    let odd = show(["title": "Odd Row", "source": "ucb_ny", "city": "New York",
                    "post_id": "abc",
                    "comedy_types": ["Improv", NSNull(), 7],
                    "cast_members": [["name": "Ana One", "slug": "ana-one"], "junk", ["slug": "nameless"]],
                    "venues": NSNull(),
                    "is_free": "yes",
                    "start": "2026-08-01T20:00:00", "has_time": true])
    checkEqual(odd.title, "Odd Row", "the row survives")
    check(odd.postID == nil, "a string post_id drops the field")
    checkEqual(odd.comedyTypes, ["Improv"], "a null inside comedy_types drops that element only")
    checkEqual(odd.castList.map(\.name), ["Ana One"], "a bad cast element drops; a nameless one is filtered")
    check(odd.venues.isEmpty, "a null venues list is empty")
    check(!odd.isFree, "a string is_free falls back to false")
    checkEqual(odd.dayKey, "2026-08-01", "…and the good fields still decode")

    // The scrapers' own "unset" is an empty string, which must take the same
    // fallback as an absent key — otherwise the id loses its source prefix
    // and the row matches no theater scope.
    let blank = show(["title": "Blank Source", "source": "", "org": "", "city": ""])
    checkEqual(blank.source, "ucb_ny", "empty source falls back like a missing one")
    checkEqual(blank.id, "ucb_ny/Blank Source", "…so the id keeps its source prefix")
    checkEqual(blank.org, "UCB", "empty org falls back")
    checkEqual(blank.city, "New York", "empty city falls back")

    let person = talentPerson(["name": "Ann Teacher", "slug": "ann", "groups": ["ny", 3, NSNull()], "bio": 12])
    checkEqual(person.groups, ["ny"], "a bad group element drops, the person stays")
    checkEqual(person.bio, "", "a wrong-typed bio drops to empty")
}

func testDaySectionGrouping() {
    let shows = [
        show(["title": "A", "source": "ucb_ny", "city": "New York",
              "start": "2026-08-01T20:00:00", "has_time": true]),
        show(["title": "B", "source": "ucb_ny", "city": "New York",
              "start": "2026-08-02T20:00:00", "has_time": true]),
        show(["title": "TBA", "source": "ucb_ny", "city": "New York"]),
    ]
    let sections = DaySection.group(shows)
    checkEqual(sections.map { $0.shows.map(\.title) }, [["A"], ["B"], ["TBA"]],
               "days sorted ascending, TBA last")
    checkEqual(sections.last!.title, "Dates to be announced", "TBA section title")
}

func testLossyPayloadDecoding() {
    let raw: [String: Any] = [
        "generated_at": "2026-07-22T12:00:00+00:00",
        "count": 3,
        "sources": [["id": "ucb_ny", "org": "UCB", "city": "New York",
                     "count": 2, "ok": true, "error": NSNull()],
                    ["id": 42]],  // malformed row: id is a number
        "shows": [["title": "Good A", "source": "ucb_ny", "city": "New York"],
                  "not an object",  // malformed element: not even a show
                  ["title": "Good B", "source": "ucb_ny", "city": "New York"]],
    ]
    let data = try! JSONSerialization.data(withJSONObject: raw)
    let payload = try? JSONDecoder().decode(ShowsPayload.self, from: data)
    checkEqual(payload?.shows.map(\.title), ["Good A", "Good B"],
               "one malformed show drops, the rest decode")

    // Multi-paragraph description: the Cast section takes only the
    // "Featuring:" paragraph; later copy (ticket prices) stays in the body.
    let descRaw: [String: Any] = ["title": "T", "source": "ucb_ny", "city": "New York",
        "description": "Body para one.\n\nBody para two.\n\nFeaturing: Ana One, Ben Two\n\nIn-person tickets are $15."]
    let descData = try! JSONSerialization.data(withJSONObject: descRaw)
    if let show = try? JSONDecoder().decode(Show.self, from: descData) {
        checkEqual(show.detailText, "Body para one.\n\nBody para two.\n\nIn-person tickets are $15.",
                   "body keeps its paragraphs and what follows the lineup")
        checkEqual(show.castLine, "Ana One, Ben Two", "cast bounded at its own paragraph")
    } else {
        check(false, "description fixture decodes")
    }
    // The type-mismatched row drops (Lossy), the good row survives; the
    // payload as a whole must never abort.
    checkEqual(payload?.sources?.map(\.id), ["ucb_ny"],
               "malformed source row drops without aborting the payload")

    let hay = show(["title": "Pérez Presents", "source": "ucb_ny", "city": "New York"])
    check(hay.searchHay.contains("perez presents"), "searchHay folds diacritics + case")
}

func testNameKeyFolding() {
    // `diacriticInsensitive` folds é/ñ but not ø/ł/ß/æ/œ — letters without a
    // combining mark. Before the fold those were stripped, so "Søren" → "sren".
    checkEqual(TalentPerson.nameKey("Søren Kierkegaard"), "soren kierkegaard", "ø folds to o")
    checkEqual(TalentPerson.nameKey("Łukasz Nowak"), "lukasz nowak", "ł folds to l")
    checkEqual(TalentPerson.nameKey("Straße"), "strasse", "ß folds to ss")
    checkEqual(TalentPerson.nameKey("Ærø Œuvre"), "aero oeuvre", "æ/œ fold to ae/oe")
    checkEqual(TalentPerson.nameKey("José Peña (LA)"), "jose pena", "combining-mark diacritics still fold")
    checkEqual(TalentPerson.nameKey("Søren"), TalentPerson.nameKey("Soren"), "a cast line typed plain matches")
}

// MARK: Tickets (Foundation-only model logic)

func testTicketBasics() {
    // cleanVenue strips city + building boilerplate, NY and LA alike.
    checkEqual(Ticket.cleanVenue("NY - 14TH ST. MAINSTAGE"), "MAINSTAGE", "NY hyphen + 14TH ST.")
    checkEqual(Ticket.cleanVenue("NY – 14th St. Mainstage"), "Mainstage", "NY en dash + 14th St.")
    checkEqual(Ticket.cleanVenue("NY - SUBCULTURE"), "SUBCULTURE", "NY without building")
    checkEqual(Ticket.cleanVenue("LA - FRANKLIN"), "FRANKLIN", "LA hyphen")
    checkEqual(Ticket.cleanVenue("LA – Annex"), "Annex", "LA en dash")
    checkEqual(Ticket.cleanVenue("Livestream"), "Livestream", "no prefix untouched")
    checkEqual(Ticket.cleanVenue(""), "", "empty")

    // whenLabel: empty (never the venue) when the start didn't parse.
    let undated = Ticket(kind: .reserved, orderID: "1", title: "Show", venueLabel: "NY - 14TH ST. MAINSTAGE",
                         source: "ucb_ny", start: nil, qrSVG: "<svg/>", releaseNonce: "n")
    checkEqual(undated.whenLabel, "", "undated whenLabel is empty, not the venue")
    let dated = Ticket(kind: .reserved, orderID: "2", title: "Show", venueLabel: "LA - FRANKLIN",
                       source: "ucb_la", start: "2026-06-26T19:00:00", qrSVG: "<svg/>", releaseNonce: "n")
    check(dated.whenLabel.contains("·"), "dated whenLabel has date · time, got \(dated.whenLabel)")
    check(dated.whenLabel.contains("7:00"), "dated whenLabel carries the venue-local time, got \(dated.whenLabel)")

    // isReleasable: false when undated; honours the one-hour cutoff via `now`.
    check(!undated.isReleasable(), "undated never releasable")
    let start = dated.startDate!
    check(dated.isReleasable(now: start.addingTimeInterval(-2 * 3600)), "2h out is releasable")
    check(!dated.isReleasable(now: start.addingTimeInterval(-3600 + 1)), "inside the hour is not")
    check(dated.isReleasable(now: start.addingTimeInterval(-3600 - 1)), "just outside the hour is")
    let noNonce = Ticket(kind: .reserved, orderID: "3", title: "Show", source: "ucb_ny",
                         start: "2026-06-26T19:00:00", qrSVG: "<svg/>")
    check(!noNonce.isReleasable(now: start.addingTimeInterval(-2 * 3600)), "no nonce -> not releasable")
    let sid = Ticket(kind: .studentID, title: "UCB Student ID", source: "ucb_ny", qrSVG: "<svg/>", releaseNonce: "n")
    check(!sid.isReleasable(now: .distantPast), "student ID never releasable")

    // isPast: reserved only, three hours after showtime.
    check(!dated.isPast(now: start.addingTimeInterval(2 * 3600)), "two hours in is not past yet")
    check(dated.isPast(now: start.addingTimeInterval(3 * 3600 + 1)), "past three hours it is")
    check(!sid.isPast(now: .distantFuture), "the student ID never expires")
    check(!undated.isPast(now: .distantFuture), "an undated ticket is never auto-expired")
    // The wallet found in tickets.json: ours, or one iCloud brought.
    checkEqual(SavedWallet.decide(signedOut: true, savedIsEmpty: false, holdsTickets: false), .discard,
               "after a sign-out another device's tickets are ignored")
    checkEqual(SavedWallet.decide(signedOut: true, savedIsEmpty: true, holdsTickets: true), .discard,
               "…whatever is held, and nothing is pushed back")
    checkEqual(SavedWallet.decide(signedOut: false, savedIsEmpty: false, holdsTickets: false), .adopt,
               "a device that never signed in adopts the iCloud wallet")
    checkEqual(SavedWallet.decide(signedOut: false, savedIsEmpty: false, holdsTickets: true), .adopt,
               "new tickets replace the ones held")
    checkEqual(SavedWallet.decide(signedOut: false, savedIsEmpty: true, holdsTickets: true), .keepOurs,
               "an empty wallet doesn't erase the one held")
    check(dated.venue?.id == "ucb_la" && undated.venue?.id == "ucb_ny", "venue resolves by source")
}

func testShowTextAnchors() {
    // The cast label is word-anchored: "podcast:" is not "cast:".
    let pod = show(["title": "P", "source": "ucb_ny", "city": "New York",
                    "description": "Our weekly podcast: live and unedited."])
    check(!pod.hasCast, "\"podcast:\" does not split off a cast section")
    checkEqual(pod.detailText, "Our weekly podcast: live and unedited.", "…and the body stays whole")
    let cast = show(["title": "C", "source": "ucb_ny", "city": "New York",
                     "description": "A show.\n\nCast: Ana One & Ben Two"])
    checkEqual(cast.castMembers, ["Ana One", "Ben Two"], "a real Cast: label still splits")

    // Copy after the lineup stays on the page, without the rule that closed it.
    func parts(_ description: String) -> [String] {
        let s = show(["title": "D", "source": "ucb_la", "city": "Los Angeles", "description": description])
        return [s.detailText, s.castLine]
    }
    checkEqual(parts("A show.\n\n——\n\nFeaturing: TBA\n\n—\n\nTickets are $5.\n\nUnder 17s need an adult."),
               ["A show.\n\n——\n\nTickets are $5.\n\nUnder 17s need an adult.", "TBA"],
               "a dash line after the lineup is dropped, the rest kept")
    checkEqual(parts("Cast: Ana One\n\nDoors at 7."), ["Doors at 7.", "Ana One"],
               "a label at the very start leaves no blank lines")
    checkEqual(parts("A show.\n\nCast: Ana One"), ["A show.", "Ana One"], "nothing after the lineup")
    checkEqual(parts("A show.\n\nCast: Ana One\n\n—-\n"), ["A show.", "Ana One"], "only a rule after the lineup")
    checkEqual(parts("A show.\n\nFeaturing:\n\nReunion Tour\n\n&\n\nMom’s World\n\n—-\n\nTeams"),
               ["A show.\n\nTeams", "Reunion Tour & Mom’s World"], "a billing split around a lone & is one lineup")

    // The time regex needs a trailing boundary: "10:00 amazing" is no time.
    let amazing = show(["title": "A", "source": "ucb_ny", "city": "New York",
                        "date_raw": "Sat 10:00 amazing hours", "start": "2026-08-01T20:00:00", "has_time": true])
    checkEqual(amazing.timeLabel, "8:00 PM", "\"10:00 amazing\" falls through to the parsed start")
    let pm = show(["title": "B", "source": "ucb_ny", "city": "New York", "date_raw": "Sat, Aug 1 at 7:30pm."])
    checkEqual(pm.timeLabel, "7:30PM", "a real time in date_raw is lifted verbatim")

    // Venue prefixes: anchored, and every UCB campus form.
    checkEqual(Show.cleanVenueName("NY - 14TH ST. Mainstage"), "Mainstage", "NY street tag stripped")
    checkEqual(Show.cleanVenueName("NY - Annex"), "Annex", "bare NY prefix stripped")
    checkEqual(Show.cleanVenueName("NY – Annex"), "Annex", "en-dash NY prefix stripped")
    checkEqual(Show.cleanVenueName("NY – 14th St. Mainstage"), "Mainstage",
               "the account page's mixed-case en-dash form strips the same way")
    checkEqual(Show.cleanVenueName("LA - FRANKLIN"), "FRANKLIN", "LA prefix stripped")
    checkEqual(Show.cleanVenueName("The NY - Room"), "The NY - Room", "a tag mid-name is left alone")
    checkEqual(Show.cleanVenueName("Mainstage"), "Mainstage", "a clean name passes through")
    checkEqual(show(["title": "V", "source": "ucb_la", "city": "Los Angeles", "venue": "LA - ANNEX"]).shortVenue,
               "ANNEX", "shortVenue uses the shared helper")
}

func testDateUtils() {
    let chicago = TimeZone(identifier: "America/Chicago")!
    check(DateUtils.parse("2026-08-29T12:00:00", in: chicago) != nil, "timed parse")
    checkEqual(DateUtils.parse("2026-08-14T19:00", in: chicago),
               DateUtils.parse("2026-08-14T19:00:00", in: chicago),
               "minute-precision parse keeps the time (UCB account scrape)")
    check(DateUtils.parse("2026-08-29", in: chicago) != nil, "date-only parse")
    check(DateUtils.parse("garbage", in: chicago) == nil, "garbage -> nil")
    // Unexpected shapes fail rather than guess midnight from the date prefix.
    check(DateUtils.parse("2026-08-29T12:00:00Z", in: chicago) == nil, "a zone suffix -> nil, not midnight")
    check(DateUtils.parse("2026-08-29T12:00:00+00:00", in: chicago) == nil, "an offset -> nil")
    check(DateUtils.parse("2026-08-29T12:00:00.500", in: chicago) == nil, "fractional seconds -> nil")
    check(DateUtils.parse("2026-08-29T12:00:00", in: City.online.timeZone) != nil, "the Online zone parses")
    testDateFastPath()
    check(DateUtils.parseTimestamp("2026-07-22T14:22:17.189113+00:00") != nil,
          "python 6-digit microseconds timestamp accepted")
    check(DateUtils.parseTimestamp("2026-07-22T14:22:17+00:00") != nil, "plain ISO accepted")

    let noonUTC = DateUtils.parseTimestamp("2026-08-01T12:00:00+00:00")!
    checkEqual(DateUtils.dayKey(noonUTC, in: TimeZone(identifier: "America/Los_Angeles")!),
               "2026-08-01", "dayKey in LA")
    // 3am UTC on the 2nd is still the evening of the 1st in LA.
    let lateUTC = DateUtils.parseTimestamp("2026-08-02T03:00:00+00:00")!
    checkEqual(DateUtils.dayKey(lateUTC, in: TimeZone(identifier: "America/Los_Angeles")!),
               "2026-08-01", "dayKey respects venue zone across midnight UTC")
}

/// `DateUtils.parseFixed` stands in for the formatter, so it has to agree with
/// it wherever it answers, and to answer for every real date.
func testDateFastPath() {
    let times = ["", "T00:00:00", "T01:30:00", "T02:30", "T03:00:00", "T12:15:30", "T23:59:59"]
    for zone in Set(City.allCases.map(\.timeZone)) {
        func formatter(_ format: String) -> DateFormatter {
            let f = DateFormatter()
            f.locale = Locale(identifier: "en_US_POSIX")
            f.timeZone = zone
            f.dateFormat = format
            return f
        }
        let byLength = [10: formatter("yyyy-MM-dd"), 16: formatter("yyyy-MM-dd'T'HH:mm"),
                        19: formatter("yyyy-MM-dd'T'HH:mm:ss")]
        var wrong: [String] = []
        for year in 2025...2028 {
            for month in 1...12 {
                for day in 1...31 {
                    for time in times {
                        let value = String(format: "%04d-%02d-%02d", year, month, day) + time
                        let want = byLength[value.count]!.date(from: value)
                        if DateUtils.parseFixed(value, in: zone) != want { wrong.append(value) }
                    }
                }
            }
        }
        check(wrong.isEmpty, "date parsing matches DateFormatter in \(zone.identifier) \(wrong.prefix(5))")
    }
    let ny = City.newYork.timeZone
    check(DateUtils.parse("2028-02-29", in: ny) != nil, "Feb 29 in a leap year")
    for bad in ["2027-02-29", "2026-02-30T20:00:00", "2026-03-08T02:30:00", "2026-08-01T24:00:00",
                "2026-08-01T20:60:00", "2026-08-01T20:00:00Z", "2026-08-01T20:00:00.5", "2026-08-01T20", ""] {
        checkEqual(DateUtils.parse(bad, in: ny), nil, "no date from \"\(bad)\"")
    }
    checkEqual(DateUtils.parse("2026-11-01T01:30:00", in: ny), DateUtils.parseTimestamp("2026-11-01T06:30:00Z"),
               "the hour that repeats in autumn is the second one")
}

func testFiltersDecoding() {
    func decode(_ json: String) -> Filters? {
        try? JSONDecoder().decode(Filters.self, from: Data(json.utf8))
    }
    // Persisted filters survive a schema change field by field: an unknown
    // DateWindow case or key resets that field alone.
    let drifted = decode(#"{"venue":"Mainstage","comedyTypes":["Improv"],"dateWindow":"nextMonth","brandNewKey":1}"#)
    checkEqual(drifted?.venue, "Mainstage", "known fields decode")
    checkEqual(drifted?.comedyTypes, ["Improv"], "…all of them")
    checkEqual(drifted?.dateWindow, .all, "an unknown DateWindow case resets that field only")
    let mistyped = decode(#"{"freeOnly":"yes","comedyTypes":"Improv","livestreamOnly":true}"#)
    check(mistyped?.freeOnly == false && mistyped?.comedyTypes.isEmpty == true, "wrong-typed fields reset")
    check(mistyped?.livestreamOnly == true, "…without touching the rest")
    checkEqual(decode("{}"), Filters(), "an empty object is the default set")
    // Round trip through the encoder the store uses.
    var f = Filters(); f.venue = "Upstairs"; f.dateWindow = .weekend; f.freeOnly = true
    let data = try! JSONEncoder().encode(f)
    checkEqual(try? JSONDecoder().decode(Filters.self, from: data), f, "encode/decode round-trips")
}

func testReminderPlan() {
    let ny = TimeZone(identifier: "America/New_York")!
    let start = DateUtils.parse("2026-08-14T19:00:00", in: ny)!

    // An hour before showtime, and nothing at all once that moment has passed.
    checkEqual(ReminderPlan.fireDate(forStart: start, now: start.addingTimeInterval(-7200)),
               start.addingTimeInterval(-3600), "reminder fires an hour before showtime")
    check(ReminderPlan.fireDate(forStart: start, now: start.addingTimeInterval(-1800)) == nil,
          "no reminder inside the last hour")
    check(ReminderPlan.fireDate(forStart: start, now: start.addingTimeInterval(3600)) == nil,
          "no reminder after the show started")

    // Ticket ↔ hearted-show dedup: same night out, allowing for the feed and
    // the account page rounding the showtime differently.
    check(ReminderPlan.sameEvent("The Prophecy", start,
                                 "the prophecy", start.addingTimeInterval(30)),
          "sameEvent matches case-insensitively within a minute")
    check(!ReminderPlan.sameEvent("The Prophecy", start,
                                  "The Prophecy", start.addingTimeInterval(86400)),
          "sameEvent rejects the same title a night later")
    check(!ReminderPlan.sameEvent("The Prophecy", start, "ASSSSCAT", start),
          "sameEvent rejects a different show at the same time")
    check(!ReminderPlan.sameEvent("The Prophecy", nil, "The Prophecy", start),
          "sameEvent needs both starts")

    // Reserve-time join: same title on the same venue-local night.
    let later = DateUtils.parse("2026-08-14T21:30:00", in: ny)!
    check(ReminderPlan.sameBooking(ticketTitle: "ASSSSCAT", ticketStart: start,
                                   showTitle: "asssscat", showStart: later, in: ny),
          "sameBooking matches a different showtime on the same night")
    check(!ReminderPlan.sameBooking(ticketTitle: "ASSSSCAT", ticketStart: start,
                                    showTitle: "ASSSSCAT",
                                    showStart: start.addingTimeInterval(7 * 86400), in: ny),
          "sameBooking rejects next week's run of the same show")
    check(ReminderPlan.sameBooking(ticketTitle: "ASSSSCAT", ticketStart: nil,
                                   showTitle: "ASSSSCAT", showStart: later, in: ny),
          "sameBooking falls back to the title when UCB's meta line didn't parse")
}

func testReminderCoverage() {
    let ny = TimeZone(identifier: "America/New_York")!
    let start = DateUtils.parse("2026-08-14T19:00:00", in: ny)!

    // In-app reserve stamps the join, so the id alone suppresses the heart.
    let joined = ReminderCoverage(showIDs: ["ucb_ny/the-prophecy"])
    check(joined.covers(showID: "ucb_ny/the-prophecy", title: "The Prophecy", start: start),
          "a ticket with the show id covers that show")
    check(!joined.covers(showID: "ucb_ny/asssscat", title: "ASSSSCAT", start: start),
          "coverage doesn't leak to other shows")

    // Website-reserved tickets carry no id — title + start still covers a show
    // hearted after the ticket was found.
    let scraped = ReminderCoverage(events: [.init(title: "The Prophecy", start: start)])
    check(scraped.covers(showID: "ucb_ny/the-prophecy", title: "the prophecy",
                         start: start.addingTimeInterval(30)),
          "a website-reserved ticket covers the matching show by title + start")
    check(!scraped.covers(showID: "ucb_ny/the-prophecy", title: "The Prophecy",
                          start: start.addingTimeInterval(86400)),
          "a website-reserved ticket doesn't cover another night of the same show")
    check(!scraped.covers(showID: "ucb_ny/the-prophecy", title: "The Prophecy", start: nil),
          "an undated show is never covered by title alone")

    // Releasing the ticket empties coverage, which is what restores the heart's
    // own reminder.
    check(!ReminderCoverage().covers(showID: "ucb_ny/the-prophecy",
                                     title: "The Prophecy", start: start),
          "empty coverage suppresses nothing")
}

@main
struct LogicTests {
    @MainActor
    static func main() async {
        testClassCurriculum()
        runClassAlertPreferenceTests()
        await runClassAlertsAccessTests()
        runNotificationDeliveryTests()
        testSubjectGroups()
        testSubjectClassification()
        testClassScope()
        testOnlinePseudoCity()
        testClassItemDecoding()
        testShowDecodingAndDayKey()
        testFieldLenientShowDecoding()
        testDaySectionGrouping()
        testLossyPayloadDecoding()
        testShowTextAnchors()
        testNameKeyFolding()
        testTicketBasics()
        testDateUtils()
        testFiltersDecoding()
        testReminderPlan()
        testReminderCoverage()
        testClassesLayoutMemo()
        testSearchByteParity()
        testSchoolFolderOrder()
        testPickedTheaterWithNoClasses()
        testClassSourceFreshness()
        testClassAlertTargets()
        testClassAlertClasses()
        testClassesStaleness()
        testInstructorLinks()
        testShowSearchByteParity()
        testShowsSectionMemo()
        testShowsSearchFiltering()
        testPastShowsPruned()
        testReconcileFilters()
        await testTalentDirectory()
        testCastMatching()
        testShowsV2Decoding()
        await testInitialFeedLoading()
        await testUnchangedFeeds()
        await testShowsFallback()
        await testDailyTalent()
        await testFollowPublish()
        print(failures == 0 ? "\nALL SWIFT LOGIC TESTS PASSED" : "\n\(failures) FAILURE(S)")
        exit(failures == 0 ? 0 : 1)
    }
}

// MARK: Classes tab layout (memoization, search, folder order)

func classesPayload(_ items: [[String: Any]]) -> ClassesPayload {
    let data = try! JSONSerialization.data(withJSONObject: ["classes": items])
    return try! JSONDecoder().decode(ClassesPayload.self, from: data)
}

private let nyClasses: [[String: Any]] = [
    ["title": "Improv 101", "source": "ucb_ny", "level": "Improv 101",
     "city": "New York", "org": "UCB", "instructor": "Renée Márquez"],
    ["title": "Musical Improv 201", "source": "ucb_ny", "level": "Musical Improv 201",
     "city": "New York", "org": "UCB"],
    ["title": "Level One", "source": "magnet", "city": "New York", "org": "Magnet Theater",
     "description": "Clown work and play"],
    ["title": "Sketch Writing", "source": "brooklyn_cc", "city": "New York",
     "org": "Brooklyn Comedy Collective"],
]

@MainActor
func testClassesLayoutMemo() {
    let store = ClassesStore()
    store.apply(classesPayload(nyClasses))

    let first = store.schoolFolders(theaters: ["magnet"])
    let builds = store.layoutBuildCount
    let second = store.schoolFolders(theaters: ["magnet"])
    checkEqual(store.layoutBuildCount, builds, "repeating a layout call is a memo hit")
    check(first == second, "the memoized layout is identical")

    _ = store.schoolFolders(theaters: ["magnet"], searchText: "improv")
    check(store.layoutBuildCount > builds, "a new query misses the memo")

    _ = store.schoolFolders(theaters: ["magnet"])
    let beforeApply = store.layoutBuildCount
    store.apply(classesPayload([nyClasses[0]]))
    let afterApply = store.schoolFolders(theaters: ["magnet"])
    check(store.layoutBuildCount > beforeApply, "a feed apply invalidates the memo")
    check(afterApply != first, "the rebuilt layout reflects the new feed")
}

@MainActor
func testSearchByteParity() {
    let items = nyClasses.map { classItem($0) }
    for raw in ["improv", "musical", "clown", "Renée", "renee", "perez presents", "", "  "] {
        let query = ClassesStore.normalizedQuery(raw)
        let needle = Array(query.utf8)
        for item in items {
            // Both sides are already diacritic-folded and lowercased, so the
            // byte scan has to agree with String.contains on every item.
            let want = query.isEmpty ? true : item.searchHay.contains(query)
            checkEqual(ClassesStore.containsBytes(item.searchBytes, needle), want,
                       "byte scan matches String.contains for \"\(raw)\" in \(item.title)")
        }
    }
}

@MainActor
func testSchoolFolderOrder() {
    let store = ClassesStore()
    store.apply(classesPayload(nyClasses))

    let magnet = store.schoolFolders(theaters: ["magnet"])
    checkEqual(magnet.selected.map(\.id).first, "magnet", "a picked non-UCB theater leads its city")
    let ucb = store.schoolFolders(theaters: ["ucb_ny"])
    checkEqual(ucb.selected.map(\.id).first, "ucb_ny", "the default theater still leads")
    // The reorder animation is keyed on orderKey, so it has to move with order.
    check(magnet.orderKey != ucb.orderKey, "orderKey changes when the folder order does")
    checkEqual(magnet.orderKey, magnet.selected.map(\.id).joined(separator: "|"),
               "orderKey is the folder id sequence")
}

@MainActor
func testPickedTheaterWithNoClasses() {
    let store = ClassesStore()
    store.apply(classesPayload([
        ["title": "Improv Level 1", "source": "second_city", "city": "Chicago", "org": "The Second City"],
        ["title": "Art of Slack", "source": "annoyance", "city": "Chicago", "org": "The Annoyance"],
    ]))

    // Logan Square has shows but no classes in the feed; picking it used to
    // make the chosen theater silently vanish from the list.
    let picked = store.schoolFolders(theaters: ["logan_square"])
    let ids = picked.selected.map(\.id)
    check(ids.contains("logan_square"), "a picked theater with no classes still gets a folder")
    checkEqual(ids.first, "logan_square", "...and it still leads its city")
    checkEqual(picked.selected.first { $0.id == "logan_square" }?.count, 0, "...reporting zero classes")
    check(picked.selected.first { $0.id == "logan_square" }?.subjects.isEmpty == true,
          "...with no subject groups, so the card renders inert")

    let searching = store.schoolFolders(theaters: ["logan_square"], searchText: "improv")
    check(!searching.selected.contains { $0.id == "logan_square" },
          "an empty picked folder is suppressed during a search")

    // An unpicked empty theater is still dropped.
    check(!picked.selected.contains { $0.id == "playground" },
          "an unpicked theater with no classes stays out of the list")
}

@MainActor
func testClassSourceFreshness() {
    let data = Data(#"""
    {"classes":[{"source":"ucb_ny","title":"Improv"},{"source":"magnet","title":"Improv"}],
     "generated_at":"2026-11-22T22:34:15Z",
     "sources":[{"id":"ucb_ny","ok":true,"count":1,"stale":true,"scraped_at":"2026-11-18T14:17:37.606261+00:00"},
                {"id":"magnet","ok":true,"count":1},
                {"id":"brooklyn_cc","ok":false,"count":0,"error":"upstream unavailable"}]}
    """#.utf8)
    let store = ClassesStore()
    store.apply(try! JSONDecoder().decode(ClassesPayload.self, from: data))
    let folders = store.schoolFolders(theaters: ["ucb_ny"]).selected
    let stale = folders.first { $0.id == "ucb_ny" }
    let date = DateUtils.parseTimestamp("2026-11-18T14:17:37Z")!
    check(stale?.sourceNotice?.contains(date.formatted(date: .abbreviated, time: .shortened)) == true,
          "a school's saved listings show its scrape date even when the aggregate is fresh")
    checkEqual(stale?.count, 1, "carried listings remain browsable")
    check(folders.first { $0.id == "magnet" }?.sourceNotice == nil,
          "a healthy legacy source without stale metadata has no freshness warning")
    checkEqual(folders.first { $0.id == "brooklyn_cc" }?.sourceNotice,
               "Class listings temporarily unavailable", "failed schools with no saved rows remain visible")
    check(!store.schoolFolders(theaters: ["ucb_ny"], searchText: "Improv").selected.contains { $0.id == "brooklyn_cc" },
          "an unavailable school with no matches stays out of search results")
    store.apply(classesPayload([["title": "Fresh", "source": "ucb_ny"]]))
    check(store.schoolFolders(theaters: ["ucb_ny"]).selected.first?.sourceNotice == nil,
          "a subsequent successful scrape clears the school's status")
}

// MARK: Class-alert deep links (tap → target → class) and foreground refresh

@MainActor
func testClassAlertTargets() {
    // School from the subscription id the push carries.
    checkEqual(ClassAlertTarget.school(fromSubscriptionID: "alert/v3/ucb_ny/0123456789abcdef"),
               "ucb_ny", "v3 subscription id names its school")
    checkEqual(ClassAlertTarget.school(fromSubscriptionID: "alert/v2/brooklyn_cc/improv"),
               "brooklyn_cc", "v2 subscription id names its school")
    checkEqual(ClassAlertTarget.school(fromSubscriptionID: "alert/magnet/all"),
               "magnet", "school-wide subscription id names its school")
    for garbage in [nil, "", "alert", "alert/", "alert/v3//abc", "alert/v3/ucb_ny",
                    "alert/v3/ucb_ny/abc/extra", "alert/ucb_ny/improv", "other/magnet/all",
                    "alert//all", "_test_probe"] as [String?] {
        checkEqual(ClassAlertTarget.school(fromSubscriptionID: garbage), nil,
                   "no school from subscription id \(garbage ?? "nil")")
    }

    // Resolving a provisional target from the alert record's fields.
    let provisional = ClassAlertTarget(school: "ucb_ny", isProvisional: true)
    let resolved = provisional.resolved(school: "ucb_la", classIDs: " ucb_la/41719 , ,")
    checkEqual(resolved.id, provisional.id, "resolving keeps the tap's id")
    check(!resolved.isProvisional, "a resolved target is no longer provisional")
    checkEqual(resolved.school, "ucb_la", "the record's school wins over the inferred one")
    checkEqual(resolved.classIDs, ["ucb_la/41719"], "class ids are trimmed, empty entries dropped")
    let failed = provisional.resolved(school: nil, classIDs: nil)
    checkEqual(failed.school, "ucb_ny", "a failed fetch keeps the inferred school")
    checkEqual(failed.classIDs, [], "...with no class ids")
    checkEqual(provisional.resolved(school: "  ", classIDs: "").school, "ucb_ny",
               "a blank record school falls back to the inferred one")
    checkEqual(provisional.resolved(school: nil, classIDs: "ucb_ny/1,ucb_ny/2").classIDs,
               ["ucb_ny/1", "ucb_ny/2"], "a flood summary keeps every id")
    check(ClassAlertTarget(school: "ucb_ny") != ClassAlertTarget(school: "ucb_ny"),
          "two taps on the same alert are distinct targets")

    // The record's listing url: what opens when the class isn't in the feed.
    func listing(_ field: String?) -> ClassAlertTarget {
        provisional.resolved(school: "ucb_la", classIDs: "ucb_la/41719", url: field)
    }
    checkEqual(listing("https://ucbcomedy.com/class/41719").url?.absoluteString,
               "https://ucbcomedy.com/class/41719", "an https listing url is kept")
    checkEqual(listing("http://magnettheater.com/classes?id=7").url?.absoluteString,
               "http://magnettheater.com/classes?id=7", "an http listing url is kept")
    for host in ["ucbcomedy.com", "www.ucbcomedy.com", "magnettheater.com", "www.crowdwork.com",
                 "www.secondcity.com", "www.wgimprovschool.com", "www.brooklyncc.com", "WWW.CrowdWork.com"] {
        check(listing("https://\(host)/x").url != nil, "a listing on \(host) opens")
    }
    for host in ["example.com", "ucbcomedy.com.evil.com", "evilucbcomedy.com", "ucbcomedy.com@evil.com"] {
        checkEqual(listing("https://\(host)/x").url, nil, "a listing on \(host) doesn't")
    }
    checkEqual(listing("  https://ucbcomedy.com/class/41719 \n").url?.absoluteString,
               "https://ucbcomedy.com/class/41719", "the listing url is trimmed")
    checkEqual(listing("HTTPS://ucbcomedy.com/x").url?.absoluteString, "HTTPS://ucbcomedy.com/x",
               "the scheme check ignores case")
    for bad in [nil, "", "   ", "javascript:alert(1)", "ucbshows://class/1", "file:///etc/hosts",
                "mailto:a@example.com", "tel:5551234", "ucbcomedy.com/class/41719", "not a url",
                "https://", "https:///class/1", "/class/41719"] as [String?] {
        checkEqual(listing(bad).url, nil, "no listing url from \(bad ?? "nil")")
    }
    let linked = listing("https://ucbcomedy.com/class/41719")
    checkEqual(linked.id, provisional.id, "a listing url leaves the tap's id alone")
    checkEqual(linked.school, "ucb_la", "...and the school")
    checkEqual(linked.classIDs, ["ucb_la/41719"], "...and the class ids")
    check(!linked.isProvisional, "...and is resolved")
    checkEqual(resolved.url, nil, "a record without a url resolves to none")
    checkEqual(failed.url, nil, "a failed fetch has no url")
    checkEqual(provisional.url, nil, "a provisional target has no url")

    // Finding the class a target names.
    let store = ClassesStore()
    store.apply(classesPayload([
        ["id": "ucb_ny/43407", "title": "Improv 201", "source": "ucb_ny", "city": "New York", "org": "UCB"],
        ["id": "magnet/12061", "title": "Level One", "source": "magnet", "city": "New York", "org": "Magnet Theater"],
        ["id": "ucb_la/43407", "title": "Sketch 101", "source": "ucb_la", "city": "Los Angeles", "org": "UCB"],
    ]))
    checkEqual(store.item(for: ClassAlertTarget(school: "magnet", classIDs: ["magnet/12061"]))?.title,
               "Level One", "a feed id finds its class")
    checkEqual(store.item(for: ClassAlertTarget(school: nil, classIDs: ["ucb_ny/43407"]))?.title,
               "Improv 201", "a feed id needs no school")
    checkEqual(store.item(for: ClassAlertTarget(school: "ucb_la", classIDs: ["43407"]))?.title,
               "Sketch 101", "a legacy bare UCB EventID resolves within its school")
    checkEqual(store.item(for: ClassAlertTarget(school: nil, classIDs: ["43407"]))?.title, nil,
               "a bare id with no school finds nothing")
    checkEqual(store.item(for: ClassAlertTarget(school: "ucb_ny",
                                                classIDs: ["ucb_ny/43407", "magnet/12061"]))?.title,
               nil, "a flood summary names no single class")
    checkEqual(store.item(for: ClassAlertTarget(school: "ucb_ny", classIDs: ["ucb_ny/99999"]))?.title,
               nil, "a class not in the feed yet is nil")
    checkEqual(store.item(for: ClassAlertTarget(school: "ucb_ny"))?.title, nil,
               "a target with no ids is nil")
    let cachedNY = classItem(["id": "ucb_ny/44239", "title": "Sketch 201", "source": "ucb_ny"])
    store.apply(classesPayload([
        ["id": "ucb_online/44239", "title": "Sketch 201", "source": "ucb_online"],
        ["id": "magnet/44239", "title": "Level One", "source": "magnet"],
        ["id": "ucb_online/section-sketch-02", "title": "Sketch 101", "source": "ucb_online"],
    ]))
    checkEqual(store.item(for: ClassAlertTarget(school: "ucb_ny", classIDs: ["ucb_ny/44239"]))?.source,
               "ucb_online", "a migrated Arlo section resolves at its corrected campus")
    checkEqual(store.currentItem(for: cachedNY)?.source, "ucb_online",
               "a detail opened from cached New York listings follows the corrected Online section")
    check(store.item(for: ClassAlertTarget(school: "brooklyn_cc", classIDs: ["brooklyn_cc/44239"])) == nil,
          "numeric IDs from another school never match UCB events")
    check(store.item(for: ClassAlertTarget(school: "ucb_ny", classIDs: ["ucb_ny/section-sketch-02"])) == nil,
          "cross-campus inference is restricted to legacy numeric IDs")
    store.apply(classesPayload([
        ["id": "ucb_online/44239", "title": "Sketch Online", "source": "ucb_online"],
        ["id": "ucb_la/44239", "title": "Sketch LA", "source": "ucb_la"],
    ]))
    check(store.item(for: ClassAlertTarget(school: "ucb_ny", classIDs: ["ucb_ny/44239"])) == nil,
          "an ambiguous Arlo EventID cannot open another campus's class")
}

@MainActor
func testClassAlertClasses() {
    let store = ClassesStore()
    store.apply(classesPayload([
        ["id": "io_chicago/2", "title": "Level 2", "source": "io_chicago", "city": "Chicago", "start": "2026-08-09"],
        ["id": "io_chicago/1", "title": "Level 1", "source": "io_chicago", "city": "Chicago", "start": "2026-08-02"],
        ["id": "io_chicago/3", "title": "Level 3", "source": "io_chicago", "city": "Chicago", "start": "2026-08-16"],
        ["id": "ucb_ny/43407", "title": "Improv 201", "source": "ucb_ny", "city": "New York"],
    ]))
    func ids(_ school: String?, _ classIDs: [String]) -> [String] {
        store.classes(for: ClassAlertTarget(school: school, classIDs: classIDs)).map(\.rawID)
    }
    checkEqual(ids("io_chicago", ["io_chicago/3", "io_chicago/1", "io_chicago/1"]), ["io_chicago/1", "io_chicago/3"],
               "a summary alert finds the classes it names, by date")
    checkEqual(ids("io_chicago", ["io_chicago/3", "io_chicago/99"]), ["io_chicago/3"], "…those in the feed")
    checkEqual(ids("io_chicago", []), ["io_chicago/1", "io_chicago/2", "io_chicago/3"],
               "an alert naming no class gives its school's")
    checkEqual(ids("io_chicago", ["io_chicago/98", "io_chicago/99"]).count, 3,
               "…as does one whose classes aren't in the feed yet")
    checkEqual(ids("ucb_ny", ["43407"]), ["ucb_ny/43407"], "a bare legacy id resolves within its school")
    checkEqual(ids("nowhere", ["nowhere/1"]), [], "an unknown school has none")
    checkEqual(ids(nil, []), [], "nor does an alert with nothing to go on")
}

@MainActor
func testClassesStaleness() {
    let now = fixedNow
    check(FeedLoader<ClassesPayload>.isStale(lastFetched: nil, now: now, maxAge: 300), "never fetched is stale")
    check(!FeedLoader<ClassesPayload>.isStale(lastFetched: now.addingTimeInterval(-120), now: now, maxAge: 300),
          "a 2-minute-old fetch is fresh")
    check(!FeedLoader<ClassesPayload>.isStale(lastFetched: now.addingTimeInterval(-300), now: now, maxAge: 300),
          "exactly maxAge is still fresh")
    check(FeedLoader<ClassesPayload>.isStale(lastFetched: now.addingTimeInterval(-301), now: now, maxAge: 300),
          "older than maxAge is stale")
    check(FeedLoader<ClassesPayload>.isStale(lastFetched: now.addingTimeInterval(3600), now: now, maxAge: 300),
          "a clock set backwards doesn't suppress refreshes")
}

// MARK: Shows tab feed (search byte parity, section memoization, pruning)

func testInstructorLinks() {
    checkEqual(ClassItem.splitInstructors("Lou Gonzalez Jr, Monika Smith"),
               ["Lou Gonzalez Jr", "Monika Smith"], "UCB joins presenters with commas")
    checkEqual(ClassItem.splitInstructors("Jane Doe & John Roe"), ["Jane Doe", "John Roe"], "ampersand splits")
    checkEqual(ClassItem.splitInstructors("Jane Doe and John Roe"), ["Jane Doe", "John Roe"], "'and' splits")
    checkEqual(ClassItem.splitInstructors("John Smith, Jr., Ann Lee"), ["John Smith, Jr.", "Ann Lee"],
               "a suffix stays with its name")
    checkEqual(ClassItem.splitInstructors("Alexandra Andrews"), ["Alexandra Andrews"],
               "'and' inside a name is not a separator")
    checkEqual(ClassItem.splitInstructors("  "), [], "blank is no one")
    check(ClassItem.isPlaceholderInstructor("Teacher TBD"), "TBD is a placeholder")
    check(ClassItem.isPlaceholderInstructor("Staff"), "Staff is a placeholder")
    check(!ClassItem.isPlaceholderInstructor("Shannon O'Neill"), "a real name is not")
    check(!ClassItem.isPlaceholderInstructor("Tbadeen Staffordshire"), "whole words only")
    check(!ClassItem.isPlaceholderInstructor("Jamie Staff"), "a surname Staff is a person")
    check(ClassItem.isPlaceholderInstructor("Teacher TBC"), "TBC is a placeholder")
    checkEqual(ClassItem.splitInstructors("Jane&John Roe"), ["Jane", "John Roe"], "& without spaces splits")
    let variant = { (a: String, b: String) in
        TalentStore.isNameVariant(a.split(separator: " ").map(String.init),
                                  of: b.split(separator: " ").map(String.init)) }
    check(variant("raymond cordova", "ray cordova"), "Raymond is Ray")
    check(variant("leslie meisel", "leslie meisel ellis"), "an added surname")
    check(variant("tristan griffin", "tristan lee griffin"), "an added middle name")
    check(!variant("kevin mcdonald", "patrick mcdonald"), "a different first name")
    check(!variant("elf lyons", "tim lyons"), "a different first name")
    check(!variant("al cordova", "alan cordova"), "a two-letter first name is too short to stretch")
    check(!variant("tristan griffin", "tristan smith"), "the surname must appear")
    checkEqual(ClassItem.instructorSearchURL(name: "Shannon O'Neill", theater: "UCB")?.absoluteString,
               "https://www.google.com/search?q=Shannon%20O'Neill%20%2B%20UCB",
               "Google search for name + theater, the + kept literal")
    checkEqual(ClassItem.instructorSearchURL(name: "Ann Lee", theater: "Magnet Theater")?.absoluteString,
               "https://www.google.com/search?q=Ann%20Lee%20%2B%20Magnet%20Theater", "theater name with a space")
    checkEqual(ClassItem.instructorSearchURL(name: "Ann & Lee", theater: "")?.absoluteString,
               "https://www.google.com/search?q=Ann%20%26%20Lee", "query separators are escaped")
}

func showsPayload(_ items: [[String: Any]]) -> ShowsPayload {
    let data = try! JSONSerialization.data(withJSONObject: ["shows": items])
    return try! JSONDecoder().decode(ShowsPayload.self, from: data)
}

private let nyShows: [[String: Any]] = [
    ["title": "Harold Night", "source": "ucb_ny", "city": "New York",
     "start": "2026-08-01T20:00:00", "has_time": true,
     "excerpt": "The Harold, every night", "comedy_types": ["Improv"]],
    ["title": "Pérez Presents", "source": "ucb_ny", "city": "New York",
     "start": "2026-08-02T20:00:00", "has_time": true,
     "excerpt": "A showcase", "comedy_types": ["Stand-Up"]],
    ["title": "Magnet Megawatt", "source": "magnet", "city": "New York",
     "start": "2026-08-02T21:00:00", "has_time": true,
     "comedy_types": ["Improv"]],
    ["title": "Dates TBA Sketch Hour", "source": "ucb_ny", "city": "New York",
     "excerpt": "Sketch comedy"],
]

@MainActor
func testShowSearchByteParity() {
    let items = nyShows.map { show($0) }
    for raw in ["harold", "improv", "stand-up", "Pérez", "perez", "sketch comedy",
                "zzzznope", "", "  "] {
        let query = SearchText.normalized(raw)
        let needle = Array(query.utf8)
        for item in items {
            // Both sides are already diacritic-folded and lowercased, so the
            // byte scan has to agree with String.contains on every show.
            let want = query.isEmpty ? true : item.searchHay.contains(query)
            checkEqual(SearchText.contains(item.searchBytes, needle), want,
                       "byte scan matches String.contains for \"\(raw)\" in \(item.title)")
        }
    }
}

@MainActor
func testShowsSearchFiltering() {
    let store = showsStore()
    store.apply(showsPayload(nyShows))

    checkEqual(store.filtered(theaters: [], searchText: "harold").map(\.title),
               ["Harold Night"], "search matches the title")
    checkEqual(store.filtered(theaters: [], searchText: "sketch comedy").map(\.title),
               ["Dates TBA Sketch Hour"], "search matches the excerpt")
    checkEqual(store.filtered(theaters: [], searchText: "improv").map(\.title),
               ["Harold Night", "Magnet Megawatt"], "search matches comedy types")
    checkEqual(store.filtered(theaters: [], searchText: "perez").map(\.title),
               ["Pérez Presents"], "a folded query matches an accented title")
    checkEqual(store.filtered(theaters: [], searchText: "Pérez").map(\.title),
               ["Pérez Presents"], "...and so does an accented query")
    check(store.filtered(theaters: [], searchText: "zzzznope").isEmpty,
          "a miss returns nothing — the case the byte scan made fast")
    checkEqual(store.filtered(theaters: [], searchText: "   ").count, nyShows.count,
               "a whitespace-only query filters nothing")
    checkEqual(store.filtered(theaters: ["magnet"], searchText: "improv").map(\.title),
               ["Magnet Megawatt"], "theater scope still applies alongside search")
}

@MainActor
func testShowsSectionMemo() {
    let store = showsStore()   // clock pinned, so the day stamp can't move mid-test
    store.apply(showsPayload(nyShows))

    let first = store.sections(theaters: ["ucb_ny"])
    let builds = store.sectionBuildCount
    let second = store.sections(theaters: ["ucb_ny"])
    checkEqual(store.sectionBuildCount, builds, "repeating a sections call is a memo hit")
    checkEqual(second.map(\.id), first.map(\.id), "the memoized sections are identical")

    _ = store.sections(theaters: ["ucb_ny"], searchText: "harold")
    check(store.sectionBuildCount > builds, "a new query misses the memo")

    _ = store.sections(theaters: ["magnet"])
    let beforeFilter = store.sectionBuildCount
    _ = store.sections(theaters: ["magnet"])
    checkEqual(store.sectionBuildCount, beforeFilter, "...and the new key memoizes in turn")
    store.filters.freeOnly = true
    _ = store.sections(theaters: ["magnet"])
    check(store.sectionBuildCount > beforeFilter, "a filter change misses the memo")
    store.filters = Filters()

    // The day stamp is part of the key: a new day rebuilds even with the
    // same feed, so a feed left on screen across midnight relabels "Today".
    _ = store.sections(theaters: ["ucb_ny"])
    let beforeDay = store.sectionBuildCount
    store.now = { fixedNow.addingTimeInterval(86400) }
    _ = store.sections(theaters: ["ucb_ny"])
    check(store.sectionBuildCount > beforeDay, "a new day misses the memo")
    store.now = { fixedNow }

    _ = store.sections(theaters: ["ucb_ny"])
    let beforeApply = store.sectionBuildCount
    store.apply(showsPayload([nyShows[0]]))
    let afterApply = store.sections(theaters: ["ucb_ny"])
    check(store.sectionBuildCount > beforeApply, "a feed apply invalidates the memo")
    checkEqual(afterApply.flatMap { $0.shows.map(\.title) }, ["Harold Night"],
               "the rebuilt sections reflect the new feed")
}

@MainActor
func testPastShowsPruned() {
    // The backend prunes daily; a device serving its cache offline for days
    // did not. Clock: 2026-07-31 12:00 New York / 09:00 Los Angeles.
    let store = showsStore()
    store.apply(showsPayload([
        ["title": "Last Night", "source": "ucb_ny", "city": "New York",
         "start": "2026-07-30T23:00:00", "has_time": true],
        ["title": "Small Hours", "source": "ucb_ny", "city": "New York",
         "start": "2026-07-31T01:00:00", "has_time": true],
        ["title": "Tonight", "source": "ucb_ny", "city": "New York",
         "start": "2026-07-31T20:00:00", "has_time": true],
        ["title": "LA Last Night", "source": "ucb_la", "city": "Los Angeles",
         "start": "2026-07-30T23:30:00", "has_time": true],
        ["title": "Undated", "source": "ucb_ny", "city": "New York"],
    ]))
    checkEqual(store.filtered(theaters: []).map(\.title), ["Small Hours", "Tonight", "Undated"],
               "shows before the venue's start of today are pruned; today's and undated stay")
    checkEqual(store.sections(theaters: []).map(\.id), ["2026-07-31", "tba"],
               "no past-date section reaches the feed")
    checkEqual(store.availableVenues(theaters: []).count, 0,
               "the raw scope is untouched — pruning is a display rule")

    // Just past midnight, the 6 h grace GoingStore uses keeps last night's
    // late show on the feed a little longer.
    store.now = { DateUtils.parse("2026-08-01T01:00:00", in: City.newYork.timeZone)! }
    store.apply(showsPayload([
        ["title": "Early Evening", "source": "ucb_ny", "city": "New York",
         "start": "2026-07-31T18:00:00", "has_time": true],
        ["title": "Late Show", "source": "ucb_ny", "city": "New York",
         "start": "2026-07-31T23:00:00", "has_time": true],
    ]))
    checkEqual(store.filtered(theaters: []).map(\.title), ["Late Show"],
               "within the grace a late show lingers past midnight; an earlier one does not")
}

@MainActor
func testReconcileFilters() {
    let store = showsStore()
    store.apply(showsPayload([
        ["title": "Mainstage Show", "source": "second_city", "city": "Chicago", "venue": "Mainstage",
         "start": "2026-08-05T20:00:00", "has_time": true, "comedy_types": ["Sketch"]],
        ["title": "No Venue Show", "source": "second_city", "city": "Chicago",
         "start": "2026-08-06T20:00:00", "has_time": true, "comedy_types": ["Sketch"]],
        ["title": "Harold Night", "source": "ucb_ny", "city": "New York", "venue": "NY - 14TH ST. Mainstage",
         "start": "2026-08-05T20:00:00", "has_time": true, "comedy_types": ["Improv"]],
    ]))

    store.filters.venue = "Mainstage"
    store.reconcileFilters(theaters: ["second_city", "ucb_ny"])
    checkEqual(store.filters.venue, "Mainstage", "a venue stays while the scope offers a choice")
    store.reconcileFilters(theaters: ["second_city"])
    check(store.filters.venue == nil,
          "a lone venue is cleared — the picker would be hidden and the filter invisible")
    store.filters.venue = "Mainstage"
    store.reconcileFilters(theaters: ["ucb_ny"])
    check(store.filters.venue == nil, "a venue the scope lacks is cleared")

    // A scope with no shows at all offers nothing to reconcile against and
    // must not wipe filters that are still valid once the source is back.
    store.filters.comedyTypes = ["Improv"]
    store.filters.venue = "Mainstage"
    store.reconcileFilters(theaters: ["annoyance"])
    checkEqual(store.filters.comedyTypes, ["Improv"], "an empty scope leaves persisted types alone")
    checkEqual(store.filters.venue, "Mainstage", "…and the venue")
    store.reconcileFilters(theaters: ["second_city"])
    check(store.filters.comedyTypes.isEmpty && store.filters.venue == nil,
          "a populated scope still drops what it lacks")
    store.filters = Filters()
}

// MARK: Talent directory (phase, city chips)

func talentPayload(_ items: [[String: Any]]) -> Data {
    try! JSONSerialization.data(withJSONObject: ["people": items])
}

@MainActor
func testTalentDirectory() async {
    // A file:// feed drives the store's phases without a network: a missing
    // file is a failed fetch, a present one a successful refresh.
    let dir = FileManager.default.temporaryDirectory
        .appendingPathComponent("improv_logic_tests_\(ProcessInfo.processInfo.processIdentifier)")
    try! FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    let feed = dir.appendingPathComponent("talent.json")
    let cacheName = "logic_tests.talent.cache.json"
    defer {
        try? FileManager.default.removeItem(at: dir)
        try? FileManager.default.removeItem(at: AppSupport.file(cacheName))
    }
    let store = TalentStore(service: FeedService(feed: feed, cacheName: cacheName))
    checkEqual(store.phase, .loading, "the directory starts loading, like the other stores")
    check(!store.loaded, "…with nothing loaded")

    await store.refresh()
    if case .failed = store.phase { check(true, "a failed first fetch is a failed phase") }
    else { check(false, "a failed first fetch is a failed phase: got \(store.phase)") }
    check(!store.loaded, "…and still nothing loaded, so the view can offer a retry")

    try! talentPayload([
        ["name": "Ana NY", "slug": "ana-ny", "groups": ["ny"]],
        ["name": "Dee DCM", "slug": "dee-dcm", "groups": ["dcm"]],
        ["name": "Tia Teacher", "slug": "tia-teacher", "groups": ["teachers"]],
        ["name": "Bi Coastal", "slug": "bi-coastal", "groups": ["ny", "la"]],
        ["name": "Lou LA", "slug": "lou-la", "groups": ["la"]],
        ["name": "", "slug": "nameless", "groups": ["ny"]],
    ]).write(to: feed)
    await store.refresh()
    checkEqual(store.phase, .loaded, "a retry that succeeds is loaded")
    check(store.loaded, "…with people on hand")
    checkEqual(store.people(matching: "").count, 5, "a nameless row is dropped")

    // City chips: everyone `cityLabel` tags New York — roster, DCM, teachers —
    // appears under the New York chip; LA membership wins for bicoastals.
    checkEqual(store.people(matching: "", group: "ny").map(\.slug), ["ana-ny", "dee-dcm", "tia-teacher"],
               "the New York chip includes teachers and excludes LA members")
    checkEqual(store.people(matching: "", group: "la").map(\.slug), ["bi-coastal", "lou-la"],
               "the LA chip is plain membership")
    let nyChip = Set(store.people(matching: "", group: "ny").map(\.slug))
    let laChip = Set(store.people(matching: "", group: "la").map(\.slug))
    check(store.people(matching: "").allSatisfy { nyChip.contains($0.slug) || laChip.contains($0.slug) },
          "nobody vanishes under both city chips")
    checkEqual(store.people(matching: "tia", group: "ny").map(\.slug), ["tia-teacher"],
               "search composes with the chip")
    checkEqual(store.person(for: CastMember(name: "Ana NY", slug: nil))?.slug, "ana-ny",
               "cast names still resolve by normalized name")

    try! FileManager.default.removeItem(at: feed)
    await store.refresh()
    checkEqual(store.phase, .offline, "a later failure keeps the data and reports offline")
    check(store.loaded, "…so cast chips keep working")
}

// MARK: Initial feed loading and cancellation

/// URLProtocol keeps these tests offline and holds a request until the test
/// explicitly finishes it, so concurrent callers are exercised deterministically.
private final class StoreFeedProbe {
    private let lock = NSLock()
    private var pending: [URLProtocol] = []
    private var policies: [URLRequest.CachePolicy] = []
    private(set) var urls: [URL] = []

    var requests: [URLRequest.CachePolicy] {
        lock.lock()
        defer { lock.unlock() }
        return policies
    }

    func start(_ request: URLProtocol) {
        lock.lock()
        pending.append(request)
        policies.append(request.request.cachePolicy)
        urls.append(request.request.url!)
        lock.unlock()
    }

    func cancel(_ request: URLProtocol) {
        lock.lock()
        pending.removeAll { $0 === request }
        lock.unlock()
    }

    func finish(data: Data? = nil, status: Int = 200, error: Error? = nil) {
        lock.lock()
        let requests = pending
        pending.removeAll()
        lock.unlock()
        for request in requests {
            if let error {
                request.client?.urlProtocol(request, didFailWithError: error)
            } else {
                let response = HTTPURLResponse(url: request.request.url!, statusCode: status,
                                               httpVersion: nil, headerFields: nil)!
                request.client?.urlProtocol(request, didReceive: response, cacheStoragePolicy: .notAllowed)
                request.client?.urlProtocol(request, didLoad: data!)
                request.client?.urlProtocolDidFinishLoading(request)
            }
        }
    }
}

private final class StoreFeedProtocol: URLProtocol {
    private static let lock = NSLock()
    private static var probes: [URL: StoreFeedProbe] = [:]

    static func register(_ probe: StoreFeedProbe?, for url: URL) {
        lock.lock()
        probes[url] = probe
        lock.unlock()
    }

    private var probe: StoreFeedProbe? {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        return request.url.flatMap { Self.probes[$0] }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() { probe?.start(self) }
    override func stopLoading() { probe?.cancel(self) }
}

@MainActor
private func waitForFeedRequests(_ count: Int, probe: StoreFeedProbe, label: String) async {
    // A generous bound reports a failure instead of hanging the test suite.
    for _ in 0..<2_000 {
        if probe.requests.count >= count { return }
        try? await Task.sleep(nanoseconds: 1_000_000)
    }
    check(false, "\(label) started request \(count)")
}

@MainActor
private func checkInitialLoad(label: String, probe: StoreFeedProbe, payload: Data,
                              load: @escaping @MainActor () async -> Void,
                              refresh: @escaping @MainActor () async -> Void,
                              cache: URL,
                              isLoaded: @escaping @MainActor () -> Bool,
                              isOffline: @escaping @MainActor () -> Bool) async {
    let first = Task { await load() }
    let second = Task { await load() }
    await waitForFeedRequests(1, probe: probe, label: label)
    checkEqual(probe.requests, [.useProtocolCachePolicy], "\(label) concurrent initial loads share one request")
    // A pull or alert that arrives during the cache-permitting launch check
    // must revalidate, and the launch response must finish writing first.
    let forcedDuringLaunch = Task { await refresh() }
    first.cancel()
    probe.finish(data: payload)
    await first.value
    await second.value
    check(isLoaded(), "\(label) one canceled caller does not cancel the shared initial load")
    await waitForFeedRequests(2, probe: probe, label: label)
    checkEqual(probe.requests.last, .reloadRevalidatingCacheData, "\(label) an overlapping pull revalidates")
    probe.finish(data: payload)
    await forcedDuringLaunch.value
    await load()
    checkEqual(probe.requests.count, 2, "\(label) revisiting a screen does not repeat initial loading")

    let manual = Task { await refresh() }
    await waitForFeedRequests(3, probe: probe, label: label)
    checkEqual(probe.requests.last, .reloadRevalidatingCacheData, "\(label) explicit refresh revalidates")
    probe.finish(error: URLError(.notConnectedToInternet))
    await manual.value
    check(isOffline(), "\(label) network failure preserves data and reports offline")

    let canceled = Task { await refresh() }
    await waitForFeedRequests(4, probe: probe, label: label)
    canceled.cancel()
    await canceled.value
    check(isOffline(), "\(label) canceled refresh preserves the previous phase and data")

    let retry = Task { await load() }
    await waitForFeedRequests(5, probe: probe, label: label)
    probe.finish(data: payload)
    await retry.value
    check(isLoaded(), "\(label) foreground retries a failed or canceled refresh")

    let malformed = Task { await refresh() }
    await waitForFeedRequests(6, probe: probe, label: label)
    probe.finish(data: Data("{}".utf8))
    await malformed.value
    check(isOffline(), "\(label) a response missing the list preserves the last good rows")
    checkEqual(try? Data(contentsOf: cache), payload, "\(label) malformed feeds leave the disk cache intact")
}

@MainActor
func testInitialFeedLoading() async {
    let configuration = URLSessionConfiguration.ephemeral
    configuration.protocolClasses = [StoreFeedProtocol.self]
    let session = URLSession(configuration: configuration)
    defer { session.invalidateAndCancel() }
    let suffix = UUID().uuidString
    for kind in ["shows", "classes", "talent"] {
        let url = URL(string: "https://improv-tests.invalid/\(suffix)/\(kind)")!
        let cacheName = "logic_tests.\(suffix).\(kind).cache.json"
        let probe = StoreFeedProbe()
        StoreFeedProtocol.register(probe, for: url)
        defer {
            StoreFeedProtocol.register(nil, for: url)
            UserDefaults.standard.removeObject(forKey: "lastFetched/\(cacheName)")
            try? FileManager.default.removeItem(at: AppSupport.file(cacheName))
        }
        switch kind {
        case "shows":
            let store = ShowsStore(service: FeedService(feed: url, cacheName: cacheName, session: session))
            let payload = Data(#"{"shows":[{"title":"Test Show","source":"ucb_ny"}]}"#.utf8)
            await checkInitialLoad(label: kind, probe: probe, payload: payload,
                                   load: { await store.refreshIfStale() }, refresh: { await store.refresh() },
                                   cache: AppSupport.file(cacheName),
                                   isLoaded: { store.phase == .loaded && store.allShows.count == 1 },
                                   isOffline: { store.phase == .offline && store.allShows.count == 1 })
        case "classes":
            let store = ClassesStore(service: FeedService(feed: url, cacheName: cacheName, session: session))
            let payload = Data(#"{"classes":[{"title":"Test Class","source":"ucb_ny"}]}"#.utf8)
            await checkInitialLoad(label: kind, probe: probe, payload: payload,
                                   load: { await store.refreshIfStale() }, refresh: { await store.refresh() },
                                   cache: AppSupport.file(cacheName),
                                   isLoaded: { store.phase == .loaded && store.allClasses.count == 1 },
                                   isOffline: { store.phase == .offline && store.allClasses.count == 1 })
        default:
            let store = TalentStore(service: FeedService(feed: url, cacheName: cacheName, session: session))
            let payload = talentPayload([["name": "Test Person", "slug": "test-person"]])
            await checkInitialLoad(label: kind, probe: probe, payload: payload,
                                   load: { await store.refreshIfStale() }, refresh: { await store.refresh() },
                                   cache: AppSupport.file(cacheName),
                                   isLoaded: { store.phase == .loaded && store.allPeople.count == 1 && store.loaded },
                                   isOffline: { store.phase == .offline && store.allPeople.count == 1 && store.loaded })
        }
    }
}

// MARK: Unchanged feeds, the older shows feed, and how often to look

/// One stubbed feed: its session, cache file and request log.
@MainActor
private final class StubFeed {
    let probe = StoreFeedProbe()
    let url: URL
    let olderURL: URL
    let cacheName = "logic_tests.\(UUID().uuidString).cache.json"
    private let session: URLSession
    private var answered = 0

    init() {
        url = URL(string: "https://improv-tests.invalid/\(cacheName)/feed")!
        olderURL = URL(string: "https://improv-tests.invalid/\(cacheName)/older")!
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StoreFeedProtocol.self]
        session = URLSession(configuration: configuration)
        StoreFeedProtocol.register(probe, for: url)
        StoreFeedProtocol.register(probe, for: olderURL)
    }

    var cache: URL { AppSupport.file(cacheName) }

    func service<Payload>(withOlder: Bool = false) -> FeedService<Payload> {
        FeedService(feed: url, fallbackFeed: withOlder ? olderURL : nil, cacheName: cacheName, session: session)
    }

    /// Run `load`, answering the request it makes.
    func answer(_ data: Data = Data(), status: Int = 200, error: Error? = nil,
                to load: @escaping @MainActor () async -> Void) async {
        let task = Task { await load() }
        await reply(data, status: status, error: error)
        await task.value
    }

    func reply(_ data: Data = Data(), status: Int = 200, error: Error? = nil) async {
        answered += 1
        await waitForFeedRequests(answered, probe: probe, label: "stub feed")
        probe.finish(data: data, status: status, error: error)
    }

    func remove() {
        session.invalidateAndCancel()
        StoreFeedProtocol.register(nil, for: url)
        StoreFeedProtocol.register(nil, for: olderURL)
        UserDefaults.standard.removeObject(forKey: "lastFetched/\(cacheName)")
        try? FileManager.default.removeItem(at: cache)
    }
}

private let offline = URLError(.notConnectedToInternet)

@MainActor
func testUnchangedFeeds() async {
    let feed = StubFeed()
    defer { feed.remove() }
    let one = Data(#"{"shows":[{"title":"One","source":"ucb_ny","city":"New York","start":"2026-08-01T20:00:00"}]}"#.utf8)
    let two = Data(#"{"shows":[{"title":"Two","source":"ucb_ny"}]}"#.utf8)
    let store = ShowsStore(service: feed.service())
    store.now = { fixedNow }
    await feed.answer(one) { await store.refreshIfStale() }
    checkEqual(store.feedVersion, 1, "the first load is applied")
    await feed.answer(one) { await store.refresh() }
    checkEqual(store.feedVersion, 1, "identical bytes are not applied again")
    checkEqual(store.phase, .loaded, "…and count as loaded")
    await feed.answer(error: offline) { await store.refresh() }
    checkEqual(store.phase, .offline, "a failure after that is offline")
    await feed.answer(one) { await store.refreshIfStale() }
    checkEqual(store.phase, .loaded, "identical bytes end an offline spell")
    checkEqual(store.feedVersion, 1, "…still without an apply")
    await feed.answer(two) { await store.refresh() }
    checkEqual(store.allShows.map(\.title), ["Two"], "changed bytes are applied")
    checkEqual(store.feedVersion, 2, "…once")

    let first = Task { await store.refresh() }
    let second = Task { await store.refresh() }
    await feed.reply(two)
    await first.value
    await second.value
    checkEqual(feed.probe.requests.count, 6, "two pulls at once share a request")

    // A day turning while the feed stays the same still moves "Today" on.
    await feed.answer(one) { await store.refresh() }
    checkEqual(store.sections(theaters: []).count, 1, "sections are built")
    let version = store.feedVersion
    await store.refreshIfStale()
    checkEqual(store.feedVersion, version, "a check on the same day changes nothing")
    store.now = { DateUtils.parse("2026-08-01T00:05:00", in: City.newYork.timeZone)! }
    let builds = store.sectionBuildCount
    await store.refreshIfStale()
    checkEqual(store.feedVersion, version + 1, "a venue's midnight refreshes the list")
    _ = store.sections(theaters: [])
    checkEqual(store.sectionBuildCount, builds + 1, "…and rebuilds its sections")
    await store.refreshIfStale()
    checkEqual(store.feedVersion, version + 1, "…once")
    checkEqual(feed.probe.requests.count, 7, "…without asking the server")

    // Last night's show outlives midnight by its grace, then goes, though no
    // later midnight or new feed prompts it.
    let late = StubFeed()
    defer { late.remove() }
    let la = City.losAngeles.timeZone
    let night = Data(#"{"shows":[{"title":"Late","source":"ucb_la","city":"Los Angeles","start":"2026-08-01T20:00:00"},{"title":"Next","source":"ucb_la","city":"Los Angeles","start":"2026-08-02T20:00:00"}]}"#.utf8)
    let listed = { (store: ShowsStore) in store.sections(theaters: []).flatMap(\.shows).map(\.title) }
    for pull in [false, true] {
        let label = pull ? "a pull" : "a check"
        let store = ShowsStore(service: late.service())
        store.now = { DateUtils.parse("2026-08-02T00:30:00", in: la)! }
        await late.answer(night) { await store.refresh() }
        checkEqual(listed(store), ["Late", "Next"], "a show is still listed just past midnight")
        store.now = { DateUtils.parse("2026-08-02T10:00:00", in: la)! }
        let version = store.feedVersion
        if pull { await late.answer(night) { await store.refresh() } } else { await store.refreshIfStale() }
        checkEqual(store.feedVersion, version + 1, "\(label) the next morning refreshes the list")
        checkEqual(listed(store), ["Next"], "…without last night's show")
        await store.refreshIfStale()
        checkEqual(store.feedVersion, version + 1, "…once")
    }

    // Bytes equal to a saved file this version can't read are not "unchanged".
    let unreadable = StubFeed()
    defer { unreadable.remove() }
    try! Data("{}".utf8).write(to: unreadable.cache)
    let blank = ShowsStore(service: unreadable.service())
    await unreadable.answer(Data("{}".utf8)) { await blank.refresh() }
    if case .failed = blank.phase { check(true, "an unreadable saved feed is decoded again") }
    else { check(false, "an unreadable saved feed is decoded again: got \(blank.phase)") }
    await unreadable.answer(two) { await blank.refresh() }
    checkEqual(blank.allShows.map(\.title), ["Two"], "…and replaced by a good one")
}

@MainActor
func testShowsFallback() async {
    let v1 = Data(#"{"shows":[{"title":"One","source":"ucb_ny"}]}"#.utf8)
    let v2 = Data(#"{"version":2,"productions":[{"title":"One","source":"ucb_ny"}],"shows":[{"p":0},{"p":0,"slug":"b"}]}"#.utf8)
    let broken = Data(#"{"version":2,"productions":[{"title":"One"}],"shows":[{"p":1}]}"#.utf8)
    let feed = StubFeed()
    defer { feed.remove() }
    let store = ShowsStore(service: feed.service(withOlder: true))
    for (label, data, status) in [("a missing", Data(), 404), ("an unreadable", broken, 200)] {
        let before = feed.probe.urls.count
        let load = Task { await store.refresh() }
        await feed.reply(data, status: status)
        await feed.reply(v1)
        await load.value
        checkEqual(Array(feed.probe.urls.dropFirst(before)), [feed.url, feed.olderURL],
                   "\(label) v2 feed falls back to shows.json")
        check(store.phase == .loaded && store.allShows.count == 1, "…which loads")
    }
    checkEqual(store.feedVersion, 1, "the same fallback again is unchanged")

    let asked = feed.probe.urls.count
    await feed.answer(error: offline) { await store.refresh() }
    await feed.answer(status: 503) { await store.refresh() }
    checkEqual(feed.probe.urls.count, asked + 2, "a network or server error is not tried twice")
    checkEqual(store.phase, .offline, "…and is offline")

    await feed.answer(v2) { await store.refresh() }
    checkEqual(store.allShows.count, 2, "v2 takes over once it is published")
    checkEqual(feed.probe.urls.last, feed.url, "…with no second request")

    // Either form may be on disk from the last launch.
    for (label, data, count) in [("v1", v1, 1), ("v2", v2, 2)] {
        try! data.write(to: feed.cache)
        let relaunched = ShowsStore(service: feed.service(withOlder: true))
        await feed.answer(error: offline) { await relaunched.refreshIfStale() }
        check(relaunched.phase == .offline && relaunched.allShows.count == count, "a saved \(label) feed opens offline")
    }
}

@MainActor
func testDailyTalent() async {
    let feed = StubFeed()
    defer { feed.remove() }
    let people = talentPayload([["name": "Test Person", "slug": "test-person"]])
    await feed.answer(people) { await TalentStore(service: feed.service()).refreshIfStale() }

    let relaunched = TalentStore(service: feed.service())
    await relaunched.refreshIfStale()
    check(relaunched.loaded && relaunched.phase == .loaded, "a relaunch the same day opens the saved directory")
    checkEqual(feed.probe.requests.count, 1, "…without asking for it again")
    await feed.answer(people) { await relaunched.refresh() }
    checkEqual(feed.probe.requests.last, .reloadRevalidatingCacheData, "a pull still asks")

    await feed.answer(error: offline) { await relaunched.refresh() }
    await feed.answer(people) { await TalentStore(service: feed.service()).refreshIfStale() }
    checkEqual(feed.probe.requests.count, 4, "a failed fetch is retried, by the next launch too")

    try! FileManager.default.removeItem(at: feed.cache)
    let missing = TalentStore(service: feed.service())
    await feed.answer(people) { await missing.refreshIfStale() }
    check(missing.loaded, "a missing saved directory is fetched however recent the last fetch")
    try! Data("{}".utf8).write(to: feed.cache)
    let unreadable = TalentStore(service: feed.service())
    await feed.answer(people) { await unreadable.refreshIfStale() }
    check(unreadable.loaded, "…and so is an unreadable one")
}

@MainActor
func testFollowPublish() async {
    let feed = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).classes.json")
    let cacheName = "logic_tests.\(UUID().uuidString).cache.json"
    defer {
        try? FileManager.default.removeItem(at: feed)
        try? FileManager.default.removeItem(at: AppSupport.file(cacheName))
    }
    func publish(hour: Int, ids: [String]) {
        let items = ids.map { ["id": $0, "title": $0, "source": "magnet"] }
        let payload: [String: Any] = ["generated_at": "2026-07-31T\(hour):00:00+00:00", "classes": items]
        try! JSONSerialization.data(withJSONObject: payload).write(to: feed)
    }
    let store = ClassesStore(service: FeedService(feed: feed, cacheName: cacheName))
    var waits: [Duration] = []
    var duringWait: [Duration: () -> Void] = [:]
    store.sleep = { waits.append($0); duringWait[$0]?() }

    publish(hour: 10, ids: ["magnet/1"])
    await store.refresh()
    await store.followPublish().value
    checkEqual(waits, [.zero, .seconds(120)], "with nothing new it looks twice and stops")

    waits = []
    publish(hour: 11, ids: ["magnet/1", "magnet/2"])
    await store.followPublish().value
    checkEqual(waits, [.zero], "a newer publish ends it at once")
    checkEqual(store.allClasses.count, 2, "…with the new class listed")

    waits = []
    let target = ClassAlertTarget(school: "magnet", classIDs: ["magnet/3"])
    duringWait[.seconds(30)] = { publish(hour: 12, ids: ["magnet/2"]) }
    duringWait[.seconds(60)] = { publish(hour: 13, ids: ["magnet/2", "magnet/3"]) }
    await store.followPublish(until: target, delays: [.seconds(30), .seconds(60), .seconds(90)]).value
    checkEqual(waits, [.seconds(30), .seconds(60)], "with a target it goes on until that class is listed")

    waits = []
    store.sleep = { waits.append($0); try await Task.sleep(for: $0) }
    let replaced = store.followPublish(until: ClassAlertTarget(school: "magnet", classIDs: ["magnet/9"]),
                                       delays: [.seconds(600)])
    while waits.isEmpty { await Task.yield() }
    publish(hour: 14, ids: ["magnet/9"])
    let latest = store.followPublish(delays: [])
    await replaced.value
    await latest.value
    checkEqual(store.allClasses.count, 2, "a second alert replaces the wait, which ends without a refresh")
}

// MARK: Who is in a show, and the v2 shows feed

func testCastMatching() {
    func row(_ title: String, _ start: String, _ fields: [String: Any]) -> Show {
        show(["title": title, "source": "ucb_ny", "city": "New York", "slug": title, "start": start]
            .merging(fields) { $1 })
    }
    let text = ["description": "A show.\n\nFeaturing: Ana Óne & Ben Two"]
    let shows = [
        row("late", "2026-08-09T20:00:00", text),
        row("linked", "2026-08-05T20:00:00", ["cast_members": [["name": "A. One", "slug": "ana-one"]]]),
        row("early", "2026-08-02T20:00:00", text),
        row("other cast", "2026-08-03T20:00:00", text.merging(["cast": "Cy Three"]) { $1 }),
        row("named link", "2026-08-04T20:00:00", ["cast_members": [["name": "Ana One"]]]),
        row("undated", "", text),
        row("nobody", "2026-08-01T20:00:00", ["description": "Ana One wrote this."]),
    ]
    func titles(_ slug: String, _ name: String) -> [String] {
        TalentPerson.shows(in: shows, featuring: slug, nameKey: TalentPerson.nameKey(name)).map(\.title)
    }
    checkEqual(titles("ana-one", "Ana One"), ["early", "named link", "linked", "late", "undated"],
               "every performance billing a person, by slug or name, soonest first")
    checkEqual(titles("cy-three", "Cy Three"), ["other cast"],
               "the same description with another cast field is read anew")
    checkEqual(titles("dee-four", "Dee Four"), [], "someone in none of them")
}

/// `docs/shows-v2.json` as the pipeline writes it, from `docs/shows.json`.
private func v2Feed(from v1: Data) -> Data {
    let own: Set<String> = ["slug", "start", "end", "has_time", "date_raw", "post_id", "url"]
    func isDefault(_ value: Any) -> Bool {
        value is NSNull || value as? String == "" || (value as? [Any])?.isEmpty == true
            || (CFGetTypeID(value as CFTypeRef) == CFBooleanGetTypeID() && value as? Bool == false)
    }
    var feed = try! JSONSerialization.jsonObject(with: v1) as! [String: Any]
    var productions: [[String: Any]] = [], places: [Data: Int] = [:]
    feed["shows"] = (feed["shows"] as! [[String: Any]]).map { full -> [String: Any] in
        let row = full.filter { $0.key != "detail_done" && !isDefault($0.value) }
        let shared = row.filter { !own.contains($0.key) }
        let key = try! JSONSerialization.data(withJSONObject: shared, options: .sortedKeys)
        if places[key] == nil { places[key] = productions.count; productions.append(shared) }
        return row.filter { own.contains($0.key) }.merging(["p": places[key]!]) { $1 }
    }
    feed["productions"] = productions
    feed["version"] = 2
    return try! JSONSerialization.data(withJSONObject: feed)
}

func testShowsV2Decoding() {
    func decode(_ json: String) -> ShowsPayload? {
        try? JSONDecoder().decode(ShowsPayload.self, from: Data(json.utf8))
    }
    let payload = decode(#"""
    {"version":2,"generated_at":"2026-07-31T10:00:00+00:00","count":2,
     "sources":[{"id":"ucb_la","org":"UCB","city":"Los Angeles","count":2,"ok":true}],
     "productions":["junk",
       {"title":"Harold Night","source":"ucb_la","org":"UCB","city":"Los Angeles","venue":"Franklin",
        "comedy_types":["Improv"],"excerpt":"Teams","description":"Long","is_free":true}],
     "shows":[{"p":1,"slug":"a","post_id":7,"start":"2026-08-01T20:00:00","has_time":true},
              "junk",
              {"p":1,"slug":"b","start":"2026-08-02T20:00:00","title":"Harold: Special","venue":"Annex","is_free":false}]}
    """#)
    let shows = payload?.shows ?? []
    checkEqual(shows.map(\.id), ["ucb_la/a", "ucb_la/b"],
               "v2 rows take their production's source; a malformed row drops")
    checkEqual(shows.map(\.title), ["Harold Night", "Harold: Special"], "a row's own field wins")
    checkEqual(shows.map(\.venue), ["Franklin", "Annex"], "…each one separately")
    checkEqual(shows.map(\.isFree), [true, false], "…a false included")
    checkEqual(shows.map(\.hasTime), [true, false], "a field in neither is the default")
    checkEqual(shows.first?.startDate, DateUtils.parse("2026-08-01T20:00:00", in: City.losAngeles.timeZone),
               "the start is read in the production's city")
    checkEqual(shows.map(\.searchHay), ["harold night teams improv", "harold: special teams improv"],
               "search text follows the row's own title")
    checkEqual(payload?.sources?.map(\.id), ["ucb_la"], "the rest of the payload is as before")
    for p in ["2", "-1", "0", "\"1\"", "null"] {
        check(decode(#"{"productions":["junk",{"title":"T"}],"shows":[{"p":\#(p)}]}"#) == nil,
              "a show naming production \(p) fails the feed")
    }
    check(decode(#"{"productions":[{"title":"T"}],"shows":[{"slug":"a"}]}"#) == nil, "…as does one naming none")

    // The published feed, both ways.
    let docs = URL(fileURLWithPath: "docs")
    let v1 = try! Data(contentsOf: docs.appendingPathComponent("shows.json"))
    let want = try! JSONDecoder().decode(ShowsPayload.self, from: v1)
    func matches(_ data: Data) -> Bool {
        guard let got = try? JSONDecoder().decode(ShowsPayload.self, from: data) else { return false }
        return got.shows == want.shows && got.shows.map(\.id) == want.shows.map(\.id)
            && got.generatedAt == want.generatedAt && got.count == want.count
    }
    check(!want.shows.isEmpty && matches(v2Feed(from: v1)), "the published feed decodes to the same shows as v2")
    if let v2 = try? Data(contentsOf: docs.appendingPathComponent("shows-v2.json")) {
        check(matches(v2), "docs/shows-v2.json agrees with docs/shows.json")
    }
}
