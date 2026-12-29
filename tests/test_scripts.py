#!/usr/bin/env python3
"""Tests for the scripts shipped in the skills. Standard library only; every test works in a temporary folder.

Run:  python -I tests/test_scripts.py -v

The merge and dashboard scripts are run as a user runs them (a subprocess with a folder argument).
The dashboard page is exercised with `node tests/dashboard_harness.js` when node is installed; those
tests are skipped without it. `autocomplete_expand.py` is loaded with the network replaced by a stub:
no test makes a real request.
"""
import ast
import contextlib
import csv
import html as html_lib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.parse
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SO = os.path.join(ROOT, "skills", "seo-optimizer")
MERGE = os.path.join(SO, "scripts", "merge_rows.py")
BUILD = os.path.join(SO, "scripts", "build_dashboard.py")
TEMPLATE = os.path.join(SO, "scripts", "dashboard_template.html")
TEMPLATES_MD = os.path.join(SO, "references", "competitive-landscape-templates.md")
AUTOCOMPLETE = os.path.join(ROOT, "skills", "seo-content", "scripts", "autocomplete_expand.py")
GSC_SQL = os.path.join(ROOT, "skills", "seo-content", "scripts", "gsc_bigquery.sql")
HARNESS = os.path.join(ROOT, "tests", "dashboard_harness.js")
NODE = shutil.which("node")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def run_script(script, *args):
    return subprocess.run([sys.executable, "-I", script, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)


def write_csv(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def write_excel_csv(path, header, rows, encoding):
    """A CSV as Excel saves it where the comma is the decimal sign: ";" between the cells."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding=encoding) as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(header)
        w.writerows(rows)


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def csv_header(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return next(csv.reader(fh))


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def folder(self, name):
        p = os.path.join(self.tmp, name)
        os.makedirs(p, exist_ok=True)
        return p


# --------------------------------------------------------------------------- merge_rows.py (N2, X1)

class MergeRows(TempDirCase):
    def pack(self, name, clusters, verticals=None, master=None):
        """A pack folder: clusters = {cluster: [row, ...]}, verticals = content of _method/verticals.json,
        master = (header, rows) of a MASTER-competitors.csv left by an earlier merge."""
        d = self.folder(name)
        os.makedirs(os.path.join(d, "matrices"), exist_ok=True)
        for cluster, rows in clusters.items():
            with open(os.path.join(d, "matrices", f"rows-{cluster}.jsonl"), "w", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        if verticals is not None:
            os.makedirs(os.path.join(d, "_method"), exist_ok=True)
            with open(os.path.join(d, "_method", "verticals.json"), "w", encoding="utf-8") as fh:
                json.dump(verticals, fh)
        if master is not None:
            write_csv(os.path.join(d, "matrices", "MASTER-competitors.csv"), *master)
        return d

    def merge(self, d):
        res = run_script(MERGE, d)
        self.assertEqual(res.returncode, 0, f"merge_rows.py failed:\n{res.stdout}\n{res.stderr}")
        return res

    def coverage(self, d):
        path = os.path.join(d, "matrices", "COVERAGE-firm-x-vertical.csv")
        return csv_header(path), {r["slug"]: r for r in read_csv(path)}

    def master(self, d):
        return read_csv(os.path.join(d, "matrices", "MASTER-competitors.csv"))

    def test_verticals_json_as_a_list(self):
        d = self.pack("list", {"main": [{"slug": "a", "name": "A", "verticals": ["energy"]}]},
                      verticals=["energy", "car"])
        self.merge(d)
        header, rows = self.coverage(d)
        self.assertEqual(header, ["slug", "name", "threat", "energy", "car"])
        self.assertEqual((rows["a"]["energy"], rows["a"]["car"]), ("X", ""))

    def test_verticals_match_whole_words_and_aliases(self):
        d = self.pack("tokens", {"main": [
            {"slug": "a", "name": "A", "verticals": ["car insurance"]},
            {"slug": "b", "name": "B", "verticals": ["credit_card"]},
            {"slug": "c", "name": "C", "verticals": ["Auto"]},
        ]}, verticals={"verticals": ["car", "credit_card"], "aliases": {"auto": "car"}})
        self.merge(d)
        header, rows = self.coverage(d)
        self.assertEqual(header[3:], ["car", "credit_card"])
        self.assertEqual((rows["a"]["car"], rows["a"]["credit_card"]), ("X", ""), "'car insurance' gives car")
        self.assertEqual((rows["b"]["car"], rows["b"]["credit_card"]), ("", "X"), "'credit_card' must not give car")
        self.assertEqual(rows["c"]["car"], "X", "the alias auto -> car applies")

    def test_hand_corrected_cell_keeps_coverage_with_verticals_json(self):
        d = self.pack("corrected-cfg", {"main": [{"slug": "a", "name": "A", "verticals": ["energy"]}]},
                      verticals=["energy", "insurance"],
                      master=(["slug", "name", "verticals"], [["a", "A", "insurance (corrected)"]]))
        self.merge(d)
        kept = {r["slug"]: r for r in self.master(d)}["a"]["verticals"]
        self.assertEqual(kept, "insurance (corrected)", "the hand correction survives the re-merge")
        _, rows = self.coverage(d)
        self.assertEqual((rows["a"]["energy"], rows["a"]["insurance"]), ("", "X"),
                         "the corrected cell, not the jsonl value, decides the coverage mark")

    def test_hand_corrected_cell_keeps_coverage_without_verticals_json(self):
        d = self.pack("corrected-nocfg", {"main": [
            {"slug": "a", "name": "A", "verticals": ["energy"]},
            {"slug": "b", "name": "B", "verticals": ["telecom"]},
        ]}, master=(["slug", "name", "verticals"], [["a", "A", "insurance (corrected); telecom"]]))
        self.merge(d)
        header, rows = self.coverage(d)
        self.assertEqual(header, ["slug", "name", "threat", "insurance", "telecom"],
                         "headers come from the cells as they stand after the MASTER merge, without the tag")
        self.assertEqual((rows["a"]["insurance"], rows["a"]["telecom"]), ("X", "X"))
        self.assertEqual((rows["b"]["insurance"], rows["b"]["telecom"]), ("", "X"))

    def test_duplicate_firm_keeps_fuller_row_fills_blanks_reports_conflicts(self):
        full = {"slug": "dup", "name": "Dup", "url": "https://a.example", "country": "PT",
                "founded": "2001", "type": "broker"}
        sparse = {"slug": "dup", "name": "Dup", "country": "ES", "employees": "50"}
        for name, clusters in (("fuller-first", {"alpha": [full], "beta": [sparse]}),
                               ("fuller-second", {"alpha": [sparse], "beta": [full]})):
            with self.subTest(order=name):
                d = self.pack(name, clusters)
                res = self.merge(d)
                rows = self.master(d)
                self.assertEqual(len(rows), 1)
                row = rows[0]
                self.assertEqual(row["url"], "https://a.example")
                self.assertEqual(row["country"], "PT", "the fuller row's value wins a conflict")
                self.assertEqual(row["employees"], "50", "a blank in the fuller row is filled from the other row")
                conflicts = [l for l in res.stdout.splitlines() if "conflict" in l.lower() and "country" in l]
                self.assertTrue(conflicts, f"the country conflict is reported under issues:\n{res.stdout}")
                self.assertIn("PT", conflicts[0])
                self.assertIn("ES", conflicts[0])

    def test_null_slug_takes_the_name_so_later_corrections_match(self):
        d = self.pack("nullslug", {"main": [
            {"slug": None, "name": "Zeta Co", "threat_to_subject": 3},
            {"slug": "alpha", "name": "Alpha", "threat_to_subject": 3},
        ]})
        self.merge(d)
        path = os.path.join(d, "matrices", "MASTER-competitors.csv")
        header, rows = csv_header(path), self.master(d)
        zeta = [r for r in rows if r["name"] == "Zeta Co"]
        self.assertEqual(len(zeta), 1)
        self.assertEqual(zeta[0]["slug"], "Zeta Co", "the name is written into the empty slug")
        zeta[0]["url"] = "https://z.example (corrected)"
        write_csv(path, header, [[r.get(k, "") for k in header] for r in rows])
        self.merge(d)
        again = [r for r in self.master(d) if r["name"] == "Zeta Co"][0]
        self.assertEqual(again["url"], "https://z.example (corrected)", "the correction is matched on the next merge")

    def test_no_usable_row_leaves_the_old_master_untouched(self):
        d = self.pack("norows", {"main": []}, master=(["slug", "name", "url"], [["a", "A", "https://a.example (corrected)"]]))
        with open(os.path.join(d, "matrices", "rows-main.jsonl"), "w", encoding="utf-8") as fh:
            fh.write('\n{"slug": "a", "name": \n')  # a write that was cut off
        path = os.path.join(d, "matrices", "MASTER-competitors.csv")
        before = read(path)
        res = run_script(MERGE, d)
        self.assertNotIn("Traceback", res.stderr)
        self.assertNotEqual(res.returncode, 0, "nothing was merged, so this is not a success")
        self.assertIn("rows-main.jsonl:2", res.stderr, "the bad line is named")
        self.assertEqual(read(path), before, "a good MASTER is not replaced by an empty one")

    def test_corrections_in_an_older_master_are_kept(self):
        # blank slug, older column names and a capital C: all written by earlier versions or by hand
        d = self.pack("oldmaster", {"main": [
            {"slug": None, "name": "Zeta Co", "threat_to_subject": 3, "url": "https://old.example"}]},
            master=(["slug", "name", "portal_queixa", "threat_to_acme", "url"],
                    [["", "Zeta Co", "80 (corrected)", "5 (corrected)", "https://z.example (Corrected)"]]))
        self.merge(d)
        row = self.master(d)[0]
        self.assertEqual(row["url"], "https://z.example (Corrected)")
        self.assertEqual(row["complaint_index"], "80 (corrected)")
        self.assertEqual(row["threat_to_subject"], "5 (corrected)")

    def test_what_a_merge_drops_from_the_old_master_is_reported(self):
        d = self.pack("dropped", {"main": [{"slug": "a", "name": "A"}]}, master=(
            ["slug", "name", "url", "my_note"],
            [["a", "A", "", "call them (corrected)"], ["gone", "Gone", "https://g.example (corrected)", ""]]))
        issues = self.merge(d).stdout
        self.assertIn("gone", issues, "a firm that left the rows files is named")
        self.assertIn("https://g.example (corrected)", issues, "its hand correction is printed, not lost")
        self.assertIn("call them (corrected)", issues, "a correction in a column outside the schema is printed")

    def test_corrected_value_wins_a_duplicate_conflict(self):
        full = {"slug": "dup", "name": "Dup", "url": "https://a.example", "country": "PT", "founded": "2001"}
        fixed = {"slug": "dup", "country": "~~PT~~ → ES [corrected 2026-10-01: register.md]"}
        for name, clusters in (("first", {"alpha": [full], "beta": [fixed]}),
                               ("second", {"alpha": [fixed], "beta": [full]})):
            with self.subTest(order=name):
                d = self.pack("corrected-dup-" + name, clusters)
                out = self.merge(d).stdout
                row = self.master(d)[0]
                self.assertEqual(row["country"], fixed["country"], "a verified correction beats the fuller row")
                self.assertEqual(row["founded"], "2001")
                self.assertTrue([l for l in out.splitlines() if "conflict" in l and "country" in l], out)

    def test_semicolon_inside_a_correction_tag_is_not_a_separator(self):
        d = self.pack("tag", {"main": [{"slug": "a", "name": "A", "verticals": ["energy"]}]}, master=(
            ["slug", "name", "verticals"], [["a", "A", "insurance [corrected 2026-10-01: a.md; b.md]; telecom"]]))
        self.merge(d)
        header, rows = self.coverage(d)
        self.assertEqual(header, ["slug", "name", "threat", "insurance", "telecom"])
        self.assertEqual((rows["a"]["insurance"], rows["a"]["telecom"]), ("X", "X"))

    def test_master_saved_from_excel_keeps_its_corrections(self):
        for encoding in ("utf-8-sig", "cp1252"):
            with self.subTest(encoding=encoding):
                d = self.pack("excel-" + encoding, {"main": [{"slug": "a", "name": "A", "owner_group": "X"}]})
                path = os.path.join(d, "matrices", "MASTER-competitors.csv")
                write_excel_csv(path, ["slug", "name", "owner_group"], [["a", "A", "Associação (corrected)"]], encoding)
                self.merge(d)
                self.assertEqual(self.master(d)[0]["owner_group"], "Associação (corrected)")
                self.assertEqual(csv_header(path)[:3], ["slug", "name", "url"], "MASTER is written with commas as before")

    def test_vertical_that_matches_no_key_is_reported(self):
        d = self.pack("nokey", {"main": [{"slug": "a", "name": "A", "verticals": ["electricity", "car"]}]},
                      verticals=["energy", "car"])
        out = self.merge(d).stdout
        self.assertIn("electricity", out, "a blank COVERAGE cell must not hide an unknown vertical name")
        self.assertNotIn("'car'", out)

    def test_missing_matrices_folder_exits_with_a_message(self):
        d = self.folder("empty")
        res = run_script(MERGE, d)
        self.assertNotEqual(res.returncode, 0)
        self.assertNotIn("Traceback", res.stderr)
        self.assertIn("matrices", res.stderr + res.stdout)

    def test_help_exits_cleanly_and_names_verticals_json(self):
        res = run_script(MERGE, "--help")
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("verticals.json", res.stdout)


# --------------------------------------------------------------------------- build_dashboard.py (N3)

MASTER_HEADER = ["slug", "name", "threat_to_subject", "type", "archetype", "verticals", "regulatory",
                 "business_model", "traffic_monthly_est", "cluster"]


def master_row(slug, name, traffic="", threat="3"):
    return [slug, name, threat, "comparator", "aggregator", "energy", "none", "commission", traffic, "main"]


class DashboardCase(TempDirCase):
    def pack(self, name, master=None, files=None):
        d = self.folder(name)
        rows = master if master is not None else [master_row("alpha", "Alpha"), master_row("beta", "Beta")]
        write_csv(os.path.join(d, "matrices", "MASTER-competitors.csv"), MASTER_HEADER, rows)
        for fname, (header, frows) in (files or {}).items():
            write_csv(os.path.join(d, "matrices", fname), header, frows)
        return d

    def build(self, d, *args):
        res = run_script(BUILD, d, *args)
        self.assertEqual(res.returncode, 0, f"build_dashboard.py failed:\n{res.stdout}\n{res.stderr}")
        return read(os.path.join(d, "LANDSCAPE.html"))

    def drive(self, d, actions=None):
        """Build the page, run its script under node, return what it drew."""
        self.build(d)
        cmd = [NODE, HARNESS, os.path.join(d, "LANDSCAPE.html")]
        if actions:
            apath = os.path.join(d, "actions.json")
            with open(apath, "w", encoding="utf-8") as fh:
                json.dump(actions, fh)
            cmd.append(apath)
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        try:
            out = json.loads(res.stdout)
        except ValueError:
            self.fail(f"harness printed no JSON:\n{res.stdout}\n{res.stderr}")
        if "error" in out:
            self.fail(f"the dashboard script failed: {out['error']}")
        return out


class BuildDashboard(DashboardCase):
    def test_no_arguments_prints_usage(self):
        res = run_script(BUILD)
        self.assertNotIn("Traceback", res.stderr)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("usage", (res.stderr + res.stdout).lower())

    def test_trailing_title_flag_prints_usage(self):
        res = run_script(BUILD, self.pack("trailing"), "--title")
        self.assertNotIn("Traceback", res.stderr)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("--title", res.stderr + res.stdout)

    def test_title_with_quote_and_cell_with_placeholder(self):
        title = 'Bob\'s "Best" <Landscape> & co'
        d = self.pack("title", master=[master_row("alpha", "__TITLE__ Ltd")])
        page = self.build(d, "--title", title)
        m = re.search(r"^const DATA=(.*);$", page, re.M)
        self.assertIsNotNone(m, "the page has a `const DATA=...;` line")
        try:
            data = json.loads(m.group(1))
        except ValueError as e:
            self.fail(f"the data in the page is not valid JSON any more: {e}")
        self.assertEqual(data["master"][0]["name"], "__TITLE__ Ltd", "a data cell is not treated as a placeholder")
        self.assertEqual(data["title"], title)
        shown = re.search(r"<title>(.*?)</title>", page, re.S).group(1)
        self.assertNotIn("<Landscape>", shown)
        self.assertEqual(html_lib.unescape(shown), title)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_csv_header_names_are_escaped(self):
        evil = 'v"><img src=x onerror=alert(1)>'
        d = self.pack("header", files={"COVERAGE-firm-x-vertical.csv": (
            ["slug", "name", "threat", evil], [["alpha", "Alpha", "3", "X"]])})
        out = self.drive(d)
        table = out["start"]["tables"]["t-cov"]
        self.assertNotIn("<img", table["html"], "a CSV header name must not become markup")
        self.assertIn(evil, table["headers"], "the header text is still shown, escaped")


# --------------------------------------------------------------------------- dashboard_template.html (N1, N6, N7)

def template_parts():
    page = read(TEMPLATE)
    css = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    script = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
    return page, css, script


def documented_columns():
    """Column names printed in templates.md: §E (TRUST) as one list, §F (TRAFFIC) as one list per code block."""
    text = read(TEMPLATES_MD)
    e = re.search(r"^## E\. .*?(?=^## F\. )", text, re.S | re.M).group(0)
    f = re.search(r"^## F\. .*?(?=^---\s*$|^## G\. )", text, re.S | re.M).group(0)

    def blocks(section):
        out = []
        for block in re.findall(r"```[^\n]*\n(.*?)```", section, re.S):
            names = [re.sub(r"\s*\(.*?\)", "", t).strip() for t in block.replace("\n", " ").split(",")]
            out.append([n for n in names if n])
        return out

    return blocks(e)[0], blocks(f), f


class DashboardTemplate(DashboardCase):
    def test_every_documented_column_is_read(self):
        trust, traffic, _ = documented_columns()
        _, _, script = template_parts()
        for name in trust + [n for block in traffic for n in block]:
            with self.subTest(column=name):
                self.assertRegex(name, r"^[a-z][a-z0-9_]*$", "templates.md must print a real column name")
                self.assertIn(f'"{name}"', script, "the dashboard does not read this documented column")

    def test_section_f_names_its_files_and_spells_out_columns(self):
        _, traffic, section = documented_columns()
        self.assertIn("TRAFFIC-APPS.csv", section)
        self.assertIn("TRAFFIC-TRIANGULATED.csv", section)
        names = [n for block in traffic for n in block]
        self.assertFalse([n for n in names if "…" in n or "..." in n], "no 'app ratings…' style placeholders")
        for name in ("visits_mo_best", "range_low", "range_high", "grade", "national_rank",
                     "rank_bucket_real_users", "ios_rating", "android_rating", "facebook_followers"):
            self.assertIn(name, names)

    def test_grade_b_note_follows_section_f(self):
        page, _, _ = template_parts()
        _, _, section = documented_columns()
        self.assertIn("~25 %", section)
        self.assertNotIn("35 %", page, "the dashboard note must not give a different grade-B tolerance")
        self.assertIn("~25 %", page)

    def test_search_boxes_are_labelled(self):
        page, _, _ = template_parts()
        boxes = re.findall(r"<input\b[^>]*type=\"?search\"?[^>]*>", page)
        self.assertGreaterEqual(len(boxes), 7)
        for box in boxes:
            box_id = re.search(r'\bid="([^"]+)"', box).group(1)
            labelled = re.search(r'\baria-label="[^"]+"', box) or re.search(rf'<label\b[^>]*for="{box_id}"', page)
            self.assertTrue(labelled, f"search box {box_id} has no accessible name")

    def test_text_on_colour_contrast_is_at_least_4_5(self):
        _, css, _ = template_parts()

        def variables(pattern):
            m = re.search(pattern, css)
            self.assertIsNotNone(m, f"CSS block not found: {pattern}")
            return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{3,8})", m.group(1)))

        light = variables(r":root\{([^}]*)\}")
        dark = variables(r':root\[data-theme="dark"\]\{([^}]*)\}')
        media = variables(r':root:not\(\[data-theme="light"\]\)\{([^}]*)\}')
        self.assertEqual(dark, media, "both dark-theme blocks set the same colours")

        def rule_colour(selector, default=None):
            m = re.search(re.escape(selector) + r"\{([^}]*)\}", css)
            self.assertIsNotNone(m, f"CSS rule not found: {selector}")
            c = re.search(r"(?:^|;)\s*color:\s*([^;}]+)", m.group(1))
            return c.group(1).strip() if c else default

        def resolve(value, theme):
            v = re.fullmatch(r"var\(--([\w-]+)\)", value)
            value = theme[v.group(1)] if v else value
            h = value.lstrip("#")
            if len(h) == 3:
                h = "".join(ch * 2 for ch in h)
            return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

        def luminance(rgb):
            lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
            return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

        def ratio(a, b):
            hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)

        pill, cell = rule_colour(".pill"), rule_colour(".cell")
        pairs = [(pill, f"var(--{t})", f"pill on --{t}") for t in ("t5", "t4", "t3", "t2", "t1")]
        pairs += [(cell, "var(--yes)", "Y cell"), (cell, "var(--part)", "P cell"),
                  (rule_colour(".X", cell), "var(--accent)", "coverage tick"),
                  (rule_colour("nav.tabs button.on"), "var(--accent)", "selected tab")]
        for name, theme in (("light", light), ("dark", {**light, **dark})):
            for text, background, what in pairs:
                with self.subTest(theme=name, pair=what):
                    r = ratio(resolve(text, theme), resolve(background, theme))
                    self.assertGreaterEqual(r, 4.5, f"{what} in the {name} theme has contrast {r:.2f}:1")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_documented_columns_show_their_values(self):
        trust, traffic, _ = documented_columns()
        tri, apps = traffic[0], traffic[-1]
        value = lambda col: "acme" if col == "slug" else f"S-{col}"
        d = self.pack("documented", files={
            "TRUST.csv": (trust, [[value(c) for c in trust]]),
            "TRAFFIC-TRIANGULATED.csv": (tri, [[value(c) for c in tri]]),
            "TRAFFIC-APPS.csv": (apps, [[value(c) for c in apps]]),
        })
        os.makedirs(os.path.join(d, "competitors"))
        with open(os.path.join(d, "competitors", "acme.md"), "w", encoding="utf-8") as fh:
            fh.write("# Acme\n")
        tables = self.drive(d)["start"]["tables"]
        for table, cols in (("t-trust", trust), ("t-tri", tri), ("t-traffic", apps)):
            for col in cols:
                with self.subTest(table=table, column=col):
                    if col == "slug":
                        self.assertIn('href="competitors/acme.md"', tables[table]["html"],
                                      "slug links the firm to its profile")
                    else:
                        self.assertIn(value(col), tables[table]["html"], "a documented column is drawn blank")
        # the names older packs used still work
        d = self.pack("older-names", files={
            "TRUST.csv": (["name", "pq_index", "pq_label", "pq_resolution_pct", "pq_category_rank",
                           "trustpilot_score", "trustpilot_reviews"],
                          [["Acme", "A-index", "A-label", "A-res", "A-rank", "A-score", "A-count"]]),
            "TRAFFIC-TRIANGULATED.csv": (["domain", "best_monthly_visits", "low", "high", "confidence",
                                          "crux_pt_rank_bucket"],
                                         [["acme.example", "A-best", "A-low", "A-high", "A-grade", "A-bucket"]]),
            "TRAFFIC-APPS.csv": (["firm", "domain", "visits_mo", "pt_rank"],
                                 [["Acme", "acme.example", "A-visits", "A-ptrank"]]),
        })
        tables = self.drive(d)["start"]["tables"]
        for table, values in (("t-trust", ["A-index", "A-label", "A-res", "A-rank", "A-score", "A-count"]),
                              ("t-tri", ["A-best", "A-low", "A-high", "A-grade", "A-bucket"]),
                              ("t-traffic", ["A-visits", "A-ptrank"])):
            for v in values:
                with self.subTest(table=table, older_value=v):
                    self.assertIn(v, tables[table]["html"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_first_tab_is_never_empty(self):
        d = self.pack("notop")  # no dimensions/threat-ranking file: there are no top threats
        for storage in ({}, {"mc-tab": "s-top"}, {"mc-tab": "s-trust"}):
            with self.subTest(remembered_tab=storage.get("mc-tab")):
                out = self.drive(d, {"storage": storage})["start"]
                self.assertEqual(len(out["visible"]), 1)
                self.assertIn(out["visible"][0], out["tabs"], "the section shown must be one that has a tab")
                rows = out["tables"]["t-" + out["visible"][0][2:]]["rows"]
                self.assertTrue(rows, "the first section shown has rows")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_sort_reads_k_and_m_suffixes(self):
        d = self.pack("sort", master=[master_row("a", "A-500k", "500k"), master_row("b", "B-2.5M", "2.5M"),
                                      master_row("c", "C-900", "900"), master_row("d", "D-blank", "")])
        out = self.drive(d, {"steps": [{"sort": ["t-master", "Traffic/mo"]}, {"sort": ["t-master", "Traffic/mo"]}]})
        first = [r[0] for r in out["after"][0]["tables"]["t-master"]["rows"]]
        second = [r[0] for r in out["after"][1]["tables"]["t-master"]["rows"]]
        self.assertEqual(first[:3], ["B-2.5M", "A-500k", "C-900"], "first click: largest first, 2.5M above 500k")
        self.assertEqual(second[:3], ["C-900", "A-500k", "B-2.5M"], "second click reverses")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_unknown_values_sort_below_numbers_in_both_directions(self):
        d = self.pack("unknowns", master=[
            master_row("a", "24 Horas", "n/a"), master_row("b", "Beta", "500k"), master_row("c", "Capa", "unknown"),
            master_row("d", "Delta", "2.5M"), master_row("e", "Eco", "900")])
        out = self.drive(d, {"steps": [{"sort": ["t-master", "Traffic/mo"]}, {"sort": ["t-master", "Traffic/mo"]},
                                       {"sort": ["t-master", "Firm"]}]})
        names = [[r[0] for r in s["tables"]["t-master"]["rows"]] for s in out["after"]]
        self.assertEqual(names[0][:3], ["Delta", "Beta", "Eco"], "largest first, n/a and unknown last")
        self.assertEqual(names[1][:3], ["Eco", "Beta", "Delta"], "smallest first, n/a and unknown still last")
        self.assertEqual(names[2], ["Eco", "Delta", "Capa", "Beta", "24 Horas"], "a text column still sorts as text")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_correction_markup_is_read_as_its_current_value(self):
        # the markup competitive-landscape-agent-prompts.md P6b tells the database editor to write
        d = self.pack("markup", master=[
            master_row("a", "Alpha", threat="1"),
            master_row("b", "Beta", threat="~~5~~ → 3 [corrected 2026-10-01: register.md]"),
            master_row("c", "Capa", threat="4")],
            files={"FEATURES-firm-x-capability.csv": (["group", "slug", "name", "app"],
                                                      [["main", "b", "Beta", "~~N~~ → Y [corrected 2026-10-01: x.md]"]])})
        out = self.drive(d, {"steps": [{"sort": ["t-master", "Threat"]}]})
        rows = out["after"][0]["tables"]["t-master"]["rows"]
        self.assertEqual([r[0] for r in rows], ["Capa", "Beta", "Alpha"], "a corrected threat sorts by its new value")
        self.assertEqual(rows[1][1], "3")
        self.assertIn('class="pill t3"', out["start"]["tables"]["t-master"]["html"])
        self.assertIn("register.md", out["start"]["tables"]["t-master"]["html"], "the source stays readable (tooltip)")
        self.assertIn('class="cell Y"', out["start"]["tables"]["t-feat"]["html"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_columns_left_out_are_named_under_the_table(self):
        d = self.pack("leftout", files={"TRUST.csv": (["slug", "name", "badges", "my_column"], [["alpha", "Alpha", "", "7"]])})
        start = self.drive(d)["start"]
        self.assertNotIn("Badges", start["tables"]["t-trust"]["headers"])
        note = start.get("notes", {}).get("u-trust", "")
        self.assertIn("Badges", note, "an empty column is named")
        self.assertIn("my_column", note, "a CSV column the page does not know is named")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_links_columns_are_documented_and_shown(self):
        section = re.search(r"^## I\. LINKS-AUTHORITY.*?```\n(.*?)```", read(TEMPLATES_MD), re.S | re.M)
        self.assertIsNotNone(section, "templates.md documents LINKS-AUTHORITY.csv")
        cols = [c.strip() for c in section.group(1).replace("\n", " ").split(",")]
        d = self.pack("links", files={"LINKS-AUTHORITY.csv": (cols, [[f"S-{c}" for c in cols]])})
        table = self.drive(d)["start"]["tables"]["t-links"]
        self.assertEqual(len(table["headers"]), len(cols), "every column drawn is documented")
        for c in cols:
            with self.subTest(column=c):
                self.assertIn(f"S-{c}", table["html"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_csv_saved_from_excel_is_shown(self):
        for encoding in ("utf-8-sig", "cp1252"):
            with self.subTest(encoding=encoding):
                d = self.pack("excel-" + encoding)
                write_excel_csv(os.path.join(d, "matrices", "TRUST.csv"), ["slug", "name", "badges"],
                                [["alpha", "Alpha", "Associação"]], encoding)
                self.assertEqual(self.drive(d)["start"]["tables"]["t-trust"]["rows"], [["Alpha", "Associação"]])

    def test_page_states_nothing_about_a_market_or_date_it_cannot_know(self):
        page = self.build(self.pack("market"))
        self.assertNotIn("PT profiles", page)
        self.assertNotRegex(page, r"web graph \w{3}–\w{3} 20\d\d")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_filter_matches_what_is_shown_not_field_names(self):
        d = self.pack("filter")
        steps = [{"filter": ["q-master", "business_model"]}, {"filter": ["q-master", "_link"]},
                 {"filter": ["q-master", "alpha"]}, {"filter": ["q-master", ""]}]
        after = [s["tables"]["t-master"]["rows"] for s in self.drive(d, {"steps": steps})["after"]]
        self.assertEqual(len(after[0]), 0, "a column's field name is not a match")
        self.assertEqual(len(after[1]), 0, "a hidden field's name is not a match")
        self.assertEqual([r[0] for r in after[2]], ["Alpha"], "a visible value still matches")
        self.assertEqual(len(after[3]), 2, "clearing the filter shows every row again")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_headers_sort_from_the_keyboard_with_aria_sort(self):
        d = self.pack("aria")
        out = self.drive(d, {"steps": [{"sort": ["t-master", "Firm"]}]})
        start, after = out["start"]["tables"]["t-master"], out["after"][0]["tables"]["t-master"]
        self.assertEqual(start["buttons"], len(start["headers"]), "each header cell holds a <button> (focusable)")
        self.assertEqual(set(start["sort"]), {"none"}, "every header states aria-sort")
        i = after["headers"].index("Firm")
        self.assertIn(after["sort"][i], ("ascending", "descending"))
        self.assertEqual({s for j, s in enumerate(after["sort"]) if j != i}, {"none"})


# --------------------------------------------------------------------------- gsc_bigquery.sql (N5)

class GscSql(unittest.TestCase):
    def test_each_query_excludes_anonymized_queries(self):
        self.check(read(GSC_SQL))

    def test_the_copy_in_the_keyword_reference_does_too(self):
        text = read(os.path.join(ROOT, "skills", "seo-content", "references", "keyword-research-1.md"))
        self.check("\n".join(re.findall(r"```sql\n(.*?)```", text, re.S)))

    def check(self, source):
        sql = "\n".join(line.split("--", 1)[0] for line in source.splitlines())
        statements = [s for s in sql.split(";") if re.search(r"\bSELECT\b", s, re.I)]
        self.assertEqual(len(statements), 3)
        for n, statement in enumerate(statements, 1):
            with self.subTest(query=n):
                where = re.search(r"\bWHERE\b(.*?)\bGROUP\s+BY\b", statement, re.S | re.I)
                self.assertIsNotNone(where)
                self.assertRegex(where.group(1), r"(?i)\bNOT\s+is_anonymized_query\b")


# --------------------------------------------------------------------------- autocomplete_expand.py (N4)

class FakeResponse:
    """What urllib.request.urlopen returns, as far as the script uses it."""
    status = 200

    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")
        self.headers = types.SimpleNamespace(get_content_charset=lambda *a, **k: "utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeNet:
    """Stands in for the network, for urllib and for the `requests` API alike. responder(query, n) returns
    the decoded JSON body of call number n, or raises."""

    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def _answer(self, params):
        self.calls.append(params)
        return self.responder(params.get("q", ""), len(self.calls))

    def urlopen(self, req, *args, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        return FakeResponse(self._answer({k: v[0] for k, v in query.items()}))

    def get(self, url, params=None, **kwargs):
        payload = self._answer(dict(params or {}))
        return types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)


@contextlib.contextmanager
def autocomplete(responder):
    """Load autocomplete_expand.py with every route to the network replaced by FakeNet."""
    net = FakeNet(responder)
    fake_requests = types.ModuleType("requests")
    fake_requests.RequestException = type("RequestException", (Exception,), {})
    fake_requests.Session = lambda: types.SimpleNamespace(get=net.get)
    fake_requests.get = net.get
    with mock.patch.dict(sys.modules, {"requests": fake_requests}), \
            mock.patch("urllib.request.urlopen", net.urlopen), \
            mock.patch("time.sleep", lambda seconds: None):
        spec = importlib.util.spec_from_file_location("autocomplete_expand_under_test", AUTOCOMPLETE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module, net


def run_main(module, argv):
    """Call main() as the command line would. Returns (exit code or exception name, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, "argv", ["autocomplete_expand.py"] + argv), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = module.main() or 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        except KeyboardInterrupt:
            code = "KeyboardInterrupt"
    return code, out.getvalue(), err.getvalue()


class AutocompleteExpand(unittest.TestCase):
    def test_uses_the_standard_library_only(self):
        tree = ast.parse(read(AUTOCOMPLETE))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("requests", imported)
        stdlib = getattr(sys, "stdlib_module_names", None)
        if stdlib:
            self.assertFalse(imported - set(stdlib), "only standard-library imports are allowed")

    def test_wrong_response_shape_warns_and_returns_nothing(self):
        for shape in ({"error": "quota"}, ["seed", 5], None, "text", ["seed", {"a": 1}], [["x"]]):
            with self.subTest(shape=shape):
                with autocomplete(lambda q, n: shape) as (module, net):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        try:
                            found = module.deep_expand("seed", "pt", "pt", 1, 0)
                        except Exception as e:  # the old code raised KeyError / TypeError here
                            self.fail(f"a wrong-shaped response raised {type(e).__name__}: {e}")
                    self.assertEqual(set(found), {"seed"}, "nothing is taken from a wrong-shaped response")
                    self.assertEqual(len(net.calls), 27)
                    self.assertIn("warn", err.getvalue())

    def test_max_requests_caps_the_run_and_the_default_does_not(self):
        fan_out = lambda q, n: [q, [] if "|" in q else [f"{q}|{i}" for i in range(10)]]
        with autocomplete(fan_out) as (module, net):
            code, out, err = run_main(module, ["seed", "--delay", "0", "--max-requests", "5"])
            self.assertEqual(code, 0, err)
            self.assertEqual(len(net.calls), 5, "the cap stops the run")
            lines = out.splitlines()
            self.assertIn("seed", lines)
            self.assertIn("seed|0", lines, "what was found before the cap is printed")
            self.assertEqual(len(lines), 51)
            self.assertIn("max-requests", err)
            self.assertEqual((net.calls[0]["hl"], net.calls[0]["gl"]), ("pt", "pt"), "the pt/pt default is sent")
        with autocomplete(fan_out) as (module, net):
            code, out, err = run_main(module, ["seed", "--delay", "0"])
            self.assertEqual(code, 0, err)
            self.assertEqual(len(net.calls), 27 + 270 * 27, "a default depth-2 run is not cut by the default cap")
            self.assertEqual(len(out.splitlines()), 271)

    def test_ctrl_c_prints_what_was_found(self):
        def responder(q, n):
            if n == 3:
                raise KeyboardInterrupt
            return [q, [f"{q} one"]]

        with autocomplete(responder) as (module, net):
            code, out, err = run_main(module, ["seed", "--delay", "0"])
        self.assertNotEqual(code, "KeyboardInterrupt", "Ctrl-C must not lose the results")
        self.assertIn("seed one", out.splitlines())
        self.assertIn("seed a one", out.splitlines())
        self.assertEqual(code, 130)

    def test_a_run_where_every_request_failed_is_not_a_success(self):
        def offline(q, n):
            raise urllib.error.URLError("offline")

        def first_call_fails(q, n):
            if n == 1:
                raise urllib.error.URLError("throttled")
            return [q, [f"{q} one"]]

        with autocomplete(offline) as (module, net):
            code, out, err = run_main(module, ["seed", "--depth", "1", "--delay", "0"])
        self.assertEqual(code, 1, "the seed alone is not a result")
        self.assertIn("all 27 requests failed", err)
        with autocomplete(first_call_fails) as (module, net):
            code, out, err = run_main(module, ["seed", "--depth", "1", "--delay", "0"])
        self.assertEqual(code, 0, "one failed call does not fail the run")
        self.assertIn("seed a one", out.splitlines())

    def test_help_states_the_defaults(self):
        with autocomplete(lambda q, n: [q, []]) as (module, net):
            code, out, err = run_main(module, ["--help"])
        self.assertEqual(code, 0)
        self.assertEqual(net.calls, [])
        text = " ".join(out.split())
        self.assertIn("--max-requests", text)
        self.assertIn("default: 10000", text)
        self.assertGreaterEqual(text.count("default: pt"), 2, "the help states the pt/pt default for --hl and --gl")


# --------------------------------------------------------------------------- routing and pointers in the skills

def skill_file(rel):
    return os.path.join(ROOT, "skills", *rel.split("/"))


TIMELINE_2 = "seo-engine-policies/references/google-updates-timeline-2.md"
METADATA = "seo-evidence/references/metadata-at-scale.md"


class Routing(unittest.TestCase):
    # (file with the pointer, words on the pointer's line, file it must name, text that file must hold)
    POINTERS = [
        ("seo-content/references/content-and-intent-2.md", "CTR and position unreliable", TIMELINE_2,
         "## Data-reliability windows"),
        ("seo-strategy/references/tactics-by-job.md", "Did an update cause it?", TIMELINE_2, "## Core and spam updates"),
        ("seo-engine-policies/references/spam-playbook-5.md", "dated updates:", TIMELINE_2, "## Core and spam updates"),
        ("seo-content/references/briefs-and-personas-2.md", "which rich results still exist", METADATA,
         "**Rich-result eligibility register**"),
        ("seo-content/references/page-types-and-serp-clustering.md", "the rich-result register", METADATA,
         "**Rich-result eligibility register**"),
        ("seo-content/references/page-types-and-serp-clustering.md", "which rich results still exist", METADATA,
         "**Rich-result eligibility register**"),
        ("seo-technical/references/schema-reference.md", "which rich results actually change", METADATA,
         "**Rich-result eligibility register**"),
        ("seo-content/references/comparison-pages-2.md", "title testing method", METADATA, "## How to run a title test"),
        ("seo-technical/references/google-apis-and-quotas-2.md", "volume-source selection",
         "seo-content/references/keyword-research-2.md", "## Validation stack"),
    ]

    def test_pointer_names_the_part_that_holds_the_content(self):
        for source, words, target, held in self.POINTERS:
            with self.subTest(source=source, words=words):
                lines = [l for l in read(skill_file(source)).splitlines() if words in l]
                self.assertEqual(len(lines), 1)
                name = os.path.basename(target)[:-3]
                self.assertRegex(lines[0], rf"› {re.escape(name)}(?![\w-])")
                self.assertIn(held, read(skill_file(target)))

    def test_eval_requires_the_part_that_holds_the_answer(self):
        evals = {e["id"]: e for e in json.loads(read(skill_file("seo-optimizer/evals/evals.json")))["evals"]}
        for eid, ref, held in (
                ("E12", "seo-content/references/programmatic-seo-2.md", "## Section-level risk check"),
                ("E16", TIMELINE_2, "## Core and spam updates"),
                ("E16", "seo-content/references/content-and-intent-2.md", "### Step 0 — detect, validate and classify")):
            with self.subTest(eval=eid, ref=ref):
                self.assertIn(ref, evals[eid]["mandatory_refs"])
                self.assertLessEqual(len(evals[eid]["mandatory_refs"]), evals[eid]["max_refs"])
                self.assertIn(held, read(skill_file(ref)))

    def test_spam_play_row_says_what_each_part_holds(self):
        row = [l for l in read(skill_file("seo-engine-policies/SKILL.md")).splitlines() if l.startswith("| EP5 |")][0]
        parts = re.findall(r"\]\(references/(spam-playbook(?:-\d)?)\.md\)([^;|\[]*)", row)
        self.assertEqual(len(parts), 9)
        for name, topic in parts:
            with self.subTest(part=name):
                self.assertRegex(topic, r"[a-zA-Z]{2,}", "an agent cannot choose a part from a bare number")


if __name__ == "__main__":
    unittest.main()
