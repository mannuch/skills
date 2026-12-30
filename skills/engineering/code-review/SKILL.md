---
name: code-review
description: "Review the changes since a fixed point (commit, branch, tag, or merge-base) along three axes: Standards (does the code follow this repo's documented coding standards?), Spec (does the code match what the originating issue/spec asked for?) and Bugs (does the code do something wrong, whatever the issue says?). Runs the reviews in parallel sub-agents and reports them side by side. Use when the user wants to review a branch, a PR, work-in-progress changes, or asks to \"review since X\"."
---

Three-axis review of the changes since a fixed point the user supplies:

- **Standards**: does the code conform to this repo's documented coding standards?
- **Spec**: does the code faithfully implement the originating issue / spec?
- **Bugs**: does the code do something wrong: crash, corrupt state, or give a wrong answer?

The axes run as **parallel sub-agents** so they don't pollute each other's context, then this skill aggregates their findings. Start every sub-agent with a fresh context window.

The issue tracker should have been provided to you. If not, tell the user to run `/setup-matt-pocock-skills`.

## Process

### 1. Pin the fixed point

Whatever the user said is the fixed point (a commit SHA, branch name, tag, `main`, `HEAD~5`, etc.). If they didn't specify one, ask for it.

The diff is `git diff --merge-base <fixed-point>` plus the untracked files (`git ls-files --others --exclude-standard`). List the commits with `git log <fixed-point>..HEAD --oneline`.

Before going further, confirm the fixed point resolves (`git rev-parse <fixed-point>`) and the diff is non-empty. A bad ref or empty diff should fail here, not inside three parallel sub-agents.

### 2. Identify the spec source

Look for the originating spec, in this order:

1. Issue references in the commit messages (`#123`, `Closes #45`, GitLab `!67`, etc.), fetched via the workflow in the tracker doc.
2. A path the user passed as an argument.
3. A spec file under `docs/`, `specs/`, or `.scratch/` matching the branch name or feature.
4. If nothing is found, ask the user where the spec is. If they say there isn't one, the **Spec** sub-agent will skip and report "no spec available".

### 3. Identify the standards sources

Search the repo for every file that documents how code should be written. When `CODING_STANDARDS.md` or `CONTRIBUTING.md` exists, it must be on the list.

On top of whatever the repo documents, the Standards axis always carries the **smell baseline** below: a fixed set of Fowler code smells (_Refactoring_, ch.3) that applies even when a repo documents nothing. Two rules bind it:

- **The repo overrides.** A documented repo standard always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation. Like any standard here, skip anything tooling already enforces.

Each smell reads *what it is* → *how to fix*; match it against the diff:

- **Mysterious Name**: a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code**: the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy**: a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps**: the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession**: a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches**: the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery**: one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change**: one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality**: abstraction, parameters, or hooks added for needs the spec doesn't have. → delete it; inline back until a real need shows.
- **Message Chains**: long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man**: a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest**: a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.

### 4. Spawn the sub-agents in parallel

Issue the three sub-agent calls together, in the foreground, and aggregate the reports they return.

**Standards sub-agent prompt** should include:

- Both diff commands and the commit list.
- The list of standards-source files you found in step 3, **plus the smell baseline from step 3** pasted in full (the sub-agent has no other access to it).
- The brief: "Report, per file/hunk where relevant, (a) every place the diff violates a documented standard: cite the standard (file + the rule); and (b) any baseline smell you spot: name it and quote the hunk. Distinguish hard violations from judgement calls: documented-standard breaches can be hard, but baseline smells are always judgement calls, and a documented repo standard overrides the baseline. Skip anything tooling enforces."

**Spec sub-agent prompt** should include:

- Both diff commands and the commit list.
- The path or fetched contents of the spec.
- The brief: "Report: (a) requirements the spec asked for that are missing or partial; (b) behaviour in the diff that wasn't asked for (scope creep); (c) requirements that look implemented but where the implementation looks wrong. Quote the spec line for each finding."

**Bugs sub-agent prompt** should include:

- Both diff commands and the commit list, and a scratch directory outside the repo for any script it writes.
- **Not** the spec's account of why the change is right, nor the PR description: this reviewer should judge what the code does, not what it was meant to do.
- The checklist below, pasted in full (the sub-agent has no other access to it).
- The brief: "Find bugs. Read the changed code *and its callers and readers*, not only the hunks. For each candidate, name the concrete input or state and the wrong result it gives, then try to confirm it: trace the code path, or write and run a small script. Report each as **confirmed** (say how: reproduced, or traced) or **plausible** (say what you could not check). Drop anything you can refute. Say whether the change introduced it or it was there before. Do not report style, naming or missing features. Do not edit the repo."

What to look for:

- **The same bug next door**: the change fixes one path; do sibling handlers, other callers, or the mirror case have it too?
- **A fix that stops short**: is there a second condition, gate or early return that still sees the old value?
- **Order**: is state written before everything that reads it, and not after?
- **Boundaries**: empty, zero, negative, exactly at the limit, first and last day, off by one, rounding.
- **Absent values**: a `None`, a missing key or a default argument that silently picks the wrong behaviour.
- **Failure paths**: an error swallowed, state left half-written, a retry that does the thing twice.
- **Shared assumptions**: a definition changed in one place while another reader still uses the old one.
- **Concurrency and shared state**: caches keyed too loosely, mutable defaults, globals.
- **Tests**: would the new test fail without the fix? One that passes either way hides a bug.

If the spec is missing, skip the Spec sub-agent and note this in the final report. The Bugs sub-agent always runs.

### 5. Check the bugs yourself

A sub-agent's bug report is a claim. Before passing one on, confirm it in the code, and run the reproduction if there is one. Move any you could not confirm to **plausible**, and drop any that turn out wrong.

### 6. Aggregate

Present the reports under `## Bugs`, `## Standards` and `## Spec` headings, verbatim or lightly cleaned. Give each bug its cause, its effect, how likely it is, and whether the change introduced it. Do **not** merge or rerank findings across axes, because they are deliberately separate (see _Why three axes_). If two axes found the same thing, report it once, under Bugs, and mention it in the other.

End with a one-line summary: total findings per axis, and the worst issue _within each axis_ (if any). Don't pick a single winner across axes: that's the reranking the separation exists to prevent.

## Why three axes

A change can pass two axes and fail the third:

- Code that follows every standard but implements the wrong thing → **Standards pass, Spec fail.**
- Code that does exactly what the issue asked but breaks the project's conventions → **Spec pass, Standards fail.**
- Code that is clean and does what the issue asked, but crashes on an input the issue never mentioned → **Standards and Spec pass, Bugs fail.**

Reporting them separately stops one axis from masking another.
