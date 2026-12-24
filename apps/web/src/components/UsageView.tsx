import { useEffect, useState, type ReactNode } from "react";
import { ApiError, usageApi } from "../api/client";
import type { AuthContextState, PrincipalMeDTO, UsageDTO, UsagePageDTO } from "../types/api";
import { formatDay, typeLabel } from "../utils/labels";
import { coverage, daysCounted, ENOUGH_DAYS, whyHardToFind } from "../utils/usage";
import { pageHref, routeHref } from "../utils/wikiLinks";

const PERIODS = [
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 3 months" },
  { days: 180, label: "Last 6 months" },
];
const ENDINGS: Array<{ key: "opened" | "unopened" | "partial" | "nothing"; label: string }> = [
  { key: "opened", label: "Opened a result" },
  { key: "unopened", label: "Found pages, but nobody opened one. An assistant can often answer from the result itself" },
  { key: "partial", label: "Found pages with only some of the words" },
  { key: "nothing", label: "Found nothing" },
];
/** Rows shown before "Show more". */
const FIRST = 10;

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
    <div data-testid="usage-view" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl px-8 py-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">Usage</h2>
            <p className="mt-1 text-sm text-ink-secondary">Which of the pages you look after get used, and what people cannot find.</p>
          </div>
          <select aria-label="Period" data-testid="usage-period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="field">
            {PERIODS.map((p) => (
              <option key={p.days} value={p.days}>
                {p.label}
              </option>
            ))}
          </select>
        </div>
        {error ? (
          <p role="alert" className="mt-6 text-sm text-ink-primary">
            {error}
          </p>
        ) : usage ? (
          <Report usage={usage} />
        ) : (
          <p className="mt-6 text-sm text-ink-muted">Loading…</p>
        )}
      </div>
    </div>
  );
}

function Report({ usage }: { usage: UsageDTO }) {
  const { pages, searches, teams } = usage;
  const counted = daysCounted(usage.counting_since);
  const missed = searches.nothing + searches.partial;
  return (
    <>
      <dl className="mt-6 grid gap-4 sm:grid-cols-3">
        <Figure label="Pages opened" value={`${pages.opened} of ${pages.total}`} />
        <Figure label="Times read" value={pages.reads_by_people + pages.reads_by_assistants} about={`${pages.reads_by_people} by people, ${pages.reads_by_assistants} by assistants`} />
        <Figure label="Searches" value={searches.total} about={`${missed} did not find everything asked for`} />
      </dl>
      <p className="mt-3 text-[13px] text-ink-secondary">
        {coverage(usage.side)} Use is counted by team, never by person, and the words of a search are not kept. A page may be used by people who are not counted here.
      </p>
      {counted < ENOUGH_DAYS && (
        <p role="status" data-testid="usage-early" className="mt-3 rounded-md border border-line/[0.14] bg-obsidian-surface px-3 py-2 text-[13px] text-ink-primary">
          {usage.counting_since ? `Counting began on ${formatDay(usage.counting_since)}.` : "Nothing has been counted yet. Numbers appear the day after they are counted."} Wait about two weeks before you
          retire a page because it looks unused.
        </p>
      )}

      <Section id="used" title="Used most" about="Keep these right first. Visits by the people who look after a page are left out." empty="No reads counted yet." rows={pages.used} total={pages.opened}>
        {(rows) => (
          <Table heads={["Page", "Read", "Last changed"]}>
            {rows.map((p) => (
              <tr key={p.key} data-testid={`usage-used-${p.key}`} className="border-b border-line/[0.08] align-top">
                <PageCell page={p} />
                <td className="py-2.5 pr-4 tabular-nums text-ink-primary">
                  {p.reads}
                  {p.by_assistants > 0 && <div className="text-xs text-ink-secondary">{p.by_assistants} by assistants</div>}
                </td>
                <td className="py-2.5 text-ink-secondary">
                  {formatDay(p.changed)}
                  {p.old && <span className="tag tag-warn ml-2">Check it is still right</span>}
                </td>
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
          <Table heads={["Page", "Why"]}>
            {rows.map((p) => (
              <tr key={p.key} data-testid={`usage-hard-${p.key}`} className="border-b border-line/[0.08] align-top">
                <PageCell page={p} />
                <td className="py-2.5 text-ink-secondary">{whyHardToFind(p)}</td>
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
          <Table heads={["Page", "Last changed"]}>
            {rows.map((p) => (
              <tr key={p.key} data-testid={`usage-unneeded-${p.key}`} className="border-b border-line/[0.08] align-top">
                <PageCell page={p} />
                <td className="py-2.5 text-ink-secondary">{formatDay(p.changed)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Section>
      {pages.too_new > 0 && (
        <p className="mt-3 text-[13px] text-ink-secondary">
          {pages.too_new === 1 ? "1 page is" : `${pages.too_new} pages are`} less than two weeks old and not judged yet.
        </p>
      )}

      {pages.not_counted > 0 && (
        <p data-testid="usage-not-counted" className="mt-3 text-[13px] text-ink-secondary">
          {pages.not_counted === 1 ? "1 more page is" : `${pages.not_counted} more pages are`} left out of all these numbers, because fewer than three people
          counted here can open {pages.not_counted === 1 ? "it" : "them"}.
        </p>
      )}

      <Section id="searches" title="How searches end" empty="No searches counted yet." rows={searches.total ? ENDINGS : []} total={0}>
        {(rows) => (
          <Table heads={["What happened", "Searches"]}>
            {rows.map(({ key, label }) => (
              <tr key={key} className="border-b border-line/[0.08]">
                <td className="py-2 pr-4 text-ink-primary">{label}</td>
                <td className="py-2 tabular-nums text-ink-secondary">{searches[key]}</td>
              </tr>
            ))}
          </Table>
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
          <Table heads={["Topic", "People", "Came up short"]}>
            {rows.map((t) => (
              <tr key={t.id} className="border-b border-line/[0.08]">
                <td className="py-2 pr-4">
                  <a href={routeHref({ name: "topic", slug: t.id })} className="link">
                    {t.title}
                  </a>
                </td>
                <td className="py-2 pr-4 tabular-nums text-ink-secondary">{t.people}</td>
                <td className="py-2 tabular-nums text-ink-secondary">{t.missed || "Too few to say"}</td>
              </tr>
            ))}
          </Table>
        )}
      </Section>

      <Section id="teams" title="Searches by team" about="A team whose searches come up short may need a page. Ask what they were looking for." empty="Nothing counted yet." rows={teams}>
        {(rows) => (
          <Table heads={["Team", "Searches", "Came up short"]}>
            {rows.map((t) => (
              <tr key={t.name} className="border-b border-line/[0.08]">
                <td className="py-2 pr-4 text-ink-primary">{t.name}</td>
                <td className="py-2 pr-4 tabular-nums text-ink-secondary">{t.searches}</td>
                <td className="py-2 tabular-nums text-ink-secondary">{t.missed}</td>
              </tr>
            ))}
          </Table>
        )}
      </Section>
    </>
  );
}

function Figure({ label, value, about }: { label: string; value: ReactNode; about?: string }) {
  return (
    <div className="rounded-lg border border-line/[0.12] p-4">
      <dt className="text-[13px] text-ink-secondary">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums text-ink-strong">{value}</dd>
      {about && <dd className="mt-0.5 text-[13px] text-ink-secondary">{about}</dd>}
    </div>
  );
}

interface SectionProps<T> {
  id: string;
  title: string;
  about?: string;
  empty: string;
  rows: T[];
  /** When the server cut the list. */
  total?: number;
  children: (rows: T[]) => ReactNode;
}

function Section<T>({ id, title, about, empty, rows, total = rows.length, children }: SectionProps<T>) {
  const [all, setAll] = useState(false);
  return (
    <section aria-labelledby={`usage-${id}`} data-testid={`usage-section-${id}`} className="mt-9">
      <h3 id={`usage-${id}`} className="text-lg font-semibold text-ink-strong">
        {title}
        {total > 0 && <span className="ml-2 text-sm font-normal text-ink-muted">{total}</span>}
      </h3>
      {about && rows.length > 0 && <p className="mt-0.5 text-[13px] text-ink-secondary">{about}</p>}
      {rows.length === 0 ? (
        <p className="mt-2 text-[13px] text-ink-secondary">{empty}</p>
      ) : (
        <>
          {children(all ? rows : rows.slice(0, FIRST))}
          {!all && rows.length > FIRST && (
            <button type="button" onClick={() => setAll(true)} className="btn btn-quiet btn-sm mt-2">
              Show {rows.length - FIRST} more
            </button>
          )}
          {all && total > rows.length && <p className="mt-2 text-[13px] text-ink-secondary">Showing the first {rows.length}.</p>}
        </>
      )}
    </section>
  );
}

function Table({ heads, children }: { heads: string[]; children: ReactNode }) {
  return (
    <table className="mt-3 w-full table-fixed text-left text-[13px]">
      <thead>
        <tr className="border-b border-line/20 text-xs text-ink-secondary">
          {heads.map((h) => (
            <th key={h} scope="col" className="py-2 pr-4 font-semibold">
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}

function PageCell({ page }: { page: UsagePageDTO }) {
  return (
    <td className="py-2.5 pr-4">
      <a href={pageHref(page.key)} className="text-sm font-medium text-diag-upstream-soft hover:underline">
        {page.title}
      </a>
      <div className="text-xs text-ink-secondary">{typeLabel(page.entity_type)}</div>
    </td>
  );
}
