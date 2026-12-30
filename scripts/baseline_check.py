"""Bridge Lane Labs baseline check: is this repo a real, started project that follows the shared rules?

Run it from inside any project folder:
    python D:\\dev\\.github\\scripts\\baseline_check.py
CI runs the same script on every pull request (.github/workflows/baseline.yml in BridgeLaneLabs/.github).

It fails if:
  - init.ps1 or init.sh is still there (template setup not finished),
  - "project-template", "Project Template" or the placeholder port 8199 is left in any file
    (HANDOFF.md history notes and links to BridgeLaneLabs/project-template are fine),
  - a compose file publishes a port that isn't on 127.0.0.1,
  - compose.yaml's 127.0.0.1 port isn't the one the handbook's port list gives this repo,
  - any compose file publishes a port the port list gives to another repo,
  - README.md has no "## Status" section,
  - there's no AGENTS.md (the one rules file for every AI tool; CLAUDE.md imports it),
  - docs/WORKFLOW.md is a full copy instead of a short pointer to the handbook.
The rules and the reasons: https://github.com/BridgeLaneLabs/handbook/blob/main/workflow/starting-a-project.md

Options:
  --template          this repo IS the template: placeholders are expected, not errors
  --repo NAME         repo name to look up in the port list (default: this folder's name)
  --ports-file PATH   read the port list from a local file instead of the handbook on GitHub
  --live              also check Docker on this PC: is one of our ports already used by another project's container?
"""
import argparse
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

PORTS_URL = "https://raw.githubusercontent.com/BridgeLaneLabs/handbook/main/workflow/ports.md"
HANDBOOK = "https://github.com/BridgeLaneLabs/handbook/blob/main/workflow"
PLACEHOLDER_PORT = "8199"
TEMPLATE_WORDS = ("project-template", "Project Template", PLACEHOLDER_PORT)
# - "127.0.0.1:8100:8000"   or   - 8000:8000   or   - "0.0.0.0:5432:5432/tcp"
PORT_LINE = re.compile(r"""^\s*-\s*["']?(?:(?P<ip>[\d.]+|\[[^\]]*\]):)?(?P<host>\d+):(?P<inside>\d+)(?:/\w+)?["']?\s*(?:#.*)?$""")
PORT_ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*([a-z0-9][a-z0-9-]*)\s*\|")
ON_CI = os.environ.get("GITHUB_ACTIONS") == "true"


class Report:
    def __init__(self):
        self.errors = 0
        self.lines: list[str] = []

    def say(self, text: str):
        print(text)
        self.lines.append(text)

    def fail(self, msg: str, file: str = "", line: int = 0, fix: str = ""):
        self.errors += 1
        where = f"{file}:{line}" if line else file
        text = f"{msg}" + (f"  Fix: {fix}" if fix else "")
        self.say(f"  FAIL  {where + '  ' if where else ''}{text}")
        if ON_CI:  # also mark the line on the pull request's Files tab
            loc = f" file={file}" + (f",line={line}" if line else "") if file else ""
            print(f"::error{loc}::{text}")

    def ok(self, msg: str):
        self.say(f"  ok    {msg}")


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True)
    if out.returncode != 0:
        return [str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]
    return [f for f in out.stdout.splitlines() if f]


def read_text(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:4096]:
        return None  # binary
    return data.decode("utf-8", errors="replace")


COMPOSE_FILE = re.compile(r"^(docker-)?compose[\w.-]*\.ya?ml$")


def published_ports(texts: dict[str, str]) -> list[tuple[str, int, str, int, int]]:
    """Every published port in these compose files: (file, line, host ip, host port, container port)."""
    out = []
    for f, text in texts.items():
        for n, line in enumerate(text.splitlines(), 1):
            m = PORT_LINE.match(line)
            if m:
                out.append((f, n, m["ip"] or "0.0.0.0", int(m["host"]), int(m["inside"])))
    return out


def live_ports() -> dict[int, list[tuple[str, str]]] | None:
    """Ports published by running containers: port -> [(container, compose project)]. None if Docker isn't reachable."""
    fmt = '{{.Names}}\t{{.Label "com.docker.compose.project"}}\t{{.Ports}}'
    try:
        out = subprocess.run(["docker", "ps", "--format", fmt], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    busy: dict[int, list[tuple[str, str]]] = {}
    for row in out.stdout.splitlines():
        name, project, ports = (row.split("\t") + ["", ""])[:3]
        for m in re.finditer(r":(\d+)->", ports):
            busy.setdefault(int(m[1]), [])
            if (name, project) not in busy[int(m[1])]:
                busy[int(m[1])].append((name, project))
    return busy


def port_list(ports_file: str | None) -> dict[str, int]:
    if ports_file:
        text = Path(ports_file).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(PORTS_URL, timeout=20) as r:
            text = r.read().decode("utf-8")
    return {m[2]: int(m[1]) for line in text.splitlines() if (m := PORT_ROW.match(line))}


def main() -> int:
    ap = argparse.ArgumentParser(description="Bridge Lane Labs baseline check")
    ap.add_argument("--template", action="store_true")
    ap.add_argument("--repo", default="")
    ap.add_argument("--ports-file", default="")
    ap.add_argument("--live", action="store_true", help="also check running containers (on your PC, before docker compose up)")
    ap.add_argument("path", nargs="?", default=".")
    a = ap.parse_args()

    root = Path(a.path).resolve()
    repo = a.repo or root.name
    files = tracked_files(root)
    r = Report()
    r.say(f"Baseline check for {repo}" + (" (template)" if a.template else ""))

    # 1. Template setup finished
    left = [f for f in ("init.ps1", "init.sh") if f in files]
    if left and not a.template:
        r.fail(f"Template setup files still here: {', '.join(left)}.", left[0],
               fix="run init.ps1 if you haven't, then delete init.ps1 and init.sh.")
    else:
        r.ok("template setup finished")

    # 2. No template words or placeholder port left
    found = 0
    if not a.template:
        for f in files:
            if f.startswith(".github/workflows/") or f.endswith("HANDOFF.md"):
                continue  # workflow calls and handoff history may name the template on purpose
            text = read_text(root / f)
            if text is None:
                continue
            for n, line in enumerate(text.splitlines(), 1):
                line = line.replace("BridgeLaneLabs/project-template", "")  # a link to the template is fine
                for word in TEMPLATE_WORDS:
                    if word in line:
                        found += 1
                        if found <= 20:
                            r.fail(f'Template placeholder "{word}" left in.', f, n,
                                   fix="run init.ps1, or replace it with this project's name / port.")
                        break
    if not found:
        r.ok("no template placeholders left")

    # 3. Ports: 127.0.0.1 only, compose.yaml uses this repo's listed port, and no port belongs to another repo
    compose_files = [f for f in files if COMPOSE_FILE.match(f)]
    published = published_ports({f: read_text(root / f) or "" for f in compose_files})
    bad = 0
    for f, n, ip, host, inside in published:
        if ip != "127.0.0.1":
            bad += 1
            r.fail(f"Port {host} is open to your whole network.", f, n,
                   fix=f'write it as "127.0.0.1:{host}:{inside}".')
    if not bad:
        r.ok("every published port is on 127.0.0.1")

    owners: dict[int, str] = {}
    if not a.template:
        try:
            owners = {port: name for name, port in port_list(a.ports_file or None).items()}
        except Exception as e:  # network trouble shouldn't hide the other results
            r.fail(f"Couldn't read the port list ({e}).")
    mine = {p for p, name in owners.items() if name == repo}
    taken = 0
    for f, n, ip, host, inside in published:
        owner = owners.get(host)
        if owner and owner != repo:
            taken += 1
            r.fail(f"Port {host} belongs to {owner} in the port list; both can't run at once.", f, n,
                   fix=f"use this repo's own port{' ' + str(min(mine)) if mine else ''}. See {HANDBOOK}/ports.md")
    if owners and not taken:
        r.ok("no port here belongs to another repo")

    if "compose.yaml" in files:
        local_ports = [host for f, n, ip, host, inside in published if f == "compose.yaml" and ip == "127.0.0.1"]
        want = int(PLACEHOLDER_PORT) if a.template else (min(mine) if mine else None)
        if not a.template and owners and want is None:
            r.fail(f"{repo} isn't in the port list.", "compose.yaml",
                   fix=f"add a row for it in {HANDBOOK}/ports.md (next free port), then use that port.")
        if want:
            if want in local_ports:
                r.ok(f"compose.yaml uses its listed port {want}")
            else:
                got = ", ".join(map(str, local_ports)) or "none"
                r.fail(f"compose.yaml should publish 127.0.0.1:{want} (from the port list); it publishes {got}.",
                       "compose.yaml", fix=f'ports: ["127.0.0.1:{want}:8000"]. See {HANDBOOK}/ports.md')

    # 3b. --live (on your PC): is one of our ports in use right now by a container from another project?
    if a.live:
        project = repo
        if "compose.yaml" in files:
            m = re.search(r"^name:\s*([\w.-]+)", read_text(root / "compose.yaml") or "", re.MULTILINE)
            project = m[1] if m else root.name
        busy = live_ports()
        if busy is None:
            r.ok("live check skipped (Docker isn't running)")
        else:
            clash = 0
            for f, n, ip, host, inside in published:
                for container, other in busy.get(host, []):
                    if other != project:
                        clash += 1
                        r.fail(f"Port {host} is in use right now by {container} (project {other or 'unknown'}).", f, n,
                               fix=f"stop it (docker compose -p {other} down) or fix whichever of the two isn't using its listed port.")
            if not clash:
                r.ok("none of these ports is in use by another project right now")

    # 4. README says what's real
    readme = read_text(root / "README.md") if "README.md" in files else None
    if readme is None:
        r.fail("No README.md.", fix="add one with a ## Status section.")
    elif not re.search(r"^##\s+Status\b", readme, re.MULTILINE):
        r.fail("README.md has no '## Status' section.", "README.md",
               fix="add '## Status' with 'What works today' and 'Planned' (or 'Status: scaffold only').")
    else:
        r.ok("README has a Status section")

    # 5. One set of rules for every AI tool
    if "AGENTS.md" in files:
        r.ok("AGENTS.md is there")
    else:
        r.fail("No AGENTS.md.", fix="move the rules from CLAUDE.md into AGENTS.md, and make CLAUDE.md just '@AGENTS.md' (see the project template).")

    # 6. WORKFLOW.md is a pointer, not a stale copy
    wf = read_text(root / "docs/WORKFLOW.md") if "docs/WORKFLOW.md" in files else None
    if wf is not None and len(wf.splitlines()) > 30:
        r.fail("docs/WORKFLOW.md is a full copy; copies go stale.", "docs/WORKFLOW.md",
               fix=f"replace it with the short pointer to {HANDBOOK}/shipping.md (see the project template).")
    else:
        r.ok("docs/WORKFLOW.md points to the handbook (or isn't there)")

    print(f"\n{'PASSED' if not r.errors else f'FAILED: {r.errors} problem(s)'}")
    return 1 if r.errors else 0


if __name__ == "__main__":
    sys.exit(main())
