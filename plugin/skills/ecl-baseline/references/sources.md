# Asking each source for the least

List first, read later. Take titles, senders and dates, pass them to `baseline.py ingest`, and open only the few items you need.

`ingest` reads one JSON object a line and accepts only these fields. It has no field for message text, on purpose. `id` is optional: `summary` gives up to three for each recurring item, so that you can open those.

```json
{"source": "mail", "title": "June NAV pack", "date": "2026-07-03", "from": "fund.operations@firm.example", "from_name": "Fund Operations", "id": "the connector's own id"}
{"source": "chat", "title": "Month-end channel", "date": "2026-07-02", "folder": "Fund Reporting"}
{"source": "site", "title": "Investor report June.xlsx", "date": "2026-07-08", "folder": "Reporting/Monthly"}
```

Write the lines to `ingest` directly. Do not save them to another file.

| Source | How to ask for the least |
|---|---|
| Outlook, Teams and SharePoint through Microsoft 365 | The search tools may return message text whatever you ask for. Search one folder, channel or site at a time over a short date range. Take only the title, sender and date, and disregard the rest. |
| Chats named after people | Leave out one-to-one and small group chats whose title is a list of names. Use channels and named group chats. |
| Gmail | `search_threads` with the metadata-only view gives senders and dates but no subject. The minimal view adds the subject and a short extract: use it for the chosen labels only. Do not fetch whole threads at this stage. |
| Google Drive | `search_files` returns long extracts unless you set `excludeContentSnippets` to true. Set it. |
| Exported mail | `baseline.py scan` reads only the headers of `.eml` and `.mbox` files. Outlook `.pst` and `.msg` files are not supported: export as `.eml`, or use a connector. |
| Network drive or synced folder | `baseline.py scan`, one work folder at a time. It skips hidden folders, links, and folders whose names look private. |
| Calendar | Titles of recurring meetings only. They show the rhythm of the work. Leave out attendees. |
| Nothing available | Go straight to the interview. |

Connector tool names change and vary between assistants. Use whatever your client lists, and choose the option that returns the least. If a connector can also send or delete, do not use those tools. If your client lets the user switch them off for this session, suggest it.

If your client can hand reading to a helper that has no tools of its own, let the helper read the few opened items and return only steps, systems and teams.
