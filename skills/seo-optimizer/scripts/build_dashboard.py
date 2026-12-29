"""Build <folder>/LANDSCAPE.html, a self-contained dashboard, from the database CSVs.

Usage: python -I build_dashboard.py <output folder> [--title "X competition landscape"]
Reads matrices/MASTER-competitors.csv, COVERAGE-firm-x-vertical.csv and, when present,
FEATURES-firm-x-capability.csv, TRUST.csv, TRAFFIC-APPS.csv, TRAFFIC-TRIANGULATED.csv, LINKS-AUTHORITY.csv, plus the top-30 table in
dimensions/threat-ranking-and-white-space.md (6 columns: rank | firm | threat | where | why | trend).
After building, validate: extract the <script> body and run `node --check`.
"""
import argparse, csv, datetime, html, io, json, os, re, sys

DEFAULT_TITLE = "Competition landscape"


def read_csv(folder, name):
    """The rows of a CSV as merge_rows.py writes it, or as Excel saves it: ";" or tab between cells, Windows-1252."""
    p = os.path.join(folder, name)
    if not os.path.exists(p):
        return []
    with open(p, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
        print(f"warn: {name} is not UTF-8; read as Windows-1252, check the accented letters", file=sys.stderr)
    m = re.match(r'\s*"?[\w .-]+"?\s*([,;\t])', text)  # what follows the first header name
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter=m.group(1) if m else ","))


def read_top(path):
    top = []
    if not os.path.exists(path):
        return top
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    for line in lines:
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) != 6:
            continue
        rank = re.sub(r"~~.*?~~", "", c[0]).replace("*", "").strip()  # re-ranked cells: "~~9~~ 8", "new 10"
        m = re.fullmatch(r"(?:new\s+)?(\d+)", rank)
        if m and int(m.group(1)) <= 30 and "Threat" not in c[2]:
            top.append({"rank": m.group(1), "_n": int(m.group(1)), "firm": c[1].replace("**", ""),
                        "threat": re.sub(r"~~.*?~~", "", c[2]).replace("**", "").strip(),
                        "where": c[3], "why": re.sub(r"\(`.*?\)\s*$", "", c[4]).strip(), "trend": c[5]})
    top.sort(key=lambda t: t.pop("_n"))
    return top


def script_json(data):
    """JSON that is safe inside <script>: no "<" (so no </script> or <!--) and no raw line separators."""
    s = json.dumps(data, ensure_ascii=False)
    return s.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def render(template, data, title):
    """Fill both placeholders in ONE pass, so text inserted for one is never scanned for the other:
    a data cell holding "__TITLE__" stays data, and a title with a quote never lands inside the JSON."""
    fill = {"/*__DATA__*/null": script_json(data), "__TITLE__": html.escape(title, quote=True)}
    return re.sub(r"/\*__DATA__\*/null|__TITLE__", lambda m: fill[m.group(0)], template)


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="build_dashboard.py", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(__doc__ or "").strip())
    p.add_argument("folder", help="the output folder that holds matrices/ (LANDSCAPE.html is written into it)")
    p.add_argument("--title", default=DEFAULT_TITLE, help=f'page title (default: "{DEFAULT_TITLE}")')
    args = p.parse_args(argv)
    D, M = args.folder, os.path.join(args.folder, "matrices")
    if not os.path.isdir(D):
        sys.exit(f"error: {D!r} is not a folder")

    master = read_csv(M, "MASTER-competitors.csv")
    features = read_csv(M, "FEATURES-firm-x-capability.csv")

    def link(slug):
        for sub in ("competitors", "international"):
            if slug and os.path.exists(os.path.join(D, sub, slug + ".md")):
                return f"{sub}/{slug}.md"
        return ""

    trust, traffic, tri = (read_csv(M, n) for n in ("TRUST.csv", "TRAFFIC-APPS.csv", "TRAFFIC-TRIANGULATED.csv"))
    for r in master + features + trust + traffic + tri:
        r["_link"] = link(r.get("slug"))

    def count(sub, cond=lambda f: True):
        d = os.path.join(D, sub)
        return len([f for f in os.listdir(d) if f.endswith(".md") and cond(f)]) if os.path.isdir(d) else 0

    top = read_top(os.path.join(D, "dimensions", "threat-ranking-and-white-space.md"))
    data = {"title": args.title, "date": datetime.date.today().isoformat(),
            "master": master, "coverage": read_csv(M, "COVERAGE-firm-x-vertical.csv"), "features": features,
            "trust": trust,
            "traffic": traffic,   # TRAFFIC-APPS.csv: apps & audience (optional)
            "tri": tri,           # TRAFFIC-TRIANGULATED.csv: graded traffic (optional)
            "links": read_csv(M, "LINKS-AUTHORITY.csv"),       # backlinks (optional)
            "top": top,
            "stats": {"profiles": count("competitors"), "intl": count("international", lambda f: not f.startswith("_")),
                      "supp": count("_supplements"), "rows": len(master)}}

    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "dashboard_template.html"), encoding="utf-8") as fh:
        tpl = fh.read()
    with open(os.path.join(D, "LANDSCAPE.html"), "w", encoding="utf-8") as fh:
        fh.write(render(tpl, data, args.title))
    print("ok", data["stats"], "top", len(top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
