import Foundation

extension TimeZone {
    /// Fallback venue timezone for feed values whose city is unknown.
    static let newYork = TimeZone(identifier: "America/New_York") ?? .current
}

/// Parsing/formatting helpers for the feed's date strings. The feed emits
/// timezone-naive venue-local times, so every helper takes the venue's timezone
/// (from `City.timeZone`) and parses/formats/buckets in that zone.
enum DateUtils {
    /// Gregorian calendar pinned to a timezone (cached per zone).
    static func calendar(in tz: TimeZone) -> Calendar {
        calendars[tz.identifier] ?? {
            var c = Calendar(identifier: .gregorian)
            c.timeZone = tz
            return c
        }()
    }

    /// Parses `yyyy-MM-dd'T'HH:mm:ss` (timed), `yyyy-MM-dd'T'HH:mm`
    /// (minute-precision, e.g. from the UCB account-page scrape), or
    /// `yyyy-MM-dd` (date-only), interpreting the value in the venue's timezone.
    /// Anything else — an offset, fractional seconds — is nil: guessing
    /// midnight from the date prefix would silently mask a scraper regression
    /// as a "Time TBA" show at the wrong instant.
    static func parse(_ value: String, in tz: TimeZone) -> Date? {
        if let date = parseFixed(value, in: tz) { return date }
        switch value.count {
        case 10: return formatter(.dateOnly, in: tz).date(from: value)
        case 16: return formatter(.dateTime, in: tz).date(from: value + ":00")
        case 19: return formatter(.dateTime, in: tz).date(from: value)
        default: return nil
        }
    }

    /// The same answer as the formatters below for every value the feeds emit,
    /// without them: `DateFormatter` was two thirds of the shows decode. Nil
    /// means "not sure", and the formatter decides: other spellings, impossible
    /// dates, and a time the spring clock change skips.
    static func parseFixed(_ value: String, in tz: TimeZone) -> Date? {
        let bytes = Array(value.utf8)
        guard bytes.count == 10 || bytes.count == 16 || bytes.count == 19 else { return nil }
        func number(_ range: Range<Int>) -> Int? {
            var n = 0
            for byte in bytes[range] {
                guard (48...57).contains(byte) else { return nil }
                n = n * 10 + Int(byte - 48)
            }
            return n
        }
        func separator(_ i: Int, _ character: Unicode.Scalar) -> Bool { bytes[i] == UInt8(ascii: character) }

        guard separator(4, "-"), separator(7, "-"),
              let year = number(0..<4), let month = number(5..<7), let day = number(8..<10),
              year >= 1900, (1...12).contains(month) else { return nil }
        let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)
        let lengths = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        guard (1...lengths[month - 1]).contains(day) else { return nil }

        var hour = 0, minute = 0, second = 0
        if bytes.count >= 16 {
            guard separator(10, "T"), separator(13, ":"),
                  let h = number(11..<13), let m = number(14..<16), h < 24, m < 60 else { return nil }
            hour = h; minute = m
        }
        if bytes.count == 19 {
            guard separator(16, ":"), let s = number(17..<19), s < 60 else { return nil }
            second = s
        }

        // Days since 1970-01-01, counting years from March so that a leap day
        // comes last.
        let y = month > 2 ? year : year - 1
        let dayOfYear = (153 * ((month + 9) % 12) + 2) / 5 + day - 1
        let days = 365 * y + y / 4 - y / 100 + y / 400 + dayOfYear - 719_468
        let local = Date(timeIntervalSince1970: Double(days * 86_400 + hour * 3600 + minute * 60 + second))
        // The zone's offset on either side of any clock change nearby. The
        // later side goes first: an hour that occurs twice in autumn is the
        // second one, as the formatter has it.
        for probe in [86_400.0, -86_400.0] {
            let offset = tz.secondsFromGMT(for: local.addingTimeInterval(probe))
            let date = local.addingTimeInterval(-Double(offset))
            if tz.secondsFromGMT(for: date) == offset { return date }
        }
        return nil
    }

    /// `yyyy-MM-dd` bucket key in the venue's local day.
    static func dayKey(_ date: Date, in tz: TimeZone) -> String {
        formatter(.dateOnly, in: tz).string(from: date)
    }

    /// Venue-local short time, e.g. "7:00 PM".
    static func timeString(_ date: Date, in tz: TimeZone) -> String {
        formatter(.time, in: tz).string(from: date)
    }

    /// Parses the feed's `generated_at` ISO8601 timestamp, e.g.
    /// "2026-06-22T16:08:31.696524+00:00". Python's `isoformat()` emits 6-digit
    /// microseconds, which `ISO8601DateFormatter` rejects (it only accepts 3), so
    /// we strip the fractional component and retry.
    static func parseTimestamp(_ value: String) -> Date? {
        if let date = isoWithFraction.date(from: value) { return date }
        if let date = isoPlain.date(from: value) { return date }
        let stripped = value.replacingOccurrences(
            of: #"\.\d+"#, with: "", options: .regularExpression)
        return isoPlain.date(from: stripped)
    }

    /// "Updated 2h ago" style label for a timestamp.
    static func relativeUpdated(_ date: Date, now: Date = Date()) -> String {
        let fmt = RelativeDateTimeFormatter()
        fmt.unitsStyle = .abbreviated
        return "Updated " + fmt.localizedString(for: date, relativeTo: now)
    }

    /// Section header for a day, e.g. "Today", "Tomorrow", or "Friday, June 26" —
    /// all reckoned in the venue's timezone, so "Today" flips at the venue's
    /// midnight, not New York's.
    static func sectionTitle(for date: Date, in tz: TimeZone, now: Date = Date()) -> String {
        let cal = calendar(in: tz)
        if cal.isDate(date, inSameDayAs: now) { return "Today" }
        if let tomorrow = cal.date(byAdding: .day, value: 1, to: now),
           cal.isDate(date, inSameDayAs: tomorrow) { return "Tomorrow" }
        return formatter(.weekdayLong, in: tz).string(from: date)
    }

    /// e.g. "Jun 26" — compact secondary label.
    static func compactDate(_ date: Date, in tz: TimeZone) -> String {
        formatter(.compact, in: tz).string(from: date)
    }

    // MARK: Formatters (prebuilt per supported timezone)

    private enum Format: String, CaseIterable {
        case dateTime = "yyyy-MM-dd'T'HH:mm:ss"
        case dateOnly = "yyyy-MM-dd"
        case weekdayLong = "EEEE, MMMM d"
        case compact = "MMM d"
        case time = "h:mm a"
    }

    /// One immutable formatter per (format, zone), built once for the supported
    /// city zones; unknown zones get a fresh instance as a safety net.
    private static func formatter(_ format: Format, in tz: TimeZone) -> DateFormatter {
        formatters["\(tz.identifier)|\(format.rawValue)"] ?? make(format, tz)
    }

    private static let supportedZones: [TimeZone] =
        City.allCases.map(\.timeZone) + [.newYork]

    private static let formatters: [String: DateFormatter] = {
        var all: [String: DateFormatter] = [:]
        for tz in supportedZones {
            for format in Format.allCases {
                all["\(tz.identifier)|\(format.rawValue)"] = make(format, tz)
            }
        }
        return all
    }()

    private static let calendars: [String: Calendar] = {
        var all: [String: Calendar] = [:]
        for tz in supportedZones {
            var c = Calendar(identifier: .gregorian)
            c.timeZone = tz
            all[tz.identifier] = c
        }
        return all
    }()

    private static func make(_ format: Format, _ tz: TimeZone) -> DateFormatter {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = tz
        f.dateFormat = format.rawValue
        return f
    }

    private static let isoWithFraction: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    private static let isoPlain: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()
}
