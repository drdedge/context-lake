import { useEffect, useState, type ReactNode } from "react";
import { ApiError, usageApi } from "../api/client";
import type { AuthContextState, PrincipalMeDTO, UsageDTO, UsagePageDTO } from "../types/api";
import { formatDay, typeLabel } from "../utils/labels";
import { coverage, daysCounted, ENOUGH_DAYS, whyHardToFind } from "../utils/usage";
import { pluralize } from "../utils/platform";
import { pageHref, routeHref } from "../utils/wikiLinks";
import { Screen, SectionHead } from "./Screen";

const PERIODS = [
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 3 months" },
  { days: 180, label: "Last 6 months" },
];
const ENDINGS: Array<{ key: "opened" | "unopened" | "partial" | "nothing"; label: string; about?: string; fill: string }> = [
  { key: "opened", label: "Opened a result", fill: "bg-ink-secondary" },
  { key: "unopened", label: "Found pages, but nobody opened one", about: "An assistant can often answer from the result itself.", fill: "bg-line/25" },
  { key: "partial", label: "Found pages with only some of the words", fill: "bg-diag-downstream" },
  { key: "nothing", label: "Found nothing", fill: "bg-diag-conflict" },
];
/** Rows shown before "Show more". Few, so that the lists that need something done stay in view. */
const FIRST = 5;

/** For stewards: what to look after, what is hard to find, what nobody needs, and what people could not find. */
export function UsageView({ auth, me }: { auth: AuthContextState; me: PrincipalMeDTO | null }) {
  const reader = me?.user_id;
  const [days, setDays] = useState(PERIODS[0].days);
  const [usage, setUsage] = useState<UsageDTO | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // The page can open before the app knows who is reading, and these numbers depend on that.
    if (!reader) return;
    let cancelled = false;
    setUsage(null);
    setError(null);
    usageApi
      .get(auth, days)
      .then((u) => !cancelled && setUsage(u))
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.message : "Could not load the numbers. Reload the page to try again.");
      });
    return () => {
      cancelled = true;
    };
  }, [auth, reader, days]);

  return (
    <Screen
      testId="usage-view"
      title="Usage"
      actions={
        <select aria-label="Period" data-testid="usage-period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="field">
          {PERIODS.map((p) => (
            <option key={p.days} value={p.days}>
              {p.label}
            </option>
          ))}
        </select>
      }
    >
      {error ? (
        <p role="alert" className="notice notice-bad">
          {error}
        </p>
      ) : usage ? (
        <Report usage={usage} />
      ) : (
        <p className="text-ink-muted">Loading…</p>
      )}
    </Screen>
  );
}

const share = (part: number, whole: number) => (whole ? Math.round((100 * part) / whole) : 0);

function Report({ usage }: { usage: UsageDTO }) {
  const { pages, searches, teams } = usage;
  const counted = daysCounted(usage.counting_since);
  const missed = searches.nothing + searches.partial;
  const reads = pages.reads_by_people + pages.reads_by_assistants;
  const mostRead = Math.max(...pages.used.map((p) => p.reads), 1);
  return (
    <>
      {counted < ENOUGH_DAYS && (
        <p role="status" data-testid="usage-early" className="notice mb-4">
          {usage.counting_since ? `Counting began on ${formatDay(usage.counting_since)}.` : "Nothing has been counted yet. Numbers appear the day after they are counted."} Wait about two weeks before you
          retire a page because it looks unused.
        </p>
      )}

      <dl className="grid grid-cols-1 gap-x-10 border-b pb-4 sm:grid-cols-2 lg:grid-cols-4 lg:gap-x-0 lg:divide-x lg:divide-line/[0.08]">
        <Figure label="Pages opened" value={pages.opened} of={`of ${pages.total}`} about={`${share(pages.opened, pages.total)}% of the pages you look after`}>
          <Split parts={[{ label: "Opened", value: pages.opened, fill: "bg-ink-secondary" }]} total={pages.total} />
        </Figure>
        <Figure label="Times read" value={reads} about={<Legend parts={[["bg-series-1", `${pages.reads_by_people} by people`], ["bg-series-2", `${pages.reads_by_assistants} by assistants`]]} />}>
          <Split parts={people(pages.reads_by_people, pages.reads_by_assistants)} total={reads} />
        </Figure>
        <Figure label="Searches" value={searches.total} about={<Legend parts={[["bg-series-1", `${searches.by_people} by people`], ["bg-series-2", `${searches.by_assistants} by assistants`]]} />}>
          <Split parts={people(searches.by_people, searches.by_assistants)} total={searches.total} />
        </Figure>
        <Figure label="Searches that came up short" value={`${share(missed, searches.total)}%`} about={`${missed} did not find everything asked for`}>
          <Split parts={[{ label: "Came up short", value: missed, fill: "bg-diag-downstream" }]} total={searches.total} />
        </Figure>
      </dl>

      <div className="mt-5 grid items-start gap-x-10 gap-y-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,400px)]">
        <div className="min-w-0 space-y-6">
          <Section id="used" title="Used most" about={<>Keep these right first. Visits by the people who look after a page are left out. <Legend parts={[["bg-series-1", "People"], ["bg-series-2", "Assistants"]]} /></>} empty="No reads counted yet." rows={pages.used} total={pages.opened}>
            {(rows) => (
              <Table heads={["Page", "Read", "Last changed"]} widths={["", "w-28 sm:w-36", "w-28 max-sm:hidden"]}>
                {rows.map((p) => (
                  <tr key={p.key} data-testid={`usage-used-${p.key}`}>
                    <PageCell page={p}>{p.old && <span className="tag tag-warn flex">Check it is still right</span>}</PageCell>
                    <td>
                      <Bar value={p.reads} max={mostRead} parts={people(p.by_people, p.by_assistants)} title={`${p.by_people} by people, ${p.by_assistants} by assistants`} />
                    </td>
                    <td className="text-ink-secondary max-sm:hidden">{formatDay(p.changed)}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>

          <Section
            id="hard"
            title="Hard to find"
            about="No reads counted. Fix how these are found before you decide whether anyone needs them."
            empty="None."
            rows={pages.hard_to_find}
            total={pages.hard_to_find_total}
          >
            {(rows) => (
              <Table heads={["Page", "Why"]} widths={["", "w-1/2"]}>
                {rows.map((p) => (
                  <tr key={p.key} data-testid={`usage-hard-${p.key}`}>
                    <PageCell page={p} />
                    <td className="text-ink-secondary">{whyHardToFind(p)}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>

          <Section
            id="unneeded"
            title="Probably not needed"
            about="Topics or other pages lead to these, but no reads were counted and no search brought them up. Ask whoever might rely on one before you retire it."
            empty="None."
            rows={pages.not_needed}
            total={pages.not_needed_total}
          >
            {(rows) => (
              <Table heads={["Page", "Last changed"]} widths={["", "w-28"]}>
                {rows.map((p) => (
                  <tr key={p.key} data-testid={`usage-unneeded-${p.key}`}>
                    <PageCell page={p} />
                    <td className="text-ink-secondary">{formatDay(p.changed)}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>
        </div>

        <div className="min-w-0 space-y-6">
          <Section id="searches" title="How searches end" empty="No searches counted yet." rows={searches.total ? ENDINGS : []} total={0}>
            {(rows) => (
              <>
                <div className="py-2">
                  <Split tall parts={rows.map((r) => ({ label: r.label, value: searches[r.key], fill: r.fill }))} total={searches.total} />
                </div>
                <Table heads={["What happened", "Searches", "Share"]} widths={["", "w-20", "w-14"]} numbers>
                  {rows.map(({ key, label, about, fill }) => (
                    <tr key={key}>
                      <td className="text-ink-primary">
                        <span className="flex gap-2">
                          <span aria-hidden="true" className={`mt-1.5 h-2 w-2 shrink-0 rounded-sm ${fill}`} />
                          <span>
                            {label}
                            {about && <span className="block text-xs text-ink-secondary">{about}</span>}
                          </span>
                        </span>
                      </td>
                      <td className="num">{searches[key]}</td>
                      <td className="num text-ink-secondary">{share(searches[key], searches.total)}%</td>
                    </tr>
                  ))}
                </Table>
              </>
            )}
          </Section>

          <Section
            id="topics"
            title="What people search for"
            about="How many people searched for each of the firm's own topics. Each person counts once a week. Only whole weeks in which at least five people searched for the topic."
            empty="No topic has had five people search for it in a week yet."
            rows={usage.topics}
          >
            {(rows) => (
              <Table heads={["Topic", "People", "Came up short"]} widths={["", "w-24", "w-28"]}>
                {rows.map((t) => (
                  <tr key={t.id}>
                    <td>
                      <a href={routeHref({ name: "topic", slug: t.id })} className="name">
                        {t.title}
                      </a>
                    </td>
                    <td>
                      <Bar value={t.people} max={Math.max(...usage.topics.map((x) => x.people), 1)} parts={[{ label: "People", value: t.people, fill: "bg-ink-secondary" }]} title={pluralize(t.people, "person", "people")} />
                    </td>
                    <td className="num whitespace-nowrap text-ink-secondary">{t.missed || "Too few to say"}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>

          <Section id="teams" title="Searches by team" about="A team whose searches come up short may need a page. Ask what they were looking for." empty="Nothing counted yet." rows={teams}>
            {(rows) => (
              <Table heads={["Team", "Searches", "Came up short"]} widths={["", "w-24", "w-28"]}>
                {rows.map((t) => (
                  <tr key={t.name}>
                    <td className="text-ink-primary">{t.name}</td>
                    <td>
                      <Bar
                        value={t.searches}
                        max={Math.max(...teams.map((x) => x.searches), 1)}
                        parts={[
                          { label: "Found", value: t.searches - t.missed, fill: "bg-ink-secondary" },
                          { label: "Came up short", value: t.missed, fill: "bg-diag-downstream" },
                        ]}
                        title={`${t.searches - t.missed} found what they asked for, ${t.missed} came up short`}
                      />
                    </td>
                    <td className="num text-ink-secondary">
                      {t.missed} ({share(t.missed, t.searches)}%)
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>
        </div>
      </div>

      <div className="mt-6 max-w-4xl space-y-1 border-t pt-3 text-xs text-ink-secondary">
        <p>{coverage(usage.side)} Use is counted by team, never by person, and the words of a search are not kept. A page may be used by people who are not counted here.</p>
        {pages.too_new > 0 && (
          <p>
            {pages.too_new === 1 ? "1 page is" : `${pages.too_new} pages are`} less than two weeks old and not judged yet.
          </p>
        )}
        {pages.not_counted > 0 && (
          <p data-testid="usage-not-counted">
            {pages.not_counted === 1 ? "1 more page is" : `${pages.not_counted} more pages are`} left out of all these numbers, because fewer than three people counted here can open{" "}
            {pages.not_counted === 1 ? "it" : "them"}.
          </p>
        )}
      </div>
    </>
  );
}

interface Part {
  label: string;
  value: number;
  fill: string;
}

const people = (byPeople: number, byAssistants: number): Part[] => [
  { label: "By people", value: byPeople, fill: "bg-series-1" },
  { label: "By assistants", value: byAssistants, fill: "bg-series-2" },
];

/** One bar cut into its parts. The numbers are always written beside it, so it is hidden from screen readers. */
function Split({ parts, total, tall }: { parts: Part[]; total: number; tall?: boolean }) {
  return (
    <div aria-hidden="true" className={`flex w-full gap-0.5 overflow-hidden rounded-sm bg-line/[0.07] ${tall ? "h-3" : "h-1.5"}`}>
      {parts
        .filter((p) => p.value > 0)
        .map((p) => (
          <div key={p.label} title={`${p.label}: ${p.value}`} className={`min-w-0.5 ${p.fill}`} style={{ width: `${(100 * p.value) / Math.max(total, 1)}%` }} />
        ))}
    </div>
  );
}

/** A number with a bar as long as its share of the largest in the column. */
function Bar({ value, max, parts, title }: { value: number; max: number; parts: Part[]; title: string }) {
  return (
    <div className="flex h-5 items-center gap-2" title={title}>
      <span className="w-8 shrink-0 text-right tabular-nums text-ink-primary">{value}</span>
      <span className="min-w-0 flex-1">
        <span aria-hidden="true" className="flex h-2 gap-0.5 overflow-hidden rounded-r-sm" style={{ width: `${(100 * value) / max}%` }}>
          {parts
            .filter((p) => p.value > 0)
            .map((p) => (
              <span key={p.label} className={`min-w-0.5 ${p.fill}`} style={{ flexGrow: p.value }} />
            ))}
        </span>
      </span>
      <span className="sr-only">{title}</span>
    </div>
  );
}

function Legend({ parts }: { parts: Array<[string, string]> }) {
  return (
    <span className="flex flex-wrap gap-x-3">
      {parts.map(([fill, text]) => (
        <span key={text} className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className={`h-2 w-2 rounded-sm ${fill}`} />
          {text}
        </span>
      ))}
    </span>
  );
}

function Figure({ label, value, of, about, children }: { label: string; value: ReactNode; of?: string; about?: ReactNode; children?: ReactNode }) {
  return (
    <div className="py-2 lg:px-5 lg:py-0 lg:first:pl-0 lg:last:pr-0">
      <dt className="text-xs text-ink-secondary">{label}</dt>
      <dd className="mt-0.5 flex items-baseline gap-1.5">
        <span className="text-xl font-semibold tabular-nums text-ink-strong">{value}</span>
        {of && <span className="tabular-nums text-ink-secondary">{of}</span>}
      </dd>
      <dd className="mt-2 flex flex-col gap-1.5 text-xs text-ink-secondary">
        {children}
        <span>{about}</span>
      </dd>
    </div>
  );
}

interface SectionProps<T> {
  id: string;
  title: string;
  about?: ReactNode;
  empty: string;
  rows: T[];
  /** When the server cut the list. */
  total?: number;
  children: (rows: T[]) => ReactNode;
}

function Section<T>({ id, title, about, empty, rows, total = rows.length, children }: SectionProps<T>) {
  const [all, setAll] = useState(false);
  return (
    <section aria-labelledby={`usage-${id}`} data-testid={`usage-section-${id}`}>
      <SectionHead id={`usage-${id}`} title={title} count={total > 0 ? total : undefined} about={rows.length > 0 ? about : undefined} />
      {rows.length === 0 ? (
        <p className="border-t py-2 text-ink-secondary">{empty}</p>
      ) : (
        <>
          {children(all ? rows : rows.slice(0, FIRST))}
          {!all && rows.length > FIRST && (
            <button type="button" onClick={() => setAll(true)} className="btn btn-quiet btn-sm -ml-2 mt-1">
              Show {rows.length - FIRST} more
            </button>
          )}
          {all && total > rows.length && <p className="mt-2 text-xs text-ink-secondary">Showing the first {rows.length}.</p>}
        </>
      )}
    </section>
  );
}

function Table({ heads, widths, numbers, children }: { heads: string[]; widths: string[]; numbers?: boolean; children: ReactNode }) {
  return (
    <table className="tbl w-full table-fixed">
      <thead>
        <tr>
          {heads.map((h, i) => (
            <th key={h} scope="col" className={`${widths[i]} ${(numbers && i > 0) || h === "Came up short" ? "num" : ""}`}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}

function PageCell({ page, children }: { page: UsagePageDTO; children?: ReactNode }) {
  return (
    <td>
      <a href={pageHref(page.key)} className="name">
        {page.title}
      </a>
      <span className="ml-2 whitespace-nowrap text-xs text-ink-secondary">{typeLabel(page.entity_type)}</span>
      {children}
    </td>
  );
}
