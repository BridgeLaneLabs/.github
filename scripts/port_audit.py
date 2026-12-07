"""Port audit: every Bridge Lane Labs repo at once, against the handbook's port list.

The baseline check only protects repos that call it. This audit looks at all of them, including
repos that haven't been rolled out yet and work-in-progress branches, so a clash shows up before
two projects fight over a port on someone's PC.

Run it on your PC (reads the clones in D:\\dev, every remote branch, no token needed):
    python D:\\dev\\.github\\scripts\\port_audit.py --local D:\\dev
CI runs it against GitHub every day (.github/workflows/port-audit.yml):
    python scripts/port_audit.py --org BridgeLaneLabs

It fails if:
  - a port the list gives to one repo is published by another repo (any branch),
  - two repos publish the same port and neither owns it in the list,
  - a repo publishes a port but has no row in the list,
  - a repo still has the template's placeholder port 8199.
Local mode looks at each clone's working folder, its default branch, and remote branches not yet merged into it.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from baseline_check import COMPOSE_FILE, HANDBOOK, PLACEHOLDER_PORT, port_list, published_ports  # noqa: E402

API = "https://api.github.com"


# ---------- where compose files come from ----------

def gh(path: str, token: str):
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json",
                                                      **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def from_org(org: str, token: str) -> tuple[dict, list[str]]:
    """{(repo, branch): {file: text}} for each repo's default branch and every open PR branch."""
    found, notes = {}, []
    repos, page = [], 1
    while True:
        batch = gh(f"/orgs/{org}/repos?per_page=100&page={page}&type=all", token)
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    for repo in repos:
        if repo.get("archived"):
            continue
        name = repo["name"]
        branches = {repo["default_branch"]}
        try:
            branches |= {pr["head"]["ref"] for pr in gh(f"/repos/{org}/{name}/pulls?state=open&per_page=100", token)
                         if pr["head"]["repo"] and pr["head"]["repo"]["full_name"] == f"{org}/{name}"}
        except Exception as e:
            notes.append(f"{name}: couldn't list pull requests ({e})")
        for br in sorted(branches):
            try:
                items = gh(f"/repos/{org}/{name}/contents/?ref={br}", token)
            except Exception:
                continue
            texts = {}
            for it in items:
                if it["type"] == "file" and COMPOSE_FILE.match(it["name"]):
                    with urllib.request.urlopen(it["download_url"], timeout=30) as r:
                        texts[it["name"]] = r.read().decode("utf-8", errors="replace")
            if texts:
                found[(name, br)] = texts
    if not token:
        notes.append("No token: private repos weren't visible. Add a PORT_AUDIT_TOKEN secret to see them.")
    return found, notes


def from_local(root: Path, org: str) -> tuple[dict, list[str]]:
    """{(repo, branch): {file: text}} for each clone of an org repo under root: its working folder and every origin/* branch."""
    found, notes, skipped = {}, [], []
    for d in sorted(p for p in root.iterdir() if (p / ".git").exists()):
        url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=d, capture_output=True, text=True).stdout.strip()
        if f"/{org}/".lower() not in url.lower() + "/":
            skipped.append(d.name)
            continue
        name = re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1]) if url else d.name
        texts = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in d.iterdir()
                 if p.is_file() and COMPOSE_FILE.match(p.name)}
        if texts:
            found[(name, "(working folder)")] = texts
        # The default branch, plus branches with work not merged into it (old merged branches are history, not risk).
        default = subprocess.run(["git", "rev-parse", "--abbrev-ref", "origin/HEAD"], cwd=d, capture_output=True,
                                 text=True).stdout.strip() or "origin/main"
        unmerged = subprocess.run(["git", "branch", "-r", "--no-merged", default, "--format=%(refname:short)"],
                                  cwd=d, capture_output=True, text=True).stdout.split()
        refs = [default, *[r for r in unmerged if r.startswith("origin/")]]
        for ref in refs:
            if ref.endswith("/HEAD") or ref == "origin":
                continue
            ls = subprocess.run(["git", "ls-tree", "--name-only", ref], cwd=d, capture_output=True, text=True).stdout.split()
            texts = {}
            for f in ls:
                if COMPOSE_FILE.match(f):
                    texts[f] = subprocess.run(["git", "show", f"{ref}:{f}"], cwd=d, capture_output=True,
                                              text=True, encoding="utf-8", errors="replace").stdout
            if texts:
                found[(name, ref.removeprefix("origin/"))] = texts
    if skipped:
        notes.append(f"Not {org} repos, skipped: {', '.join(skipped)}")
    notes.append("Local mode reads what's fetched. Run `git fetch` in a repo to include its newest branches.")
    return found, notes


# ---------- the audit ----------

def audit(found: dict, owners: dict[int, str]) -> list[str]:
    listed = set(owners.values())
    problems = []
    users = defaultdict(set)  # port -> {repo}
    for (repo, br), texts in sorted(found.items()):
        for f, n, ip, host, inside in published_ports(texts):
            if f.startswith("compose.prod") or host == int(PLACEHOLDER_PORT) and repo == "project-template":
                continue
            owner = owners.get(host)
            where = f"{repo} @ {br}: {f}:{n}"
            if host == int(PLACEHOLDER_PORT):
                problems.append(f"TEMPLATE    {where} still has the template's placeholder port {host}: template setup isn't finished.")
                continue
            users[host].add(repo)
            if owner and owner != repo:
                problems.append(f"CLASH       {where} publishes {host}, which belongs to {owner}.")
            elif not owner and repo not in listed:
                problems.append(f"UNLISTED    {where} publishes {host}, and {repo} has no row in the port list.")
    for port, repos in sorted(users.items()):
        if len(repos) > 1 and port not in owners:
            problems.append(f"SHARED      port {port} is published by {', '.join(sorted(repos))}, and nobody owns it in the list.")
    return sorted(set(problems))


def main() -> int:
    ap = argparse.ArgumentParser(description="Bridge Lane Labs port audit")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--org", help="GitHub org to read (uses GH_TOKEN / GITHUB_TOKEN if set)")
    g.add_argument("--local", help="folder holding the clones, e.g. D:\\dev")
    ap.add_argument("--owner", default="BridgeLaneLabs", help="with --local: only clones of this org's repos")
    ap.add_argument("--ports-file", default="")
    a = ap.parse_args()

    owners = {port: name for name, port in port_list(a.ports_file or None).items()}
    if a.org:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
        found, notes = from_org(a.org, token)
    else:
        found, notes = from_local(Path(a.local), a.owner)
    problems = audit(found, owners)

    repos = sorted({r for r, _ in found})
    lines = [f"Port audit: {len(repos)} repos, {len(found)} branches with compose files, {len(owners)} ports in the list.", ""]
    lines += problems or ["No clashes. Every published port matches the port list."]
    lines += ["", *[f"Note: {n}" for n in notes], f"Port list: {HANDBOOK}/ports.md"]
    print("\n".join(lines))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Port audit\n\n```\n" + "\n".join(lines) + "\n```\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
