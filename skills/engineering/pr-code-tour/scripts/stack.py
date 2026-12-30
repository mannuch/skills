#!/usr/bin/env python3
"""Find a PR or a stack of PRs and outline what each one changes, to choose tour stops from.

    stack.py                      # the stack containing the current branch's PR
    stack.py 200                  # the stack containing PR #200
    stack.py 200 --only           # just PR #200
    stack.py 194 195 196          # just these PRs, in stack order (a run from a stack)
    stack.py --branches main a b  # no GitHub: a on main, b on a

Writes a spec skeleton (PRs filled, stops empty) to --spec, and prints, per PR, its line
counts and the definitions it adds in each source file, so stops can be chosen without
reading every diff line first. Run `git fetch` before it, so origin refs are current.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from build_tour import (DEFAULT_EXCLUDE, DEFAULT_TESTS, classify, git, merge_base,  # noqa: E402
                        resolve)

DEF = re.compile(
    r"^\+\s*(?:export\s+)?(?:pub(?:\(\w+\))?\s+)?(?:async\s+)?"
    r"(?:def|class|function|fn|func|struct|enum|interface|type|trait|impl)\s+\w+"
    r"|^\+[A-Z][A-Z0-9_]{3,}\s*[:=]"
)


def gh_prs(repo):
    out = subprocess.run(
        ["gh", "pr", "list", "--state", "open", "--limit", "500", "--json",
         "number,headRefName,baseRefName,title,url"],
        cwd=repo, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def default_branch(repo):
    out = subprocess.run(["gh", "repo", "view", "--json", "defaultBranchRef", "-q",
                          ".defaultBranchRef.name"], cwd=repo, capture_output=True, text=True)
    return out.stdout.strip() or None


def stack_of(prs, start, only):
    by_head = {p["headRefName"]: p for p in prs}
    if only:
        return [start]
    chain = [start]
    while chain[0]["baseRefName"] in by_head:          # walk down to the bottom
        chain.insert(0, by_head[chain[0]["baseRefName"]])
    while True:                                          # and up to the top
        above = [p for p in prs if p["baseRefName"] == chain[-1]["headRefName"]]
        if len(above) != 1:
            if len(above) > 1:
                print(f"note: {chain[-1]['headRefName']} has {len(above)} PRs on it "
                      f"({', '.join('#%d' % p['number'] for p in above)}); stopping there",
                      file=sys.stderr)
            break
        chain.append(above[0])
    return chain


def outline(repo, base, head, exclude, tests):
    mb = merge_base(repo, base, head)
    src = tst = 0
    files = []
    for line in git(repo, "diff", "--numstat", mb, head).splitlines():
        a, _, path = line.split("\t", 2)
        if a == "-":
            continue
        kind = classify(path, exclude, tests)
        if kind == "source":
            src += int(a)
            files.append((path, int(a)))
        elif kind == "test":
            tst += int(a)
    defs = {}
    for path, _ in files:
        diff = git(repo, "diff", "-U0", mb, head, "--", path)
        defs[path] = [l[1:].strip()[:100] for l in diff.splitlines() if DEF.match(l)]
    return src, tst, files, defs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pr", nargs="*", type=int,
                    help="one PR: its whole stack (or just it, with --only); several: just those")
    ap.add_argument("--only", action="store_true", help="just this PR, not its stack")
    ap.add_argument("--branches", nargs="+", help="base then heads, bottom to top")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--spec", help="write a spec skeleton here")
    a = ap.parse_args()
    repo = os.path.abspath(a.repo)

    if a.branches:
        refs = a.branches
        entries = [dict(number=None, branch=h, base=b, title=h, base_pr=None)
                   for b, h in zip(refs, refs[1:])]
    else:
        prs = gh_prs(repo)
        if a.pr:
            unknown = set(a.pr) - {p["number"] for p in prs}
            if unknown:
                sys.exit(f"not an open PR: {sorted(unknown)}")
            start = next(p for p in prs if p["number"] == a.pr[0])
        else:
            cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
            start = next((p for p in prs if p["headRefName"] == cur), None)
            if not start:
                sys.exit("no open PR for the current branch; name one")
        chain = stack_of(prs, start, a.only and len(a.pr) < 2)
        if len(a.pr) > 1:
            rest = [p for p in prs if p["number"] in a.pr and p not in chain]
            chain = [p for p in chain if p["number"] in a.pr] + rest
            if rest:
                print("note: not all in one stack; the ones outside it come last",
                      file=sys.stderr)
        by_head = {p["headRefName"]: p for p in prs}
        entries = [dict(number=p["number"], branch=p["headRefName"], base=p["baseRefName"],
                        title=p["title"],
                        base_pr=by_head[p["baseRefName"]]["number"]
                        if p["baseRefName"] in by_head else None) for p in chain]

    spec = dict(title="", lede="", default_branch=None if a.branches else default_branch(repo),
                exclude=DEFAULT_EXCLUDE, tests=DEFAULT_TESTS, prs=[])
    for e in entries:
        head, base = resolve(repo, e["branch"]), resolve(repo, e["base"])
        src, tst, files, defs = outline(repo, base, head, DEFAULT_EXCLUDE, DEFAULT_TESTS)
        tag = f"#{e['number']}" if e["number"] else e["branch"]
        on = f" (open PR #{e['base_pr']}: merge that first)" if e.get("base_pr") else ""
        print(f"\n== {tag} {e['title']}\n   {e['branch']} on {e['base']}{on}: "
              f"{src} source + {tst} test lines")
        for path, n in sorted(files, key=lambda f: -f[1]):
            print(f"   {n:5d}  {path}")
            for d in defs[path][:12]:
                print(f"            {d}")
            if len(defs[path]) > 12:
                print(f"            ... {len(defs[path]) - 12} more")
        spec["prs"].append(dict(e, summary="", group="", tests=[], stops=[]))
    if a.spec:
        json.dump(spec, open(a.spec, "w"), indent=2)
        print(f"\nspec skeleton: {a.spec}")


if __name__ == "__main__":
    main()
