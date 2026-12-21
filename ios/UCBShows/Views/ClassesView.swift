import SwiftUI

/// Classes & workshops organized by school folder. Classes are browsed
/// city-wide: every school in the selected theaters' cities gets a card with
/// collapsible subject sub-sections inside, the picked theaters first. The city
/// is inferred from the sidebar selection — it's never asked for.
struct ClassesView: View {
    @Environment(ClassesStore.self) private var store
    @Environment(ClassAlertsStore.self) private var alertsStore
    @Environment(AppState.self) private var app
    @Environment(\.horizontalSizeClass) private var hSize
    /// The one sheet this tab presents. A single item rather than a flag per
    /// sheet: an alert tap's listing page has to be able to take over from
    /// the Class Alerts settings, and two `.sheet`s on one presenter can't
    /// both be up — changing the item swaps them.
    @State private var sheet: ActiveSheet?
    @State private var query = ""
    @State private var expandedSchool: String?
    @State private var expandedSubjects: Set<String> = []
    @State private var retrying = false
    /// Held so a class-alert tap can open its class from wherever the stack
    /// was. Untyped: a class page pushes an instructor's bio, and a bio pushes
    /// their shows.
    @State private var path = NavigationPath()
    /// Zoom-transition namespace that `ShowDetailView` requires; shows pushed
    /// from a bio here have no zoom source, so it is never matched.
    @Namespace private var zoom
    /// A school whose folder was just opened from outside the list (an alert
    /// tap); the list scrolls it into view and clears this.
    @State private var revealedSchool: String?

    private enum ActiveSheet: Identifiable {
        /// The Class Alerts settings (the bell).
        case alerts
        /// A tapped alert's listing on the school's website.
        case listing(WebLink)

        var id: String {
            switch self {
            case .alerts: "alerts"
            case .listing(let link): link.id.uuidString
            }
        }
    }

    private var theaters: Set<String> { app.selectedTheaters }
    /// During a search every folder and subject is held open: the layout only
    /// keeps folders with hits, and hits two collapsed levels deep are as good
    /// as hidden. The user's own expand state is left alone for when the
    /// query clears.
    private var searching: Bool { !query.isEmpty }
    private var title: String { app.scopeCityName ?? "Classes" }
    private var searchPrompt: String {
        app.scopeCityName.map { "Search \($0) classes" } ?? "Search classes"
    }

    var body: some View {
        let layout = store.schoolFolders(theaters: theaters, searchText: query)
        NavigationStack(path: $path) {
            Group {
                if store.allClasses.isEmpty && !layout.selected.contains(where: { $0.sourceNotice != nil }) {
                    switch store.phase {
                    case .loading: SkeletonList()
                    case .failed(let message): errorState(message)
                    case .loaded, .offline:
                        ScrollablePlaceholder { emptyDataState }
                            .safeAreaInset(edge: .top) {
                                if store.phase == .offline {
                                    OfflineBanner(updatedLabel: store.updatedLabel, noun: "classes")
                                }
                            }
                    }
                } else {
                    // The empty state is an overlay, not a sibling branch: a
                    // query that momentarily matches nothing used to flip the
                    // `_ConditionalContent` branch, tearing down the ScrollView
                    // and losing the scroll position mid-typing.
                    list(layout)
                        .overlay {
                            if layout.selected.isEmpty {
                                emptyState.background(Color(.systemGroupedBackground))
                                    .allowsHitTesting(false)
                            }
                        }
                }
            }
            .navigationTitle(title)
            .toolbar {
                hamburgerToolbarItem
                alertsToolbarItem
            }
            .navigationDestination(for: ClassItem.self) { item in
                if let current = store.currentItem(for: item) {
                    ClassDetailView(item: current)
                } else {
                    ContentUnavailableView("Class No Longer Listed", systemImage: "graduationcap")
                }
            }
            .navigationDestination(for: AlertedClassesRoute.self) { route in
                AlertedClassesView(route: route)
            }
            // An instructor's bio (from a class page) and that person's
            // shows (from the bio), as in the Shows tab.
            .navigationDestination(for: TalentRoute.self) { route in
                switch route {
                case .person(let person): TalentBioView(person: person)
                case .directory(let initialSearch): TalentDirectoryView(initialSearch: initialSearch)
                }
            }
            .navigationDestination(for: Show.self) { show in
                ShowDetailView(show: show, namespace: zoom)
            }
            .searchable(text: $query, prompt: searchPrompt)
            .sheet(item: $sheet) { sheet in
                switch sheet {
                case .alerts: ClassAlertsView()
                case .listing(let link): VenueWebView(url: link.url)
                }
            }
            .refreshable { await store.refresh() }
            .onSwipeRight {
                if hSize == .compact { app.sidebarOpen = true }
            }
            .onChange(of: app.scopeCities) { _, _ in
                // A new *city* is a new set of schools, so start it fully
                // collapsed rather than leaving a card from the old scope open.
                // Keyed on the city, not the theater: every theater within one
                // city yields the identical folder set, so clearing on each
                // pick only slammed an open card shut a frame after the list
                // had already re-ordered — and cost a second full body
                // evaluation to do it.
                withAnimation(.snappy(duration: 0.2)) {
                    expandedSchool = nil
                    expandedSubjects = []
                }
            }
        }
        // On the stack, not its root: pushing a class must not cancel a wait
        // for the alerted one. Keyed on the whole target, so a new tap, the
        // record resolving or the tab going away each cancel the run in
        // progress.
        .task(id: app.activeTab == 2 ? app.classAlertTarget : nil) {
            guard app.activeTab == 2 else { return }
            await followAlert(app.classAlertTarget)
        }
    }

    // MARK: List

    /// Scroll anchors for the two kinds of header (see `keepInView`).
    private static func schoolAnchor(_ id: String) -> String { "school-header/\(id)" }
    private static func subjectAnchor(_ id: String) -> String { "subject-header/\(id)" }

    /// After a header is tapped, bring it to the top of the list so what it
    /// opened is on screen. Opening a school closes the one that was open, and
    /// when that one sat above, everything below it jumps up by its height:
    /// the tapped header used to end up far off the top, with the user left
    /// looking at whatever had been further down. On the next main-queue
    /// turn, so the target is the layout after the change, not before it.
    private func keepInView(_ anchor: String, with proxy: ScrollViewProxy) {
        DispatchQueue.main.async {
            withAnimation(.snappy(duration: 0.25)) {
                proxy.scrollTo(anchor, anchor: .top)
            }
        }
    }

    /// A tap on a school's header. Held open by a search, a tap has nothing
    /// to show and must not silently change the remembered pick.
    private func toggleSchool(_ id: String, with proxy: ScrollViewProxy) {
        guard !searching else { return }
        withAnimation(.snappy(duration: 0.25)) {
            expandedSchool = expandedSchool == id ? nil : id
        }
        keepInView(Self.schoolAnchor(id), with: proxy)
    }

    /// A tap on a subject's header inside an open school.
    private func toggleSubject(_ id: String, with proxy: ScrollViewProxy) {
        guard !searching else { return }
        withAnimation(.snappy(duration: 0.2)) {
            if expandedSubjects.contains(id) {
                expandedSubjects.remove(id)
            } else {
                expandedSubjects.insert(id)
            }
        }
        keepInView(Self.subjectAnchor(id), with: proxy)
    }

    #if DEBUG
    /// Replays header taps without touch input, for simulator checks of the
    /// expand/collapse scrolling. `UITEST_CLASSES_STEPS` is a ";"-separated
    /// list run 1.5 s apart once the feed is in: `school:<id>` and
    /// `subject:<school>/<title>` tap that header, `subjects:<school>` taps
    /// every subject header of a school, and `bottom:<school>` scrolls so
    /// that school's header sits at the bottom edge, as a finger would
    /// before tapping it.
    private func runDebugSteps(with proxy: ScrollViewProxy) async {
        guard let steps = ProcessInfo.processInfo.environment["UITEST_CLASSES_STEPS"] else { return }
        while store.allClasses.isEmpty {
            try? await Task.sleep(for: .milliseconds(300))
            if Task.isCancelled { return }
        }
        for step in steps.split(separator: ";") {
            try? await Task.sleep(for: .milliseconds(1500))
            if Task.isCancelled { return }
            let parts = step.split(separator: ":", maxSplits: 1).map(String.init)
            guard parts.count == 2 else { continue }
            switch parts[0] {
            case "school": toggleSchool(parts[1], with: proxy)
            case "subject": toggleSubject(parts[1], with: proxy)
            case "subjects":
                for group in openableFolder(parts[1])?.subjects ?? [] { toggleSubject(group.id, with: proxy) }
            case "bottom": proxy.scrollTo(Self.schoolAnchor(parts[1]), anchor: .bottom)
            default: break
            }
        }
    }
    #endif

    private func list(_ layout: SchoolFolderLayout) -> some View {
        ScrollViewReader { proxy in
            listContent(layout, proxy: proxy)
                #if DEBUG
                .task { await runDebugSteps(with: proxy) }
                #endif
                // A tapped alert opens its school's folder from outside the
                // list; bring that folder up too.
                .onChange(of: revealedSchool) { _, school in
                    guard let school else { return }
                    revealedSchool = nil
                    keepInView(Self.schoolAnchor(school), with: proxy)
                }
        }
    }

    private func listContent(_ layout: SchoolFolderLayout, proxy: ScrollViewProxy) -> some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                if store.phase == .offline {
                    OfflineBanner(updatedLabel: store.updatedLabel, noun: "classes")
                        .padding(.bottom, 8)
                }

                ForEach(layout.selected) { folder in
                    schoolCard(folder, proxy: proxy)
                }

                if store.lastUpdated != nil, store.phase != .offline {
                    // An unchanged feed isn't applied again; the age still moves.
                    TimelineView(.periodic(from: .now, by: 60)) { _ in
                        Text(store.updatedLabel ?? "")
                    }
                    .font(.caption)
                    .foregroundStyle(.tertiary)
                    .frame(maxWidth: .infinity)
                    .padding(.top, 12)
                }
            }
            .padding(.top, 8)
            .padding(.bottom, Theme.Space.section)
            // Picking a theater moves it to the front of its city, so the cards
            // re-permute. UCB New York is the default pick and happens to be
            // first already, which is why only the *other* theaters looked
            // broken: identical folders, teleporting in a single frame. Keyed on
            // `orderKey` so expanding a card doesn't drag the whole list into
            // this animation. 0.28s matches the sidebar drawer, so the pick and
            // the re-order read as one motion.
            .animation(.snappy(duration: 0.28), value: layout.orderKey)
        }
    }

    // MARK: School Card

    @ViewBuilder
    private func schoolCard(_ folder: SchoolFolder, proxy: ScrollViewProxy) -> some View {
        let isOpen = searching || expandedSchool == folder.id
        // Lazy, as is each subject inside: a search opens every folder, and a
        // plain stack built all of a large school's rows on the first letter.
        LazyVStack(spacing: 0) {
            if folder.subjects.isEmpty {
                // A picked theater with nothing in the class feed. Present but
                // inert — there's nothing to open, and a tappable card that
                // does nothing is worse than a labelled empty one.
                cardHeader(folder, isOpen: false,
                           trailing: folder.sourceNotice == nil ? "No classes listed" : nil, chevron: false)
            } else {
                Button {
                    toggleSchool(folder.id, with: proxy)
                } label: {
                    cardHeader(folder, isOpen: isOpen, trailing: "\(folder.count)", chevron: true)
                }
                .buttonStyle(.plain)
                .id(Self.schoolAnchor(folder.id))
                .accessibilityValue(isOpen ? "Expanded" : "Collapsed")
                // Keyed on the user's own pick, not `isOpen`: a search
                // holding every card open must not fire a haptic per card.
                .sensoryFeedback(.selection, trigger: expandedSchool == folder.id)

                if isOpen {
                    ForEach(folder.subjects) { group in
                        subjectSection(group, proxy: proxy)
                    }
                }
            }
        }
        .background(Color(.secondarySystemGroupedBackground))
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .padding(.horizontal, Theme.Space.gutter)
        .padding(.top, 10)
    }

    private func cardHeader(_ folder: SchoolFolder, isOpen: Bool,
                            trailing: String?, chevron: Bool) -> some View {
        HStack(spacing: 12) {
            TheaterIcon(id: folder.id, size: 36)
            VStack(alignment: .leading, spacing: 3) {
                Text(folder.name)
                    .font(.body.weight(.semibold))
                    .foregroundStyle(.primary)
                if let notice = folder.sourceNotice {
                    Text(notice)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 4)
            if let trailing {
                Text(trailing)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            if chevron {
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.tertiary)
                    .rotationEffect(.degrees(isOpen ? 90 : 0))
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 14)
        .contentShape(Rectangle())
    }

    // MARK: Subject Sub-section

    private func subjectSection(_ group: SubjectGroup, proxy: ScrollViewProxy) -> some View {
        let isOpen = searching || expandedSubjects.contains(group.id)
        return LazyVStack(spacing: 0) {
            Divider().padding(.leading, 14)
            Button {
                toggleSubject(group.id, with: proxy)
            } label: {
                HStack(spacing: 8) {
                    Text(group.title)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.secondary)
                    Spacer(minLength: 4)
                    Text("\(group.classes.count)")
                        .font(.caption)
                        .foregroundStyle(.tertiary)
                    Image(systemName: "chevron.right")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.tertiary)
                        .rotationEffect(.degrees(isOpen ? 90 : 0))
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(isOpen ? "Expanded" : "Collapsed")
            .id(Self.subjectAnchor(group.id))

            if isOpen {
                // Iterating the array directly, not `Array(enumerated())`: that
                // copied the whole expanded group on every body evaluation
                // purely to decide whether to draw a divider.
                ForEach(group.classes) { item in
                    VStack(spacing: 0) {
                        if item.id != group.classes.first?.id {
                            Divider().padding(.leading, 72)
                        }
                        NavigationLink(value: item) {
                            ClassRow(item: item, showsCityTag: app.spansMultipleCities)
                        }
                        .buttonStyle(.plain)
                        .padding(.horizontal, 14)
                    }
                }
            }
        }
    }

    // MARK: Class-alert deep link

    /// Open the class a tapped alert names (`AppState.classAlertTarget`).
    /// When the feed doesn't have it, open its listing on the school's
    /// website instead or, for an alert with no link, the school's classes.
    /// Runs as the `.task` keyed on the target, so it is cancelled and
    /// restarted whenever the target changes, and cancelled when the tab
    /// goes away.
    private func followAlert(_ target: ClassAlertTarget?) async {
        guard isCurrent(target), let target else { return }
        // A listing still up is an earlier tap's (presenting it consumed that
        // target): this tap must not land behind it.
        if case .listing = sheet { sheet = nil }
        // Record still on its way (bounded at ~10 s): land on the school
        // now; the resolved target re-runs this task.
        if target.isProvisional {
            if !path.isEmpty { path = NavigationPath() }
            sheet = nil
            revealFolder(target.school)
            return
        }
        // A flood summary, or an alert whose record couldn't be read: the
        // school's classes are the closest thing to "that class".
        guard target.classIDs.count == 1 else {
            if !path.isEmpty { path = NavigationPath() }
            sheet = nil
            revealFolder(target.school)
            await store.refresh()
            guard isCurrent(target) else { return }
            openSchool(for: target)
            return
        }
        if let item = store.item(for: target) {
            open(item, for: target)
            // Present immediately, then update the displayed availability.
            Task { await store.refresh() }
            return
        }
        // Our copy predates the class; the published feed may not.
        await store.refresh()
        guard isCurrent(target) else { return }
        if let item = store.item(for: target) { open(item, for: target); return }

        // Not in the feed, but the alert says where it is on the school's
        // site.
        if let url = target.url { openListing(url, for: target); return }

        store.followPublish(until: target, delays: [.seconds(120)])
        openSchool(for: target)
    }

    /// SwiftUI can deliver cancellation after the tab or the target changes.
    /// Check both again after each wait before updating the navigation stack.
    private func isCurrent(_ target: ClassAlertTarget?) -> Bool {
        !Task.isCancelled && app.activeTab == 2 && app.classAlertTarget == target
    }

    /// Open the alerted class: its folder and subject group expanded behind
    /// it (when the current theater selection shows that school — the
    /// selection is never changed to make it), the stack popped to root and
    /// the class pushed in one assignment, like the Tickets tab's deep links.
    private func open(_ item: ClassItem, for target: ClassAlertTarget) {
        if let folder = openableFolder(item.source) {
            let group = folder.subjects.first { $0.classes.contains { $0.id == item.id } }
            withAnimation(.snappy(duration: 0.25)) {
                expandedSchool = folder.id
                if let group { expandedSubjects.insert(group.id) }
            }
        }
        path = NavigationPath([item])
        sheet = nil   // the Class Alerts settings would otherwise cover it
        consume(target)
    }

    /// The alerted class isn't in the feed: show its listing page in the
    /// in-app browser, over the school's folder. The stack goes back to its
    /// root first, as in `open`, and for the same reason plus one: a pushed
    /// page's own sheet (a class's Register page) would hold this one back,
    /// and leaves with its page. Replaces the Class Alerts settings if they
    /// are up (see `sheet`). Only reached from the alert task, which runs
    /// while the tab is on screen, so there is always a presenter.
    private func openListing(_ url: URL, for target: ClassAlertTarget) {
        revealFolder(target.school)
        if !path.isEmpty { path = NavigationPath() }
        sheet = .listing(WebLink(url: url))
        // The feed was checked just now; look once more, so the class can be
        // in the list by the time the listing page is closed.
        store.followPublish(until: target, delays: [.seconds(120)])
        consume(target)
    }

    /// Land on the alerted school's classes: its folder, clearing a search
    /// that hides it, or a page of them when the selected theaters' cities
    /// don't include the school. The selection is never changed to make it.
    private func openSchool(for target: ClassAlertTarget) {
        sheet = nil
        if let school = target.school, openableFolder(school, searchText: "") != nil {
            if openableFolder(school) == nil { query = "" }
            revealFolder(school)
        } else if target.school != nil || !store.classes(for: target).isEmpty {
            path = NavigationPath([AlertedClassesRoute(school: target.school, classIDs: target.classIDs)])
        }
        consume(target)
    }

    /// Expand `school`'s folder if the list currently shows one.
    private func revealFolder(_ school: String?) {
        guard let school, let folder = openableFolder(school) else { return }
        withAnimation(.snappy(duration: 0.25)) { expandedSchool = folder.id }
        revealedSchool = folder.id
    }

    /// `school`'s folder in the layout on screen, if it has anything to open.
    /// By default the same key as `body`, so this is a memo hit, not a rebuild.
    private func openableFolder(_ school: String, searchText: String? = nil) -> SchoolFolder? {
        store.schoolFolders(theaters: theaters, searchText: searchText ?? query).selected
            .first { $0.id == school && !$0.subjects.isEmpty }
    }

    /// Clear the target — only if it is still this one; a newer tap owns it
    /// otherwise.
    private func consume(_ target: ClassAlertTarget) {
        if app.classAlertTarget?.id == target.id { app.classAlertTarget = nil }
    }

    // MARK: States

    /// Only reachable during a search: with an empty query every picked
    /// theater keeps its folder (see `ClassesStore.buildSchoolFolders`) and
    /// the selection is never empty, so an empty layout always means "no
    /// matches".
    private var emptyState: some View {
        ContentUnavailableView.search(text: query)
    }

    private var emptyDataState: some View {
        ContentUnavailableView(
            "No Classes Yet",
            systemImage: "graduationcap",
            description: Text("Check back soon for upcoming classes.")
        )
    }

    private func errorState(_ message: String) -> some View {
        ContentUnavailableView {
            Label("Can't Load Classes", systemImage: "wifi.exclamationmark")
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

    private var alertsToolbarItem: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            Button {
                sheet = .alerts
            } label: {
                Image(systemName: alertsStore.activeCount > 0 ? "bell.badge.fill" : "bell")
                    .foregroundStyle(Theme.accent)
                    .accessibilityLabel("Class alerts")
            }
        }
    }
}

/// The classes a tapped alert is about, for a school the list has no folder
/// for (its city isn't among the selected theaters').
private struct AlertedClassesRoute: Hashable {
    let school: String?
    let classIDs: [String]
}

private struct AlertedClassesView: View {
    let route: AlertedClassesRoute
    @Environment(ClassesStore.self) private var store

    private var schoolName: String? { route.school.flatMap { SourceCatalog.entry($0)?.name } }

    var body: some View {
        let classes = store.classes(for: ClassAlertTarget(school: route.school, classIDs: route.classIDs))
        Group {
            if classes.isEmpty {
                ScrollablePlaceholder {
                    ContentUnavailableView(
                        "No Classes Listed",
                        systemImage: "graduationcap",
                        description: Text("The app has no classes from \(schoolName ?? "this school") right now."))
                }
            } else {
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(classes) { item in
                            if item.id != classes.first?.id {
                                Divider().padding(.leading, 64)
                            }
                            NavigationLink(value: item) { ClassRow(item: item) }
                                .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal, Theme.Space.gutter)
                    .padding(.bottom, Theme.Space.section)
                }
            }
        }
        .navigationTitle(schoolName ?? "Classes")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await store.refresh() }
    }
}

/// Skeleton placeholder shown on first load of the Classes tab.
private struct SkeletonList: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                ForEach(0..<8, id: \.self) { _ in
                    HStack(spacing: 12) {
                        RoundedRectangle(cornerRadius: Theme.Radius.thumb, style: .continuous)
                            .fill(.quaternary)
                            .frame(width: 52, height: 52)
                        VStack(alignment: .leading, spacing: 6) {
                            RoundedRectangle(cornerRadius: 4).fill(.quaternary).frame(height: 14)
                            RoundedRectangle(cornerRadius: 4).fill(.quaternary).frame(width: 160, height: 12)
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
