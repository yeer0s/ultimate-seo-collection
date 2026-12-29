# Changelog

All notable changes to the Ultimate SEO Collection. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Sources
- Removed five dead or redirected links from the practitioner digests; one claim now cites Google's
  core-updates page. IndexNow participants re-read from indexnow.org (2026-12-29). Dropped one citation
  of files this pack does not ship.
- Pointed two claims at pages that support them and dropped a visit threshold with no source left.

### Fixed
- `merge_rows.py`: `_method/verticals.json` may be a list or `{"verticals": [...], "aliases": {...}}`;
  verticals match on whole words (`credit_card` no longer marks `car`); a hand-corrected cell such as
  `insurance (corrected)` keeps its coverage mark; a duplicate firm keeps the fuller row, takes the
  other row's values for its blank cells and lists conflicting values under `issues`; a row with a
  name but no slug gets the name as its slug; a missing `matrices/` folder and `--help` print a message.
- Dashboard: reads the column names documented in `competitive-landscape-templates.md` §E and §F
  (older names still work); `500k` sorts below `2.5M`; the filter matches only what a table shows;
  the first tab is never empty; headers sort from the keyboard and carry `aria-sort`; search boxes
  are labelled; text-on-colour contrast is at least 4.5:1.
- `build_dashboard.py`: a title with a quote, a cell holding `__TITLE__` and unusual CSV header names
  no longer break the page; missing arguments print usage.
- `gsc_bigquery.sql`: all three queries exclude anonymized queries (`NOT is_anonymized_query`).
- `autocomplete_expand.py`: standard library only (no `requests`); a response of the wrong shape is
  skipped with a warning; new `--max-requests` (default 10000); Ctrl-C prints what was found.
- `merge_rows.py`, existing folders: with no usable row it stops and leaves MASTER as it is; corrections
  survive in a MASTER with blank slugs, older column names or `Corrected` with a capital; a corrected value
  wins a conflict between two rows of one firm; a `;` inside a correction tag no longer splits the cell.
  Firms and corrected cells that a merge drops, and verticals that match no key, are listed under `issues`.
- `merge_rows.py` and `build_dashboard.py` read CSVs saved from Excel (`;` between cells, Windows-1252).
- Dashboard: `~~4~~ → 3 [corrected …]` is shown and sorted as `3`; `n/a` and `unknown` sort below the
  numbers in both directions; columns left out of a table are named under it; the "PT profiles" label and
  the fixed Common Crawl date are gone.
- `autocomplete_expand.py`: exits with code 1 and says so when every request failed.
- The SQL copy in `keyword-research-1.md` also excludes anonymized queries.
- Nine pointers that named the wrong half of a split file; evals E12 and E16 required the wrong half;
  route row EP5 now says what each of the nine spam-playbook files holds.
- Wrong cross-references, the router's missing rows (EP4, EP5, EV6; no ST4), the 9-label list, eval
  E04 and five placeholder eval paths, and pointers to skills that are not part of this collection.

### Added
- `competitive-landscape-templates.md` §I: the columns of `matrices/LINKS-AUTHORITY.csv`.
- `tests/test_scripts.py`, `tests/check_pack.py` and a GitHub Actions workflow that runs both.

## [1.1.0] — 2026-10-15

### Added
- **Competitive-landscape research protocol** in `seo-optimizer` (route row OP3). A repeatable,
  multi-agent study of every competitor in a market: pinned inputs, discovery by cluster,
  gap-closing and fact-check rounds at primary sources, real-browser checks of regulator registers,
  search / traffic / backlink / paid-media / AI-citation dimensions, and a saturation stop rule.
  Output contract: one profile per firm, vertical and dimension files, CSV matrices, sources, gaps,
  a two-page snapshot and a self-contained HTML dashboard.
  - `references/competitive-landscape-research.md` — the protocol (phases P0–P10, operating rules,
    output design, dimension checklist, safety rules, hand-offs to the seo- subskills).
  - `references/competitive-landscape-agent-prompts.md`, `-templates.md`, `-methods.md`,
    `-market-pack-example.md` — opened only for the phase that needs them.
  - `scripts/merge_rows.py` and `scripts/build_dashboard.py` + `scripts/dashboard_template.html`
    (Python standard library, no network calls).
- Eval case **E33** and routing probe **R17** for the new route.

### Changed
- `seo-optimizer` description and router: competitor and landscape questions now route to OP3.
- Research findings keep their own claim tags inside the study pack and take the collection's
  evidence labels when they become SEO recommendations; a competitor's traffic-panel figure is
  `[vendor]` and is never forecast onto your own site.

## [1.0.1] — 2026-10-14

### Changed
- Practitioner evidence now cites anonymised sources only.

## [1.0.0] — 2026-10

### Added
- First public release: eight skills (router + seven specialists), engine policy pages for
  11 search and AI engines, the 87-play spam-defence catalogue, and a 32-case eval set.
