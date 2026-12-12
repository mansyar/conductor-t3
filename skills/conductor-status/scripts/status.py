"""Deterministic, read-only status, drift, roadmap, and doctor inspector for Conductor."""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys

CONDUCTOR_DIR = "conductor"
VERSION_RE = re.compile(r"conductor[-_ ]?version\s*:\s*(\d+)", re.IGNORECASE)
TRACK_LINE_RE = re.compile(
    r"^\s*-\s*\[([ ~x-])\]\s*\*\*Track:\s*(.+?)\*\*\s*(?:—|--|-)\s*\[([^\]]+)\]\(([^)]+)\)(?:\s*(?:—|--|-)\s*(\S+))?(?:\s*(?:—|--|-)\s*(\S+))?"
)
PHASE_HEADING_RE = re.compile(r"^##\s+Phase\s+(R?\d+)\s*:\s*(.+?)\s*$")
TASK_LINE_RE = re.compile(r"^\s*-\s*\[([ xX~-])\]\s*\*\*(P\d+\.T\d+(?:\.\d+)?)\s*:")
REVIEW_TASK_RE = re.compile(r"^\s*-\s*\[([ xX~-])\]\s*\*\*(R\d+\.T\d+(?:\.\d+)?)\s*:")
FIELD_RE = re.compile(r"^\s*(?:-\s*)?\*\*([A-Za-z ]+):\*\*\s*(.+?)\s*$")
NEXT_RM_RE = re.compile(r"<!--\s*next-rm-id\s*:\s*(\d+)\s*-->", re.IGNORECASE)
TRACK_BRANCH_PREFIXES = ("feat/", "fix/", "chore/", "refactor/", "revert/")


def _read(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _run_git(*args):
    try:
        res = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except OSError as exc:
        return 127, "", str(exc)


def _detect_host():
    t3code = bool(
        os.environ.get("T3CODE_THREAD_ID")
        or os.environ.get("T3_ACP_MCP_ENDPOINT")
        or os.environ.get("T3_ACP_MCP_CALL")
    )
    opencode = bool(
        os.environ.get("OPENCODE")
        or os.environ.get("OPENCODE_SESSION_ID")
        or os.environ.get("AI_AGENT", "").lower() == "opencode"
        or os.path.isdir(".opencode")
        or os.path.isfile("opencode.json")
        or os.path.isfile("opencode.jsonc")
    )
    host = "t3code" if t3code else ("opencode" if opencode else "generic")
    return host, t3code, opencode


def _parse_workflow_config(workflow_text):
    """Lightweight parser for the ## Workflow Config YAML block (stdlib only)."""
    cfg = {
        "git.base_branch": "main",
        "git.fetch": True,
        "pr.enabled": True,
        "pr.tool": "gh",
        "pr.base": None,
        "pr.media": "always",
        "pr.watch_ci": False,
        "pr.watch_timeout_minutes": 15,
        "pr.merge_method": "merge",
        "agents.phase": "inherit",
        "agents.reviewer": "inherit",
        "tower.enabled": False,
        "tower.max_parallel": 3,
        "tower.report_mode": "queue",
        "tower.impl_model": "inherit",
    }
    has_block = "## Workflow Config" in workflow_text
    if not has_block:
        return cfg, False, {}

    match = re.search(
        r"##\s+Workflow Config.*?```ya?ml\s*\n(.*?)```",
        workflow_text,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        return cfg, False, {}

    section = None
    commands = {}
    for raw in match.group(1).splitlines():
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if indent == 0 and line.endswith(":"):
            section = line[:-1].strip()
            continue
        if ":" not in line or section is None:
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if val.startswith('"') and val.endswith('"'):
            val = val[1:-1]
        elif val.startswith("'") and val.endswith("'"):
            val = val[1:-1]
        elif val.lower() == "true":
            val = True
        elif val.lower() == "false":
            val = False
        elif val.isdigit():
            val = int(val)
        full_key = f"{section}.{key}"
        if full_key in cfg:
            cfg[full_key] = val
        if section == "commands":
            commands[key] = val

    if not cfg["pr.base"]:
        cfg["pr.base"] = cfg["git.base_branch"]
    return cfg, True, commands


# Control-tower ledger states that occupy a parallel slot (rules/conductor_t3code.md §7).
# "queued" and "cleaned" hold no slot; "blocked"/"awaiting-decision" hold theirs so a
# stalled track cannot be silently over-subscribed.
_TOWER_SLOT_STATES = {
    "running", "rework", "reviewing", "action-needed",
    "awaiting-merge", "awaiting-decision", "blocked", "merging", "merged", "failed",
}
_TOWER_AWAITING_STATES = {"awaiting-merge", "awaiting-decision", "blocked", "action-needed"}


def _tower_int(value, default):
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        return default
    return ivalue if ivalue > 0 else default


def _parse_control_tower(cfg_max_parallel, cfg_impl_model="inherit"):
    """Parse .conductor/control-tower.json (tower runtime binding + ledger); absent -> inactive."""
    tower = {
        "present": False,
        "invalid": False,
        "active": False,
        "thread_id": None,
        "link": None,
        "environment_id": None,
        "max_parallel": _tower_int(cfg_max_parallel, 3),
        "report_mode": "queue",
        "impl_model": cfg_impl_model or "inherit",
        "tracks": {},
        "slots_used": 0,
        "slots_free": None,
        "awaiting_decision": [],
    }
    path = os.path.join(".conductor", "control-tower.json")
    if not os.path.isfile(path):
        return tower
    tower["present"] = True
    data = _load_json(path)
    if not isinstance(data, dict):
        tower["invalid"] = True
        return tower
    tower["active"] = data.get("active") is True
    tower["thread_id"] = data.get("thread_id")
    tower["link"] = data.get("link")
    tower["environment_id"] = data.get("environment_id")
    tower["report_mode"] = data.get("report_mode") or "queue"
    # The runtime file mirrors workflow policy at activation; a declared tower's
    # runtime value wins locally (declared-but-policy-off projects).
    tower["max_parallel"] = _tower_int(data.get("max_parallel"), tower["max_parallel"])
    tracks = data.get("tracks")
    if isinstance(tracks, dict):
        tower["tracks"] = {tid: t for tid, t in tracks.items() if isinstance(t, dict)}
    tower["slots_used"] = sum(
        1 for t in tower["tracks"].values() if t.get("state") in _TOWER_SLOT_STATES
    )
    tower["slots_free"] = max(0, tower["max_parallel"] - tower["slots_used"])
    tower["awaiting_decision"] = sorted(
        tid for tid, t in tower["tracks"].items() if t.get("state") in _TOWER_AWAITING_STATES
    )
    return tower


def _parse_tracks_registry(text):
    entries = []
    seen = {}
    duplicates = []
    for lineno, line in enumerate(text.splitlines(), 1):
        m = TRACK_LINE_RE.match(line)
        if not m:
            continue
        marker, title, track_id, link, track_type, priority = m.groups()
        if track_id in seen:
            duplicates.append(track_id)
        seen[track_id] = lineno
        entries.append(
            {
                "id": track_id,
                "title": title.strip(),
                "marker": marker,
                "link": link.strip(),
                "type": track_type,
                "priority": priority,
            }
        )
    return entries, duplicates


def _resolve_track_dir(track_id):
    active_dir = os.path.join(CONDUCTOR_DIR, "tracks", track_id)
    archive_dir = os.path.join(CONDUCTOR_DIR, "archive", track_id)
    in_active = os.path.isdir(active_dir)
    in_archive = os.path.isdir(archive_dir)
    if in_active:
        return active_dir, False, in_active and in_archive
    if in_archive:
        return archive_dir, True, False
    return None, False, False


def _parse_plan(plan_text):
    phases = []
    current = None
    for line in plan_text.splitlines():
        hm = PHASE_HEADING_RE.match(line)
        if hm:
            pid, pname = hm.groups()
            current = {
                "id": pid,
                "name": pname,
                "is_review": pid.startswith("R"),
                "status": "pending",
                "result": None,
                "checkpoint": None,
                "evidence": None,
                "depends_on": "none",
                "tasks_total": 0,
                "tasks_done": 0,
            }
            phases.append(current)
            continue
        if current is None:
            continue
        fm = FIELD_RE.match(line)
        if fm:
            k = fm.group(1).strip().lower()
            v = fm.group(2).strip()
            if k == "status":
                current["status"] = v.lower()
            elif k == "result":
                current["result"] = v.lower()
            elif k == "checkpoint":
                current["checkpoint"] = v.strip("`")
            elif k == "evidence":
                current["evidence"] = v.strip("`")
            elif k == "depends on":
                current["depends_on"] = v
            continue
        tm = REVIEW_TASK_RE.match(line) if current["is_review"] else TASK_LINE_RE.match(line)
        if tm:
            current["tasks_total"] += 1
            if tm.group(1).lower() == "x":
                current["tasks_done"] += 1

    impl_phases = [p for p in phases if not p["is_review"]]
    review_phases = [p for p in phases if p["is_review"]]
    verified_impl = [p for p in impl_phases if p["status"] == "verified"]
    last_cp = verified_impl[-1]["checkpoint"] if verified_impl else None
    return {
        "phases": phases,
        "phases_total": len(impl_phases),
        "phases_verified": len(verified_impl),
        "tasks_total": sum(p["tasks_total"] for p in impl_phases),
        "tasks_done": sum(p["tasks_done"] for p in impl_phases),
        "last_checkpoint": last_cp,
        "has_pending_review_phase": any(
            p["status"] != "verified" for p in review_phases
        ),
        "has_blocked_phase": any(p["status"] == "blocked" for p in phases),
    }


def _parse_review(review_text):
    if not review_text:
        return None, None
    verdict = None
    doc_sync = None
    for line in review_text.splitlines():
        fm = FIELD_RE.match(line)
        if not fm:
            continue
        k = fm.group(1).strip().lower()
        v = fm.group(2).strip().strip("`")
        if k == "verdict" and verdict is None:
            verdict = v
        elif k == "doc sync" and doc_sync is None:
            doc_sync = v.lower()
    return verdict, doc_sync


def _branch_exists(branch):
    if not branch:
        return False
    rc, _, _ = _run_git("show-ref", "--verify", "--quiet", f"refs/heads/{branch}")
    return rc == 0


def _is_ancestor(ancestor, descendant):
    if not ancestor or not descendant:
        return False
    rc, _, _ = _run_git("merge-base", "--is-ancestor", ancestor, descendant)
    return rc == 0


def _resolve_base_ref(base_branch):
    for ref in (f"origin/{base_branch}", base_branch, "origin/main", "main", "master"):
        rc, _, _ = _run_git("rev-parse", "--verify", "--quiet", ref)
        if rc == 0:
            return ref
    return None


def _parse_iso_age_days(ts):
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        now = datetime.datetime.now(datetime.timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return (now - dt).days
    except ValueError:
        return None


def _derive_state(
    marker,
    meta,
    plan_info,
    deps_unmet,
    has_remote,
    pr_enabled,
    warnings,
):
    status = (meta.get("status") or "").lower()
    if marker == "-" or status in ("reverted", "abandoned"):
        if status == "abandoned":
            return "abandoned"
        return "reverted"
    if meta.get("legacy") is True:
        return "legacy"
    if status == "blocked" or (plan_info and plan_info["has_blocked_phase"]):
        return "blocked"
    if deps_unmet:
        return "blocked"

    review_verdict = (meta.get("review_verdict") or "").upper()
    if review_verdict in ("BLOCK", "SUPERSEDED") or (
        plan_info and plan_info["has_pending_review_phase"]
    ):
        return "fixes"

    prog = (
        {
            "phases_total": plan_info["phases_total"],
            "phases_verified": plan_info["phases_verified"],
        }
        if plan_info
        else meta.get("progress") or {}
    )
    all_verified = (
        prog.get("phases_total", 0) > 0
        and prog.get("phases_verified", 0) >= prog.get("phases_total", 0)
    )
    if all_verified or marker == "x" or status == "complete":
        if marker == "x" and status not in ("complete", ""):
            warnings.append(
                f"Registry is [x] but metadata.status is '{status}'."
            )
            return "drift"
        if all_verified:
            if not review_verdict:
                return "in_review"
            doc_sync = (meta.get("doc_sync") or "pending").lower()
            if doc_sync == "pending":
                return "doc_sync"
            if not has_remote or not pr_enabled:
                return "complete"
            if meta.get("pr_url"):
                return "complete" if status == "complete" and not _branch_exists(meta.get("branch")) else "pr_open"
            return "drift"
        if marker == "x" and status == "complete":
            if not has_remote or not pr_enabled:
                return "complete"
            return "pr_open" if meta.get("pr_url") else "drift"

    if marker == "~" or status == "in_progress":
        return "in_progress"
    if marker == " " or status in ("new", "ready", ""):
        return "ready"
    return "drift"


def _next_action(state, meta, plan_info, archived, branch_live, branch_merged, pr_enabled, has_remote):
    if state == "legacy":
        return "Recreate with conductor-new-track or repair the spec/plan"
    if state == "ready":
        return "Implement Phase 1"
    if state == "in_progress":
        if plan_info:
            for p in plan_info["phases"]:
                if not p["is_review"] and p["status"] != "verified":
                    return f"Implement Phase {p['id']}"
        return "Continue implementation"
    if state == "blocked":
        return "Resolve blocker or unmet dependency"
    if state == "in_review":
        return "Run conductor-review"
    if state == "fixes":
        return "Implement review fixes"
    if state == "doc_sync":
        return "Run post-review doc sync"
    if state == "pr_open":
        return "Await review/merge (run status --pr for live CI)"
    if state == "complete":
        if not archived:
            return "Archive the track directory on the base branch (legacy layout)"
        if branch_live and branch_merged:
            return "Run conductor-implement cleanup"
        return "None"
    if state == "reverted":
        if not meta.get("revert_pr_url") and has_remote and pr_enabled:
            return "Open the revert PR manually"
        if meta.get("revert_pr_url"):
            return "Review and merge revert PR"
        return "None"
    if state == "drift":
        if has_remote and pr_enabled and not meta.get("pr_url"):
            return "Open PR"
        return "Inspect drift warnings"
    return "None"


def _parse_roadmap(roadmap_text):
    if not roadmap_text:
        return None
    rm_match = NEXT_RM_RE.search(roadmap_text)
    next_id = int(rm_match.group(1)) if rm_match else None
    buckets = {"Now": [], "Next": [], "Later": [], "Dropped": []}
    current = None
    seen_ids = set()
    duplicate_ids = []
    for raw in roadmap_text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            name = line[3:].strip()
            current = name if name in buckets else None
            continue
        if not current or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells or cells[0].lower() == "id" or set(cells[0]) <= {"-", " "}:
            continue
        rm_id = cells[0]
        if rm_id in seen_ids:
            duplicate_ids.append(rm_id)
        seen_ids.add(rm_id)
        if current == "Dropped":
            buckets[current].append(
                {
                    "id": rm_id,
                    "title": cells[1] if len(cells) > 1 else "",
                    "reason": cells[2] if len(cells) > 2 else "",
                }
            )
        else:
            buckets[current].append(
                {
                    "id": rm_id,
                    "title": cells[1] if len(cells) > 1 else "",
                    "type": cells[2] if len(cells) > 2 else "",
                    "priority": cells[3] if len(cells) > 3 else "",
                    "depends_on": cells[4] if len(cells) > 4 else "—",
                    "track": cells[5] if len(cells) > 5 else "—",
                    "origin": cells[6] if len(cells) > 6 else "",
                }
            )
    return {
        "next_rm_id": next_id,
        "buckets": buckets,
        "duplicate_ids": duplicate_ids,
    }


def _scan_all_branches(base_ref):
    rc, out, _ = _run_git("for-each-ref", "--format=%(refname:short)", "refs/heads")
    if rc != 0 or not out:
        return []
    results = []
    for branch in out.splitlines():
        if not branch.startswith(TRACK_BRANCH_PREFIXES):
            continue
        rc_ls, ls_out, _ = _run_git(
            "ls-tree",
            "-r",
            "--name-only",
            branch,
            "--",
            "conductor/tracks",
            "conductor/archive",
        )
        meta_paths = [
            p for p in (ls_out.splitlines() if rc_ls == 0 else [])
            if p.endswith("/metadata.json")
        ]
        merged = _is_ancestor(branch, base_ref) if base_ref else None
        branch_tracks = []
        for mp in meta_paths:
            rc_show, content, _ = _run_git("show", f"{branch}:{mp}")
            if rc_show != 0:
                continue
            try:
                m = json.loads(content)
            except ValueError:
                continue
            if m.get("branch") == branch or branch.startswith(f"revert/{m.get('id', '')}"):
                branch_tracks.append(
                    {
                        "id": m.get("id"),
                        "title": m.get("title"),
                        "status": m.get("status"),
                        "progress": m.get("progress"),
                        "pr_url": m.get("pr_url"),
                        "archived": mp.startswith("conductor/archive/"),
                    }
                )
        results.append(
            {
                "branch": branch,
                "merged_into_base": merged,
                "tracks": branch_tracks,
            }
        )
    return results


def _opencode_goal_guard_installed():
    """True when the OpenCode goal-guard plugin is discoverable: project-local
    `.opencode/plugins/` or a global OpenCode plugins directory."""
    candidates = [
        os.path.join(".opencode", "plugins", "conductor-goal-guard.js"),
    ]
    cfg_dir = os.environ.get("OPENCODE_CONFIG_DIR")
    if cfg_dir:
        candidates.append(
            os.path.join(cfg_dir, "plugins", "conductor-goal-guard.js")
        )
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        candidates.append(
            os.path.join(xdg, "opencode", "plugins", "conductor-goal-guard.js")
        )
    candidates.append(
        os.path.join(
            os.path.expanduser("~"),
            ".config",
            "opencode",
            "plugins",
            "conductor-goal-guard.js",
        )
    )
    return any(os.path.isfile(p) for p in candidates)


def _run_doctor(host, t3code, opencode, cfg, commands, has_wf_cfg, git_info, tracks, base_ref, tower=None):
    checks = []

    def add(status, area, message, fix=None):
        item = {"status": status, "area": area, "message": message}
        if fix:
            item["fix"] = fix
        checks.append(item)

    # 1. Repository
    if git_info["is_repo"]:
        add("ok", "repository", f"Git repo detected on branch '{git_info['branch'] or 'DETACHED'}'.")
    else:
        add("error", "repository", "Not inside a Git repository.", "Run `git init -b main`.")
    if cfg["pr.enabled"] and not git_info["has_remote"]:
        add("warn", "repository", "pr.enabled is true but no Git remote is configured.", "Add a remote (`git remote add origin <url>`) or set `pr.enabled: false`.")
    if git_info["is_repo"] and not base_ref:
        add("warn", "repository", f"Configured base branch '{cfg['git.base_branch']}' does not resolve yet.", "Create an initial commit on the base branch.")

    # 2. Working tree
    if git_info["dirty_files"]:
        add(
            "warn",
            "working_tree",
            f"Working tree has {len(git_info['dirty_files'])} dirty path(s): {', '.join(git_info['dirty_files'][:5])}",
            "Commit or stash unrelated changes before running implement/review/revert.",
        )
    else:
        add("ok", "working_tree", "Working tree is clean (ignoring .conductor/).")

    # 3. Setup artifacts
    index_text = _read(os.path.join(CONDUCTOR_DIR, "index.md"))
    vm = VERSION_RE.search(index_text)
    if vm and int(vm.group(1)) == 2:
        add("ok", "setup", "conductor/index.md has v2 marker.")
    else:
        add("error", "setup", "conductor/index.md missing or lacks v2 marker.", "Run `conductor-setup` or `conductor-setup upgrade`.")

    required_docs = ["product.md", "product-guidelines.md", "tech-stack.md", "workflow.md", "tracks.md"]
    missing_docs = [f for f in required_docs if not os.path.isfile(os.path.join(CONDUCTOR_DIR, f))]
    if missing_docs:
        add("error", "setup", f"Missing setup artifact(s): {', '.join(missing_docs)}.", "Run `conductor-setup` to restore missing files.")
    else:
        add("ok", "setup", "All core conductor/ artifacts exist.")

    # 4. Workflow Config
    if has_wf_cfg:
        placeholders = [k for k, v in commands.items() if isinstance(v, str) and "{{" in v]
        if placeholders:
            add("error", "workflow_config", f"Unreplaced command placeholders: {', '.join(placeholders)}.", "Run `conductor-setup` to configure real commands.")
        else:
            add("ok", "workflow_config", "Workflow Config parses with no command placeholders.")
    else:
        add("error", "workflow_config", "Missing ## Workflow Config YAML block in conductor/workflow.md.", "Run `conductor-setup upgrade` or regenerate workflow.md.")

    # 5. Runtime ignore
    gi_lines = [l.strip().lstrip("/").rstrip("/") for l in _read(".gitignore").splitlines() if l.strip() and not l.strip().startswith("#")]
    if ".conductor" in gi_lines:
        add("ok", "runtime_ignore", ".conductor/ is listed in .gitignore.")
    else:
        add("error", "runtime_ignore", ".conductor/ is missing from .gitignore.", "Add `.conductor/` to `.gitignore`.")
    rc_tr, tracked_runtime, _ = _run_git("ls-files", ".conductor")
    if rc_tr == 0 and tracked_runtime:
        add("error", "runtime_ignore", "Tracked files found under .conductor/.", "Run `git rm -r --cached .conductor/`.")

    # 6. Tracks
    legacy_ids = [t["id"] for t in tracks if t["state"] == "legacy"]
    drift_ids = [t["id"] for t in tracks if t["state"] == "drift"]
    if legacy_ids:
        add("warn", "tracks", f"Legacy tracks found: {', '.join(legacy_ids)}.", "Recreate with `conductor-new-track` or repair spec/plan and remove `legacy: true`.")
    if drift_ids:
        add("error", "tracks", f"Tracks in drift state: {', '.join(drift_ids)}.", "Run `conductor-status <id>` to inspect mismatches.")
    if not legacy_ids and not drift_ids:
        add("ok", "tracks", f"Inspected {len(tracks)} track(s); no drift or legacy blockers.")

    # 7. Host integration (T3 Code & OpenCode)
    if t3code:
        add("ok", "host_t3code", "T3 Code host detected via runtime environment (uses native delegate_task / PR / CI tools; .opencode/agents/ not required).")
        if os.path.isdir(os.path.join(".agents", "skills")):
            add("ok", "host_t3code", "Project-local .agents/skills/ directory present.")
        agents_md = _read("AGENTS.md")
        if "<!-- conductor:start -->" in agents_md:
            add("ok", "host_t3code", "AGENTS.md contains managed Conductor block.")
        else:
            add("warn", "host_t3code", "AGENTS.md lacks the optional managed Conductor block.", "Run `conductor-setup` (§2.9) if you want project-level Conductor instructions.")

    if opencode:
        for agent_name, marker in (
            ("conductor-phase.md", "PROJECT COMMANDS"),
            ("conductor-reviewer.md", "PROJECT CHECKS"),
        ):
            apath = os.path.join(".opencode", "agents", agent_name)
            if not os.path.isfile(apath):
                level = "warn" if t3code else "error"
                add(level, "host_opencode", f"Missing {apath}.", "Run `conductor-setup` (§2.7) in standalone OpenCode.")
            else:
                atext = _read(apath)
                if marker in atext:
                    add("error", "host_opencode", f"{apath} still contains '{marker}' marker block.", "Re-run `conductor-setup` to fill shell allowlist.")
                else:
                    add("ok", "host_opencode", f"{apath} installed and configured.")
    elif not t3code:
        add("ok", "host", "Generic host detected (neither T3 Code nor OpenCode).")

    # 8. Tooling
    for tool in ("git", "python3" if shutil.which("python3") else "python"):
        if shutil.which(tool):
            add("ok", "tooling", f"{tool} is available.")
        else:
            add("error", "tooling", f"{tool} not found on PATH.", f"Install {tool}.")
    if cfg["pr.enabled"] and git_info["has_remote"]:
        pr_tool = cfg["pr.tool"] or "gh"
        if shutil.which(pr_tool):
            add("ok", "tooling", f"Configured PR tool '{pr_tool}' is installed.")
        else:
            level = "warn" if t3code else "error"
            add(level, "tooling", f"Configured PR tool '{pr_tool}' not found on PATH.", f"Install {pr_tool} (T3 Code native pull_request_* tools still work without media --attach).")

    # 9. Runtime state (.conductor/runs/*.json and .conductor/goal.json)
    track_map = {t["id"]: t for t in tracks}
    runs_dir = os.path.join(".conductor", "runs")
    if os.path.isdir(runs_dir):
        for fname in sorted(os.listdir(runs_dir)):
            if not fname.endswith(".json"):
                continue
            rpath = os.path.join(runs_dir, fname)
            rdata = _load_json(rpath) or {}
            tid = rdata.get("track") or fname[:-5]
            t = track_map.get(tid)
            if t and t["state"] in ("complete", "reverted", "abandoned") and rdata.get("status") == "running":
                add("warn", "runtime_state", f"Stale run file {rpath} says 'running' for terminal track '{tid}'.", "Run `conductor-implement recover` and choose Clean Stale Run State.")
            elif rdata.get("branch") and not _branch_exists(rdata.get("branch")):
                add("warn", "runtime_state", f"Run file {rpath} points to missing branch '{rdata.get('branch')}'.", "Run `conductor-implement recover` to clean stale state.")

    goal_path = os.path.join(".conductor", "goal.json")
    if os.path.isfile(goal_path):
        gdata = _load_json(goal_path)
        if not isinstance(gdata, dict):
            add("warn", "runtime_state", "Invalid JSON in .conductor/goal.json.", "Delete `.conductor/goal.json` to clear corrupt autonomous goal state.")
        elif gdata.get("active") is True:
            gtid = str(gdata.get("track") or "").strip()
            gt = track_map.get(gtid)
            g_archived = bool(gtid and os.path.isdir(os.path.join(CONDUCTOR_DIR, "archive", gtid)))
            g_exists = bool(gt or g_archived or (gtid and os.path.isdir(os.path.join(CONDUCTOR_DIR, "tracks", gtid))))
            g_age_days = _parse_iso_age_days(gdata.get("updated_at") or gdata.get("started_at"))
            if not gtid or not g_exists:
                add("warn", "runtime_state", f"Active .conductor/goal.json references missing track '{gtid}'.", "Remove `.conductor/goal.json` or set `\"active\": false`.")
            elif g_archived or (gt and gt["state"] in ("complete", "reverted", "abandoned")):
                add("warn", "runtime_state", f"Active .conductor/goal.json references terminal/archived track '{gtid}'.", "Remove `.conductor/goal.json` or set `\"active\": false`.")
            elif g_age_days is not None and g_age_days >= 1:
                add("warn", "runtime_state", f"Active .conductor/goal.json for track '{gtid}' is {g_age_days} day(s) old (stale).", "Confirm no autonomous run is active, then remove `.conductor/goal.json` or set `\"active\": false`.")
            else:
                add("ok", "runtime_state", f"Active .conductor/goal.json points to track '{gtid}'.")
            if opencode and not _opencode_goal_guard_installed():
                add(
                    "warn",
                    "runtime_state",
                    "Active .conductor/goal.json but the OpenCode goal-guard plugin is not installed; autonomous continuation will not be guarded.",
                    "Copy `plugins/conductor-goal-guard.js` to `~/.config/opencode/plugins/` or `<project>/.opencode/plugins/` (see README Installation §4), or remove `.conductor/goal.json`.",
                )

    # 10. Control tower (.conductor/control-tower.json; T3-only, absent on other projects)
    if tower is not None:
        if tower.get("invalid"):
            add("warn", "control_tower", "Invalid JSON in .conductor/control-tower.json.", "Have the tower thread rewrite the file, or delete it to clear stale tower runtime state.")
        elif tower.get("present"):
            tname = tower.get("thread_id") or "unknown thread"
            if tower.get("active"):
                add("ok", "control_tower", f"Control tower is active ({tname}); {tower['slots_used']} slot(s) used of {tower['max_parallel']}.")
            else:
                add("ok", "control_tower", "Control tower runtime present but inactive (active=false).")
            if tower.get("active") and not tower.get("thread_id"):
                add("warn", "control_tower", "Control tower is marked active but has no thread_id; tower identity cannot be verified.", "Run the activation handshake again from the tower thread (t3_thread_search currentThreadId) to rewrite .conductor/control-tower.json before sending any decision.")
            if tower["slots_used"] > tower["max_parallel"]:
                add("warn", "control_tower", f"Control tower ledger holds {tower['slots_used']} slot(s) but max_parallel is {tower['max_parallel']}.", "Wait for a track to clean up or raise tower.max_parallel in workflow.md; do not launch more tracks meanwhile.")
            for tid in sorted(tower["tracks"]):
                entry = tower["tracks"][tid]
                state = entry.get("state")
                rpath = os.path.join(".conductor", "runs", f"{tid}.json")
                rdata = _load_json(rpath) if os.path.isfile(rpath) else None
                if not isinstance(rdata, dict):
                    rdata = None
                branch = entry.get("branch")
                if branch and state != "cleaned" and rdata is None and not _branch_exists(branch):
                    add("warn", "control_tower", f"Control tower ledger track '{tid}' points to missing branch '{branch}'.", "Sweep the ledger against run files and live branches before launching replacements.")
                if state == "cleaned" and rdata is not None and rdata.get("status") == "running":
                    add("warn", "control_tower", f"Control tower ledger says '{tid}' is cleaned but its run file still says 'running'.", "Run `conductor-implement recover` and choose Clean Stale Run State, then re-check the ledger.")
                if state not in (None, "queued") and not entry.get("thread_id"):
                    add("warn", "control_tower", f"Control tower ledger track '{tid}' is '{state}' but has no thread_id; decisions cannot be routed to it.", "Verify the impl thread with t3_thread_search/t3_thread_read and have the tower thread repair the ledger before sending any decision.")
                merge_sha = entry.get("merge_sha")
                head_sha = entry.get("head_sha")
                if state in ("merged", "cleaned") and merge_sha and base_ref:
                    if merge_sha == head_sha and not _is_ancestor(head_sha, base_ref):
                        add("warn", "control_tower", f"Control tower track '{tid}' reports state '{state}' with merge == its own head, which is not on the base branch; the merge may not have landed.", "Verify the merge actually landed (or merge now), then have the tower thread correct the ledger before its slot is reused.")
                    elif not _is_ancestor(merge_sha, base_ref):
                        add("warn", "control_tower", f"Control tower track '{tid}' merge '{merge_sha}' is not an ancestor of the base branch.", "Fetch and re-check; if the PR is still open this is expected, but a 'merged'/'cleaned' ledger state claims the merge already landed.")

    errors = sum(1 for c in checks if c["status"] == "error")
    warnings = sum(1 for c in checks if c["status"] == "warn")
    return {"checks": checks, "errors": errors, "warnings": warnings}


def collect_status(
    *,
    track_query=None,
    scan_all=False,
    verify=False,
    doctor=False,
    roadmap=False,
):
    host, t3code, opencode = _detect_host()
    initialized = os.path.isfile(os.path.join(CONDUCTOR_DIR, "index.md"))
    registry_path = os.path.join(CONDUCTOR_DIR, "tracks.md")
    has_registry = os.path.isfile(registry_path)

    workflow_text = _read(os.path.join(CONDUCTOR_DIR, "workflow.md"))
    cfg, has_wf_cfg, commands = _parse_workflow_config(workflow_text)
    tower = _parse_control_tower(cfg.get("tower.max_parallel"), cfg.get("tower.impl_model"))

    rc_top, _, _ = _run_git("rev-parse", "--show-toplevel")
    is_repo = rc_top == 0
    _, cur_branch, _ = _run_git("branch", "--show-current") if is_repo else (1, "", "")
    _, rem_out, _ = _run_git("remote") if is_repo else (1, "", "")
    remotes = [r for r in rem_out.splitlines() if r.strip()]
    has_remote = bool(remotes)
    base_ref = _resolve_base_ref(cfg["git.base_branch"]) if is_repo else None
    ahead = behind = 0
    if is_repo and base_ref:
        rc_ab, ab_out, _ = _run_git("rev-list", "--left-right", "--count", f"{base_ref}...HEAD")
        if rc_ab == 0 and "\t" in ab_out:
            parts = ab_out.split("\t")
            behind, ahead = int(parts[0]), int(parts[1])

    dirty_files = []
    if is_repo:
        _, st_out, _ = _run_git("status", "--porcelain")
        for line in st_out.splitlines():
            path_part = line[3:].strip() if len(line) > 3 else ""
            if path_part.startswith(".conductor/") or path_part == ".conductor":
                continue
            if path_part:
                dirty_files.append(path_part)

    git_info = {
        "is_repo": is_repo,
        "branch": cur_branch or None,
        "base_branch": cfg["git.base_branch"],
        "base_ref": base_ref,
        "ahead": ahead,
        "behind": behind,
        "dirty_files": dirty_files,
        "has_remote": has_remote,
    }

    global_warnings = []
    if not has_wf_cfg:
        global_warnings.append("conductor/workflow.md missing or lacks ## Workflow Config; assuming PRs enabled and base 'main'.")
    if dirty_files:
        global_warnings.append(f"Dirty working tree ({len(dirty_files)} file(s)).")
    for doc in ("product.md", "tech-stack.md", "product-guidelines.md"):
        if initialized and not os.path.isfile(os.path.join(CONDUCTOR_DIR, doc)):
            global_warnings.append(f"Missing context doc: conductor/{doc}.")
    roadmap_path = os.path.join(CONDUCTOR_DIR, "roadmap.md")
    if initialized and not os.path.isfile(roadmap_path):
        global_warnings.append("conductor/roadmap.md is missing (run conductor-setup or conductor-roadmap).")

    entries, dup_ids = _parse_tracks_registry(_read(registry_path)) if has_registry else ([], [])
    for dup in dup_ids:
        global_warnings.append(f"Duplicate registry entry in tracks.md: {dup}.")

    # Archive directory listing
    archive_root = os.path.join(CONDUCTOR_DIR, "archive")
    archived_names = (
        sorted(
            d for d in os.listdir(archive_root)
            if os.path.isdir(os.path.join(archive_root, d))
        )
        if os.path.isdir(archive_root)
        else []
    )

    # Allow querying an archived track even if absent from registry
    entry_ids = {e["id"] for e in entries}
    if track_query and track_query not in entry_ids and track_query in archived_names:
        entries.append(
            {
                "id": track_query,
                "title": track_query,
                "marker": "x",
                "link": f"./archive/{track_query}/index.md",
                "type": None,
                "priority": None,
            }
        )

    # First pass metadata load for dependency resolution
    meta_by_id = {}
    for e in entries:
        tdir, _, _ = _resolve_track_dir(e["id"])
        if tdir:
            meta_by_id[e["id"]] = _load_json(os.path.join(tdir, "metadata.json")) or {}

    tracks = []
    for e in entries:
        tid = e["id"]
        tdir, archived, duplicated_dir = _resolve_track_dir(tid)
        twarn = []
        if duplicated_dir:
            twarn.append(f"Track directory exists in both conductor/tracks/{tid} and conductor/archive/{tid}.")
        if not tdir:
            tracks.append(
                {
                    "id": tid,
                    "title": e["title"],
                    "marker": e["marker"],
                    "type": e["type"],
                    "priority": e["priority"],
                    "state": "drift",
                    "archived": False,
                    "warnings": [f"Track directory missing for registry entry {tid}."],
                    "next_action": "Inspect drift warnings",
                }
            )
            continue

        meta = meta_by_id.get(tid, {})
        if not meta:
            twarn.append("metadata.json missing or invalid JSON.")
        if e["marker"] == "x" and not archived:
            twarn.append("Registry is [x] but track directory is still under conductor/tracks/ (expected archive).")
        if bool(meta.get("archived_at")) != bool(meta.get("archive_path")):
            twarn.append("metadata.archived_at and metadata.archive_path disagree.")
        if not meta.get("branch") and not meta.get("legacy"):
            twarn.append("metadata.branch is missing.")

        should_read_plan = bool(
            verify
            or (track_query and (tid == track_query or track_query.lower() in (meta.get("title") or e["title"]).lower()))
            or e["marker"] == "~"
            or (meta.get("status") or "").lower() in ("in_progress", "blocked")
            or not meta.get("progress")
        )
        plan_info = None
        if should_read_plan:
            plan_text = _read(os.path.join(tdir, meta.get("plan") or "plan.md"))
            if plan_text:
                plan_info = _parse_plan(plan_text)
                for p in plan_info["phases"]:
                    if p["status"] == "verified" and (not p["checkpoint"] or not p["evidence"]):
                        twarn.append(f"Phase {p['id']} marked verified without Checkpoint or Evidence.")
                mp = meta.get("progress") or {}
                if mp and (
                    mp.get("phases_verified") != plan_info["phases_verified"]
                    or mp.get("tasks_done") != plan_info["tasks_done"]
                    or mp.get("phases_total") != plan_info["phases_total"]
                    or mp.get("tasks_total") != plan_info["tasks_total"]
                ):
                    twarn.append(
                        f"Metadata progress ({mp.get('phases_verified')}/{mp.get('phases_total')} phases, "
                        f"{mp.get('tasks_done')}/{mp.get('tasks_total')} tasks) differs from plan "
                        f"({plan_info['phases_verified']}/{plan_info['phases_total']} phases, "
                        f"{plan_info['tasks_done']}/{plan_info['tasks_total']} tasks)."
                    )
            elif e["marker"] == "~":
                twarn.append("Active track has missing or empty plan.md.")

        review_verdict, review_doc_sync = _parse_review(_read(os.path.join(tdir, "review.md")))
        if review_verdict and meta.get("review_verdict") and review_verdict.upper() != str(meta.get("review_verdict")).upper():
            twarn.append(f"review.md verdict ({review_verdict}) disagrees with metadata ({meta.get('review_verdict')}).")

        deps = meta.get("depends_on") or []
        deps_unmet = []
        for dep in deps:
            dmeta = meta_by_id.get(dep)
            if dmeta is None:
                dmeta = _load_json(os.path.join(CONDUCTOR_DIR, "archive", dep, "metadata.json"))
            if not dmeta or (dmeta.get("status") or "").lower() != "complete" or dmeta.get("legacy"):
                deps_unmet.append(dep)

        branch = meta.get("branch")
        branch_live = _branch_exists(branch)
        branch_merged = _is_ancestor(branch, base_ref) if (branch_live and base_ref) else False
        if e["marker"] == "-" and branch_live:
            twarn.append(f"Reverted/abandoned track still has live branch '{branch}'.")
        if archived and branch_live:
            twarn.append(f"Archived track still has live local branch '{branch}'.")

        age_days = _parse_iso_age_days(meta.get("updated_at"))
        state = _derive_state(
            e["marker"], meta, plan_info, deps_unmet, has_remote, cfg["pr.enabled"], twarn
        )
        if state in ("in_progress", "in_review", "fixes") and age_days is not None and age_days > 14:
            twarn.append(f"Track updated_at is {age_days} days old (stale).")

        run_data = _load_json(os.path.join(".conductor", "runs", f"{tid}.json"))
        progress = (
            {
                "phases_total": plan_info["phases_total"],
                "phases_verified": plan_info["phases_verified"],
                "tasks_total": plan_info["tasks_total"],
                "tasks_done": plan_info["tasks_done"],
                "source": "plan",
            }
            if plan_info
            else {
                **(meta.get("progress") or {"phases_total": 0, "phases_verified": 0, "tasks_total": 0, "tasks_done": 0}),
                "source": "metadata",
            }
        )

        tracks.append(
            {
                "id": tid,
                "title": meta.get("title") or e["title"],
                "type": meta.get("type") or e["type"],
                "priority": meta.get("priority") or e["priority"],
                "marker": e["marker"],
                "state": state,
                "archived": archived,
                "branch": branch,
                "branch_live": branch_live,
                "branch_merged": branch_merged,
                "base_branch": meta.get("base_branch"),
                "base_sha": meta.get("base_sha"),
                "progress": progress,
                "depends_on": deps,
                "deps_unmet": deps_unmet,
                "review_verdict": meta.get("review_verdict") or review_verdict,
                "review_rounds": meta.get("review_rounds", 0),
                "doc_sync": meta.get("doc_sync") or review_doc_sync,
                "pr_url": meta.get("pr_url"),
                "revert_pr_url": meta.get("revert_pr_url"),
                "run": run_data,
                "phases": plan_info["phases"] if plan_info else None,
                "warnings": twarn,
                "next_action": _next_action(
                    state, meta, plan_info, archived, branch_live, branch_merged, cfg["pr.enabled"], has_remote
                ),
            }
        )

    if track_query:
        q = track_query.lower()
        tracks = [t for t in tracks if t["id"].lower() == q or q in (t["title"] or "").lower()]

    result = {
        "host": host,
        "initialized": initialized,
        "has_registry": has_registry,
        "git": git_info,
        "workflow_config": cfg,
        "control_tower": tower,
        "tracks": tracks,
        "archived": {
            "count": len(archived_names),
            "recent": archived_names[-3:][::-1],
        },
        "warnings": global_warnings,
    }

    if scan_all and is_repo:
        result["branches"] = _scan_all_branches(base_ref)

    if roadmap:
        rm = _parse_roadmap(_read(roadmap_path))
        rm_warnings = []
        if rm is None:
            rm_warnings.append("conductor/roadmap.md is missing.")
        else:
            for d in rm["duplicate_ids"]:
                rm_warnings.append(f"Duplicate roadmap id: {d}.")
            track_by_id = {t["id"]: t for t in tracks}
            dropped_ids = {r["id"] for r in rm["buckets"]["Dropped"]}
            for bname in ("Now", "Next", "Later"):
                for row in rm["buckets"][bname]:
                    tid = row["track"]
                    if not tid or tid in ("—", "-", "none"):
                        row["effective_state"] = "idea"
                    else:
                        t = track_by_id.get(tid)
                        if t is None:
                            tdir, _, _ = _resolve_track_dir(tid)
                            tmeta = _load_json(os.path.join(tdir, "metadata.json")) if tdir else None
                            if not tmeta:
                                row["effective_state"] = "missing"
                                rm_warnings.append(f"Roadmap {row['id']} points to missing track '{tid}'.")
                            else:
                                st = (tmeta.get("status") or "").lower()
                                row["effective_state"] = "complete" if st == "complete" else ("abandoned" if st in ("reverted", "abandoned") else st or "scheduled")
                        else:
                            mapping = {
                                "ready": "scheduled",
                                "in_progress": "in progress",
                                "in_review": "in progress",
                                "fixes": "in progress",
                                "doc_sync": "in progress",
                                "pr_open": "in progress",
                                "complete": "complete",
                                "reverted": "abandoned",
                                "abandoned": "abandoned",
                            }
                            row["effective_state"] = mapping.get(t["state"], t["state"])
                            if row["priority"] and t.get("priority") and row["priority"].lower() != str(t["priority"]).lower():
                                rm_warnings.append(f"Roadmap {row['id']} priority '{row['priority']}' differs from track '{tid}' metadata '{t['priority']}'.")
                        if row["effective_state"] == "complete":
                            rm_warnings.append(f"Roadmap {row['id']} is complete ('{tid}') and should have been retired.")
                        elif row["effective_state"] == "abandoned":
                            rm_warnings.append(f"Roadmap {row['id']} is abandoned ('{tid}') and should be in Dropped.")
                    deps_raw = row.get("depends_on") or ""
                    for dep in [d.strip() for d in deps_raw.split(",") if d.strip() and d.strip() not in ("—", "-")]:
                        if dep in dropped_ids:
                            rm_warnings.append(f"Roadmap {row['id']} depends on dropped item '{dep}'.")
            rm["warnings"] = rm_warnings
        result["roadmap"] = rm

    if doctor:
        result["doctor"] = _run_doctor(
            host, t3code, opencode, cfg, commands, has_wf_cfg, git_info, tracks, base_ref, tower=tower
        )

    return result


def main():
    parser = argparse.ArgumentParser(description="Read-only Conductor status inspector.")
    parser.add_argument("--track", default=None, help="Filter to one track id or title.")
    parser.add_argument("--all", dest="scan_all", action="store_true", help="Scan local track branches.")
    parser.add_argument("--verify", action="store_true", help="Recompute progress from every plan.")
    parser.add_argument("--doctor", action="store_true", help="Run read-only doctor checks.")
    parser.add_argument("--roadmap", action="store_true", help="Join roadmap rows to track state.")
    args = parser.parse_args()
    data = collect_status(
        track_query=args.track,
        scan_all=args.scan_all,
        verify=args.verify,
        doctor=args.doctor,
        roadmap=args.roadmap,
    )
    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
