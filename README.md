# echeckin in-app announcements — feed

Per-year JSON files that back in-app announcements in the echeckin app
(iOS / Android / web). These files are normally generated automatically; they
can also be edited here directly when needed (see §6). Always validate before
committing.

- **Schema:** [`announcements.schema.json`](announcements.schema.json) (JSON Schema 2020-12)
- **Validator:** [`validate_announcements.py`](validate_announcements.py)
- **Example:** [`years/2026.json`](years/2026.json)

---

## 1. Hosting & paths

Feed files live under `years/`, one file per calendar year:

```
years/{year}.json   →   years/2026.json
```

GitHub Pages is published by the [`pages.yml`](.github/workflows/pages.yml)
Actions workflow, which validates the feed and then deploys the repo root on
every push to `main`. The repo name supplies the `/announcements/` URL segment
and the `years/` folder supplies the rest.

Setup (one-time): Settings → Pages → Build and deployment → **Source: GitHub
Actions**. The repo is **public**, so Pages publishes on any plan and the feed is
fetchable anonymously (the Pages URL and the raw URL both send CORS `*`).

Fallback (no Actions): Settings → Pages → Deploy from a branch → `main` / `/ (root)`
works too — the files already sit at root, so the `years/` URL is unchanged.

| | URL |
|---|---|
| Pages | `https://echeckin.github.io/announcements/years/{year}.json` |
| Raw   | `https://raw.githubusercontent.com/eCheckin/announcements/main/years/{year}.json` |

- Files are **append-only**. Add new announcements to the current year's file;
  never reuse or rewrite an existing `id`.
- Keep an **empty** previous-year file (`{ "schema": 1, "announcements": [] }`)
  so the app's request for last year gets a `200`, not a `404`.

## 2. How it works

The app fetches the **current and previous** year files on
launch / foreground (and on network reconnect), caches them for offline history,
and shows:

- **Pop-up** — the newest unseen, not-expired announcement targeting this
  platform, once. `severity:"high"` adds a reminder ~24h before `start`.
- **Badge & history** — an unread count and a per-row dot for unseen, not-expired
  items; a history list shows everything, newest first.
- **Force-update** — an announcement with `type:"update"` + `dismissible:false`
  becomes a non-dismissible gate. Use `match` to target specific app versions.

## 3. Field reference

Top level: `{ "schema": 1, "announcements": [ … ] }`

| Field | Required | Type | Notes |
|---|---|---|---|
| `id` | ✅ | string | Stable, unique per env. The seen/reminder key. **Never reuse or change.** |
| `type` | ✅ | string | `maintenance` \| `info` \| `news` \| `update` |
| `title` | ✅ | string | Default-language (Croatian) title. |
| `body` | ✅ | string | Default-language (Croatian) body. |
| `severity` | — | string | `high` \| `normal`. `high` enables the 24h-before-`start` reminder. |
| `start` | — | ISO date | Event start; drives the high-severity reminder. |
| `end` | — | ISO date | Once past, the item stops popping up / badging (history only). |
| `publishedAt` | — | ISO date | Sort key (newest first); falls back to `start`. |
| `dismissible` | — | bool | Default `true`. `false` + `type:update` = force-update gate. |
| `platforms` | — | string[] | `ios` \| `android` \| `web`. **Omit = all platforms.** |
| `action` | — | object | `{ "label": "...", "url": "https://..." }` — adds a button. |
| `match` | — | object | Force-update targeting (`type:update` only); `versions` / `minVersion` / `maxVersion` (semver). |
| `localized` | — | object | Per-language overrides keyed by two-letter code (`en`, `de`, `it`, …). |

`localized` example (any missing field falls back to the top-level value):

```json
"localized": {
  "en": { "title": "…", "body": "…", "actionLabel": "…", "actionUrl": "https://…" },
  "de": { "title": "…", "body": "…" }
}
```

## 4. Two footguns

1. **Strict dates.** Dates must be ISO-8601 **with a timezone and no fractional
   seconds**, e.g. `2026-06-14T02:00:00Z`. A value like `2026-06-14T02:00:00.000Z`
   can make the whole file fail to decode → the app shows **no** announcements.
2. **Typos are silent.** Unknown/misspelled keys (`dismissable`, `platfroms`) are
   ignored by the client. The schema and validator use `additionalProperties:false`
   to flag them.

Always validate before committing.

## 5. Validate before committing

```bash
python3 validate_announcements.py            # walk the whole repo
python3 validate_announcements.py years        # one folder
python3 validate_announcements.py years/2026.json
```

Exit `0` = good (warnings allowed), `1` = at least one error. Works with no
dependencies; `pip install jsonschema` additionally runs full schema validation.
CI ([`.github/workflows/validate.yml`](.github/workflows/validate.yml)) runs this
on every push and pull request.

## 6. Editing

Validate before every commit (§5). These files may also be updated automatically,
so coordinate before hand-editing — a manual change can later be reconciled or
replaced by the automated source of record.
