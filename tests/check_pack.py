#!/usr/bin/env python3
"""Static checks on the skill pack. Standard library only; reads files, writes nothing.

Run:  python -I tests/check_pack.py            exit 0 = clean, 1 = errors (listed on stdout)
      python -I tests/check_pack.py --strict   heading anchors (file.md#anchor) become errors too

Checks
 1. Every relative Markdown link (and href/src in Markdown) points at a file that exists.
    Code spans and fenced code are skipped; so are URLs and links that leave the repository.
 2. Every cross-skill pointer  skill `seo-x` › file  names a file in that skill's references/.
    When the pointer goes on to name a heading (› file § Heading, › file §5), that heading must be in
    that file; for a split file (name-2.md, ...) this means the heading is in that part.
 3. Each skills/<folder>/SKILL.md has front matter with `name` equal to the folder and a description
    shorter than 1024 characters.
 4. Every reference path in seo-optimizer/evals/evals.json exists, its skills exist, and the file keeps
    its 1-space indent.
"""
import json
import os
import re
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills")
SKIP_DIRS = {".git", "node_modules", "__pycache__"}

errors, warnings = [], []


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def read(path):
    with open(path, encoding="utf-8-sig") as fh:
        return fh.read()


def markdown_files():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            if f.lower().endswith(".md"):
                yield os.path.join(base, f)


def without_fences(text):
    """The text with fenced code blocks blanked out, line numbers unchanged."""
    out, fence = [], None
    for line in text.split("\n"):
        s = line.lstrip()
        marker = s[:3] if s[:3] in ("```", "~~~") else None
        if fence:
            if marker == fence:
                fence = None
            out.append("")
        elif marker:
            fence = marker
            out.append("")
        else:
            out.append(line)
    return out


def without_code_spans(line):
    return re.sub(r"(`+)(.+?)\1", lambda m: " " * len(m.group(0)), line)


def words(s):
    return re.findall(r"[^\W_]+", s.lower())


_headings = {}


def headings(path):
    """[(level, text)] for the ATX headings of a Markdown file, outside fenced code."""
    if path not in _headings:
        found = []
        for line in without_fences(read(path)):
            m = re.match(r"\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$", line)
            if m:
                found.append((len(m.group(1)), m.group(2)))
        _headings[path] = found
    return _headings[path]


def slugs(path):
    """GitHub-style anchors of a file's headings."""
    seen, out = {}, set()
    for _, text in headings(path):
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"[`*]", "", text).strip().lower()
        slug = re.sub(r"[^\w\- ]", "", text).replace(" ", "-")
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        out.add(slug if n == 0 else f"{slug}-{n}")
    return out


# --------------------------------------------------------------------------- 1. links

LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'(][^)]*)?\)")
ATTR = re.compile(r"\b(?:href|src)=\"([^\"]+)\"")


def check_links(path, lines, assume_present, strict):
    for n, raw in enumerate(lines, 1):
        line = without_code_spans(raw)
        for target in LINK.findall(line) + ATTR.findall(line):
            if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("//"):
                continue  # a URL, mailto:, etc.
            file_part, _, anchor = target.partition("#")
            file_part = urllib.parse.unquote(file_part.split("?", 1)[0])
            dest = os.path.normpath(os.path.join(os.path.dirname(path), file_part)) if file_part else path
            try:
                inside = os.path.commonpath([ROOT, os.path.abspath(dest)]) == ROOT
            except ValueError:  # another drive
                inside = False
            if not inside:
                continue  # leaves the repository (e.g. ../../releases on the hosting site)
            if not os.path.exists(dest):
                if rel(dest) not in assume_present:
                    errors.append(f"{rel(path)}:{n}: link target does not exist: {target}")
                continue
            if anchor and dest.lower().endswith(".md") and anchor.lower() not in slugs(dest):
                msg = f"{rel(path)}:{n}: no heading for anchor #{anchor} in {rel(dest)}"
                (errors if strict else warnings).append(msg)


# --------------------------------------------------------------------------- 2. pointers

POINTER = re.compile(r"skill `(seo-[a-z-]+)` › ([A-Za-z0-9][A-Za-z0-9._-]*)")
CUT = re.compile(r"[;|()\[\],]| — | – |\. |\.$| § |§")


def heading_named(target, rest):
    """True when the text after `§` names a heading of the target file."""
    full = words(rest)[:14]
    cand = words(CUT.split(rest, 1)[0])
    if not cand:
        return False
    hs = [words(text) for _, text in headings(target)]
    hs = [h for h in hs if h]
    if re.fullmatch(r"\d+[a-z]?", cand[0]):  # §5, § 3, §3a: a numbered section
        return any(h[0] == cand[0] for h in hs)
    for h in hs:
        if full[:len(h)] == h or h[:len(cand)] == cand:
            return True
        if any(h[i:i + len(cand)] == cand for i in range(len(h) - len(cand) + 1)):
            return True
    return False


def check_pointers(path, lines, assume_present):
    count = 0
    for n, line in enumerate(lines, 1):
        for m in POINTER.finditer(line):
            count += 1
            skill, token = m.group(1), m.group(2).rstrip(".,")
            if token.lower().endswith(".md"):
                token = token[:-3]
            skill_dir = os.path.join(SKILLS, skill)
            if not os.path.isdir(skill_dir):
                errors.append(f"{rel(path)}:{n}: pointer names a skill that is not in this pack: {skill}")
                continue
            target = os.path.join(skill_dir, "references", token + ".md")
            if token == "SKILL":
                target = os.path.join(skill_dir, "SKILL.md")
            if not os.path.exists(target):
                if rel(target) not in assume_present:
                    errors.append(f"{rel(path)}:{n}: pointer target does not exist: skill `{skill}` › {token} "
                                  f"(looked for {rel(target)})")
                continue
            after = re.match(r"\s*§\s*(.*)", line[m.end():])
            if after and not heading_named(target, after.group(1)):
                part = " (a part of a split file: the heading may be in another part)" if is_split(target) else ""
                errors.append(f"{rel(path)}:{n}: pointer names a heading that is not in {rel(target)}{part}: "
                              f"§ {after.group(1)[:60].strip()}")
    return count


def is_split(path):
    stem = os.path.basename(path)[:-3]
    base = re.sub(r"-\d+$", "", stem)
    folder = os.path.dirname(path)
    return stem != base or any(os.path.exists(os.path.join(folder, f"{base}-{i}.md")) for i in (1, 2))


# --------------------------------------------------------------------------- 3. SKILL.md front matter

def front_matter(text):
    """A small reader for the `key: value` / `key: >-` front matter the skills use. None when absent."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return None
    data, key, block, style = {}, None, [], ""
    for line in lines[1:end]:
        m = re.match(r"([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m and not line.startswith((" ", "\t")):
            if key is not None and block:
                data[key] = ("\n" if style.startswith("|") else " ").join(block).strip()
            key, value, block = m.group(1), m.group(2).strip(), []
            if re.fullmatch(r"[>|][+-]?", value):
                style = value
            else:
                style = ""
                data[key] = value.strip("\"'")
        elif key is not None and style and line.strip():
            block.append(line.strip())
    if key is not None and block:
        data[key] = ("\n" if style.startswith("|") else " ").join(block).strip()
    return data


def check_skills():
    names = sorted(d for d in os.listdir(SKILLS) if os.path.isdir(os.path.join(SKILLS, d)))
    for folder in names:
        path = os.path.join(SKILLS, folder, "SKILL.md")
        if not os.path.exists(path):
            errors.append(f"skills/{folder}: no SKILL.md")
            continue
        fm = front_matter(read(path))
        if fm is None:
            errors.append(f"{rel(path)}: no front matter")
            continue
        if fm.get("name") != folder:
            errors.append(f"{rel(path)}: name is {fm.get('name')!r}, the folder is {folder!r}")
        description = fm.get("description", "")
        if not description:
            errors.append(f"{rel(path)}: no description")
        elif len(description) >= 1024:
            errors.append(f"{rel(path)}: description has {len(description)} characters (must be under 1024)")
    return names


# --------------------------------------------------------------------------- 4. evals

def check_evals(assume_present):
    path = os.path.join(SKILLS, "seo-optimizer", "evals", "evals.json")
    text = read(path)
    try:
        data = json.loads(text)
    except ValueError as e:
        errors.append(f"{rel(path)}: not valid JSON: {e}")
        return 0
    indents = {len(l) - len(l.lstrip(" ")) for l in text.split("\n")[1:4] if l.strip()}
    if indents != {1}:
        errors.append(f"{rel(path)}: must keep its 1-space indent")
    seen = set()
    for case in data.get("evals", []):
        cid = case.get("id", "?")
        if cid in seen:
            errors.append(f"{rel(path)}: duplicate eval id {cid}")
        seen.add(cid)
        for field in ("mandatory_refs", "optional_refs"):
            for ref in case.get(field, []):
                full = os.path.join(SKILLS, *ref.split("/"))
                if not os.path.isfile(full) and rel(full) not in assume_present:
                    errors.append(f"{rel(path)}: {cid} {field}: reference path does not exist: {ref}")
        for field in ("must_load", "bodies"):
            for skill in case.get(field, []):
                if not os.path.isdir(os.path.join(SKILLS, skill)):
                    errors.append(f"{rel(path)}: {cid} {field}: no such skill: {skill}")
    return len(data.get("evals", []))


def main(argv):
    strict = "--strict" in argv
    # --assume-present <repo-relative path>: treat a file as existing (for a partial checkout).
    assume_present = {argv[i + 1].replace("\\", "/") for i, a in enumerate(argv[:-1]) if a == "--assume-present"}
    files = pointers = 0
    for path in markdown_files():
        files += 1
        lines = without_fences(read(path))
        check_links(path, lines, assume_present, strict)
        pointers += check_pointers(path, lines, assume_present)
    skills = check_skills()
    cases = check_evals(assume_present)
    for w in warnings:
        print("warning:", w)
    for e in errors:
        print("ERROR:", e)
    print(f"checked {files} Markdown files, {pointers} skill pointers, {len(skills)} skills, {cases} eval cases: "
          f"{len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    sys.exit(main(sys.argv[1:]))
