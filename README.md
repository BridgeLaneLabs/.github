# BridgeLaneLabs/.github

Two jobs, both org-wide:

1. **`profile/`**: the org's public profile page on GitHub.
2. **Shared CI**: workflows every Bridge Lane Labs repo calls instead of keeping its own copy. Fix it here once, and every repo gets it on its next version bump.

| Workflow | What it does | Call it with |
|---|---|---|
| [`baseline.yml`](.github/workflows/baseline.yml) | The baseline check: template setup finished, no placeholders, ports on `127.0.0.1` and matching the [port list](https://github.com/BridgeLaneLabs/handbook/blob/main/workflow/ports.md), README has a Status section, AGENTS.md is there, WORKFLOW.md is a pointer. | `uses: BridgeLaneLabs/.github/.github/workflows/baseline.yml@v1` |
| [`port-audit.yml`](.github/workflows/port-audit.yml) | Runs here every day, not called by repos: checks **every** org repo and every open PR branch against the port list, so a clash shows up even in repos not rolled out yet. Needs a `PORT_AUDIT_TOKEN` secret to see private repos. | (scheduled) |
| [`python-app.yml`](.github/workflows/python-app.yml) | Test, build & ship to UAT for a FastAPI + Docker project: tests, build-and-check, publish to GHCR on `main`. | `uses: BridgeLaneLabs/.github/.github/workflows/python-app.yml@v1` |

The project template's `.github/workflows/ci.yml` shows both calls. What "started" means and why: [Starting a project](https://github.com/BridgeLaneLabs/handbook/blob/main/workflow/starting-a-project.md).

## Run the baseline check on your PC

From inside a project folder (clone this repo to `D:\dev\.github` once):

```
python D:\dev\.github\scripts\baseline_check.py
```

## Check ports on your PC

Before `docker compose up` in any project, this tells you if its port is already taken by another repo in the list **or by a container running right now**:

```
python D:\dev\.github\scripts\baseline_check.py --live
```

And this checks every clone in `D:\dev` at once (working folders and unmerged branches):

```
python D:\dev\.github\scripts\port_audit.py --local D:\dev
```

## Versions

Repos call a version tag (`@v1`), never `@main`, so a change here can't break every repo at once.

- **A fix that changes no rules:** merge, then move the tag: `git tag -f v1 && git push -f origin v1`. Every repo gets it on its next run.
- **A new rule** (something that could turn a green repo red): merge, tag `v2`, then bump repos one pull request at a time.

If you change `baseline_check.py`, keep `tools-ref` in `baseline.yml` equal to the tag.
