#!/usr/bin/env python3
"""Check a project's docs/LEARNINGS.md Rules against its current code (#239).

Coders and Resolvers follow the `## Rules` section of `docs/LEARNINGS.md`,
and the Critic reports a change that breaks one as a `repeat-failure`. A
Rule that names a renamed helper or a removed module keeps steering them.

This checker pulls the checkable claims out of each Rule (backticked file
paths and code symbols) and reports each Rule:

- OUTDATED: a claimed path is not tracked, or a claimed symbol has no match
  in the tracked files (evidence: the commit that deleted or last changed it);
- CURRENT: every claim was found (evidence: the path, or `file:line`). It
  only means each named path and symbol still appears somewhere in the
  tracked files, not that the Rule is still right;
- UNPROVEN: the Rule has no claim this checker can test, or git failed while
  testing one (a failure is never reported as absence).

Checking never edits the file. Whether a CURRENT or UNPROVEN Rule still
agrees with what the code does is a semantic question for a fresh read-only
`agency-researcher` with a claims-only brief, run by the Director's
procedure; a Rule that disagrees with the code is a conflict for the
Operator, never retired automatically (the code may be what is wrong).

`--retire R<n> --approval <record>` moves one Rule into a `## Retired Rules`
section after the Log, with its evidence and the Operator's approval record
(studio-gate OPERATOR_APPROVAL_REQUIRED); without `--approval` it refuses.
The `## Log` entries are never edited or deleted. Specialists read only
`## Rules` and tag-matched `## Log` entries, so a retired Rule stops steering
them but stays visible.

Shipped into every activated project's `.claude/runtime/`. Standard library
only; it imports no other Kit module.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LEARNINGS = "docs/LEARNINGS.md"
RULES_HEADING = "## Rules"
RETIRED_HEADING = "## Retired Rules"
_RULE_RE = re.compile(r"^\s*(?:[-*]\s+)?(R\d+):\s*(.+?)\s*$")
_CLAIM_RE = re.compile(r"`([^`\n]+)`")
_SYMBOL_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*(?:\(\))?")
_FILE_EXTENSIONS = frozenset({
    "py", "md", "json", "js", "mjs", "cjs", "ts", "tsx", "jsx", "yml", "yaml", "toml", "sh", "css", "scss",
    "html", "php", "txt", "lock", "cfg", "ini", "rb", "go", "rs", "java", "kt", "swift", "sql", "xml",
})
_EXCLUDE_SELF = f":(exclude){LEARNINGS}"


class LearningsError(RuntimeError):
    pass


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, env=env, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(["git", *args], 127, "", str(exc))


def _section_bounds(lines: list[str], heading: str) -> tuple[int, int] | None:
    """(first line after the heading, end) of a `## ` section, or None."""
    for index, line in enumerate(lines):
        if line.rstrip() == heading:
            end = next((j for j in range(index + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
            return index + 1, end
    return None


def parse_rules(text: str) -> list[dict]:
    lines = text.splitlines()
    bounds = _section_bounds(lines, RULES_HEADING)
    if bounds is None:
        return []
    rules = []
    for index in range(*bounds):
        match = _RULE_RE.match(lines[index])
        if match:
            rules.append({"id": match.group(1), "text": match.group(2), "line": index})
    return rules


def _claim_kind(token: str) -> str | None:
    token = token.strip()
    if not token or any(c.isspace() for c in token):
        return None
    if "/" in token:
        return "path"
    stem, dot, ext = token.rpartition(".")
    if dot and stem and ext.lower() in _FILE_EXTENSIONS:
        return "path"
    if _SYMBOL_RE.fullmatch(token):
        return "symbol"
    return None


def _check_path(root: Path, token: str, tracked: list[str]) -> dict:
    path = token.strip().removeprefix("./")
    if path.endswith("/"):
        found = [t for t in tracked if t.startswith(path)]
    elif "/" in path:
        found = [t for t in tracked if t == path]
    else:
        found = [t for t in tracked if t == path or t.endswith("/" + path)]
    if found:
        return {"claim": token, "kind": "path", "status": "CURRENT", "evidence": found[:3]}
    evidence = ["not in the tracked files"]
    deleted = _git(root, "log", "--diff-filter=D", "--format=%h", "-1", "--", path.rstrip("/") or path)
    if deleted.returncode == 0 and deleted.stdout.strip():
        evidence.append(f"deleted in {deleted.stdout.strip()}")
    return {"claim": token, "kind": "path", "status": "OUTDATED", "evidence": evidence}


def _check_symbol(root: Path, token: str) -> dict:
    name = token.strip().removesuffix("()").split(".")[-1]
    grep = _git(root, "grep", "-n", "-w", "-F", "-e", name, "--", ".", _EXCLUDE_SELF)
    if grep.returncode == 0 and grep.stdout:
        path, line = grep.stdout.splitlines()[0].split(":", 2)[:2]
        return {"claim": name, "kind": "symbol", "status": "CURRENT", "evidence": [f"{path}:{line}"]}
    if grep.returncode != 1:  # 1 is "no match"; anything else is a failure, not evidence of absence
        why = (grep.stderr or "").strip().splitlines()[-1:] or [f"exit {grep.returncode}"]
        return {"claim": name, "kind": "symbol", "status": "UNPROVEN", "evidence": [f"git grep failed: {why[0][:200]}"]}
    evidence = ["no match in the tracked files"]
    last = _git(root, "log", "-S", name, "--format=%h", "-1", "--", ".", _EXCLUDE_SELF)
    if last.returncode == 0 and last.stdout.strip():
        evidence.append(f"last changed in {last.stdout.strip()}")
    return {"claim": name, "kind": "symbol", "status": "OUTDATED", "evidence": evidence}


def check_rule(root: Path, rule: dict, tracked: list[str]) -> dict:
    claims = []
    seen = set()
    for token in _CLAIM_RE.findall(rule["text"]):
        kind = _claim_kind(token)
        if kind is None or (kind, token) in seen:
            continue
        seen.add((kind, token))
        claims.append(_check_path(root, token, tracked) if kind == "path" else _check_symbol(root, token))
    if any(c["status"] == "OUTDATED" for c in claims):
        status = "OUTDATED"
    elif claims and all(c["status"] == "CURRENT" for c in claims):
        status = "CURRENT"
    else:
        status = "UNPROVEN"
    return {"id": rule["id"], "text": rule["text"], "status": status, "claims": claims}


def _tracked(root: Path) -> list[str]:
    listed = _git(root, "ls-files")
    if listed.returncode != 0:
        raise LearningsError(f"git ls-files failed in {root}: {listed.stderr.strip()}")
    return listed.stdout.splitlines()


def check(project) -> dict:
    root = Path(project)
    path = root / LEARNINGS
    if not path.is_file():
        return {"file": str(path), "exists": False, "rules": []}
    text = path.read_text(encoding="utf-8")
    tracked = _tracked(root)
    head = _git(root, "rev-parse", "HEAD")
    return {"file": str(path), "exists": True, "head": head.stdout.strip() if head.returncode == 0 else None,
            "rules": [check_rule(root, rule, tracked) for rule in parse_rules(text)]}


def retire(project, rule_id: str, approval: str) -> dict:
    """Move one Rule into `## Retired Rules` with its evidence and the
    Operator's approval record. The Log section is never touched."""
    if not approval.strip():
        raise LearningsError("--retire needs --approval <the Operator's studio-gate approval record>")
    root = Path(project)
    path = root / LEARNINGS
    if not path.is_file():
        raise LearningsError(f"{path} does not exist")
    text = path.read_text(encoding="utf-8")
    rule = next((r for r in parse_rules(text) if r["id"] == rule_id), None)
    if rule is None:
        raise LearningsError(f"no Rule {rule_id} in the {RULES_HEADING} section of {LEARNINGS}")
    result = check_rule(root, rule, _tracked(root))
    evidence = "; ".join(f"{c['claim']}: {', '.join(c['evidence'])}" for c in result["claims"]) or "no checkable claims"
    entry = [f"{rule_id}: {rule['text']}",
             f"  - retired {time.strftime('%Y-%m-%d')} as {result['status']}: {evidence}",
             f"  - approval: {approval.strip()}"]
    lines = text.splitlines()
    del lines[rule["line"]]
    bounds = _section_bounds(lines, RETIRED_HEADING)
    if bounds is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", RETIRED_HEADING] + entry
    else:
        end = bounds[1]
        while end > bounds[0] and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = entry
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return {"retired": rule_id, "status": result["status"], "claims": result["claims"], "approval": approval.strip()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project", type=Path, default=Path("."))
    parser.add_argument("--retire", metavar="RULE", help="move this Rule (e.g. R2) into ## Retired Rules")
    parser.add_argument("--approval", default="", help="the Operator's studio-gate approval record (needed by --retire)")
    args = parser.parse_args(argv)
    try:
        result = retire(args.project, args.retire, args.approval) if args.retire else check(args.project)
    except (LearningsError, OSError, UnicodeDecodeError) as exc:
        print(f"learnings check error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
