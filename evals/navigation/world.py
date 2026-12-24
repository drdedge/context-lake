"""An invented credit firm's lake, big enough to get lost in, for testing how agents find their way.

    ECL_ORG_CONFIG=config/org.example.yaml CONTEXT_LAKE_DB=/tmp/nav/lake.sqlite3 python evals/navigation/world.py

About 2,100 pages and 24,000 statements: borrowers with similar names, agent banks, funds, policies, systems, data sources
and procedures. Everything is invented and the same on every run, so the answers in questions.json stay right.
"""

from __future__ import annotations

import asyncio
import os
import random
from pathlib import Path
from typing import Any

STARTS = "Al Be Cor Dun El Fin Gar Har Jas Kel Lor Mer Nor Os Pel Quen Ros Sel Tor Ul Ver Wen Yar Zel".split()
ENDS = "ton field gate ward brook mark ley stead".split()
TRADES = ["Logistics", "Freight", "Packaging", "Dental Group", "Software", "Foods", "Roofing", "Marine Services", "Care Homes", "Print"]
PLACES = {"united-kingdom": ["England", "Scotland", "Wales"], "euro-area": ["Ireland", "Germany", "France", "Spain"], "north-america": ["Ohio", "Texas", "Ontario"]}
PACKAGES = ["shares in the parent and a floating charge", "first-ranking charge over all assets", "shares only", "property and receivables"]
TESTS = ["quarterly", "monthly", "every six months", "only when the revolving facility is over 40% drawn"]
FILLER = [
    ("insurance_note", "Insurance certificates are renewed each {month} and kept in the deal folder"),
    ("information_undertaking", "Management accounts arrive {n} days after month end"),
    ("auditor_note", "Audited accounts are due {n} days after the year end in {month}"),
    ("consent_note", "Disposals above the agreed basket need consent from two thirds of lenders"),
    ("meeting_note", "The borrower holds a lender call each {month}"),
    ("hedging_note", "Interest hedging must cover at least half of the term debt"),
    ("transfer_note", "Transfers to competitors on the restricted list need the borrower's consent"),
    ("site_visit_note", "The team visits the main site every {month}"),
    ("payment_note", "Interest is paid at the end of each quarter through the agent bank"),
    ("reporting_contact", "Queries about the reporting pack go to the borrower's finance team first"),
]
MONTHS = "January February March April May June July August September October November December".split()
REGISTERS = ["Operations", "Legal", "Valuation", "Compliance", "Client Service", "Treasury", "Credit Risk", "Tax"]
WORK = [
    "Drawdown notice", "Interest payment check", "Covenant certificate review", "Month-end price check", "Quarterly investor letter", "Trade settlement",
    "New borrower set-up", "Fee invoice", "Side letter request", "Fund expense allocation", "Currency hedge roll", "Audit request", "Tax form renewal",
    "Restricted list update", "Data feed failure", "Capital call notice", "Distribution notice", "Board pack",
]


def build(state: dict[str, Any]) -> dict[str, Any]:
    from context_core.models import Claim, Entity, TopicAttachment

    rnd = random.Random(11)

    def page(kind: str, slug: str, title: str, about: str = "", topics: tuple[str, ...] = (), **extra: Any) -> str:
        eid = f"ent:nav-{kind}-{slug}"
        attributes = {**({"topics": list(topics)} if topics else {}), **({"record": extra.pop("record")} if "record" in extra else {})}
        state["entities"].append(Entity(
            entity_id=eid, entity_type=kind, canonical_key=f"{kind.replace('_', '-')}:{slug}", display_name=title, description=about,
            owner_group="unit:firm:stewards", write_acl_groups=["unit:firm:stewards"], attributes=attributes, **extra))
        for t in topics:
            state["topic_attachments"].append(TopicAttachment(
                attachment_id=f"filed:{eid}:{t}", topic_id=f"topic:{t}", target_type="entity", target_id=eid, attachment_source="page"))
        return eid

    def say(eid: str, name: str, text: str, other: str | None = None) -> None:
        state["claims"].append(Claim(
            claim_id=f"clm-nav-{len(state['claims'])}", subject_id=eid, predicate=name, object_value=text, object_entity_id=other,
            acl={"read_acl_groups": ["firm-all"]}, provenance={"source_system": "invented"}))

    def slug(name: str) -> str:
        return name.lower().replace(" ", "-").replace("&", "and").replace("'", "")

    banks = {}
    for n in range(40):
        name = f"{STARTS[n % 24]}{ENDS[(n * 3 + n // 24) % 8]} {['Trust Bank', 'Agency Services', 'Corporate Trust'][n % 3]}"
        banks[name] = page("legal_party", slug(name), name, "Agent bank and security trustee")
        say(banks[name], "notices_mailbox", f"Send notices to agency-{n:02d}@{slug(name).split('-')[0]}.example, with the facility name in the subject")
        say(banks[name], "cut_off_time", f"Same-day payment instructions must arrive before {10 + n % 6}:{['00', '15', '30', '45'][n % 4]} London time")
        say(banks[name], "holiday_note", "Closed on the bank holidays of the country where the facility is run")
    names = [f"{s}{e} {t}" for s in STARTS for e in ENDS for t in TRADES]
    rnd.shuffle(names)
    for n, name in enumerate(names[:1500]):
        region = rnd.choice(list(PLACES))
        place, trade = rnd.choice(PLACES[region]), name.split(" ", 1)[1]
        covenant = rnd.random() < 0.5
        topics = (region, *(["leverage-covenants"] if covenant else []), rnd.choice(["portfolio-monitoring", "underwriting", "deal-screening"]))
        eid = page("issuer", slug(name), name, f"{trade} business in {place}", topics)
        bank = rnd.choice(list(banks))
        say(eid, "agent_bank", bank, banks[bank])
        say(eid, "security_package", f"Security is {rnd.choice(PACKAGES)}")
        if covenant:
            say(eid, "leverage_test", f"The leverage covenant is tested {rnd.choice(TESTS)}")
        long = n % 25 == 0
        for i in range(90 if long else rnd.randint(6, 12)):
            kind, text = rnd.choice(FILLER)
            say(eid, f"{kind}_{i}" if long else kind, text.format(month=rnd.choice(MONTHS), n=rnd.choice([20, 30, 45, 60, 90])))
        if long:
            say(eid, "equity_cure_right", f"The sponsor may cure a breach {rnd.choice(['twice', 'three times', 'once'])} over the life of the loan, within {rnd.choice([10, 15, 20])} business days")
    funds = [f"{a} {b}" for a in ["Meridian Senior Loan", "Meridian Direct Lending", "Meridian Opportunities", "Meridian Structured Income"] for b in ["Fund I", "Fund II", "Fund III", "Fund IV", "Master Fund"]]
    for n, name in enumerate(funds):
        eid = page("legal_vehicle", slug(name), name, "Closed-ended credit fund" if n % 2 else "Open-ended credit fund", ("fees-terms",))
        say(eid, "administrator", f"Northlight Fund Services, team {n % 4 + 1}")
        say(eid, "dealing_note", f"Subscriptions close {n % 5 + 3} business days before month end")
        say(eid, "year_end", f"The fund's year ends in {MONTHS[(n * 5) % 12]}")
    systems = ["Lantern", "Quarry", "Tidewater", "Signal Box", "Greenhouse", "Ledgerline", "Paperchase", "Watchtower", "Millrace", "Compass Rose"]
    roles = ["portfolio system", "loan servicing system", "cash management system", "price store", "client relationship system", "fund accounting ledger",
             "document store", "restricted list", "reporting warehouse", "research library"]
    for name, role in zip(systems, roles, strict=True):
        page("app", slug(name), name, "", ("portfolio-system",) if role == "portfolio system" else (), record={
            "kind": "system", "schema": 1, "name": name, "summary": f"The firm's {role}", "owner": f"{rnd.choice(REGISTERS)} Systems",
            "access": f"Ask the service desk for the {name} reader role"})
    figures = [
        ("Fund AUM", "Assets under management of each fund", "Tidewater", "Holdings, Fund totals", "Use the last business day of the month, after the administrator signs off"),
        ("Performance", "Net and gross returns by share class", "Millrace", "Returns, By share class", "Use the official month-end run, never the daily estimate"),
        ("Attribution", "Return split by sector and by credit decision", "Millrace", "Returns, Attribution", "Quarter end only. Ask the desk before using a month"),
        ("Loan Balances", "Drawn and undrawn amounts by borrower", "Quarry", "Facilities, Balances", "Balances settle at 18:00 London time"),
        ("Loan Prices", "Marks used in the official valuation", "Signal Box", "Prices, Official", "Prices are final two business days after month end"),
        ("Fee Accruals", "Management and performance fee accruals", "Ledgerline", "Accruals, Fees", "Use the closed period, not the open one"),
        ("Investor Commitments", "Signed and uncalled commitments by investor", "Greenhouse", "Investors, Commitments", "Use the date of the last capital call"),
    ]
    for name, about, system, where, rule in figures:
        page("data_source", slug(name), name, "", ("performance-returns",) if name in ("Performance", "Attribution") else (), record={
            "kind": "data_source", "schema": 1, "name": name, "summary": about, "system": {"ref": f"app:{slug(system)}", "name": system},
            "owner": f"{REGISTERS[len(name) % 8]} Data", "contact": f"{slug(name)}-data@meridian.example", "location": f"{system}, {where}",
            "how_to_get": f"Open {system}, choose {where} and export", "as_of_rule": rule, "refresh": "Daily",
            "figures": [{"name": name, "definition": about, "how_to_get": f"{where} export", "main": True}]})
    for n in range(50):
        name = f"{REGISTERS[n % 8]} extract {n:02d}"
        page("data_source", slug(name), name, "", record={
            "kind": "data_source", "schema": 1, "name": name, "summary": f"Working extract used by {REGISTERS[n % 8]}", "owner": f"{REGISTERS[n % 8]} Data",
            "system": {"ref": f"app:{slug(systems[n % 10])}", "name": systems[n % 10]}, "refresh": "Weekly"})
    for n, (work, team) in enumerate((w, t) for w in WORK for t in REGISTERS):
        name, source = f"{work} ({team})", figures[n % 7]
        approver = f"Head of {REGISTERS[(n * 3 + 1) % 8]}"
        page("sop", slug(name).replace("(", "").replace(")", ""), name, "", ("investor-reporting",) if "investor" in work else ("cashflows-liquidity",) if "notice" in work else (), record={
            "kind": "sop", "schema": 1, "name": name, "summary": f"How {team} handles a {work.lower()}", "owner": team, "approver": approver,
            "trigger": f"A {work.lower()} reaches the {team} mailbox", "frequency": rnd.choice(["Weekly", "Monthly", "Quarterly", "When asked"]),
            "inputs": [{"what": source[0], "source": {"ref": f"data-source:{slug(source[0])}", "name": source[0]}}],
            "steps": [
                {"do": f"Open the request and check it is complete within {n % 4 + 1} business days"},
                {"do": f"Compare it with {source[0]}", "system": {"ref": f"app:{slug(source[2])}", "name": source[2]}, "check": f"Differences above {n % 9 + 1} basis points go to {approver}"},
                {"do": f"Send it to {approver} for approval"}, {"do": "File the approved version in Paperchase"}],
            "exceptions": [f"If {approver} is away, the Chief Operating Officer approves"]})
    special(page, say)
    subjects = ["travel", "gifts", "recording calls", "personal trading", "vendor checks", "data retention", "office access", "expenses", "remote working", "press enquiries",
                "outside roles", "complaints", "email archiving", "software requests", "visitor passes", "training", "translations", "couriers", "records disposal", "branding"]
    for n in range(320):
        subject, team = subjects[n % 20], REGISTERS[(n // 20) % 8]
        name = f"{subject.capitalize()} guidance for {team}" + (" (earlier)" if n >= 160 else "")
        eid = page("concept", slug(name).replace("(", "").replace(")", ""), name, f"What {team} should know about {subject}", ("governance-controls",) if n % 3 == 0 else ())
        for i in range(4):
            say(eid, f"guidance_{i}", f"{['Ask', 'Tell', 'Check with', 'Write to'][i]} {REGISTERS[(n + i) % 8]} about {subject} {['before you start', 'within a week', 'each quarter', 'if anything changes'][i]}")
    return state


def special(page: Any, say: Any) -> None:
    """Pages the harder questions turn on: house terms, a rule kept in one place, and a page that points to another."""
    eid = page("concept", "amber-list", "Amber list", "Borrowers we watch more closely before anything has gone wrong", ("portfolio-monitoring",), aliases=["Early warning list"])
    say(eid, "who_decides", "The Credit Risk team adds a borrower after two late reporting packs or one waiver request")
    say(eid, "review_rhythm", "Every name is reviewed on the first Tuesday of the month")
    say(eid, "way_off", "A borrower comes off after two clean quarters in a row")
    eid = page("concept", "soft-close", "Soft close", "The first cut of month-end numbers, before the administrator signs off", ("valuation-cycle",))
    say(eid, "timing", "Soft close is on business day three. The official numbers follow on business day eight")
    say(eid, "use", "Soft close numbers may be used inside the firm only, never in anything sent to investors")
    eid = page("concept", "leverage-in-documents", "How we quote leverage", "House style for leverage in memos and letters", ("leverage-covenants",))
    say(eid, "format", "Quote net leverage as a multiple with one decimal, such as 4.5x, and say whether it includes the revolving facility")
    say(eid, "adjustments", "Leave out run-rate savings that management has not yet delivered")
    eid = page("concept", "releasing-fund-names", "Naming funds outside the firm", "When a fund may be named in public", ("investor-reporting",))
    say(eid, "rule", "A fund may be named in a public document only after Compliance clears it in Watchtower")
    say(eid, "time", "Allow three business days for the clearance")
    eid = page("concept", "waiver-ladder", "Waiver ladder", "Who can agree to a borrower's request to relax its loan terms", ("leverage-covenants", "portfolio-monitoring"))
    say(eid, "small_requests", "The deal team can agree to a delay of up to ten business days in delivering information")
    say(eid, "larger_requests", "Anything that changes a covenant level goes to the Credit Committee")
    say(eid, "urgent_requests", "Out of hours, two committee members can agree by email and the full committee confirms at its next meeting")
    eid = page("concept", "dry-powder", "Dry powder", "Money investors have promised that we have not called yet", ("cashflows-liquidity",))
    say(eid, "where", "Take it from Investor Commitments, as uncalled commitments less the reserve for fees")
    say(eid, "reserve", "The reserve is set by Treasury each quarter")


async def main() -> None:
    from context_api.bootstrap import create_runtime_context
    from context_core.org import OrgDirectory

    db = Path(os.environ["CONTEXT_LAKE_DB"])
    ctx = await create_runtime_context(db_path=db, runtime_dir=db.parent, seed_fixtures=False, org=OrgDirectory.load(os.environ["ECL_ORG_CONFIG"]))
    state = build(await ctx.registry.store.export_state())
    await ctx.registry.store.import_state(state)
    print(f"{len(state['entities'])} pages, {len(state['claims'])} statements")
    await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
