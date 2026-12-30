#!/usr/bin/env python3
"""Build a code tour page from a spec.

    build_tour.py spec.json out.html [--repo PATH]

Every stop's code is read from its PR's head commit; a line is marked new if the PR's
diff (merge-base of base and head, to head) added it; each stop links to exactly those
lines on GitHub at that commit, so links stay right when later PRs move the code.

Prints each stop's location, how many of its lines are new and its first line, and every
anchor that did not match, so the spec can be corrected and the build run again.
The page is self-contained: the data is inlined, so it opens from disk or publishes alone.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys

TEMPLATE = os.path.join(os.path.dirname(__file__), "..", "assets", "tour.html")

# Left out of the line counts and never offered as stops: docs, notes, data, lockfiles.
DEFAULT_EXCLUDE = [
    "*.md", "*.rst", "*.txt", "*.json", "*.jsonl", "*.toml", "*.yaml", "*.yml", "*.lock",
    "*.csv", "*.parquet", "*.svg", "*.png", "docs/*", ".scratch/*", "scratch/*",
    "*/fixtures/*", "*/snapshots/*", "*/__snapshots__/*", "*.snap", "*/golden*",
]
DEFAULT_TESTS = [
    "tests/*", "*/tests/*", "test/*", "*/test/*", "*/__tests__/*", "spec/*", "*/spec/*",
    "test_*.py", "*/test_*.py", "*_test.py", "*_test.go", "*.test.*", "*.spec.*",
    "*Test.java", "*Tests.swift",
]


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                          check=True).stdout


def has_ref(repo, ref):
    return subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "-q", ref],
                          capture_output=True).returncode == 0


def resolve(repo, ref):
    """origin/<ref> when it exists: the links are to GitHub, so the pushed commit is the
    one to read, and a stale local base would put already-merged work in the diff."""
    if not ref.startswith("origin/") and has_ref(repo, f"origin/{ref}"):
        return f"origin/{ref}"
    return ref


def merge_base(repo, base, head):
    return git(repo, "merge-base", base, head).strip()


def classify(path, exclude, tests):
    match = lambda globs: any(fnmatch.fnmatch(path, g) for g in globs)  # noqa: E731
    if match(tests):
        return "test"
    if match(exclude):
        return "excluded"
    return "source"


def github_url(repo):
    try:
        url = git(repo, "remote", "get-url", "origin").strip()
    except subprocess.CalledProcessError:
        return None             # no remote: the page shows locations without links
    m = re.match(r"(?:git@|ssh://git@|https://)([^/:]+)[/:](.+?)(?:\.git)?$", url)
    return f"https://{m.group(1)}/{m.group(2)}" if m else None


def hunks(repo, mb, head, path):
    """(old_start, old_count, new_start, new_count) for each hunk of the PR's diff."""
    out = git(repo, "diff", "-U0", mb, head, "--", path)
    return [(int(a), int(b or 1), int(c), int(d or 1)) for a, b, c, d in
            re.findall(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", out, re.M)]


def locate(lines, s, where):
    """The 0-based start of a stop (or a `before`) in `lines`, or None with a report."""
    if "line" in s:
        return s["line"] - 1
    hits = [k for k, l in enumerate(lines) if re.search(s["anchor"], l)]
    if len(hits) < s.get("nth", 1):
        print(f"MISSING {where} /{s['anchor']}/ ({len(hits)} matches)", file=sys.stderr)
        return None
    return hits[s.get("nth", 1) - 1] + s.get("offset", 0)


def excerpt(lines, i, n):
    chunk = lines[max(i, 0):max(i, 0) + n]
    while chunk and not chunk[-1].strip():
        chunk.pop()
    return max(i, 0) + 1, chunk


def show(repo, rev, path):
    try:
        return git(repo, "show", f"{rev}:{path}").splitlines()
    except subprocess.CalledProcessError:
        return None


def build(spec, repo):
    gh = spec.get("github") or github_url(repo)
    exclude = spec.get("exclude", DEFAULT_EXCLUDE)
    tests = spec.get("tests", DEFAULT_TESTS)
    out, missing, unpushed = [], 0, []
    for p in spec["prs"]:
        head, base = resolve(repo, p["branch"]), resolve(repo, p["base"])
        sha = git(repo, "rev-parse", head).strip()
        if head.startswith("origin/") and has_ref(repo, f"refs/heads/{p['branch']}"):
            if git(repo, "rev-parse", f"refs/heads/{p['branch']}").strip() != sha:
                unpushed.append(p["branch"])
        mb = merge_base(repo, base, head)
        files = []
        for line in git(repo, "diff", "--numstat", mb, head).splitlines():
            a, d, path = line.split("\t", 2)
            files.append(dict(path=path, added=0 if a == "-" else int(a),
                              deleted=0 if d == "-" else int(d),
                              kind=classify(path, exclude, tests)))
        src = sum(f["added"] for f in files if f["kind"] == "source")
        tst = sum(f["added"] for f in files if f["kind"] == "test")
        cache, stops = {}, []
        for s in p.get("stops", []):
            path = s["path"]
            where = f"#{p.get('number') or p['branch']} {path}"
            if path not in cache:
                cache[path] = (show(repo, sha, path) or [], hunks(repo, mb, sha, path))
            lines, hs = cache[path]
            added = {n for _, _, ns, nc in hs for n in range(ns, ns + nc) if nc}
            i = locate(lines, s, where)
            if i is None:
                missing += 1
                continue
            first, chunk = excerpt(lines, i, s.get("lines", 20))
            last = first + len(chunk) - 1
            code = [[l, (first + k) in added] for k, l in enumerate(chunk)]
            # Old lines this stop's code replaced: hunks reaching into its range that deleted.
            replaces = sum(oc for os_, oc, ns, nc in hs
                           if os_ and oc and ns <= last and ns + max(nc, 1) - 1 >= first)
            replaces = replaces if replaces >= 3 else 0     # a stray blank or brace is not a rewrite
            before = None
            if s.get("before"):
                b = dict(s["before"])
                bpath = b.get("path", path)
                old = show(repo, mb, bpath)
                j = None if old is None else locate(old, b, f"{where} (before, at base)")
                if j is None:
                    missing += 1
                else:
                    deleted = set()
                    if bpath == path:
                        deleted = {o for os_, oc, _, _ in hs for o in range(os_, os_ + oc) if oc}
                    else:
                        deleted = {o for os_, oc, _, _ in hunks(repo, mb, sha, bpath)
                                   for o in range(os_, os_ + oc) if oc}
                    bfirst, bchunk = excerpt(old, j, b.get("lines", 20))
                    before = dict(path=bpath, start=bfirst, end=bfirst + len(bchunk) - 1,
                                  url=gh and f"{gh}/blob/{mb}/{bpath}#L{bfirst}-L{bfirst + len(bchunk) - 1}",
                                  code=[[l, (bfirst + k) in deleted] for k, l in enumerate(bchunk)])
            new = sum(a for _, a in code)
            # A `before` from another file says what this code replaced, not that it changed.
            own_before = before and before["path"] == path
            kind = ("changed" if own_before or replaces or 0 < new < len(code)
                    else "new" if new and new == len(code) else "context")
            stops.append(dict(
                title=s["title"], note=s.get("note", ""), path=path, start=first, end=last,
                url=gh and f"{gh}/blob/{sha}/{path}#L{first}-L{last}", kind=kind,
                replaces=replaces, code=code, before=before))
        num = p.get("number")
        out.append(dict(
            number=num, branch=p["branch"], base=p["base"], title=p["title"],
            base_pr=p.get("base_pr"), default_branch=spec.get("default_branch"),
            summary=p.get("summary", ""), group=p.get("group", ""), sha=sha[:7],
            pr_url=gh and num and f"{gh}/pull/{num}", src=src, tests=tst, files=files,
            test_files=[dict(path=t, url=gh and f"{gh}/blob/{sha}/{t}")
                        for t in p.get("tests", [])],
            stops=stops))
    return dict(title=spec.get("title", "Code tour"), lede=spec.get("lede", ""), prs=out), \
        missing, unpushed


def report(tour):
    for p in tour["prs"]:
        print(f"#{p['number']} {p['title'][:60]}  ({p['src']} src, {p['tests']} test, "
              f"{len(p['stops'])} stops)")
        for s in p["stops"]:
            new = sum(a for _, a in s["code"])
            hint = ""
            if s["before"]:
                gone = sum(a for _, a in s["before"]["code"])
                hint = f"  before {s['before']['path']}:{s['before']['start']}-{s['before']['end']} removed {gone}"
            elif s["replaces"]:
                hint = f"  REPLACES {s['replaces']} old lines: consider a `before`"
            print(f"   {s['kind']:7} {s['path']}:{s['start']}-{s['end']}  new {new}/{len(s['code'])}"
                  f" | {s['code'][0][0].strip()[:60] if s['code'] else '(empty)'}{hint}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("out")
    ap.add_argument("--repo", default=".")
    a = ap.parse_args()
    tour, missing, unpushed = build(json.load(open(a.spec)), os.path.abspath(a.repo))
    report(tour)
    data = json.dumps(tour).replace("</", "<\\/")
    html = open(TEMPLATE).read()
    html = html.replace("__TOUR_TITLE__", tour["title"].replace("<", "&lt;"))
    html = html.replace("__TOUR_DATA__", data)
    open(a.out, "w").write(html)
    print(f"\nwrote {a.out} ({len(html) // 1024} KB); missing anchors: {missing}")
    if unpushed:
        print("WARNING: local branch differs from origin; the tour shows what is pushed "
              "(push, or rebuild once pushed): " + ", ".join(unpushed))


if __name__ == "__main__":
    main()
