# Following & BP visibility

What the "Follow" feature actually does, and how it interacts with the three
visibility tiers. Written because the behaviour isn't obvious from the UI —
the word "Following" suggests a feed subscription, but it's an access-control
grant.

Source of truth: `backend/app/services/follow_service.py` and
`backend/app/services/visibility_service.py`.

## The one-sentence version

**An active follow does exactly one thing: it turns that entrepreneur's
`followship`-tier business plans from teaser-only into fully readable.**

It is not a feed subscription, it does not notify anyone, and it never
unlocks a private plan.

## The relationship

```
(:Investor)-[:CAN_VIEW { status, source, message, requested_at, accepted_at }]->(:Entrepreneur)
```

Note the target: you follow **a person, not a plan**. One follow covers every
BP that entrepreneur owns, now and in future.

- `status` — `pending` | `active` | `denied`
- `source` — `investor_request` | `entrepreneur_invite`

## The three tiers

`BusinessPlan.visibility`, defaulting to `private`:

| tier | investor with no / pending / denied follow | investor with an **active** follow |
|---|---|---|
| `private` | invisible — not listed, and a direct GET returns **404** (deliberately "not found", so the URL leaks nothing) | **still invisible.** A follow never unlocks private. |
| `followship` | visible as a teaser only — title, `teaser_md`, tags. Opening returns **403**. | **fully readable** |
| `public` | fully readable | fully readable (a follow adds nothing) |

The rule is encoded once, in Cypher, so application code can't widen it
(`visibility_service.visible_bps_for`):

```cypher
WHERE bp.visibility = 'public'
   OR ( bp.visibility = 'followship'
        AND EXISTS { MATCH (i:Investor {id: $investor_id})-[:CAN_VIEW {status:'active'}]->(e) } )
```

## What an active follow unlocks downstream

Everything below rides the same predicate, so all of it flips together:

- the investor's BP feed (`GET /investors/{id}/visible-bps`)
- full BP read (`GET /investors/{id}/bps/{bp_id}`)
- RAG / semantic search scope — unfollowed followship BPs aren't searchable
- transforms — memo / scorecard / custom template all 403 without it
- `can_open` on the entrepreneur's public profile
- loading the profile of an entrepreneur who has `discoverable = false`

Not affected: the investor's own storage and artefacts (private to them
either way).

## How a follow is created

**Investor requests** (`POST /investors/{iid}/follows/{eid}`) — starts
`pending`, waits for the entrepreneur. `MERGE`-based, so re-requesting is
idempotent. A previously **denied** edge silently returns to `pending`; there
is no block or rate limit on re-asking.

**Entrepreneur invites** (`POST /entrepreneurs/{eid}/invitations/{iid}`) —
starts **`active` immediately**, no approval step, because the entrepreneur is
the access authority. This path currently has no UI; it's API-only.

## Decisions

| action | resulting status |
|---|---|
| accept | `active` (stamps `accepted_at`) |
| deny | `denied` |
| revoke | `denied` |

Deny and revoke are literally the same operation — there is no distinct
"revoked" state, and a revoked investor can request again.

## Known gaps

- **No notification of any kind.** `follow_service` emits no websocket event
  and sends no email. An entrepreneur discovers a pending request only by
  opening their home page and looking at the "Investor access" column. This is
  why there is no notifications bell — there is nothing to put in it yet.
- **`message` is never collected.** The API accepts a note with a follow
  request, but no UI asks for one, so it is always null.
- **`FollowRequestPanel.tsx` is dead code** — a complete, unused
  implementation of the accept/deny panel; `EntrepreneurHomePage` reimplements
  it inline. It would be the natural body of a notifications dropdown.
- **No `require_role` guards** on the follow routes in
  `api/routes/investors.py` — the module trusts the `X-Investor-Id` header,
  unlike `entrepreneurs.py`. Anyone who can reach the API can accept a follow
  on an entrepreneur's behalf.
