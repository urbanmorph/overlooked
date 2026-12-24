# Usage metrics

yellide counts how the site is used so that we can improve it. The counts are first-party, server-side and aggregate. This follows the mugilu pattern (`mugilu/apps/worker/src/metrics.ts`): aggregate counters in D1, no IP, no cookies, no per-user rows, no client-side beacon.

## How it works

- `functions/_middleware.js` runs after each response is ready. It gives the response back unchanged.
- `functions/lib/metrics.js` (`observe`) looks at the request and the response and returns a list of counters to add. `record` adds them to D1 in one batch, inside `waitUntil`, so the visitor does not wait for it.
- All counts come from requests that the site already makes. The site sends no extra request for metrics.
- If the `DB` binding is absent, nothing is counted. If D1 fails, the error is ignored. A metrics error never changes or delays a page or a `/data/` file.
- `site/_routes.json` keeps `/assets/*` and `/fonts/*` out of the Functions, so static files do not use Functions requests.

## What is stored

One table, `daily(day, dim, key, n)`: one counter per UTC day, per dimension, per key (`migrations/0001_metrics.sql`).

| dim | key | from |
|---|---|---|
| `class` | `human`, `llm` or `bot` | each HTML page request |
| `page` | page path, for example `/ledger` | human HTML page views |
| `country` | two-letter country code | `request.cf.country` |
| `device` | `mobile`, `tablet` or `desktop` | the user agent, read and then dropped |
| `ref` | referring host, for example `google.com` | the `Referer` header; host only, our own hosts dropped |
| `view` | `observed`, `identified` or `iucn` | `?view=` on the front page |
| `group` | group key, for example `birds` | `?group=` on the front page |
| `state` | LGD state code | `?state=` on the front page |
| `species` | GBIF key or Catalogue of Life ID | species page opens (`/species/<key>/<slug>`, or `/species?key=` before 11 Nov 2026) |
| `search` | first two letters of a search, for example `pa` | the search file the front page fetches (`layers/master/<m>/search/<p>.json`) |
| `group_open` | group index | the group file the front page fetches (`layers/master/<m>/g/<gi>.json`) |
| `inat_out` | shortlist group key, for example `true-bugs` | a link followed from the Shortlists page to iNaturalist (`/go/inat/<id>?g=<group>`, a 302 redirect by `functions/go/inat/[id].js`); the observation id is not stored |
| `mcp` | tool name, for example `list_species` | a tool call to the MCP server (`/mcp`, `functions/lib/mcp.js`); the arguments are not stored |
| `mode` | `website`, `api`, `download` or `mcp` | use by mode (below) |
| `mcp_client` | `monitor`, `claude-code`, `claude-ai`, `cursor`, `codex`, `chatgpt`, `windsurf`, `vscode`, `gemini`, `cline`, `zed`, `inspector` or `other` | an MCP `initialize` (below) |

Only page views with status 200 and an HTML body count, and the `/go/inat/` redirects with status 302. Prefetches, HEAD requests, errors and other files do not count, except as use by mode (below). Values that do not match a strict pattern (for example a long or strange `?group=`) are dropped, not stored.

Bots and AI crawlers add one `class` counter and nothing else (the same lists as mugilu), so the other counts show people. A page asked for with no `Sec-Fetch-*` header and no `Accept-Language` is a bot whatever browser its user agent names (since 23 Nov 2026): every current browser sends both, and scripts and headless browsers often send neither. A page asked for from a hosting network (cloud servers such as Alibaba, Tencent, Huawei, AWS, Google Cloud, Azure; `hostingNetwork` in `functions/lib/metrics.js`, by ASN and by the network's name, read from `request.cf` and never stored) is a bot too (since 24 Dec 2026). Cloudflare's own network is not one, because people use WARP as a VPN. A script on a cloud server that reads the API still counts as `mode` `api`.

### Use by mode (since 18 Nov 2026)

Every app counts its use by mode as daily totals, bots excluded. In yellide (`mode` dimension):

| key | one count for |
|---|---|
| `website` | each human page view (the same requests as `class` `human`) |
| `api` | a JSON file under `/data/` (status 200 or 304) read by anything but our own pages: a script, an agent, another site |
| `download` | a whole other file under `/data/` (status 200; for example a Parquet file) read by anything but our own pages. Range reads (206), such as DuckDB's, are parts of a file and are not counted |
| `mcp` | each tool call to `/mcp` (one per call, also inside a JSON-RPC batch) |

- The files our own pages fetch (`Sec-Fetch-Site: same-origin`, or our page as the `Referer` in browsers without Sec-Fetch headers) are the website and are not counted again as `api`; a person who follows a link to a file (a navigation) is counted.
- Bots here are crawlers, monitors, link previews and requests with no user agent (`isBot` in `functions/lib/metrics.js`). Scripts (curl, Python, Node, DuckDB) and AI clients acting for a person (Claude-User, ChatGPT-User) are use: that is how the API and MCP are read. So `api` and `mcp` count requests the `class` dimension calls `bot` or `llm`.
- `mcp_client`: one count per MCP `initialize` (bots excluded), by the client product read from `params.clientInfo.name` and mapped to a fixed list (`MCP_CLIENTS`); any other name is `other`. The name the client sent is read and dropped, never stored. The list is shared with ops and mugilu (agreed 23 Nov 2026; reference copy `ops-dashboard/worker/src/mcp-clients.js`), and the first match wins: `monitor` (uptime checks, probes, registries and directories such as mcpbeat or glama) comes first, whatever product word the name carries. A monitor's tool calls in the same request are not counted as `mode` `mcp`: they are not use. `monitor` and `codex` were added on 23 Nov 2026; before that, those names counted as `other` (or, for some probes, as the product they named).
- The `mcp` dimension (per tool) still counts every tool call, bots included, as before; `mode` `mcp` leaves bots out, so it can be lower.

## What is not stored

- Nothing about the caller: no IP address, no cookie, no user agent string, no name (not even the MCP client's name as sent; only its product from a fixed list), no session or user ID.
- No search text. Only the two-letter prefix that picks the search file. The rest of the text stays in the browser.
- No full referrer URL. Only the host.
- No observation id for a link to iNaturalist. Only the shortlist group.
- No arguments of an MCP call and no address of an API call beyond its mode.
- No rows per visit. Each dimension is a separate counter, so the table cannot say which country opened which species, or which search came from which page.

## Limits

- **Filters are not recorded.** The filters on the front page run in the browser and send no request, so the server cannot see them.
- `?view=`, `?group=` and `?state=` show the state when a front page loads (a shared link or a reload). Changes made on the page update the address with `history.replaceState` and send no request, so they are not counted. Groups opened on the page are counted through `group_open`.
- The browser caches `/data/` files for 5 minutes, and the page fetches each file once per page load. So `search` and `group_open` count at most one per prefix or group per page load, and fewer when the browser cache answers.
- A counter can be low for a day when D1 drops a write. The counts are approximate.
- **19 to 22 November 2026 are too high.** Human page views (`class` `human`, `mode` `website`, `page`, `device`, `country`, `species`) on those days include about 5,000 to 40,000 a day from a headless browser (Lightpanda), rising day by day and mostly `/species`, before it was counted as a bot (22 Nov). The rows are left as they are: a correction could only be a guess. 30-day totals include them until about 22 Dec 2026.
- **Up to 24 December 2026 the species and page counts are far too high.** A crawler on cloud servers in Singapore and China, with rotating Chrome versions and browser headers, opened 13,000 to 68,000 species pages a day as `human` (23 Dec: 68,097 species pages against 322 front-page views; Singapore 47,362, China 19,188, India 210). From 24 Dec 2026 requests from hosting networks count as `class` `bot` only. The old rows are left as they are.
- A refused write (for example "D1 DB is overloaded") leaves one line, `metrics: D1 write failed: <error>`, in the Pages function logs, with the error only.

## Retention

The counters hold no personal data, so they are kept. To delete old days, run:

```sh
npx wrangler d1 execute overlooked-metrics --remote --command "DELETE FROM daily WHERE day < date('now','-400 days')"
```

## Privacy paragraph (for PDGI.md)

> **Privacy.** No third-party analytics, no tracking scripts, no ad tech, no accounts and no personal data. The first-party usage counts we keep (to improve the site, not to sell) are aggregate and server-side: daily counters of page views, country, device class, referring host, species pages opened, groups opened, links followed to iNaturalist per shortlist group, the two-letter prefix of front-page searches, use by mode (website, API, download, MCP; bots excluded) and MCP tool calls by tool and by client product (such as Claude or Cursor, from a fixed list). We store nothing about the caller: no IP address, no cookies, no user agent, no names, no search text, no per-user or per-visit records, and the site sends no client-side beacon. Each count is kept separately, so no record links one visitor's country, searches and pages. Evidence: `functions/_middleware.js`, `functions/lib/metrics.js`, `migrations/`, this file.

## Set-up steps (for the lead; not done by the code)

The D1 database `overlooked-metrics` exists (account `6ba72cdd965276a57d19bf0aadc4d551`, id `44a6390d-8ac8-4ba8-a4a9-3d06294978e0`). Still to do:

### 1. Apply the migrations

Apply each file in `migrations/` in order (`0002_daily_dim_day.sql`, 24 Dec 2026: the index on `(dim, day, key)` that reads of recent days use).

With wrangler (no `wrangler.toml` is needed when the database is named):

```sh
set -a; . ./.env; set +a     # CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID; never echo them
npx wrangler d1 execute overlooked-metrics --remote --file migrations/0001_metrics.sql
npx wrangler d1 execute overlooked-metrics --remote --command "SELECT name FROM sqlite_master WHERE type='table'"
```

Or with the API:

```sh
python3 - <<'EOF' | curl -sS -X POST \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/d1/database/44a6390d-8ac8-4ba8-a4a9-3d06294978e0/query" \
  -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" -H "Content-Type: application/json" --data @-
import json; print(json.dumps({"sql": open("migrations/0001_metrics.sql").read()}))
EOF
```

### 2. Add the D1 binding `DB` to the Pages project, keeping `DATA`

The binding name is `DB`, as in geodata, mdshare and twelveswaras. The project is git-connected and has no `wrangler.toml`, so set the binding in the dashboard (Workers & Pages > overlooked-india > Settings > Bindings > Add > D1 database, name `DB`, database `overlooked-metrics`, for Production and for Preview) or with the API. Send the R2 binding again in the same request, so that it stays:

```sh
curl -sS -X PATCH "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/overlooked-india" \
  -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" -H "Content-Type: application/json" --data '{
  "deployment_configs": {
    "production": {
      "d1_databases": { "DB": { "id": "44a6390d-8ac8-4ba8-a4a9-3d06294978e0" } },
      "r2_buckets":   { "DATA": { "name": "'"$R2_BUCKET"'" } }
    },
    "preview": {
      "d1_databases": { "DB": { "id": "44a6390d-8ac8-4ba8-a4a9-3d06294978e0" } },
      "r2_buckets":   { "DATA": { "name": "'"$R2_BUCKET"'" } }
    }
  }
}' | python3 -c "import json,sys; r=json.load(sys.stdin); c=r['result']['deployment_configs']; print(r['success'], {e: sorted(list(c[e].get('d1_databases') or {}) + list(c[e].get('r2_buckets') or {})) for e in c})"
```

The last line prints only the binding names (expect `['DATA', 'DB']` for both). Bindings apply from the next deployment: push to `main` (or retry the latest deployment) after the change. Preview deployments write to the same database; to keep preview traffic out, bind a separate database for preview or leave preview without `DB`.

### 3. Turn on Web Analytics (RUM)

Workers & Pages > overlooked-india > Metrics > Web Analytics > Enable. This adds the Cloudflare beacon on the next deployment, like collect.bharatlas.com. This is Cloudflare Web Analytics (cookieless, no personal data); it is separate from the server-side counts above. Then put the GraphQL `siteTag` into `ops-dashboard/dashboard.py` (`APPS["overlooked"]["rum"]["tag"]`).

Note: the Web Analytics beacon is a client-side script. If the PDGI Privacy claim must say "no client-side beacon", do not turn it on, and rely on the server-side counts.

### Token permissions

The token in `.env` has R2 Storage Edit, Pages Edit and Account Settings Read. It cannot read D1 now (the D1 API answers 401). Add:

| Task | Permission |
|---|---|
| Apply the migration, delete old days | Account > D1 > Edit |
| Ops dashboard reads the counts | Account > D1 > Read (Edit includes it) |
| Add the binding to the Pages project | Account > Cloudflare Pages > Edit (already there) |
| Ops dashboard reads Web Analytics | Account > Account Analytics > Read (or set `CLOUDFLARE_ANALYTICS_TOKEN` in `.env`) |

Until the token has D1 Read, the ops dashboard falls back to geodata's token (same account).

## Tests

```sh
node --test tests/*.test.mjs
```
