---
name: pr-code-tour
description: Build a "code tour" page for reviewing a pull request or a stack of stacked PRs. One section per PR, each with a handful of stops showing the important code at the PR's head commit, the PR's own new lines tinted, a GitHub link to the exact lines, and a note on what the reviewer should check. Use this whenever the user wants to review, walk through, or get oriented in a PR, a branch, or a chain of PRs before merging ("make a code tour", "walk me through this PR", "help me review the stack", "show me the important parts of each PR", "tour of the changes on this branch"), even if they don't say "tour". Not for hunting bugs or writing review findings; that is a code review.
---

# PR code tour

A tour is a reading guide for a reviewer. For each PR it picks out the few places where
the change actually happens: the new state, the rule, the guard, the call site that wires
it in. It shows that code with the PR's own lines marked. The reviewer reads the stops in
order and opens GitHub only where they want more.

There are two scripts:

- `scripts/stack.py` finds the PRs and outlines what each one changes.
- `scripts/build_tour.py` turns a spec you write into a self-contained page.

The skill handles git and the page. Your part is reading each diff and choosing what is
worth stopping at. Spend your effort there.

## 1. Find the PRs

```bash
git fetch -q
python3 <skill>/scripts/stack.py [PR] --spec <scratchpad>/tour/spec.json
```

- Run it from the repo. With no PR number it starts from the current branch's PR.
- Given one PR, it walks the bases down to the default branch and the heads up to the
  top. `--only` takes just that PR. Use it whenever the user names a single PR: a
  whole stack is the default only when they ask about the stack. Several numbers (`stack.py 194 195 196`) take
  exactly those, in stack order, which is how to tour a run from the middle of a stack.
- `--branches main a b c` works without GitHub: `a` is on `main`, `b` on `a`, and so on.
- It needs `gh`, authenticated.

For each PR it prints:
- the source and test lines added;
- each source file changed, and the definitions added in it;
- whether its base is another open PR, which has to merge first.

It also writes a spec skeleton with the PRs, their base PRs and the default branch filled
in, and no stops.

**Docs and helper scripts are left out by default.** Markdown, `docs/`, data files,
lockfiles, fixtures and snapshots are not counted and are not offered as stops. Tests are
counted apart. If the repo keeps probes or scripts somewhere else (`scripts/`, `tools/`,
`bench/`), add that path to the spec's `exclude` list, unless the user wants them in.

## 2. Read each PR and choose its stops

Read the source diff of every PR:

```bash
git diff $(git merge-base origin/<base> origin/<branch>) origin/<branch> -- <source paths>
```

Read the code itself; the outline from step 1 is only an index. A stop earns its place
if a reviewer who reads only the stops would understand the change and know where it
could go wrong. Good stops include:

- **the new shape**: a new type, column, enum or variant, a changed signature;
- **the rule**: the function where the decision or computation the PR is about happens;
- **guards and invariants**: what is refused, clamped or checked, and the error path;
- **the wiring**: the call site where the new code is reached, which is the place
  reviewers most often miss;
- **existing behaviour that changed**: a condition flipped, an order swapped, a default
  moved. These are short diffs that are easy to skim past.

Skip renames, pure moves, logging, formatting and boilerplate, unless the whole PR is one.

**How many stops.** About one stop per 60–100 source lines, between 1 and 9 per PR.
Order them so they read as a story, usually data, then logic, then wiring.

**Each stop needs:**

- `title`: what this code does, in a few words.
- `note`: what to check here. Write it as the reviewer's question or the risk, in one to
  three sentences, in the code's own vocabulary. For example: "Check that nothing reads
  `label` without filtering on `status == 'open'`." Don't paraphrase the code; they can
  read it. Backticks render as code.
- `before` (optional): where the PR **replaced or deleted** code, show what was there.
  It takes the same location fields as a stop, read at the PR's base (`path` defaults to
  the stop's own), and renders as a collapsed block with the removed lines marked.
  Use it when the old code is what the reviewer must compare against: a rewritten rule,
  a removed guard, a helper deleted in favour of another. The build flags each stop
  whose range replaced 3 or more old lines, so you can decide.
- the location: `path`, plus `anchor`, a regex matched against single lines of the file
  at the PR's head. `nth` picks among repeated matches, `offset` shifts the start (for
  example -2 to include a comment above), and `lines` gives the length. You can use
  `line` (1-based) instead of `anchor`. Anchors survive later commits better.

**Each PR also needs:**

- `summary`: one or two sentences on what changes in behaviour, not which files changed.
- `tests`: the test files that pin it.
- `group` (optional): a label for a run of PRs in a long stack, such as "Phase 1" or
  "Follow-ups", shown under the chart.

For the whole tour, set `title` and a one-line `lede` saying what the tour covers and
what was left out.

### Spec format

```json
{
  "title": "Auth rewrite: code tour",
  "lede": "The 4 PRs from #51 to #54. Docs and migration scripts are left out.",
  "exclude": ["...defaults from stack.py, plus any probe or script paths..."],
  "tests": ["...defaults..."],
  "prs": [
    {"number": 51, "branch": "auth-1-tokens", "base": "main",
     "title": "Tokens carry their scope", "group": "Tokens",
     "summary": "...", "tests": ["tests/test_tokens.py"],
     "stops": [
       {"path": "src/auth/token.py", "anchor": "^class Token\\b", "lines": 24,
        "title": "A token names its scope", "note": "Check ..."},
       {"path": "src/auth/check.py", "anchor": "def require\\(", "offset": -2,
        "lines": 18, "nth": 1, "title": "...", "note": "..."}
     ]}
  ]
}
```

`number` can be `null` for a branch with no PR. A `github` key overrides the URL taken
from `origin`. A stop's `before` looks like
`"before": {"anchor": "def _annual_multiplier", "lines": 12}`.

The page works out the rest for itself, so you don't write it into the spec:
- each stop's tag: `new`, `changed` or `context`;
- each PR's changed files with their counts, sorted into source, test and left out;
- a warning on a PR whose base is an open PR outside the tour, saying that PR merges
  first.

`stack.py` fills in `base_pr` and `default_branch`. Keep them if you write the spec by
hand.

## 3. Build and check

```bash
python3 <skill>/scripts/build_tour.py <scratchpad>/tour/spec.json <scratchpad>/tour/tour.html
```

The build prints every stop as `path:start-end  new k/n | first line`, any `MISSING`
anchors, and a warning if a local branch differs from origin. The tour reads what is
pushed, because its links point at GitHub. Go through that output before showing
anyone:

- **No missing anchors.** Fix any that missed and rebuild.
- **Each stop starts on the line you meant.** Check the printed first line.
- **No stop runs into the next one.** Shorten `lines` if it does.
- **Look at stops with `new 0/n`** (tagged `context`). One meant as context for a change
  is fine; otherwise the anchor probably caught an old copy of the code.
- **Act on `REPLACES n old lines`.** Add a `before` where the old code matters to the
  review. Leave it where it doesn't, such as a rename or a moved block.

Rebuild until the output is clean.

## 4. Publish

The page is one self-contained HTML file with its data inlined:

- **If the Artifact tool is available**, publish `tour.html` as a page, with icon `code`
  and the tour's title. Follow the tool's own first-publish steps.
- **Otherwise**, give the user the file's full path. It opens straight from disk.

Don't restyle the template (`assets/tour.html`). It works in light and dark, on narrow
screens, for one PR or many, and with C-like or `#`-comment languages.

In the reply, give the link and say:

- how many PRs and stops it covers;
- what was left out;
- where the weight is: the few PRs that carry most of the source lines;
- the merge order, if any PR's base is an open PR that isn't in the tour;
- that you can rebuild and republish to the same page when the branches move.

## Refreshing

When new commits land, for example after review fixes, re-run `build_tour.py` on the
same spec and republish to the same file path. Stops follow their anchors, so most
survive. Fix any reported as `MISSING`, and add stops for new code that deserves them.
