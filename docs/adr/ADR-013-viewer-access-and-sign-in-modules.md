# ADR-013: Viewer Access and Sign-in Modules

- **Status:** Proposed (2026-12-22)
- **Builds on:** ADR-003 (barrier and read groups), ADR-011 (organisation file and layers)
- **Replaces:** the Entra group, overage and wall-side handling of ADR-003

## Context

Anyone who passed the firm's single sign-on could read all firm-wide, public-side material, whether or not the organisation file named them. There was no way to show one team or topic to somebody who should not see the rest. Entra token code sat inside the core policy module although the standard deployment never uses it.

## Decision

1. **Sign-in and access are separate.** A sign-in provider returns a login (`context_core.access.SignedIn`) and nothing else. Groups, roles and wall side found in a token are ignored, so a misconfigured identity provider cannot make someone a steward or move them across the barrier. The proxy-header provider is built in. Entra lives in `packages/signin`, is an optional install and is loaded only when configured.
2. **Closed by default.** Access comes from the organisation file (members) or a viewer assignment. Everyone else gets 403 `no_access`. Production refuses to start without an organisation file.
3. **Viewer assignments live in the database, not the file,** so a steward can add or end one without a redeploy. Rows are never deleted. Access for people outside the organisation file always ends: after 90 days unless set otherwise, and after 365 at most. It also ends for good once they are named in the file, so it cannot come back when they leave the firm. Unit stewards assign to their own unit; topics and the firm cross teams, so firm stewards assign those.
4. **Assignments open public-side material only,** even for a private-side colleague. This keeps the barrier out of a steward's hands: crossing it still needs compliance through a change set.
5. **A topic assignment does not widen a page's audience.** It opens firm-wide pages filed under the topic. Otherwise anyone able to file a team's page under a topic could publish it to that topic's viewers.
6. **Viewers are read-only at three levels:** a route and tool allow-list, the change service, and `PolicyEngine.authorize_write`. A colleague who is a viewer elsewhere keeps their normal rights, but groups held for viewing never count towards a write, an approval or steward status (`Principal.own_groups`). Outside viewers cannot see pending changes either.

## How it is enforced

`Principal.viewer_groups` marks the groups held only for viewing. `PolicyEngine` and the store's access query match them against public-side records only. For topics, the store resolves the assigned topics to record ids at sign-in (`viewer_scope`) and the policy engine accepts those records if they are firm-wide and public-side.

## Consequences

- People missing from the organisation file lose access on upgrade unless they are added or assigned.
- In `entra_jwt` mode assistants must use personal access tokens; an Entra token is no longer accepted on `/mcp`. Symmetric (HS256) test tokens are gone.
- Each refusal is logged with the sign-in name, so people locked out by a gap in the file can be found.
- Nesting or merging a topic under an assigned one adds its firm-wide pages to those viewers. Whoever may edit topics can therefore widen a topic viewer's reading, up to firm-wide public-side pages and no further.
- Assignments are matched on the sign-in email. If the firm reassigns an address, end its assignments first.
