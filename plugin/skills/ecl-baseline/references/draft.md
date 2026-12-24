# The draft

`draft.json` in the working folder. Field names are the lake's own and unknown ones are refused. Only `name` is required. Leave out what you don't know. Write `"don't know"` when the user has said they don't.

```json
{
  "terms": {"Fund Reporting": "team", "Ledgerline": "system", "Investor report template": "document", "0.5%": "limit"},
  "profile": {
    "role": "Reporting analyst",
    "responsibilities": ["Prepare the monthly investor report"],
    "systems": ["Ledgerline"],
    "data_sources": ["Fund assets"],
    "requests": [{"ask": "Re-run a report after a late price", "from_team": "Investor Relations", "frequency": "monthly"}],
    "works_with": [{"team": "Fund Operations", "about": "month-end files"}]
  },
  "sops": [{
    "name": "Monthly investor report",
    "summary": "Turns month-end files into the report investors receive.",
    "trigger": "Fund Operations says the month is closed. Due by working day 5.",
    "frequency": "monthly",
    "approver": "head of reporting",
    "inputs": [{"what": "month-end assets", "source": "Fund assets", "from_team": "Fund Operations"}],
    "steps": [{"do": "Export the month-end file", "system": "Ledgerline", "check": "Stop if assets moved by more than 0.5% without a known flow"}],
    "outputs": [{"what": "Investor report", "to_team": "Investor Relations"}],
    "exceptions": ["If a price is late, send a draft and mark it as one"],
    "basis": "Seen three times in 90 days, and confirmed by you"
  }],
  "data_sources": [{
    "name": "Fund assets",
    "summary": "Assets under management for each fund at month end.",
    "system": "Ledgerline",
    "owner": "Fund Operations",
    "refresh": "monthly, working day 3",
    "how_to_get": "Run the saved month-end export",
    "figures": [{"name": "assets under management", "definition": "Net of borrowing", "main": "yes"}]
  }],
  "systems": [{"name": "Ledgerline", "summary": "Fund accounting records", "owner": "Fund Operations"}],
  "answered": {"probe:not-mine": "nothing to add"}
}
```

- **`terms`** lists every name the user has confirmed, and what it is: `system`, `team`, `role`, `document`, `place`, `word` (a market or industry word), or `limit` for a fixed number in a rule. Clients, borrowers, deals and people have no kind, because they never belong here.
- **`basis`** is one plain line saying how you know. The user sees it, and it is not saved in the record.
- **`requests`** also covers work that is passed on. Put the destination in the words: "Questions about waivers, passed to Portfolio Management".
- **`answered`** holds the ids of `probe:` questions you have asked, and of any question with nothing to add.
- Other fields: `system` and `data_source` take `access`, `also_called` and `topics`. `data_source` takes `location`, `contact` (a team mailbox name, not an address) and `as_of_rule`. `sop` takes `owner` and `followed_by`. `questions` holds open questions in words.
- Name another team the way the lake does. If it is not in the lake, use the plain name: it links up when that team has a page.
