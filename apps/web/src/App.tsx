import { useCallback, useEffect, useMemo, useState } from "react";
import { ShieldOff } from "lucide-react";
import { agentsApi, api, ApiError, API_ROOT, curationApi, hierarchiesApi, proposalsApi, wikiApi } from "./api/client";
import { CommandPalette } from "./components/CommandPalette";
import { GraphView } from "./components/GraphView";
import { Header } from "./components/Header";
import { Sidebar, type NavKey } from "./components/Sidebar";
import { GuidePage } from "./components/GuidePage";
import { HomeView } from "./components/HomeView";
import { InspectorDrawer, type DrawerTab } from "./components/InspectorDrawer";
import { MyContextView } from "./components/MyContextView";
import { LayersView } from "./components/LayersView";
import { ViewersPanel } from "./components/ViewersPanel";
import { TokensPanel } from "./components/TokensPanel";
import { InboxView, isStewardPrincipal } from "./components/InboxView";
import { ProposalView } from "./components/ProposalView";
import { AskForPageDialog } from "./components/AskForPageDialog";
import { NewPageDialog } from "./components/NewPageDialog";
import { LinkIndexContext } from "./components/LinkedText";
import { TopicPage } from "./components/TopicPage";
import { TopicsIndex } from "./components/TopicsIndex";
import { AgentsView } from "./components/AgentsView";
import { ContributeView } from "./components/ContributeView";
import { ToolsView } from "./components/ToolsView";
import { UsageView } from "./components/UsageView";
import { Tour } from "./components/Tour";
import { WikiPage } from "./components/WikiPage";
import type {
  AuthContextState,
  EntitySummaryDTO,
  GraphDirection,
  GraphLens,
  HealthDTO,
  HierarchiesDTO,
  PersonaDTO,
  PrincipalMeDTO,
  TemporalSnapshot,
  TopicDTO,
} from "./types/api";
import { FALLBACK_PERSONAS, TEMPORAL_SNAPSHOTS } from "./utils/platform";
import { applyTheme, nextTheme, persistTheme, resolveTheme, type Theme } from "./utils/theme";
import { hasSeenTour, markTourSeen, stepIndexForRoute } from "./tour/tour";
import { getSearchShortcutLabel } from "./utils/platform";
import { isViewer } from "./utils/access";
import { flatten } from "./utils/hierarchies";
import { buildLinkIndex, parseHash, routeHref, type Route } from "./utils/wikiLinks";

/** The sidebar entry for a route; a page is shown in the page tree instead. */
function navKeyFor(route: Route): NavKey | null {
  switch (route.name) {
    case "page":
    case "guide":
      return null;
    case "topic":
      return "topics";
    case "proposal":
      return "inbox";
    default:
      return route.name;
  }
}

function getInitialLens(): GraphLens {
  const params = new URLSearchParams(window.location.search);
  const l = params.get("lens");
  if (
    l === "topic" ||
    l === "app" ||
    l === "skill" ||
    l === "project" ||
    l === "issuer" ||
    l === "fund_hierarchy"
  ) {
    return l;
  }
  return "topic";
}

function getInitialUser(): string {
  const params = new URLSearchParams(window.location.search);
  return params.get("user") || "user:fund-steward";
}

/** Items this person can act on. A queue that cannot be read counts as empty. */
async function countWaiting(auth: AuthContextState, steward: boolean): Promise<number> {
  const [proposed, mine, asSteward, unverified, found] = await Promise.allSettled([
    proposalsApi.list(auth),
    curationApi.inbox(auth, "mine"),
    steward ? curationApi.inbox(auth, "steward") : Promise.resolve(null),
    steward ? api.getInbox(auth) : Promise.resolve(null),
    steward ? agentsApi.findings(auth) : Promise.resolve([]),
  ]);
  const ids = new Set<string>();
  if (proposed.status === "fulfilled") proposed.value.forEach((p) => ids.add(p.proposal_id));
  for (const r of [mine, asSteward]) {
    if (r.status !== "fulfilled" || !r.value) continue;
    r.value.suggestions.forEach((s) => ids.add(s.id));
    r.value.awaiting_approval.filter((c) => c.can_approve).forEach((c) => ids.add(c.change_set_id));
  }
  if (unverified.status === "fulfilled") unverified.value?.items.forEach((c) => ids.add(c.claim_id));
  if (found.status === "fulfilled") found.value.forEach((f) => ids.add(f.id));
  return ids.size;
}

/** Screens about a member's own work. Viewers have none of it, so links to these open Home. */
const MEMBER_SCREENS: ReadonlySet<Route["name"]> = new Set(["inbox", "proposal", "layers", "context", "contribute", "tools", "usage", "agents"]);

export function App() {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
  const navigate = useCallback((next: Route) => {
    const href = routeHref(next);
    if (window.location.hash === href) setRoute(next);
    else window.location.hash = href;
  }, []);
  useEffect(() => {
    const onHash = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const [auth, setAuth] = useState<AuthContextState>({
    userId: getInitialUser(),
    actorMode: "obo",
    channelMode: "direct",
    groupsOverage: getInitialUser() === "user:overage-director",
  });
  const [snapshot, setSnapshot] = useState<TemporalSnapshot>(
    TEMPORAL_SNAPSHOTS[0],
  );

  // Server identity, health, adapters
  const [tokensOpen, setTokensOpen] = useState(false);
  const [viewersOpen, setViewersOpen] = useState(false);
  const [newPageOpen, setNewPageOpen] = useState(false);
  const [askingFor, setAskingFor] = useState<string | null>(null);
  const [me, setMe] = useState<PrincipalMeDTO | null>(null);
  const [isRevoked, setIsRevoked] = useState(false);
  const [personas, setPersonas] = useState<PersonaDTO[]>(FALLBACK_PERSONAS);
  // "pending" until /personas answers; "none" hides the picker (production).
  const [personaMode, setPersonaMode] = useState<"pending" | "mock" | "none">(
    "pending",
  );
  const [health, setHealth] = useState<HealthDTO | null>(null);
  const [dataEpoch, setDataEpoch] = useState<number>(0);

  // Domain data slices
  const [topics, setTopics] = useState<TopicDTO[]>([]);
  const [hierarchies, setHierarchies] = useState<HierarchiesDTO | "failed" | null>(null);

  const [entities, setEntities] = useState<EntitySummaryDTO[]>([]);
  const [pageTotal, setPageTotal] = useState(0);
  const [loadingPages, setLoadingPages] = useState(true);
  const [typeParents, setTypeParents] = useState<ReadonlyMap<string, string | null>>(new Map());
  const [inboxCount, setInboxCount] = useState<number | null>(null);
  /** Signed in, but nobody has given them access yet. */
  const [noAccess, setNoAccess] = useState(false);

  // Graph lens & focus state
  const [graphLens, setGraphLens] = useState<GraphLens>(getInitialLens);
  const [graphFocusNodeId, setGraphFocusNodeId] = useState<string | null>(null);
  const [graphFocusDirection, setGraphFocusDirection] =
    useState<GraphDirection>("both");

  // Overlays & Drawers
  const [selectedEntityId, setSelectedEntityId] = useState<string | null>(null);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>("facts");
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth >= 1024);
  const [cmdkOpen, setCmdkOpen] = useState(false);

  // Theme (the inline script in index.html already set data-theme before first paint)
  const [theme, setTheme] = useState<Theme>(() => resolveTheme());
  useEffect(() => {
    applyTheme(theme);
  }, [theme]);
  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const next = nextTheme(t);
      persistTheme(next);
      return next;
    });
  }, []);

  // Guided tour: opens once for first-time visitors, or on request from the header.
  // Someone who followed a link to a page came for that page, so it waits until they start at Home.
  const [tourStart, setTourStart] = useState<number | null>(() => (hasSeenTour() || route.name !== "home" ? null : 0));
  const closeTour = useCallback(() => {
    markTourSeen();
    setTourStart(null);
  }, []);

  // Global Ctrl+K / Cmd+K shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdkOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Load personas & health on boot
  useEffect(() => {
    api
      .getPersonas(auth)
      .then((res) => {
        if (res.personas && res.personas.length > 0) setPersonas(res.personas);
        setPersonaMode("mock");
      })
      .catch((err: unknown) => {
        // 403/404 means a non-mock deployment: hide the picker. Other
        // failures keep the picker usable in dev builds only.
        if (
          err instanceof ApiError &&
          (err.status === 403 || err.status === 404)
        ) {
          setPersonaMode("none");
        } else {
          setPersonaMode(import.meta.env.DEV ? "mock" : "none");
        }
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const refreshHealthAndAdapters = useCallback(async () => {
    try {
      const h = await api.getHealth(auth);
      setHealth(h);
      if (typeof h.data_epoch === "number") {
        setDataEpoch(h.data_epoch);
      }
    } catch {
      // Ignore if revoked or offline
    }
  }, [auth]);

  // Load caller identity (/api/v1/me) on auth changes
  useEffect(() => {
    let cancelled = false;
    if (personaMode === "pending") return;
    setSelectedEntityId(null);
    setGraphFocusNodeId(null);

    api
      .getMe(auth)
      .then((profile) => {
        if (cancelled) return;
        setMe(profile);
        setIsRevoked(false);
        setNoAccess(false);
        void refreshHealthAndAdapters();
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const refused = err instanceof ApiError && err.code === "no_access";
        if (refused || (err instanceof ApiError && err.status === 401)) {
          setNoAccess(refused);
          setIsRevoked(true);
          setMe(null);
          setEntities([]);
          setTopics([]);
          setHierarchies(null);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [auth, refreshHealthAndAdapters, personaMode]);

  // Load SKOS topics
  const loadTopics = useCallback(async () => {
    if (isRevoked) return;
    try {
      const res = await api.getTopics(auth, {
        as_of: snapshot.asOf,
        recorded_as_of: snapshot.recordedAsOf,
      });
      setTopics(res.topics || []);
    } catch {
      setTopics([]);
    }
  }, [auth, snapshot, isRevoked]);

  useEffect(() => {
    void loadTopics();
  }, [loadTopics, dataEpoch]);

  // The firm's hierarchies, with how much is under each topic
  useEffect(() => {
    if (isRevoked) return;
    let cancelled = false;
    hierarchiesApi
      .list(auth)
      .then((res) => !cancelled && setHierarchies(res))
      .catch(() => !cancelled && setHierarchies("failed"));
    return () => {
      cancelled = true;
    };
  }, [auth, dataEpoch, isRevoked]);
  const trees = hierarchies === "failed" ? null : hierarchies;
  const topicCount = useMemo(() => flatten(trees).length, [trees]);

  // Load every page this person may read (sidebar, Home, links and pickers)
  useEffect(() => {
    if (isRevoked) return;
    let cancelled = false;

    api
      .getEntities(auth, {
        as_of: snapshot.asOf,
        recorded_as_of: snapshot.recordedAsOf,
        limit: 500,
      })
      .then((res) => {
        if (cancelled) return;
        setEntities(res.items || []);
        setPageTotal(res.total ?? res.items?.length ?? 0);
      })
      .catch(() => {
        if (!cancelled) setEntities([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingPages(false);
      });

    return () => {
      cancelled = true;
    };
  }, [auth, snapshot, dataEpoch, isRevoked]);

  // Kinds of page as a tree, which decides the sidebar sections
  const viewer = isViewer(me);
  const member = me !== null && !isViewer(me);
  useEffect(() => {
    if (isRevoked || !member) return;
    let cancelled = false;
    wikiApi
      .pageTypeParents(auth)
      .then((m) => !cancelled && setTypeParents(m))
      .catch(() => !cancelled && setTypeParents(new Map()));
    return () => {
      cancelled = true;
    };
  }, [auth, isRevoked, member]);

  // How many inbox items need this person (the number beside Inbox)
  useEffect(() => {
    if (isRevoked || !me || !member) {
      setInboxCount(me || isRevoked ? 0 : null);
      return;
    }
    let cancelled = false;
    countWaiting(auth, isStewardPrincipal(me)).then((n) => !cancelled && setInboxCount(n));
    return () => {
      cancelled = true;
    };
  }, [auth, me, member, dataEpoch, isRevoked]);

  // Subscribe to lightweight non-sensitive SSE epoch stream
  useEffect(() => {
    if (isRevoked || !member || typeof EventSource === "undefined") return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_ROOT}/api/v1/events`);
      // The number the server sends, never a guess: a decision that names one the server has not reached is refused
      const bump = (e: MessageEvent<string>) => {
        const { data_epoch: now } = JSON.parse(e.data) as { data_epoch?: number };
        if (typeof now === "number") setDataEpoch(now);
      };
      es.addEventListener("epoch_updated", bump);
      es.addEventListener("claim_written", bump);
      es.addEventListener("conflict_resolved", bump);
    } catch {
      // SSE optional in static preview
    }
    return () => {
      es?.close();
    };
  }, [isRevoked, member]);

  const handleCreateTopic = async (payload: {
    slug: string;
    pref_label: string;
    broader_topic_id?: string | null;
  }) => {
    const res = await api.createTopic(auth, {
      ...payload,
      topic_kind: "emergent_candidate",
    });
    setDataEpoch(res.data_epoch);
    await loadTopics();
  };

  const handleArchiveTopic = async (topicId: string) => {
    const res = await api.updateTopic(auth, topicId, { status: "archived" });
    setDataEpoch(res.data_epoch);
    await loadTopics();
  };

  // Open a page (the wiki is the primary surface); the edit drawer closes with navigation.
  const openPage = useCallback(
    (idOrKey: string) => {
      setSelectedEntityId(null);
      navigate({ name: "page", key: idOrKey });
    },
    [navigate],
  );

  const openTopic = useCallback(
    (slug: string) => {
      setSelectedEntityId(null);
      navigate({ name: "topic", slug });
    },
    [navigate],
  );

  const handleNavigate = useCallback(
    (next: Route) => {
      setSelectedEntityId(null);
      if (next.name === "graph") setGraphFocusNodeId(null);
      navigate(next);
    },
    [navigate],
  );

  const handleFocusInGraph = useCallback(
    (entityId: string, direction: GraphDirection = "both") => {
      setGraphFocusNodeId(entityId);
      setGraphFocusDirection(direction);
      setGraphLens("topic"); // the only one that holds every kind of page
      setSelectedEntityId(null);
      navigate({ name: "graph" });
    },
    [navigate],
  );

  const linkIndex = useMemo(() => buildLinkIndex(entities, topics), [entities, topics]);

  const handleMutated = useCallback(() => {
    setDataEpoch((e) => e + 1);
    void refreshHealthAndAdapters();
  }, [refreshHealthAndAdapters]);

  const openDrawer = useCallback((key: string, tab: DrawerTab) => {
    setDrawerTab(tab);
    setSelectedEntityId(key);
  }, []);

  const activeNav = navKeyFor(route);
  const samplePageKey = useMemo(() => {
    // The tour shows a page with something on it: one with facts and links to other pages.
    const best = [...entities].sort((a, b) => (b.edge_count ?? 0) - (a.edge_count ?? 0))[0];
    return best ? best.canonical_key : null;
  }, [entities]);

  return (
    <LinkIndexContext.Provider value={linkIndex}>
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-obsidian-canvas text-ink-primary">
      <Header
        onNavigate={handleNavigate}
        onToggleSidebar={() => setSidebarOpen((o) => !o)}
        sidebarOpen={sidebarOpen}
        onOpenCommandPalette={() => setCmdkOpen(true)}
        snapshot={snapshot}
        onSelectSnapshot={setSnapshot}
        auth={auth}
        me={me}
        personas={personas}
        showPersonaPicker={personaMode !== "none"}
        onChangeAuth={setAuth}
        onOpenTokens={() => setTokensOpen(true)}
        onOpenViewers={() => setViewersOpen(true)}
        health={health}
        theme={theme}
        onToggleTheme={toggleTheme}
        onStartTour={() => setTourStart(0)}
        onPageHelp={() => setTourStart(stepIndexForRoute(route))}
      />

      <div className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
        {sidebarOpen && !isRevoked && (
          <Sidebar
            route={route}
            activeNav={activeNav}
            onNavigate={handleNavigate}
            pages={entities}
            typeParents={typeParents}
            inboxCount={inboxCount ?? 0}
            topicCount={topicCount}
            readOnly={viewer}
            steward={Boolean(me?.can_assign_viewers)}
            onNewPage={member ? () => setNewPageOpen(true) : undefined}
          />
        )}
        <main
          role="main"
          className="flex min-h-0 min-w-0 flex-1 overflow-hidden"
        >
          <h1 className="sr-only">Context Lake</h1>
          {isRevoked ? (
            <div
              data-testid={noAccess ? "no-access-state" : "revoked-state"}
              className="flex flex-1 items-center justify-center p-8"
            >
              <div className="flex max-w-md items-start gap-3 text-[13px]">
                <ShieldOff className="mt-0.5 h-4 w-4 shrink-0 text-diag-conflict" aria-hidden="true" />
                <div>
                  <div className="text-sm font-semibold text-ink-strong">
                    {noAccess ? "You don't have access yet" : "You no longer have access"}
                  </div>
                  <div className="mt-0.5 text-[13px] text-ink-secondary">
                    {noAccess
                      ? "You are signed in, but nobody has shared this wiki with you. Ask the team you work with to add you."
                      : "Ask your administrator if you think this is a mistake."}
                  </div>
                </div>
              </div>
            </div>
          ) : route.name === "home" || (viewer && MEMBER_SCREENS.has(route.name)) ? (
            <HomeView
              pages={entities}
              total={pageTotal}
              loading={loadingPages}
              me={me}
              typeParents={typeParents}
              inboxCount={inboxCount}
            />
          ) : route.name === "page" ? (
            <WikiPage
              entityKey={route.key}
              auth={auth}
              snapshot={snapshot}
              dataEpoch={dataEpoch}
              me={me}
              drawerOpen={selectedEntityId !== null}
              typeParents={typeParents}
              hierarchies={trees}
              onChanged={handleMutated}
              onManage={openDrawer}
              onShowInGraph={handleFocusInGraph}
            />
          ) : route.name === "guide" ? (
            <GuidePage id={route.id} auth={auth} topics={topics} dataEpoch={dataEpoch} />
          ) : route.name === "topics" ? (
            <TopicsIndex
              key={route.hierarchy ?? ""}
              hierarchies={hierarchies}
              topics={topics}
              initial={route.hierarchy}
              onCreateTopic={viewer ? undefined : handleCreateTopic}
            />
          ) : route.name === "topic" ? (
            <TopicPage
              slug={route.slug}
              auth={auth}
              snapshot={snapshot}
              topics={topics}
              hierarchies={trees}
              dataEpoch={dataEpoch}
              onArchive={viewer ? undefined : handleArchiveTopic}
            />
          ) : route.name === "graph" ? (
            <GraphView
              auth={auth}
              snapshot={snapshot}
              topics={topics}
              lens={graphLens}
              onChangeLens={setGraphLens}
              focusNodeId={graphFocusNodeId}
              focusDirection={graphFocusDirection}
              onChangeFocus={(nodeId, dir) => {
                setGraphFocusNodeId(nodeId);
                if (dir) setGraphFocusDirection(dir);
              }}
              selectedEntityId={null}
              onSelectEntity={openPage}
              dataEpoch={dataEpoch}
            />
          ) : route.name === "inbox" ? (
            <InboxView auth={auth} me={me} entities={entities} dataEpoch={dataEpoch} onMutated={handleMutated} focusItem={route.item} />
          ) : route.name === "proposal" ? (
            <ProposalView key={route.id} id={route.id} auth={auth} onMutated={handleMutated} />
          ) : route.name === "usage" ? (
            <UsageView auth={auth} me={me} />
          ) : route.name === "contribute" ? (
            <ContributeView me={me} hierarchies={trees} onConnect={() => setTokensOpen(true)} />
          ) : route.name === "tools" ? (
            <ToolsView auth={auth} me={me} />
          ) : route.name === "agents" ? (
            <AgentsView auth={auth} me={me} />
          ) : route.name === "layers" ? (
            <LayersView auth={auth} dataEpoch={dataEpoch} />
          ) : (
            <MyContextView
              auth={auth}
              me={me}
              snapshot={snapshot}
              entities={entities}
              topics={topics}
              onSelectEntity={openPage}
            />
          )}
        </main>

        {/* Secondary: propose change, resolve conflicts, history for the current page */}
        {!isRevoked && selectedEntityId && (
          <InspectorDrawer
            key={`${selectedEntityId}:${drawerTab}`}
            entityIdOrKey={selectedEntityId}
            initialTab={drawerTab}
            auth={auth}
            me={me}
            snapshot={snapshot}
            entities={entities}
            dataEpoch={dataEpoch}
            onClose={() => setSelectedEntityId(null)}
            onSelectEntity={openPage}
            onSelectTopic={openTopic}
            onMutated={handleMutated}
          />
        )}

        {newPageOpen && (
          <NewPageDialog auth={auth} typeParents={typeParents} hierarchies={trees} onClose={() => setNewPageOpen(false)} onSent={handleMutated} />
        )}
        {viewersOpen && <ViewersPanel auth={auth} onClose={() => setViewersOpen(false)} />}
        {tokensOpen && <TokensPanel auth={auth} onClose={() => setTokensOpen(false)} />}
      </div>

      {tourStart !== null && !isRevoked && member && (
        <Tour
          key={tourStart}
          startIndex={tourStart}
          samplePageKey={samplePageKey}
          searchShortcut={getSearchShortcutLabel()}
          onNavigate={handleNavigate}
          onClose={closeTour}
        />
      )}

      <CommandPalette
          typeParents={typeParents}
        open={cmdkOpen}
        onClose={() => setCmdkOpen(false)}
        auth={auth}
        snapshot={snapshot}
        onSelectEntity={openPage}
        onSelectTopic={openTopic}
        onNavigate={handleNavigate}
        readOnly={viewer}
        onAsk={member && me?.wall_side === "public_side" ? setAskingFor : undefined}
      />
      {askingFor !== null && <AskForPageDialog auth={auth} words={askingFor} onClose={() => setAskingFor(null)} />}
    </div>
    </LinkIndexContext.Provider>
  );
}
export default App;
