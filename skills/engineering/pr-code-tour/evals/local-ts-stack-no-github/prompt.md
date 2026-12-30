---
tags: [skill-creator]
max_turns: 60
timeout_seconds: 1800
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

In the ratelimit repo I've got two stacked branches, limiter-1-bucket on main and limiter-2-wire on top of it. Haven't pushed or opened PRs yet. Walk me through what each one changes so I can review before I push. Ignore the docs and the bench script.

Input files: ratelimit (a git repo; build it with make-ts-repo.sh)
