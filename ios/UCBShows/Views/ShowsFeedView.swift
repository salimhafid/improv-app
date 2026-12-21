import SwiftUI

/// Tab 1 — the date-sectioned chronological feed for the currently selected
/// theater (chosen in the hamburger sidebar). An inline search bar sits above the
/// list (revealed by scrolling to the top).
struct ShowsFeedView: View {
    @Environment(ShowsStore.self) private var store
    @Environment(AppState.self) private var app
    @Environment(TalentStore.self) private var talent
    @Environment(\.horizontalSizeClass) private var hSize
    @State private var showFilters = false
    @State private var query = ""
    @State private var path = NavigationPath()
    @State private var retrying = false
    @Namespace private var zoom

    private var theaters: Set<String> { app.selectedTheaters }
    /// Single theater's name, or just "Shows" when several are selected.
    private var title: String { app.scopeTheaterName ?? "Shows" }
    private var searchPrompt: String {
        app.scopeTheaterName.map { "Search \($0)" } ?? "Search shows"
    }

    var body: some View {
        // One filter+group pass per body evaluation — the emptiness check and
        // the feed both read it (filtering twice was measurable at feed scale).
        let sections = store.sections(theaters: theaters, searchText: query)
        NavigationStack(path: $path) {
            Group {
                if store.allShows.isEmpty {
                    switch store.phase {
                    case .loading: SkeletonFeed()
                    case .failed(let message): errorState(message)
                    case .loaded, .offline:
                        ScrollablePlaceholder { emptyDataState }
                            .safeAreaInset(edge: .top) {
                                if store.phase == .offline {
                                    OfflineBanner(updatedLabel: store.updatedLabel, noun: "shows")
                                }
                            }
                    }
                } else if sections.isEmpty {
                    ScrollablePlaceholder { emptyState }
                        .safeAreaInset(edge: .top) {
                            // The feed shows this banner inline; an empty
                            // filtered/searched list still deserves to know
                            // it's looking at saved data.
                            if store.phase == .offline {
                                OfflineBanner(updatedLabel: store.updatedLabel)
                                    .padding(.top, Theme.Space.gutter)
                            }
                        }
                } else {
                    feed(sections)
                }
            }
            .navigationTitle(title)
            .toolbar {
                hamburgerToolbarItem
                filterToolbarItem
            }
            .navigationDestination(for: Show.self) { show in
                ShowDetailView(show: show, namespace: zoom)
            }
            .searchable(text: $query, prompt: searchPrompt)
            .sheet(isPresented: $showFilters) {
                FilterSheet(store: store, theaters: theaters)
            }
            .refreshable { await store.refresh() }
            .onSwipeRight {                             // swipe L→R opens the theater drawer
                if hSize == .compact { app.sidebarOpen = true }
            }
            .task { store.reconcileFilters(theaters: theaters) }
            .onChange(of: theaters) { _, _ in
                // Scope changed — drop venue/types not in the new selection.
                store.reconcileFilters(theaters: theaters)
            }
            .onChange(of: store.feedVersion) { _, _ in
                // Re-reconcile on every successful load (keyed on the feed revision,
                // not the count, so a same-count refresh still reconciles).
                maybeAutoPush()
                store.reconcileFilters(theaters: theaters)
            }
            .onChange(of: talent.loaded) { _, _ in
                maybeAutoPushTalent()
            }
        }
    }

    // MARK: Feed

    private func feed(_ sections: [DaySection]) -> some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: Theme.Space.section, pinnedViews: [.sectionHeaders]) {
                if store.phase == .offline {
                    OfflineBanner(updatedLabel: store.updatedLabel)
                }

                ShowSectionsList(sections: sections, namespace: zoom,
                                 showsCityTags: app.spansMultipleCities)

                if store.lastUpdated != nil, store.phase != .offline {
                    // An unchanged feed isn't applied again; the age still moves.
                    TimelineView(.periodic(from: .now, by: 60)) { _ in
                        Text(store.updatedLabel ?? "")
                    }
                    .font(.caption)
                    .foregroundStyle(.tertiary)
                    .frame(maxWidth: .infinity)
                    .padding(.top, 4)
                }
            }
            .padding(.top, Theme.Space.gutter)
            .padding(.bottom, Theme.Space.section)
        }
    }

    // MARK: States

    @ViewBuilder
    private var emptyState: some View {
        // Filters win over the search copy: with both set, the filters may be
        // what emptied the list, and the way out must stay on screen.
        if store.filters.isActive {
            noMatchesState
        } else if !query.isEmpty {
            ContentUnavailableView.search(text: query)
        } else {
            noShowsForTheater
        }
    }

    private var noMatchesState: some View {
        ContentUnavailableView {
            Label("No Shows Match", systemImage: "line.3.horizontal.decrease.circle")
        } description: {
            Text(query.isEmpty
                 ? "Try removing a filter to see more shows."
                 : "No results for “\(query)” with these filters. Try removing a filter.")
        } actions: {
            Button("Clear Filters") { store.filters.clear() }
                .buttonStyle(.borderedProminent)
        }
    }

    private var noShowsForTheater: some View {
        ContentUnavailableView {
            Label("No Upcoming Shows", systemImage: "theatermasks")
        } description: {
            Text(app.scopeTheaterName.map { "\($0) has no upcoming shows right now. Try another theater." }
                ?? "The selected theaters have no upcoming shows right now.")
        } actions: {
            // The drawer only exists on compact width — iPad already shows the
            // persistent theater column, so the button would be a dead control.
            if hSize == .compact {
                Button("Choose Theater") { app.sidebarOpen = true }
                    .buttonStyle(.borderedProminent)
            }
        }
    }

    private var emptyDataState: some View {
        ContentUnavailableView(
            "No Upcoming Shows",
            systemImage: "theatermasks",
            description: Text("Check back soon for new shows.")
        )
    }

    private func errorState(_ message: String) -> some View {
        ContentUnavailableView {
            Label("Can’t Load Shows", systemImage: "wifi.exclamationmark")
        } description: {
            Text(message)
        } actions: {
            // `refresh()` leaves the phase at `.failed` until it resolves, so
            // the button carries its own in-progress state.
            Button {
                retrying = true
                Task {
                    await store.refresh()
                    retrying = false
                }
            } label: {
                if retrying {
                    ProgressView().frame(minWidth: 72)
                } else {
                    Text("Try Again").frame(minWidth: 72)
                }
            }
            .buttonStyle(.borderedProminent)
            .disabled(retrying)
        }
    }

    /// The drawer only exists on compact width — iPad shows a persistent column.
    @ToolbarContentBuilder
    private var hamburgerToolbarItem: some ToolbarContent {
        if hSize == .compact {
            ToolbarItem(placement: .topBarLeading) {
                Button { app.sidebarOpen = true } label: {
                    Image(systemName: "line.3.horizontal")
                }
                .accessibilityLabel("Theaters")
            }
        }
    }

    private var filterToolbarItem: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            Button {
                showFilters = true
            } label: {
                FilterToolbarIcon(activeCount: store.filters.activeCount)
            }
        }
    }

    /// DEBUG-only: push a show from a requested source (verification screenshots).
    private func maybeAutoPush() {
        guard path.isEmpty, let src = ProcessInfo.processInfo.uiTestPushSource else { return }
        let pick = store.allShows.first { $0.source == src && $0.hasCast }
            ?? store.allShows.first { $0.source == src }
        if let pick {
            path.append(pick)
            maybeAutoPushTalent()
        }
    }

    /// DEBUG-only: push the talent directory or a performer bio on top of the
    /// auto-pushed show (verification screenshots).
    private func maybeAutoPushTalent() {
        guard path.count == 1, talent.loaded,
              let what = ProcessInfo.processInfo.uiTestTalent else { return }
        switch what {
        case "directory":
            path.append(TalentRoute.directory(initialSearch: ""))
        case "person":
            if let person = talent.allPeople.first {
                path.append(TalentRoute.person(person))
            }
        default:
            if let person = talent.person(named: what) {
                path.append(TalentRoute.person(person))
            }
        }
    }
}

/// Skeleton placeholder shown on first load instead of a bare spinner.
private struct SkeletonFeed: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Space.section) {
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .fill(.quaternary)
                    .frame(height: 230)
                    .padding(.horizontal, Theme.Space.gutter)
                ForEach(0..<6, id: \.self) { _ in
                    HStack(spacing: 12) {
                        RoundedRectangle(cornerRadius: Theme.Radius.thumb, style: .continuous)
                            .fill(.quaternary)
                            .frame(width: 92, height: 58)
                        VStack(alignment: .leading, spacing: 6) {
                            RoundedRectangle(cornerRadius: 4).fill(.quaternary).frame(height: 14)
                            RoundedRectangle(cornerRadius: 4).fill(.quaternary).frame(width: 140, height: 12)
                        }
                    }
                    .padding(.horizontal, Theme.Space.gutter)
                }
            }
            .padding(.top, Theme.Space.gutter)
        }
        .redacted(reason: .placeholder)
        .allowsHitTesting(false)
    }
}
