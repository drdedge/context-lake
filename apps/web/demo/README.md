# The demo wiki

The web app on an invented firm, Tidewell Credit Partners, with no server behind it. Use it to show people the wiki. Nothing a visitor does is kept.

The live copy is at https://claude.ai/artifact/ReM1BHJ7X2CVQVEbUrBa7M. It does not follow this folder by itself: after a change, build again and replace its files with the new `demo/dist`.

- `org.yaml` and `content.py` hold the firm, its topics, its pages and what an assistant proposes. Every name is invented; keep it that way.
- `build_data.py` starts the real server on that firm, makes each decision a visitor can make, and records the answers in `public/data.json` (about 70 seconds, not kept in the repository).
- `server.ts` answers the web app's requests from that recording, and works out the visitor's other edits itself.
- `main.tsx` adds the bar at the top and the five things to try. The screens are the real ones from `apps/web/src`.

Build it from `apps/web`:

```bash
../../.venv/bin/python demo/build_data.py
npx tsc --noEmit -p demo
npx vitest run demo
npx vite build --config demo/vite.config.ts
```

Put the files in `demo/dist` on any static host. The tests that read the recording only run once it exists. Changing who can see things, undoing a change, sharing a note with a team and access tokens are left out.
