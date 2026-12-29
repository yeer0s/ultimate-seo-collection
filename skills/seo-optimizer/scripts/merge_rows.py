"""Merge matrices/rows-*.jsonl into MASTER-competitors.csv + COVERAGE-firm-x-vertical.csv.

Usage: python -I merge_rows.py <output folder>

Verticals come from <folder>/_method/verticals.json when it exists. Two forms are accepted:
  ["energy", "car", "credit_card"]                                  a list of keys
  {"verticals": ["energy", "car"], "aliases": {"auto": "car"}}      keys plus optional aliases
Without that file the keys found in the rows are used.
A row's vertical is matched to a key on whole words: "car insurance" marks `car`, "credit_card" does not.
Cells already in MASTER that carry a "corrected" tag are kept (hand corrections survive a re-merge);
the tag itself, e.g. "insurance (corrected)", is ignored when the coverage marks are computed.
A MASTER saved from Excel with ";" between the cells, or as Windows-1252, is read too.
A firm that appears in two files keeps its fuller row, takes the other row's values for its blank cells,
and every cell where the two rows disagree is listed under "issues"; a corrected value wins over one that is not.
Also listed under "issues": verticals that match no key, and what a re-merge drops from the old MASTER.
When no row can be used, nothing is written.
"""
import argparse, collections, csv, glob, io, json, os, re, sys

KEYS = ["slug", "name", "url", "country", "type", "archetype", "verticals", "regulatory",
        "business_model", "monetization", "owner_group", "founded", "employees", "revenue_eur",
        "revenue_year", "traffic_monthly_est", "traffic_source", "trustpilot", "complaint_index",
        "app_rating", "gated_results", "threat_to_subject", "threat_reason", "last_verified", "cluster"]
RENAME = {"portal_queixa": "complaint_index"}  # legacy field names; any "threat_to_<name>" maps to threat_to_subject

_STRUCK = re.compile(r"~~.*?~~\s*(?:→|->)?")            # "~~old~~ → new": the struck value is not data
_TAG = re.compile(r"[(\[]\s*corrected[^)\]]*[)\]]", re.I)  # "(corrected)", "[corrected 2026-10-01: file]"
_WORD = re.compile(r"[^\W_]+")
_CORRECTED = re.compile(r"\bcorrected\b", re.I)
_FIRST_DELIMITER = re.compile(r'\s*"?[\w .-]+"?\s*([,;\t])')  # what follows the first header name


def blank(v):
    return v is None or v == "" or v == []


def is_corrected(v):
    return not blank(v) and bool(_CORRECTED.search(str(v)))


def canonical(column):
    """The schema name of a column that an older pack may have named differently."""
    return "threat_to_subject" if column.startswith("threat_to_") else RENAME.get(column, column)


def read_table(path):
    """(rows, note) of a CSV as we write it, or as Excel saves it: ";" or tab between cells, Windows-1252."""
    with open(path, "rb") as fh:
        raw = fh.read()
    note = ""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
        note = f"{path} is not UTF-8; read as Windows-1252, check the accented letters"
    m = _FIRST_DELIMITER.match(text)
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter=m.group(1) if m else ",")), note


def untag(v):
    """A cell value without its correction markup."""
    return " ".join(_TAG.sub(" ", _STRUCK.sub(" ", str(v))).split())


def words(s):
    return _WORD.findall(str(s).lower())


def has_words(hay, needle):
    n = len(needle)
    return n > 0 and any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def as_list(v):
    """A verticals cell as clean lower-case items: a JSON list, or a kept "a; b (corrected)" string."""
    if blank(v):
        return []
    items = v if isinstance(v, (list, tuple)) else untag(v).split(";")  # untag first: a tag may hold a ";"
    return [x for x in (untag(i).lower() for i in items if i is not None) if x]


def load_config(path):
    """Return (vertical keys, aliases) from _method/verticals.json; ([], {}) when the file is absent."""
    if not os.path.exists(path):
        return [], {}
    try:
        with open(path, encoding="utf-8-sig") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError) as e:
        sys.exit(f"error: cannot read {path}: {e}")
    if isinstance(cfg, list):
        verts, aliases = cfg, {}
    elif isinstance(cfg, dict):
        verts, aliases = cfg.get("verticals") or [], cfg.get("aliases") or {}
    else:
        verts = aliases = None
    if not isinstance(verts, list) or not isinstance(aliases, dict):
        sys.exit(f"error: {path} must be a list of vertical keys, or an object "
                 '{"verticals": [...], "aliases": {...}}')
    seen, keys = set(), []
    for v in verts:
        v = str(v).strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            keys.append(v)
    return keys, {str(k).lower().strip(): str(v).strip() for k, v in aliases.items()}


def norm_verts(value, verts, alias):
    """The set of vertical keys a verticals cell marks. With no keys yet, the cleaned items themselves."""
    out = set()
    for x in as_list(value):
        x = alias.get(x, x)
        if not verts:
            out.add(x)
            continue
        xw = words(x)
        for k in verts:
            if x.lower() == k.lower() or has_words(xw, words(k)):
                out.add(k)
    return out


def merge_duplicate(slug, old, new, issues):
    """Keep the fuller of two rows for one firm, fill its blanks from the other, report conflicts.
    A cell tagged "corrected" wins its conflict whichever row holds it."""
    filled = lambda d: sum(not blank(v) for v in d.values())
    keep, other = (new, old) if filled(new) > filled(old) else (old, new)
    issues.append(f"duplicate slug {slug}: {old['cluster']} vs {new['cluster']} (kept {keep['cluster']})")
    for k, v in other.items():
        if k == "cluster" or blank(v):
            continue
        if blank(keep.get(k)):
            keep[k] = v
        elif keep[k] != v:
            kept, dropped = (keep[k], keep["cluster"]), (v, other["cluster"])
            if is_corrected(v) and not is_corrected(keep[k]):
                kept, dropped = dropped, kept
                keep[k] = v
            issues.append(f"conflict {slug}.{k}: kept {kept[0]!r} ({kept[1]}), dropped {dropped[0]!r} ({dropped[1]})")
    return keep


def keep_corrections(rows, previous, issues):
    """Copy the hand-corrected cells of the old MASTER into the new rows; report whatever has no place there."""
    names = collections.Counter(str(r.get("name") or "").strip() for r in rows.values())
    by_name = {str(r.get("name") or "").strip(): r for r in rows.values()}
    for line in previous:
        old = {}
        for k, v in line.items():
            if k and isinstance(v, str) and blank(old.get(canonical(k))):
                old[canonical(k)] = v
        slug, name = untag(old.get("slug") or ""), untag(old.get("name") or "")
        r = rows.get(slug)
        # A row without a slug was written with a blank slug, or with its name as the slug: match it by name.
        if r is None and name and slug in ("", name) and names[name] == 1:
            r = by_name[name]
        corrected = {k: v for k, v in old.items() if is_corrected(v)}
        if r is None:
            if slug or name:
                lost = "".join(f"; corrected {k}: {v!r}" for k, v in corrected.items())
                issues.append(f"{slug or name}: in the old MASTER but in no rows file; dropped{lost}")
            continue
        for k, v in corrected.items():
            if k not in KEYS:
                issues.append(f"{r['slug']}: column {k!r} is not in the schema; dropped corrected value {v!r}")
            elif k != "slug" and not is_corrected(cell(r.get(k))):
                r[k] = v


def cell(v):
    return "; ".join(map(str, v)) if isinstance(v, list) else v


def threat(r):
    try:
        return -float(untag(r.get("threat_to_subject") or 0))
    except (TypeError, ValueError):
        return 0


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="merge_rows.py", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(__doc__ or "").strip())
    p.add_argument("folder", help="the output folder; it must hold matrices/rows-<cluster>.jsonl")
    p.add_argument("--subject", help=argparse.SUPPRESS)  # accepted and ignored: older prompts passed it
    args = p.parse_args(argv)
    D = args.folder
    for stream in (sys.stdout, sys.stderr):  # a cp1252 console must not crash on a firm name
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    mdir = os.path.join(D, "matrices")
    if not os.path.isdir(mdir):
        sys.exit(f"error: no matrices/ folder in {D!r}; expected {mdir} holding rows-<cluster>.jsonl files")
    files = sorted(glob.glob(os.path.join(mdir, "rows-*.jsonl")))
    if not files:
        sys.exit(f"error: no rows-*.jsonl files in {mdir}; nothing to merge, nothing written")

    verts, alias = load_config(os.path.join(D, "_method", "verticals.json"))

    rows, issues = {}, []
    for f in files:
        cluster = os.path.basename(f)[5:-6]
        with open(f, encoding="utf-8-sig") as fh:
            for i, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception as e:
                    issues.append(f"{f}:{i}: {e}")
                    continue
                if not isinstance(r, dict):
                    issues.append(f"{f}:{i}: not a JSON object; skipped")
                    continue
                for k in [k for k in r if k.startswith("threat_to_") and k != "threat_to_subject"]:
                    r.setdefault("threat_to_subject", r.pop(k))
                for old, new in RENAME.items():
                    if old in r and new not in r:
                        r[new] = r.pop(old)
                r["cluster"] = cluster
                if blank(r.get("slug")):
                    if blank(r.get("name")):
                        issues.append(f"{f}:{i}: row has neither slug nor name; skipped")
                        continue
                    r["slug"] = r["name"]  # MASTER then carries a key, so later corrections match
                slug = r["slug"] = str(r["slug"]).strip()
                rows[slug] = merge_duplicate(slug, rows[slug], r, issues) if slug in rows else r

    if not rows:  # do not replace a good MASTER with an empty one
        sys.exit("\n  ".join([f"error: no usable row in {mdir}; nothing written"] + issues))

    mp = os.path.join(mdir, "MASTER-competitors.csv")
    if os.path.exists(mp):
        previous, note = read_table(mp)
        if note:
            issues.append(note)
        if previous and not {"slug", "name"} & set(previous[0]):
            sys.exit(f"error: {mp} has no slug or name column, so its corrections cannot be matched; "
                     "nothing written. Fix its header row or move the file away")
        keep_corrections(rows, previous, issues)

    # Headers are computed only now, so a vertical that exists only in a hand-corrected cell gets a column.
    if not verts:
        verts = sorted({x for r in rows.values() for x in norm_verts(r.get("verticals"), [], alias)})
    else:
        unmatched = collections.Counter(x for r in rows.values() for x in as_list(r.get("verticals"))
                                        if not norm_verts([x], verts, alias))
        for x, n in sorted(unmatched.items()):
            issues.append(f"vertical {x!r} ({n} firm{'s' if n > 1 else ''}) matches no key or alias in "
                          "verticals.json; it has no mark in COVERAGE")

    ordered = sorted(rows.values(), key=lambda r: (threat(r), r["slug"]))
    with open(mp, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(KEYS)
        for r in ordered:
            w.writerow([cell(r.get(k)) for k in KEYS])

    with open(os.path.join(mdir, "COVERAGE-firm-x-vertical.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["slug", "name", "threat"] + verts)
        for r in ordered:
            vs = norm_verts(r.get("verticals"), verts, alias)
            w.writerow([r.get("slug"), r.get("name"), r.get("threat_to_subject")] + ["X" if v in vs else "" for v in verts])

    print("firms:", len(rows), dict(collections.Counter(r["cluster"] for r in rows.values())))
    print("issues:", len(issues))
    for b in issues:
        print(" ", b)
    return 0


if __name__ == "__main__":
    sys.exit(main())
