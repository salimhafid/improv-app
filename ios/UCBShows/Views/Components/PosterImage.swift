import ImageIO
import SwiftUI

/// Downsampling loader for posters and headshots. The feed's LazyVStack never recycles rows, so
/// decoding every poster at source resolution (what AsyncImage does) let
/// full-size bitmaps accumulate as the user scrolled. This decodes each poster
/// at its display scale with ImageIO and caches the decoded thumbnail; bytes
/// still come through URLSession.shared → the app's generous URLCache.
enum PosterPipeline {
    private static let decoded: NSCache<NSString, UIImage> = {
        let c = NSCache<NSString, UIImage>()
        c.totalCostLimit = 64 * 1024 * 1024
        return c
    }()
    /// Fetch + decode currently running per cache key. Posters repeat heavily
    /// across the feed (one Second City image sits on 170+ rows), so a screen
    /// of identical thumbs would otherwise fetch and decode the same bitmap
    /// once per row before the first landed; later rows await the first
    /// row's task instead. Main-actor isolated so the map is never raced.
    @MainActor private static var inFlight: [NSString: Task<UIImage?, Never>] = [:]

    private static func cacheKey(_ url: URL, _ maxPixel: Int) -> NSString {
        "\(url.absoluteString)#\(maxPixel)" as NSString
    }

    /// The decoded image if it is already in memory.
    static func cachedImage(for url: URL, maxPixel: Int) -> UIImage? {
        decoded.object(forKey: cacheKey(url, maxPixel))
    }

    @MainActor
    static func image(for url: URL, maxPixel: Int) async -> UIImage? {
        let key = cacheKey(url, maxPixel)
        if let hit = decoded.object(forKey: key) { return hit }
        if let running = inFlight[key] { return await running.value }
        // Detached so the shared load survives any one row scrolling off and
        // cancelling its own `.task`; only the creator clears the entry.
        let task = Task.detached(priority: .userInitiated) {
            await Self.load(url: url, maxPixel: maxPixel, key: key)
        }
        inFlight[key] = task
        defer { inFlight[key] = nil }
        return await task.value
    }

    private static func load(url: URL, maxPixel: Int, key: NSString) async -> UIImage? {
        guard let (data, response) = try? await URLSession.shared.data(from: url),
              (response as? HTTPURLResponse).map({ (200..<300).contains($0.statusCode) }) ?? true
        else { return nil }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: maxPixel,
        ]
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let cg = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
        else { return nil }
        let image = UIImage(cgImage: cg)
        decoded.setObject(image, forKey: key, cost: cg.bytesPerRow * cg.height)
        return image
    }
}

/// A downsampled remote image that fills its frame. `placeholder` stands in
/// while it loads (false) and when it is missing or fails (true). The caller
/// sizes and clips it. `maxPixel` bounds the decode's long side, so allow for a
/// source of another shape than the frame.
struct RemoteImage<Placeholder: View>: View {
    let url: URL?
    let maxPixel: Int
    /// Wait before fetching, for long lists: a load outlives the row that
    /// started it, so a fast scroll would otherwise queue every row it passes.
    var delay: Duration = .zero
    @ViewBuilder let placeholder: (_ failed: Bool) -> Placeholder

    @State private var image: UIImage?
    @State private var failed = false
    /// The URL `image`/`failed` describe, so a changed URL on a stable or
    /// reused row reloads instead of tripping the "already loaded" guard below.
    @State private var loadedURL: URL?

    var body: some View {
        ZStack {
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                placeholder(failed || url == nil)
            }
        }
        .task(id: url) {
            if loadedURL != url {
                loadedURL = url
                image = nil
                failed = false
            }
            guard image == nil, let url else { return }
            if delay > .zero {
                if let hit = PosterPipeline.cachedImage(for: url, maxPixel: maxPixel) { image = hit; return }
                do { try await Task.sleep(for: delay) } catch { return }
            }
            let loaded = await PosterPipeline.image(for: url, maxPixel: maxPixel)
            // A row scrolling off cancels this task; a nil result then means
            // "cancelled", not "missing" — don't pin the fallback on a row
            // whose re-run will load the image when it scrolls back.
            guard !Task.isCancelled else { return }
            if let loaded {
                withAnimation(.easeInOut(duration: 0.25)) { image = loaded }
            } else {
                failed = true
            }
        }
    }
}

/// A show's poster, with a quiet placeholder while loading and a first-class
/// `GeneratedCover` fallback when the image is missing or fails — never a
/// broken-image gap. The row default for `maxPixel` covers a 92×58pt thumb @3x
/// for posters from 2:3 portrait to about 2.4:1; the detail hero passes a
/// larger budget.
struct PosterImage: View {
    let show: Show
    var maxPixel: Int = 420

    var body: some View {
        RemoteImage(url: show.imageURL, maxPixel: maxPixel) { failed in
            if failed {
                GeneratedCover(show: show)
            } else {
                // Plain placeholder — a spinner per thumbnail is visual noise
                // during fast scrolls.
                Rectangle().fill(.quaternary)
            }
        }
    }
}

/// A typographic 2:1 cover seeded deterministically from the title, with a large
/// comedy-type SF Symbol. Used whenever a poster URL is absent or fails.
struct GeneratedCover: View {
    let show: Show
    var body: some View {
        ZStack {
            LinearGradient(
                colors: [
                    Color(hue: show.seedHue, saturation: 0.50, brightness: 0.55),
                    Color(hue: (show.seedHue + 0.08).truncatingRemainder(dividingBy: 1.0),
                          saturation: 0.62, brightness: 0.34),
                ],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
            Image(systemName: Theme.symbol(forType: show.primaryType))
                .font(.system(size: 40, weight: .semibold))
                .foregroundStyle(.white.opacity(0.92))
                .shadow(radius: 6, y: 2)
                .accessibilityHidden(true)
        }
    }
}
