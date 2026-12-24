"""What the invented firm in the demo knows. Every name is made up, and no figure that moves is ever given."""

from __future__ import annotations

from typing import Any

PRIYA, OWEN, LENA = "user:priya", "user:owen", "user:lena"
TEAM = "team-client-reporting"

PEOPLE = [(PRIYA, "Priya Anand", "Client Reporting"), (OWEN, "Owen Hartley", "Steward"), (LENA, "Lena Moritz", "Client Reporting")]

Row = tuple[str, str, str, str, list[str]]  # kind, key, name, summary, topics

PAGES: list[Row] = [
    ("fund_family", "fund:harbour-senior-loans", "Harbour Senior Loan Fund II", "Lends to mid-sized European and North American companies, secured on their assets. Closed to new investors.", ["portfolio-monitoring", "europe", "north-america"]),
    ("fund_family", "fund:lantern-opportunities", "Lantern Credit Opportunities Fund", "Buys loans and bonds of companies in transition. Open to new investors every quarter.", ["portfolio-monitoring", "north-america"]),
    ("fund_family", "fund:quayside-income", "Quayside Income Fund", "Senior loans and bonds held for steady income. Pays investors every quarter.", ["portfolio-monitoring", "europe"]),
    ("issuer", "borrower:brindle-packaging", "Brindle Packaging", "Makes recycled packaging for food producers in the United Kingdom. Senior loan, tested every quarter.", ["covenants", "united-kingdom"]),
    ("issuer", "borrower:osprey-cold-storage", "Osprey Cold Storage", "Runs refrigerated warehouses across North America. On the watchlist while its new site opens.", ["portfolio-monitoring", "north-america"]),
    ("issuer", "borrower:larchmere-software", "Larchmere Software", "Sells scheduling software to hospitals. Term loan and an undrawn facility.", ["underwriting", "north-america"]),
    ("issuer", "borrower:skerry-ferries", "Skerry Ferries", "Runs passenger ferries in the Nordics. Seasonal income, so its covenants are tested twice a year.", ["covenants", "nordics"]),
    ("client", "investor:fjellheim-pension", "Fjellheim Pension Fund", "Pension investor in the Harbour and Quayside funds. Asks for its own reporting template.", ["fees-and-terms", "nordics"]),
    ("client", "investor:aldergate-foundation", "Aldergate Foundation", "Charitable foundation invested in Quayside. Wants plain-English commentary.", ["investor-letters", "united-kingdom"]),
]

#: page, predicate, value or linked page
FACTS: list[tuple[str, str, str]] = [
    ("fund:harbour-senior-loans", "base_currency", "Euro"),
    ("fund:harbour-senior-loans", "valuation_day", "Last business day of the month"),
    ("fund:harbour-senior-loans", "administrator", "Stonepier Fund Services"),
    ("fund:harbour-senior-loans", "lends_to", "borrower:brindle-packaging"),
    ("fund:harbour-senior-loans", "lends_to", "borrower:skerry-ferries"),
    ("fund:harbour-senior-loans", "lends_to", "borrower:larchmere-software"),
    ("fund:lantern-opportunities", "base_currency", "US dollar"),
    ("fund:lantern-opportunities", "valuation_day", "Last business day of the month"),
    ("fund:lantern-opportunities", "administrator", "Stonepier Fund Services"),
    ("fund:lantern-opportunities", "lends_to", "borrower:osprey-cold-storage"),
    ("fund:quayside-income", "base_currency", "Sterling"),
    ("fund:quayside-income", "administrator", "Stonepier Fund Services"),
    ("fund:quayside-income", "lends_to", "borrower:brindle-packaging"),
    ("borrower:brindle-packaging", "covenants_tested", "Every quarter"),
    ("borrower:brindle-packaging", "financial_year_end", "31 March"),
    ("borrower:osprey-cold-storage", "covenants_tested", "Every quarter"),
    ("borrower:osprey-cold-storage", "financial_year_end", "31 December"),
    ("borrower:skerry-ferries", "covenants_tested", "Twice a year, in April and October"),
    ("borrower:larchmere-software", "covenants_tested", "Every quarter"),
    ("investor:fjellheim-pension", "invests_in", "fund:harbour-senior-loans"),
    ("investor:fjellheim-pension", "invests_in", "fund:quayside-income"),
    ("investor:fjellheim-pension", "reporting_language", "English, with a Norwegian summary page"),
    ("investor:aldergate-foundation", "invests_in", "fund:quayside-income"),
]

#: Two sources that disagree: page, predicate, [(value, source, said by)]
DISAGREEMENT = ("fund:quayside-income", "investor_report_due", [
    ("15 business days after quarter end", "Fund agreement"),
    ("20 business days after quarter end", "Old reporting calendar"),
])

RULES = [
    ("firm", "firm", "Never quote a figure for AUM or performance from memory. Say where it lives and fetch it from there.", True),
    ("firm", "firm", "Every performance table sent outside the firm says whether it is before or after fees.", True),
    ("bu", "bu-operations", "Use the last signed-off month end, not the nightly estimate, in anything an investor will read.", False),
    ("team", TEAM, "Write commentary in plain English and keep each fund to one page.", False),
]


def ref(key: str, name: str) -> dict[str, str]:
    return {"ref": key, "name": name}


LEDGER = ref("app:ledgerpoint", "Ledgerpoint")
HELM = ref("app:loanbook", "Loanbook")
CONTOUR = ref("app:prismwork", "Prismwork")
RELAY = ref("app:clientdesk", "Clientdesk")
VAULT = ref("app:deedbox", "Deedbox")

PACK = ref("src:month-end-pack", "Month-end administrator pack")
RETURNS = ref("src:fund-returns", "Fund returns table")
ATTR = ref("src:attribution-report", "Performance attribution report")
POSITIONS = ref("src:positions", "Positions and exposures")
COVENANTS = ref("src:covenant-tracker", "Covenant tracker")
REGISTER = ref("src:investor-register", "Investor register")

CR, FO, IR, RES, PM = ({"name": n} for n in ("Client Reporting", "Fund Operations", "Investor Relations", "Credit Research", "Portfolio Management"))

#: page type, key, topics, record. Shared with the whole firm.
RECORDS: list[tuple[str, str, list[str], dict[str, Any]]] = [
    ("app", LEDGER["ref"], ["aum-and-nav", "cash-movements"], {"kind": "system", "name": "Ledgerpoint", "summary": "The fund administrator's portal. Official NAV, investor balances and cash movements.", "owner": "Fund Operations", "access": "Ask Fund Operations for a read-only login"}),
    ("app", HELM["ref"], ["portfolio-monitoring"], {"kind": "system", "name": "Loanbook", "summary": "The portfolio system. Every loan and bond held, by fund.", "owner": "Portfolio Management", "access": "Request the viewer role from Portfolio Management", "also_called": ["Portfolio system"]}),
    ("app", CONTOUR["ref"], ["performance"], {"kind": "system", "name": "Prismwork", "summary": "Works out where performance came from: by sector, by borrower and by currency.", "owner": "Client Reporting", "access": "Ask Client Reporting to add you"}),
    ("app", RELAY["ref"], ["due-diligence"], {"kind": "system", "name": "Clientdesk", "summary": "Investor contacts, meetings and requests.", "owner": "Investor Relations", "access": "Open to everyone in the firm", "also_called": ["CRM"]}),
    ("app", VAULT["ref"], ["fees-and-terms"], {"kind": "system", "name": "Deedbox", "summary": "Signed documents: fund agreements, side letters and loan agreements.", "owner": "Fund Operations", "access": "Open to everyone in the firm, except private deals"}),
    ("data_source", PACK["ref"], ["aum-and-nav", "month-end"], {
        "kind": "data_source", "name": PACK["name"], "summary": "The signed-off pack for each fund and month end. This is the place to take fund AUM and NAV from.",
        "system": LEDGER, "owner": "Fund Operations", "contact": "fund-operations@tidewell.example", "location": "Ledgerpoint, Reports, Month-end packs, one folder for each fund",
        "how_to_get": "Open the pack for the fund and month, then the Summary tab", "as_of_rule": "Use the last month end marked Final, never the nightly estimate",
        "refresh": "Monthly, final by the eighth business day", "access": "Ask Fund Operations for a read-only login",
        "figures": [
            {"name": "Fund AUM", "definition": "Net assets plus undrawn commitments", "how_to_get": "Summary tab, first line", "unit": "fund currency", "main": True},
            {"name": "Net asset value", "definition": "Official NAV by share class", "how_to_get": "Share class tab", "unit": "fund currency", "main": True},
        ], "also_called": ["Admin pack", "NAV pack"]}),
    ("data_source", RETURNS["ref"], ["performance", "month-end"], {
        "kind": "data_source", "name": RETURNS["name"], "summary": "Returns for every fund and period, before and after fees.", "system": CONTOUR, "owner": "Client Reporting",
        "contact": "client-reporting@tidewell.example", "location": "Prismwork, Library, Fund returns", "how_to_get": "Choose the fund, then the period, then Net or Gross",
        "as_of_rule": "Match the month end of the administrator pack", "refresh": "Monthly, a day after the pack is final", "access": "Ask Client Reporting to add you",
        "figures": [
            {"name": "Fund performance", "definition": "Time-weighted return, before and after fees", "how_to_get": "Returns tab", "unit": "%", "main": True},
            {"name": "IRR since inception", "definition": "Money-weighted return after fees", "how_to_get": "Since inception tab", "unit": "%", "main": True},
        ]}),
    ("data_source", ATTR["ref"], ["performance", "quarter-end"], {
        "kind": "data_source", "name": ATTR["name"], "summary": "What helped and what hurt performance, by sector and by borrower.", "system": CONTOUR, "owner": "Client Reporting",
        "contact": "client-reporting@tidewell.example", "location": "Prismwork, Library, Attribution", "how_to_get": "Run the saved report called Investor letter for the fund and quarter",
        "as_of_rule": "Use the quarter end in the letter's title", "refresh": "On request, takes a few minutes",
        "figures": [{"name": "Attribution by sector", "definition": "Contribution to performance from each sector", "how_to_get": "Sector tab", "unit": "basis points", "main": True}]}),
    ("data_source", POSITIONS["ref"], ["portfolio-monitoring", "every-day"], {
        "kind": "data_source", "name": POSITIONS["name"], "summary": "Everything each fund holds, live.", "system": HELM, "owner": "Portfolio Management", "location": "Loanbook, Holdings",
        "how_to_get": "Open the fund, then Holdings. Export if you need a list", "as_of_rule": "Use close of business for anything sent outside the team", "refresh": "Live during the day",
        "figures": [{"name": "Positions", "definition": "Holdings by fund", "how_to_get": "Holdings tab", "main": True}, {"name": "Sector exposure", "definition": "Share of the fund in each sector", "how_to_get": "Exposure tab", "unit": "%", "main": True}]}),
    ("data_source", COVENANTS["ref"], ["covenants", "quarter-end"], {
        "kind": "data_source", "name": COVENANTS["name"], "summary": "Each borrower's covenants, when they are tested and the latest certificate.", "owner": "Credit Research",
        "contact": "credit-research@tidewell.example", "location": "Shared drive, Credit Research, Covenant tracker", "how_to_get": "Filter by borrower. The certificate is linked in the last column",
        "refresh": "Within a week of each certificate", "figures": [{"name": "Covenant headroom", "definition": "How far the borrower is from its limit", "how_to_get": "Headroom column", "unit": "%", "main": True}]}),
    ("data_source", REGISTER["ref"], ["fees-and-terms", "cash-movements"], {
        "kind": "data_source", "name": REGISTER["name"], "summary": "Who is invested in each fund, what they committed and their fee terms.", "system": LEDGER, "owner": "Fund Operations",
        "location": "Ledgerpoint, Investors", "how_to_get": "Open the fund, then Investor register", "refresh": "The day after each cash movement",
        "figures": [{"name": "Undrawn commitments", "definition": "Committed but not yet called", "how_to_get": "Commitments tab", "unit": "fund currency", "main": True}]}),
    ("sop", "sop:quarterly-investor-letter", ["investor-letters", "quarter-end"], {
        "kind": "sop", "name": "Quarterly investor letter", "summary": "How the letter to each fund's investors is put together after quarter end.", "trigger": "The quarter-end pack is marked Final", "frequency": "Quarterly",
        "owner": "Client Reporting", "approver": "Head of Client Reporting",
        "inputs": [{"what": "Fund AUM and NAV", "source": PACK}, {"what": "Performance after fees", "source": RETURNS}, {"what": "What helped and hurt", "source": ATTR}, {"what": "Market commentary", "from_team": PM}],
        "steps": [
            {"do": "Take fund AUM and NAV from the administrator pack", "system": LEDGER, "check": "The pack is marked Final"},
            {"do": "Run the attribution report for the quarter", "system": CONTOUR},
            {"do": "Ask Portfolio Management for one paragraph on the market"},
            {"do": "Draft the letter from last quarter's template", "check": "One page for each fund"},
            {"do": "Send it to Compliance, then to Investor Relations"}],
        "outputs": [{"what": "Signed-off letter", "to_team": IR}], "exceptions": ["If the pack is late, tell Investor Relations. Do not use the nightly estimate"]}),
    ("sop", "sop:monthly-performance-pack", ["performance", "month-end"], {
        "kind": "sop", "name": "Monthly performance pack", "summary": "The short pack portfolio managers read at the start of each month.", "trigger": "The month-end pack is marked Final", "frequency": "Monthly", "owner": "Client Reporting",
        "inputs": [{"what": "Performance before and after fees", "source": RETURNS}, {"what": "Sector exposure", "source": POSITIONS}],
        "steps": [{"do": "Export fund returns for the month", "system": CONTOUR}, {"do": "Add sector exposure at close of business", "system": HELM, "check": "The dates match"}, {"do": "Send the pack to Portfolio Management"}],
        "outputs": [{"what": "Performance pack", "to_team": PM}]}),
    ("sop", "sop:month-end-nav-check", ["aum-and-nav", "month-end"], {
        "kind": "sop", "name": "Month-end NAV check", "summary": "How the administrator's NAV is checked before anyone uses it.", "trigger": "The administrator's draft pack arrives", "frequency": "Monthly", "owner": "Fund Operations",
        "inputs": [{"what": "Draft NAV", "source": PACK}, {"what": "Positions at month end", "source": POSITIONS}],
        "steps": [{"do": "Compare our positions with the administrator's list", "system": HELM}, {"do": "Raise each difference with the administrator", "check": "Every difference has a reason"}, {"do": "Mark the pack Final", "system": LEDGER}],
        "outputs": [{"what": "Final month-end pack", "to_team": CR}]}),
    ("sop", "sop:covenant-check", ["covenants", "quarter-end"], {
        "kind": "sop", "name": "Quarterly covenant check", "summary": "How we check that each borrower is keeping to its loan terms.", "trigger": "A borrower sends its compliance certificate", "frequency": "Quarterly", "owner": "Credit Research",
        "inputs": [{"what": "Covenant levels and test dates", "source": COVENANTS}], "steps": [{"do": "Check the certificate against the loan agreement", "system": VAULT}, {"do": "Update the covenant tracker"}, {"do": "Tell Portfolio Management about anything close to its limit"}],
        "outputs": [{"what": "Updated covenant tracker", "to_team": PM}]}),
    ("sop", "sop:capital-call", ["cash-movements", "on-request"], {
        "kind": "sop", "name": "Capital call", "summary": "How we ask investors for money they have committed.", "trigger": "Portfolio Management confirms a new loan", "frequency": "When needed", "owner": "Fund Operations", "approver": "Head of Operations",
        "inputs": [{"what": "Undrawn commitments", "source": REGISTER}, {"what": "Amount and date needed", "from_team": PM}],
        "steps": [{"do": "Work out each investor's share", "system": LEDGER, "check": "A second person agrees the shares"}, {"do": "Send notices through the administrator"}, {"do": "Track receipts until everyone has paid"}],
        "outputs": [{"what": "Call notices", "to_team": IR}]}),
    ("sop", "sop:due-diligence-questionnaire", ["due-diligence", "on-request"], {
        "kind": "sop", "name": "Due diligence questionnaire", "summary": "How we answer an investor's questionnaire.", "trigger": "An investor sends a questionnaire", "frequency": "About twice a month", "owner": "Investor Relations",
        "inputs": [{"what": "Fund AUM", "source": PACK}, {"what": "Performance after fees", "source": RETURNS}, {"what": "Past answers", "from_team": IR}],
        "steps": [{"do": "Log the request and its deadline", "system": RELAY}, {"do": "Reuse approved answers where they still hold"}, {"do": "Fetch each figure from its source", "check": "Every figure has the same month end"}, {"do": "Send to Compliance before it goes out"}],
        "outputs": [{"what": "Completed questionnaire"}]}),
]

#: Read by Client Reporting only.
TEAM_RECORDS: list[tuple[str, str, list[str], dict[str, Any]]] = [
    ("profile", "profile:client-reporting", ["reporting"], {
        "kind": "profile", "name": "What Client Reporting does", "summary": "Writes everything investors read about how their funds are doing.",
        "responsibilities": ["Letters to investors every quarter", "The monthly performance pack", "Looking after Prismwork"],
        "requests": [
            {"ask": "Performance after fees for a questionnaire", "from_team": IR, "frequency": "twice a month", "sop": ref("sop:due-diligence-questionnaire", "Due diligence questionnaire")},
            {"ask": "What helped and hurt this quarter", "from_team": PM, "frequency": "every quarter", "sop": ref("sop:quarterly-investor-letter", "Quarterly investor letter")}],
        "works_with": [{"team": FO, "about": "the month-end pack"}, {"team": IR, "about": "letters and questionnaires"}, {"team": PM, "about": "market commentary"}],
        "systems": [CONTOUR, LEDGER], "data_sources": [PACK, RETURNS, ATTR]}),
]

GUIDES = [
    ("quoting-aum", "How we quote AUM", ["aum-and-nav", "investor-letters"], """# How we quote AUM

People mean different things by AUM. In anything an investor reads, we mean **net assets plus undrawn commitments** at the last month end marked Final.

## Where to get it

Open the month-end administrator pack for the fund. The figure is on the first line of the Summary tab.

## Before you send it

- Say which month end it is.
- Use the same month end for every figure in the document.
- Do not copy the figure into the wiki. It will be out of date next month, so link to the source instead.
"""),
    ("letter-style", "House style for investor letters", ["investor-letters"], """# House style for investor letters

Write for someone who knows their own business well and ours less well.

- Start with what changed in the quarter.
- One page for each fund.
- Say whether performance is before or after fees, every time.
- Explain a term the first time you use it.
"""),
    ("covenants-explained", "Covenants in plain English", ["covenants"], """# Covenants in plain English

A covenant is a promise a borrower makes in its loan agreement, such as keeping its debt below a set multiple of its earnings.

## What we do

We compare each certificate with the loan agreement, update the tracker and tell Portfolio Management early if a borrower is close to a limit.
"""),
]

NOTES = [
    ("letter-order", "I draft the Quayside letter first, because its commentary is reused in the others."),
    ("fjellheim-format", "Fjellheim's template wants dates written day first."),
]

#: What Priya's assistant asks for. The lake refuses the last item, because it gives a figure that moves.
PROPOSAL: dict[str, Any] = {
    "title": "What I learned from the third-quarter investor letter",
    "reason": "We finished the letter today. These are the parts worth keeping.",
    "skill": "quarterly-letter",
    "items": [
        {"key": "my-note", "kind": "note", "to": "personal", "title": "Check the pack status first", "text": "Before I quote AUM, check that the administrator pack is marked Final.", "reason": "You corrected this twice while drafting."},
        {"key": "attribution-check", "kind": "sop", "to": TEAM, "title": "Check attribution before the letter", "reason": "The attribution was run for the wrong quarter at first, and nothing in the letter procedure catches that.",
         "fields": {"summary": "A two-minute check that the attribution covers the right quarter.", "trigger": "The attribution report has been run", "frequency": "Quarterly", "owner": "Client Reporting",
                    "inputs": [{"what": "Attribution by sector", "source": ATTR}, {"what": "Performance after fees", "source": RETURNS}],
                    "steps": [{"do": "Compare the report's dates with the letter's title", "check": "Both show the same quarter end"},
                              {"do": "Compare the total with the fund returns table", "system": CONTOUR, "check": "The two totals agree"},
                              {"do": "Attach the report to the draft letter"}],
                    "outputs": [{"what": "Checked attribution report", "to_team": CR}], "topics": ["performance", "quarter-end"]}},
        {"key": "deadlines", "kind": "data_source", "to": TEAM, "title": "Report deadlines", "reason": "I could not find where report deadlines are kept, and you showed me.",
         "fields": {"summary": "When each fund's report to investors is due.", "system": VAULT, "owner": "Fund Operations", "location": "Deedbox, Fund agreements, Reporting section",
                    "how_to_get": "Open the fund's agreement and read the Reporting section", "as_of_rule": "Use the latest signed agreement, not the old reporting calendar", "refresh": "When an agreement changes",
                    "topics": ["investor-letters", "quarter-end"]}},
        {"key": "market-paragraph", "kind": "fact", "to": TEAM, "page": f"unit:{TEAM}", "text": "Portfolio Management needs three days for its part of the letter", "reason": "They said so when we asked for it."},
        {"key": "aum-figure", "kind": "fact", "to": TEAM, "page": f"unit:{TEAM}", "text": "Fund AUM of the Quayside Income Fund is £640 million", "reason": "It was used in the letter."},
    ],
}

#: A colleague's edit that is already waiting for the steward.
COLLEAGUE_EDIT = ("borrower:osprey-cold-storage", "Runs refrigerated warehouses across North America. Its new site opened in the autumn, so Credit Research will review whether it stays on the watchlist.", "The site is open now.")
