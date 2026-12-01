#!/usr/bin/env python3
"""PreToolUse:Bash hook: enforce native worktree isolation for agency-director.

Kit switch: STUDIO_KIT=off (written to settings.local.json by
studio_activation.py --deactivate) is checked before every gate below and
lets every call through. Any other set value keeps every gate on.

Empirical finding: agency-director's only repository-mutation path is
Bash, and Claude Code's native worktree-isolation latch
(worktree.bgIsolation) blocks Edit/Write in the shared checkout but not
Bash. Without this gate, EnterWorktree is only a prompted convention --
a Director that skips it can still write straight into the shared
checkout on the real branch.

Second empirical finding: a Bash call delegated to a specialist reports
the SPECIALIST's own agent_type (e.g. "agency-coder"), not
"agency-director" -- captured from a live hook payload. Gating on the
current call's agent_type alone therefore misses exactly the escape
route this hook exists to close: a Director that delegates before
isolating. The original fix read the session's own transcript_path for
its root `{"type": "agent-setting", "agentSetting": ...}` record -- the
one place a real top-level `claude -p --agent ...` session records its
own launch identity -- and gated on that root identity.

Third empirical finding, from a live nested-Director interactive-
resumption pilot: a subagent spawned through this harness's own
background Agent-tool mechanism never gets an inline agent-setting
record in its own .jsonl transcript at all -- its identity instead
lives in a sidecar `agent-<id>.meta.json` next to it (`agentType`), and
a delegated agent's meta.json carries `parentAgentId` pointing at
whichever agent spawned it. The agent-setting scan above never finds
anything for this shape, so a specialist delegated by a Director whose
own worktree binding was lost ran Bash completely unblocked in the
shared checkout -- reproduced live and confirmed against the real
transcript artifact this pilot produced. `_root_agent_type_via_sidecar()`
closes this by walking the sidecar meta.json parentAgentId chain
(bounded, cycle-safe) for whether any ancestor is agency-director, and
is checked in addition to (never instead of) the agent-setting scan
above, so neither session shape regresses the other. agent_type is
still checked first as a fast path (the Director's own direct Bash
calls never need either lookup), and a chain that never reaches
agency-director (a standalone specialist dispatched on its own, or one
delegated by a non-Director agent) is left untouched.

Fourth empirical finding, from a live dogfood this session: isolation
used to be detected purely by the path substring "/.claude/worktrees/".
A genuinely isolated `git worktree add <arbitrary path>` was therefore
rejected as "not isolated" and the Director was blocked inside a
worktree it had correctly created (forcing an awkward nested-worktree
workaround), while a plain directory that merely *looked* like
`.claude/worktrees/x` was waved through. Isolation is now asked of Git
itself: `git rev-parse --git-dir --git-common-dir` run in the cwd, with
both answers normalized against that cwd -- a linked worktree is
exactly the case where those two differ (measured on git 2.55.0:
shared checkout `.git`/`.git`; linked worktree
`<main>/.git/worktrees/<name>` vs `<main>/.git`; a worktree of a
worktree likewise differs; a non-repo exits 128). Normalizing both is
load-bearing, not cosmetic: from a SUBDIRECTORY of the shared checkout
git answers with an ABSOLUTE --git-dir and a CWD-RELATIVE --git-common-
dir, so comparing the raw strings would report "isolated" and fail the
gate open in exactly the shared checkout it exists to block. So is
running the probe with a SANITIZED, GIT_*-stripped environment:
rev-parse honours ambient GIT_DIR / GIT_COMMON_DIR, and an independent
review reproduced the shared checkout answering `.git` /
`<other-repo>/.git` -- "isolated", gate open -- purely because the hook
process had inherited a GIT_COMMON_DIR. The old pathname check had no
environment sensitivity at all, so stripping GIT_* is what keeps the
move to rev-parse from trading one fail-open for another.

Why rev-parse rather than the much cheaper "is `.git` a file?" signal:
a submodule's `.git` is a file too (`gitdir: ../.git/modules/<name>`),
byte-for-byte the same on-disk shape as a linked worktree, so that
heuristic FALSELY ACCEPTS a submodule working directory as isolated --
fail-open, the one direction this gate must never fail. rev-parse gets
it right: for a submodule both answers are the same
`<outer>/.git/modules/<name>` path, so it is correctly not isolated.
Unlike every other check here, the isolation probe fails CLOSED: git
missing, timing out, exiting non-zero or answering unexpectedly all
mean "not isolated", i.e. a director-rooted session gets blocked.

Canonical source: this file is rendered into every fresh install at
`.claude/hooks/studio_worktree_gate.py` (see studio_renderer.py /
studio_installer.py) and wired into `.claude/settings.json` by
studio_settings_merge.py, additively and only when absent -- an
Operator who has already configured this hook, or an incompatible
value at the same setting, is never silently overwritten.

Wiring reference (installed path, via $CLAUDE_PROJECT_DIR: a plain
relative path breaks once EnterWorktree has switched the session's cwd
into a worktree that doesn't contain this script -- confirmed by a
real pilot; Claude Code itself detects and reports this). Since #240 the
composed command also falls back to the git root when
$CLAUDE_PROJECT_DIR is stale, and warns and exits 0 when the script is
missing; studio_settings_merge.GATE_COMMAND is the source of truth:

    "hooks": {
      "PreToolUse": [
        {"matcher": "Bash", "hooks": [
          {"type": "command",
           "command": "<GATE_COMMAND from studio_settings_merge.py>"}
        ]}
      ]
    }

Guardrail, not a security boundary: repo-local config can disable it.
Fails open (exit 0) on any payload/transcript it cannot read or parse,
or that falls outside its narrow scope, so a broken or unrelated
invocation never blocks a tool, agent or session that isn't a
director-rooted background session. The isolation probe is the one
deliberate exception, and only once a session is already known to be
director-rooted: it fails closed (see _is_isolated).

Fifth finding (ADR 0004, Front Door entry routing): the Director-
ancestry checks above assume a Director is always somewhere in a
gated session's lineage, but that stopped being the only mutation
path once entry classification moved to the Front Door. A DELEGATE
decomposition spawns a write-class specialist (agency-coder,
agency-resolver) directly via Agent(..., isolation: "worktree") --
with no Director anywhere in its ancestry at all, by design: this is
the canonical NON-governed mutation path, and DELEGATE never creates
or delegates to a Director. Ancestry-only gating therefore misses it
completely: a standalone write-class specialist ran Bash unblocked in
the shared checkout with no Director in sight. Unlike a Director,
neither agency-coder nor agency-resolver has an EnterWorktree tool at
all (see studio_renderer.ROLE_TOOLS), so they cannot self-isolate --
they can only be BORN isolated by whoever spawns them. This gate
cannot make that happen; it can only fail closed and say so.
WRITE_CLASS_AGENTS closes this, purely additively: gate if ancestry
says director-rooted (unchanged, in full) OR if the current call's own
agent_type names a write-class agent -- nothing gated today becomes
ungated, and every existing Director-ancestry path (including a
Director-delegated specialist reached only through the transcript/
sidecar chain) is preserved exactly as before.

agency-researcher and agency-critic are deliberately NOT in
WRITE_CLASS_AGENTS: researcher's own role contract carries no Bash
tool at all (studio_renderer.ROLE_TOOLS), and critic is contractually
non-mutating and must remain free to run standalone verification
commands (Bash) without being forced into a worktree it will never
write to. route_entry() already assigns both isolation: None for
exactly this reason -- this gate agrees with that decision rather than
second-guessing it.

Model-pin gate (#116), wired as a second PreToolUse entry with matcher
"Agent" on this same script. Claude Code resolves a subagent's model
per-invocation `model` parameter first, frontmatter second, so a
caller's `Agent(subagent_type="agency-coder", model="sonnet")` silently
replaced the reviewed `claude-sonnet-5` pin with `claude-sonnet-5-5` in
the #112 D1 live row. P §23 / §25.7 allow a per-invocation override only
as a recorded escalation, and no such mechanism exists, so any `model`
on an Agent call to a Kit-pinned agent is blocked (exit 2) with the
reason; the caller retries without it and the frontmatter pin applies.
No alias is normalized and no value is stripped silently. Agents
outside MODEL_PINNED_AGENTS are left alone.

Finish gate (A2), wired as a third PreToolUse entry with matcher
"SubagentHandback" on this same script. Spiked on Claude Code 2.1.319: a
subagent hands its report back through the SubagentHandback tool, and a
SubagentStop block fires only after that report has been delivered, so it
cannot hold back unfinished work; frontmatter `hooks:` never ran at all.
Denying the SubagentHandback call does return control to the subagent with
the reason. For an agency-coder/agency-resolver whose brief carries the
`studio-work-order-id:` marker, the handback must contain the specialist-
result JSON for that work_id with status `completed`, one `done` claim with
evidence per `- [id]` criterion in the brief, and a clean `git status`;
status `blocked`/`failed` with a summary passes at once. Mode comes from
STUDIO_FINISH_GATE (`shadow` when unset: record, never block; `enforce`,
which Kit activation composes; `off`); in enforce mode a delegation is
blocked at most three times, and the release prints an Operator notice. Every
decision is appended to a per-session JSONL ledger. Contract:
docs/release/certification/dogfood/finish-gate/CONTRACT.md.

Open-work-order Stop gate, wired as `Stop` and `SubagentStop` entries on
this same script. A role rule is advice the Director can drift past; this
makes ending a Director turn with delegated work still unaccounted for a
blocked action instead. Scope: the Director's own session only -- a
SubagentStop whose `agent_type` is agency-director (the Front Door's
normal Agent(agency-director, ...) route), or a Stop whose session root is
agency-director (`claude --agent agency-director`). Every work order the
Director delegated to a write-class specialist with a
`studio-work-order-id: <id>` line is open until the Director's final
message carries `studio-work-order-status: <id> <STATUS>` for it, with
STATUS one of WORK_ORDER_TERMINAL_STATUSES. The work order's own state
file is not consulted: on the native Agent() path nothing ever records a
work order as closed, so the declaration is the closure record. Payload
fields used here (`stop_hook_active`, `last_assistant_message`,
`agent_type`, `agent_transcript_path`) were captured from a live Claude
Code 2.1.318 session. Fails open on anything unreadable, and gives up
after MAX_STOP_BLOCKS consecutive blocks so a confused Director is never
trapped in an endless continuation loop; giving up prints an Operator notice.

Lessons gate, on the finish gate's PreToolUse "SubagentHandback" entry: for
the reason above, only denying the handback can hold a subagent. Both gates
run on every handback, lessons gate first, and a deny from either holds it
with each gate's reason written out. Each keeps its own deny count (the
lessons and Stop gates' counter file is keyed on the gate name; the finish
gate counts its own ledger denies); an error inside one gate counts as allow
for that gate only and is written to stderr as `GATE ERROR:`. When the lessons gate denies, the finish ledger records a
passing verdict or a loop-guard release as `held`. When either gate denies, a give-up by the other is not
announced to the Operator, since nothing was let through. The lessons gate has no shadow mode. An agency-resolver whose own transcript
shows an Edit/Write-family call on any file other than <project
root>/docs/LEARNINGS.md must hand back a report (`tool_input.message`)
carrying the lessons entry resolver.md requires: a `### L<n>` heading plus
FAILURE, ROOT CAUSE, FIX, LESSON and TAGS lines, whether it appended that
entry to docs/LEARNINGS.md or returns it because the file is outside its
owned paths. The entry may be plain lines or one string field of the
specialist-result JSON (the whole message, or its last ```json block); it is
never assembled across fields. The project root is the git top level of the
payload's `cwd` (the Resolver's worktree); relative paths resolve against
`cwd`. The entry in the report is checked, not the file on disk; edits made
only through Bash or MCP tools do not trigger it, and a Resolver that ends
with a plain final message without calling SubagentHandback is not gated at
all. Fails open on anything unreadable, and releases after MAX_STOP_BLOCKS
consecutive denies; when its counter file cannot be written, the earlier
SubagentHandback calls in the Resolver's transcript are the count, so a
first handback is still denied.
"""
from __future__ import annotations

import calendar
import fnmatch
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time

GATED_AGENT = "agency-director"
GATED_TOOL = "Bash"

# Write-class specialist identities: agents whose own role contract grants
# a mutation-capable tool (Edit/Write/NotebookEdit, per
# studio_renderer.ROLE_TOOLS) and
# therefore have no EnterWorktree tool of their own to self-isolate with.
# Duplicated here rather than imported because this file is rendered
# stdlib-only into external projects, where studio_renderer is not
# importable -- tests/test_worktree_gate.py pins this set against
# studio_renderer.ROLE_TOOLS so the duplicate cannot silently drift.
# agency-researcher (no Bash tool at all) and agency-critic (contractually
# non-mutating, must remain free to run standalone verification Bash) are
# deliberately excluded.
WRITE_CLASS_AGENTS = frozenset({"agency-coder", "agency-resolver"})
# Every Kit agent with a reviewed frontmatter model pin (_studio/kit/
# manifest.json); duplicated for the same stdlib-only reason and pinned
# against the manifest by tests/test_model_governance.py.
MODEL_PINNED_AGENTS = frozenset({
    "agency-director", "agency-researcher", "agency-coder",
    "agency-resolver", "agency-critic",
})
AGENT_TOOL = "Agent"
STOP_EVENTS = frozenset({"Stop", "SubagentStop"})
# The marker line studio_scope_context.WORK_ORDER_ID_MARKER defines; same
# stdlib-only duplication, pinned by tests/test_work_order_stop_gate.py.
WORK_ORDER_ID_LINE = re.compile(
    r"(?m)^studio-work-order-id:[ \t]+([A-Za-z0-9][A-Za-z0-9._-]{0,80})[ \t]*$"
)
# Column 0 only, after _strip_fenced_blocks has removed what it detects as
# fenced blocks (its own fence rules, not a full CommonMark parser).
WORK_ORDER_STATUS_LINE = re.compile(
    r"(?m)^studio-work-order-status:[ \t]+([A-Za-z0-9][A-Za-z0-9._-]{0,80})[ \t]+(\S+)[ \t]*$"
)
# CommonMark indentation: a fence line is indented at most 3 spaces; a tab or
# a 4th space makes it indented-code text, not a fence.
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
CLOSING_LINE_RULE = "at the start of a line and outside any code block"


def _strip_fenced_blocks(text: str, *, keep_unclosed: bool = False) -> str:
    """Drop fenced code blocks: fence lines are indented at most 3 spaces, a
    backtick opener's info string may not contain a backtick (so an inline
    ```x``` span is not an opener), and a closer is a fence of the same
    character, at least as long, with nothing else on its line. By default
    an unclosed fence runs to the end, so no status line after it counts; a
    missing line then blocks, but a hidden line can also hide a conflict.
    keep_unclosed treats an opener that never closes as plain text instead,
    for briefs, so only a fence that closes can hide a real marker."""
    lines = text.split("\n")
    closers = [FENCE_CLOSE.match(line) for line in lines]
    # Longest closer of each fence character strictly after each line.
    longest_after: list[dict[str, int]] = [{}] * len(lines)
    if keep_unclosed:
        best = {"`": 0, "~": 0}
        for index in range(len(lines) - 1, -1, -1):
            longest_after[index] = dict(best)
            if closers[index]:
                fence_text = closers[index].group(1)
                best[fence_text[0]] = max(best[fence_text[0]], len(fence_text))
    kept: list[str] = []
    fence = None
    for index, line in enumerate(lines):
        if fence is None:
            opener = FENCE_OPEN.match(line)
            if opener and not (opener.group(1)[0] == "`" and "`" in opener.group(2)):
                candidate = opener.group(1)
                if not keep_unclosed or longest_after[index][candidate[0]] >= len(candidate):
                    fence = candidate
                    continue
            kept.append(line)
            continue
        closer = closers[index]
        if closer and closer.group(1)[0] == fence[0] and len(closer.group(1)) >= len(fence):
            fence = None
    return "\n".join(kept)


WORK_ORDER_TERMINAL_STATUSES = ("DONE", "BLOCKED", "OPERATOR_INPUT_REQUIRED")
MAX_STOP_BLOCKS = 3
# Counter-file keys for the gates that cap through _block_with_cap.
STOP_GATE = "work-order-stop"
LESSONS_GATE = "resolver-lessons"
GATE_LABELS = {STOP_GATE: "WORK ORDER GATE", LESSONS_GATE: "LESSONS GATE"}
# #195: a gate that gives up says so to the Operator instead of passing
# silently. Claude Code shows a hook's `systemMessage` to the user; main()
# prints every notice of this run as one JSON object on stdout.
_OPERATOR_NOTICES: list[str] = []
# Lessons gate: an agency-resolver that changed files must end with the
# docs/LEARNINGS.md entry its role contract (resolver.md) requires.
LESSON_AGENT = "agency-resolver"
LESSONS_FILE = "docs/LEARNINGS.md"
LESSON_FIELDS = ("FAILURE", "ROOT CAUSE", "FIX", "LESSON", "TAGS")
LESSON_HEADING = re.compile(r"(?m)^[ \t>]*###[ \t]+L\d+\b")
EDIT_TOOLS = frozenset({"Edit", "MultiEdit", "Write", "NotebookEdit"})
TRANSCRIPT_SCAN_LINES = 50
MAX_LINEAGE_HOPS = 20
GIT_PROBE_TIMEOUT_SECONDS = 5
HANDBACK_TOOL = "SubagentHandback"
FINISH_GATE_ENV = "STUDIO_FINISH_GATE"
FINISH_GATE_LEDGER_ENV = "STUDIO_FINISH_GATE_LEDGER_DIR"
FINISH_GATE_MAX_DENIES = 3
# #228: with STUDIO_FINISH_CHECKS=on (exactly) and the finish gate in enforce,
# a handback the gate would allow is first checked with the project's local
# checks (studio_ci_budget.py --local-checks, installed under .claude/runtime),
# using the base revision's commands. The default limit stays inside Claude
# Code's 60 s default hook timeout; a longer limit needs the SubagentHandback
# hook's `timeout` raised too.
FINISH_CHECKS_ENV = "STUDIO_FINISH_CHECKS"
FINISH_CHECKS_SECONDS_ENV = "STUDIO_FINISH_CHECKS_SECONDS"
FINISH_CHECKS_DEFAULT_SECONDS = 50.0
FINISH_CHECKS_MAX_SECONDS = 86400.0  # a larger value is invalid and falls back to the default
# #243 Critic handback gate: an agency-critic handback must carry the
# critic-verdict JSON (schemas/critic-verdict.schema.json); every valid
# verdict is appended to a per-repository Critic ledger that the Critic
# round cap (#242) and the merge gate (#241) read.
CRITIC_AGENT = "agency-critic"
CRITIC_LEDGER_ENV = "STUDIO_CRITIC_LEDGER_DIR"
CRITIC_VERDICTS = ("PASS", "FAIL", "BLOCKED_INCONCLUSIVE")
CRITIC_RESULTS = ("pass", "fail", "inconclusive")
# #267: at least 12 hex digits, so no commit can be ground out to share a
# recorded prefix (7 digits fall to about 2^28 tries).
REVISION_MIN_CHARS = 12
_REVISION_RE = re.compile(r"[0-9a-fA-F]{%d,64}" % REVISION_MIN_CHARS)
# #242: FAIL verdicts since the last PASS after which a new Critic for the
# same work order is blocked; STUDIO_CRITIC_ROUND_CAP=off disables the cap.
CRITIC_MAX_FAILS = 3
CRITIC_ROUND_CAP_ENV = "STUDIO_CRITIC_ROUND_CAP"
# #254: the round cap ignores ledger rows older than this many days, so a
# reused work id is not capped forever. The merge gate's PASS lookup is
# by exact revision and keeps every row.
CRITIC_LEDGER_RETENTION_DAYS = 90
# #241: STUDIO_MERGE_GATE=off disables the merge gate for a project that
# does not use the Critic.
MERGE_GATE_ENV = "STUDIO_MERGE_GATE"
# STUDIO_KIT=off makes every gate in this script inert for a deactivated
# project (studio_activation.py --deactivate). Any other set value keeps
# the Kit on and prints a notice: a mistyped switch never drops a gate.
KIT_SWITCH_ENV = "STUDIO_KIT"
# #264: a longer Bash command is denied before any lexing; one 2.2 MB token
# cost about 79 s in shlex, past Claude Code's 60 s hook timeout.
MAX_COMMAND_CHARS = 256 * 1024
_ENV_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_CRITERION_ID_RE = re.compile(r"(?m)^[ \t]*-[ \t]*\[([A-Za-z0-9][A-Za-z0-9._-]{0,40})\][ \t]+\S")
_JSON_FENCE_RE = re.compile(r"```json[ \t]*\r?\n(.*?)```", re.S)


def _is_isolated(cwd: object) -> bool:
    """Ask Git, not the pathname, whether `cwd` sits in a linked worktree.

    A linked worktree is exactly the case where --git-dir and
    --git-common-dir differ; the shared checkout, a bare repo and a
    submodule working directory all report the same path for both. The
    submodule case is why this beats the cheaper "is `.git` a file?"
    heuristic, which a submodule satisfies identically to a linked
    worktree and would therefore fail OPEN on.

    Both answers are normalized against `cwd` before comparison because
    git mixes forms: from a subdirectory of the shared checkout
    --git-dir comes back absolute while --git-common-dir comes back
    relative to cwd, and a raw string compare would call that isolated.

    The probe runs with a SANITIZED environment -- every inherited GIT_*
    variable stripped -- because rev-parse honours them and they are
    attacker- and accident-reachable through whatever environment the
    hook process happens to inherit. Measured: with GIT_COMMON_DIR
    pointing at another repository, rev-parse in the shared checkout
    answers `.git` / `<other>/.git`, i.e. "isolated", failing this gate
    OPEN in exactly the checkout it exists to block; stripped, the same
    call answers `.git` / `.git`. GIT_DIR and GIT_COMMON_DIR set to a
    mismatched pair do the same. The old pathname check had no
    environment sensitivity at all, so this sanitizing is what keeps the
    move to rev-parse from being a fail-open regression.

    Fails CLOSED: any failure to get a clean, two-line answer (git
    missing, timeout, non-zero exit, unexpected output, unusable cwd)
    returns False, which blocks a director-rooted session rather than
    letting it run in the shared checkout.
    """
    if not isinstance(cwd, str) or not cwd:
        return False
    probe_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        probe = subprocess.run(
            ["git", "rev-parse", "--git-dir", "--git-common-dir"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=GIT_PROBE_TIMEOUT_SECONDS,
            env=probe_env,
        )
        if probe.returncode != 0:
            return False
        lines = [line.strip() for line in probe.stdout.splitlines() if line.strip()]
        if len(lines) != 2:
            return False
        git_dir = os.path.realpath(os.path.join(cwd, lines[0]))
        common_dir = os.path.realpath(os.path.join(cwd, lines[1]))
        return git_dir != common_dir
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _root_agent_type(transcript_path: object) -> str | None:
    if not isinstance(transcript_path, str) or not transcript_path:
        return None
    try:
        with open(transcript_path, encoding="utf-8") as handle:
            for _, line in zip(range(TRANSCRIPT_SCAN_LINES), handle):
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(record, dict) and record.get("type") == "agent-setting":
                    return record.get("agentSetting")
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return None


def _root_agent_type_via_sidecar(transcript_path: object) -> str | None:
    """Empirical finding: a background Agent-tool spawn's own
    .jsonl transcript never carries an inline {"type": "agent-setting"}
    record at all (confirmed by inspecting real transcript files) --
    its identity lives only in a sidecar agent-<id>.meta.json next to
    it ("agentType"), and a delegated agent's meta.json carries
    "parentAgentId" pointing at whichever agent spawned it. Without
    this, a specialist delegated by a Director whose own worktree
    binding was lost ran Bash completely unblocked in the shared
    checkout (reproduced live). Walk the parentAgentId chain, bounded,
    to find whether any ancestor is agency-director."""
    if not isinstance(transcript_path, str) or not transcript_path:
        return None
    if not transcript_path.endswith(".jsonl"):
        return None
    current = transcript_path
    seen: set[str] = set()
    last_agent_type: str | None = None
    for _ in range(MAX_LINEAGE_HOPS):
        if current in seen:
            return None
        seen.add(current)
        meta_path = current[: -len(".jsonl")] + ".meta.json"
        try:
            with open(meta_path, encoding="utf-8") as handle:
                meta = json.load(handle)
        except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(meta, dict):
            return None
        last_agent_type = meta.get("agentType")
        if last_agent_type == GATED_AGENT:
            return last_agent_type
        parent_id = meta.get("parentAgentId")
        if not isinstance(parent_id, str) or not parent_id:
            return last_agent_type
        current = os.path.join(os.path.dirname(meta_path), f"agent-{parent_id}.jsonl")
    return None



_GIT_C_RE = re.compile(r"(?:^|[\s;|&])git(?:\s+-[^C\s]+)*\s+-C\s+(\S+)")
_GIT_ENV_RE = re.compile(
    r"(?:^|[\s;|&])(?:GIT_DIR|GIT_WORK_TREE|GIT_INDEX_FILE|GIT_COMMON_DIR)="
)


def _normalize_cwd(cwd: object) -> str | None:
    """Normalize a hook cwd. Returns None when malformed/unusable."""
    if not isinstance(cwd, str) or not cwd.strip():
        return None
    text = cwd.strip().replace("\\", "/")
    while "//" in text:
        text = text.replace("//", "/")
    # Collapse . segments without resolving symlinks (path may not exist yet).
    parts = text.split("/")
    if any(part == ".." for part in parts):
        return None
    rebuilt: list[str] = []
    absolute = text.startswith("/")
    for part in parts:
        if part in {"", "."}:
            continue
        rebuilt.append(part)
    if absolute:
        return "/" + "/".join(rebuilt) if rebuilt else "/"
    if not rebuilt:
        return None
    return "/".join(rebuilt)


def _extract_bash_command(payload: dict) -> str:
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        for key in ("command", "cmd"):
            value = tool_input.get(key)
            if isinstance(value, str):
                return value
    for key in ("command", "cmd"):
        value = payload.get(key)
        if isinstance(value, str):
            return value
    return ""


# #71 (Operator, 2026-11-25): commands a Director may run in the shared
# checkout without EnterWorktree, because none of them can write.
READ_ONLY_COMMANDS = frozenset({"pwd", "ls", "echo", "cat", "head", "tail", "wc"})
READ_ONLY_GIT = frozenset({"status", "rev-parse", "log", "diff", "show", "ls-files", "describe", "merge-base"})
# Only a whole `2>&1`-style dup or a redirect to exactly /dev/null; anchored so
# `>&2tmp` or `>/dev/nullfoo` never loses its `>` and leaves a filename behind.
_HARMLESS_REDIRECT_RE = re.compile(r"(?<!\S)[0-9]?>(?:&[0-9]|[ \t]*/dev/null)(?=$|[\s;&|])")


def _git_read_only(args: list[str], cwd: str) -> bool:
    index = 0
    target = None
    while index < len(args) and args[index].startswith("-"):
        if args[index] == "-C" and index + 1 < len(args):
            # git resolves each -C relative to the previous one; only the final
            # directory matters, and it must be this repository (its main
            # checkout or a linked worktree): a foreign repo's config
            # (diff.external, textconv) would run code.
            target = os.path.realpath(os.path.join(target or cwd, args[index + 1]))
            index += 2
        elif args[index] in ("--no-pager", "-P"):
            index += 1
        else:
            return False  # -c, --git-dir, --exec-path ... can change what git runs
    if index >= len(args):
        return False
    if target is not None:
        here = _repo_key(cwd)
        if here is None or _repo_key(target) != here:
            return False
    sub, rest = args[index], args[index + 1:]
    if any(a in ("-o", "--output", "--ext-diff") or a.startswith("--output=") for a in rest):
        return False
    if sub in READ_ONLY_GIT:
        return True
    positional = [a for a in rest if not a.startswith("-")]
    if sub == "worktree":
        return rest[:1] == ["list"]
    if sub == "remote":
        return all(a in ("-v", "--verbose") for a in rest)
    if sub == "branch":
        listing = {"--list", "-l", "-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose",
                   "--show-current", "--contains", "--merged", "--no-merged"}
        return not positional and all(a in listing for a in rest)
    if sub == "symbolic-ref":
        return len(positional) == 1 and all(a in ("-q", "--quiet", "--short") or not a.startswith("-") for a in rest)
    return False


def _director_read_only(command: object, cwd: str) -> bool:
    """True only when every simple command in the line is on the read-only
    allowlist: no output redirection (bar 2>&1 and /dev/null), no command
    substitution, no environment assignment, no unlisted command."""
    if not isinstance(command, str) or not command.strip():
        return False
    stripped = _HARMLESS_REDIRECT_RE.sub(" ", _shell_prepass(command))
    if _shell_scan(command)[1]:
        return False  # $'...', $"...", backticks or =( ): quoting the scan does not model
    if any(token in stripped for token in (">", "<", "$(", "`", "\\\n", "=(", "${")):
        return False
    for line in stripped.splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        lexer.commenters = ""  # comments were removed on the raw text by _shell_prepass
        try:
            tokens = list(lexer)
        except ValueError:
            return False
        segment: list[str] = []
        for token in tokens + [";"]:
            if token and set(token) <= set(";&|"):
                if token not in (";", "&&", "||", "|"):
                    return False  # a background `&` or an odd operator
                if segment:
                    head = segment[0]
                    if _ENV_ASSIGNMENT_RE.match(head):
                        return False
                    if head == "git":
                        if not _git_read_only(segment[1:], cwd):
                            return False
                    elif head not in READ_ONLY_COMMANDS:
                        return False
                segment = []
            else:
                segment.append(token)
    return True


def _command_retargets_scm(command: str, cwd: str) -> str | None:
    """Return a reason if the Bash command overrides SCM targeting.

    Detects `git -C <path>`, GIT_DIR=/GIT_WORK_TREE=/GIT_INDEX_FILE=
    assignments, and `-C` targeting the linked worktree's common/main root.
    """
    if not command or not isinstance(command, str):
        return None
    if _GIT_ENV_RE.search(command):
        return "GIT_* override in command"
    match = _GIT_C_RE.search(command)
    if not match:
        return None
    target = match.group(1).strip("'\"")
    # Resolve relative -C targets against cwd.
    if not target.startswith("/"):
        target_abs = os.path.realpath(os.path.join(cwd, target))
    else:
        target_abs = os.path.realpath(target)
    # Compare against this cwd's common dir (main root) when probeable.
    probe_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        probe = subprocess.run(
            ["git", "rev-parse", "--show-toplevel", "--git-common-dir"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=GIT_PROBE_TIMEOUT_SECONDS,
            env=probe_env,
        )
        if probe.returncode == 0:
            lines = [line.strip() for line in probe.stdout.splitlines() if line.strip()]
            if len(lines) >= 2:
                toplevel = os.path.realpath(lines[0])
                common = os.path.realpath(os.path.join(cwd, lines[1]))
                # common dir's parent is typically the main checkout root
                main_root = os.path.dirname(common) if common.endswith("/.git") or common.endswith(".git") else common
                if target_abs in {toplevel, main_root, common} or target_abs.startswith(main_root + os.sep):
                    # Allow -C that still points inside the linked worktree cwd tree.
                    cwd_real = os.path.realpath(cwd)
                    if target_abs == cwd_real or target_abs.startswith(cwd_real + os.sep):
                        return None
                    return "git -C targets main/common checkout"
    except (OSError, ValueError, subprocess.SubprocessError):
        # Fail closed for write-class: any unclean probe while -C is present.
        return "git -C present and main-root probe failed"
    return "git -C retarget"



def _agent_model_override(payload: dict) -> str | None:
    """Return a block reason when an Agent call overrides a Kit model pin."""
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    subagent = tool_input.get("subagent_type")
    if subagent not in MODEL_PINNED_AGENTS:
        return None
    if tool_input.get("model") is None:
        return None
    return (
        f"MODEL PIN GATE: Agent(subagent_type={subagent!r}, model="
        f"{tool_input['model']!r}) is blocked. {subagent} runs on its reviewed "
        "frontmatter model pin; a per-invocation model override needs a recorded "
        "escalation and none exists. Retry the same Agent call without `model`.\n"
    )


def _critic_round_cap(payload: dict) -> str | None:
    """#242: block a new agency-critic for a work order whose Critic ledger
    holds CRITIC_MAX_FAILS FAIL verdicts since its last PASS. An unmarked
    Critic, an unreadable ledger or STUDIO_CRITIC_ROUND_CAP=off never blocks."""
    if os.environ.get(CRITIC_ROUND_CAP_ENV) == "off":
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict) or tool_input.get("subagent_type") != CRITIC_AGENT:
        return None
    prompt = tool_input.get("prompt")
    markers = set(WORK_ORDER_ID_LINE.findall(
        _strip_fenced_blocks(prompt if isinstance(prompt, str) else "", keep_unclosed=True)))
    if len(markers) != 1:
        return None
    work_id = markers.pop()
    failed_runs: list = []
    now = time.time()
    for row in _critic_rows(payload.get("cwd")):
        # #255: an unmarked row (marked False) cannot cap or reset a work
        # order; rows written before #255 have no field and still count.
        if row.get("work_id") != work_id or row.get("marked") is False or _row_is_stale(row, now):
            continue
        if row.get("verdict") == "PASS":
            failed_runs = []
        elif row.get("verdict") == "FAIL":
            # One Critic run (agent_id) counts once, however many rows it left.
            run = row.get("agent_id") or len(failed_runs)
            if run not in failed_runs:
                failed_runs.append(run)
    fails = len(failed_runs)
    if fails < CRITIC_MAX_FAILS:
        return None
    return (
        f"CRITIC ROUND CAP: work order {work_id} has {fails} FAIL Critic runs since its last PASS "
        f"(cap {CRITIC_MAX_FAILS}), so another agency-critic round is blocked. Stop and escalate to "
        "the Operator with the findings that keep failing: the acceptance criteria, the approach or "
        f"the work order itself needs a decision. The Operator can set {CRITIC_ROUND_CAP_ENV}=off "
        "(session env or .claude/settings.local.json \"env\") to allow more rounds.\n"
    )


_SEPARATOR_CHARS = set(";&|(){}\n")
_HEREDOC_STOP = set(" \t\r\n;&|()<>")


def _heredoc_word(command: str, j: int) -> tuple[str, int, bool]:
    """(word, end, unmodelled): the heredoc delimiter starting at j, as the
    shell computes it: the whole word with its quotes and backslashes removed
    (`EOF"x"` and `E'O'F` give EOFx and EOF). ("", j, False) when there is no
    word or a quote never closes. unmodelled when the word holds a backslash-newline,
    `$(`, `${` or a backtick, whose word the shell builds differently."""
    word: list[str] = []
    k, n = j, len(command)
    while k < n and command[k] not in _HEREDOC_STOP:
        c = command[k]
        if command.startswith(("\\\n", "\\\r\n", "$(", "${", "`", "$'", '$"'), k):
            return "", k, True
        if c in "'\"":
            close = command.find(c, k + 1)
            if close == -1:
                return "", j, False
            segment = command[k + 1:close]
            word.append(segment if c == "'" else re.sub(r'\\([\\"$`])', r"\1", segment))
            k = close + 1
        elif c == "\\" and k + 1 < n:
            word.append(command[k + 1])
            k += 2
        else:
            word.append(c)
            k += 1
    return "".join(word), k, False




def _shell_prepass(command: str) -> str:
    return _shell_scan(command)[0]


def _shell_scan(command: str) -> tuple[str, bool]:
    """(text, unmodelled): the command with shell comments and here-document
    bodies removed, and whether it uses a construct the scan does not model
    (an unquoted `$'...'`, `$"..."`, backticks, `=(`, a heredoc delimiter
    built from an expansion or continuation, or a heredoc no line closes). Removal is
    decided on the raw text the way the shell decides it: a `#` starts a
    comment only at an unquoted word start, and `<<WORD` opens a heredoc
    only outside quotes (but inside `$(...)`, also within double quotes).
    Quotes, escapes and everything else are kept for the lexer."""
    out: list[str] = []
    # "'", '"', "$(" or "((": the open quoting / substitution / arithmetic contexts
    stack: list[str] = []
    unmodelled = False
    pending: list[tuple[bool, str]] = []
    # True where an unquoted, unescaped word may begin: the shell starts a
    # comment only there. Tracked as state so `a\\ #b` (escaped space) is one word.
    at_word_start = True
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        top = stack[-1] if stack else None
        if top in ("'", '"'):
            at_word_start = False
        if top == "'":
            out.append(c)
            if c == "'":
                stack.pop()
            i += 1
            continue
        if top == "((":
            # arithmetic: `<<` is a shift and `#` a base, never a heredoc or comment
            if command.startswith("))", i):
                stack.pop()
                out.append("))")
                at_word_start = False
                i += 2
                continue
            out.append(c)
            i += 1
            continue
        if top == '"':
            if c == "`":
                unmodelled = True  # command substitution in backticks is not modelled
            if c == "\\" and i + 1 < n:
                out.append(command[i:i + 2])
                i += 2
                continue
            if command.startswith("$((", i):
                stack.append("((")
                out.append("$((")
                i += 3
                continue
            if command.startswith("$(", i):
                stack.append("$(")
                out.append("$(")
                i += 2
                continue
            out.append(c)
            if c == '"':
                stack.pop()
            i += 1
            continue
        # unquoted: top level or inside $( ... )
        if command.startswith(("$'", '$"'), i) or c == "`" or (command.startswith("=(", i) and at_word_start):
            unmodelled = True  # ANSI-C/locale quoting, zsh =( ), backticks: not modelled here
        if command.startswith("$((", i) or (command.startswith("((", i) and at_word_start):
            stack.append("((")
            prefix = "$((" if c == "$" else "(("
            out.append(prefix)
            i += len(prefix)
            continue
        if c == "\\" and i + 1 < n:
            out.append(command[i:i + 2])
            at_word_start = False
            i += 2
            continue
        if c in "'\"":
            stack.append(c)
            out.append(c)
            at_word_start = False
            i += 1
            continue
        if command.startswith("$(", i):
            stack.append("$(")
            out.append("$(")
            at_word_start = True
            i += 2
            continue
        if c == ")" and top == "$(":
            stack.pop()
            out.append(c)
            at_word_start = False  # a command substitution is part of its word
            i += 1
            continue
        if c == "#" and at_word_start:
            newline = command.find("\n", i)
            i = n if newline == -1 else newline
            continue
        if (command.startswith("<<", i) and not command.startswith("<<<", i)
                and (i == 0 or command[i - 1] != "<")):
            j = i + 2
            tabs = command.startswith("-", j)
            j += 1 if tabs else 0
            while j < n and command[j] in " \t":
                j += 1
            word, end, odd = _heredoc_word(command, j)
            unmodelled = unmodelled or odd
            if word:
                pending.append((tabs, word))
                out.append(command[i:end])
                at_word_start = False
                i = end
                continue
        if c == "\n" and pending:
            out.append("\n")
            at_word_start = True
            i += 1
            while pending and i < n:
                newline = command.find("\n", i)
                line = command[i:] if newline == -1 else command[i:newline]
                i = n if newline == -1 else newline + 1
                tabs, word = pending[0]
                body = line.rstrip("\r")
                if (body.lstrip("\t") if tabs else body) == word:
                    pending.pop(0)
            if pending:
                unmodelled = True  # no line closes the heredoc: do not let it swallow the rest
            continue
        out.append(c)
        at_word_start = c in " \t\r\n;&|()"
        i += 1
    return "".join(out), unmodelled


def _shell_segments(command: str) -> list[list[str]] | None:
    """Each simple command in a Bash command as argv tokens. Comments and
    heredoc bodies are removed on the raw text first (_shell_prepass), then
    `\\`-continuations are joined and the whole command is lexed once (so a
    quoted string may span lines), split on newlines, ; & | operators and
    ( ) { } grouping; leading VAR=value assignments are dropped (`env`
    and other wrappers are unwrapped by _expand_command).
    None when the command cannot be lexed (an unbalanced quote), so a
    caller can fail closed instead of skipping it."""
    stripped, unmodelled = _shell_scan(command)
    if unmodelled:
        return None
    text = re.sub(r"\\\r?\n", " ", stripped)
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""  # comments were removed on the raw text
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    segments: list[list[str]] = []
    current: list[str] = []
    for token in tokens + [";"]:
        if token and set(token) <= _SEPARATOR_CHARS:
            while current and _ENV_ASSIGNMENT_RE.match(current[0]):
                current.pop(0)
            if current:
                segments.append(current)
            current = []
        else:
            current.append(token)
    return segments


def _git_out(directory: str, *args: str) -> str | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        probe = subprocess.run(["git", *args], cwd=directory, capture_output=True, text=True,
                               timeout=GIT_PROBE_TIMEOUT_SECONDS, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return probe.stdout.strip() if probe.returncode == 0 and probe.stdout.strip() else None


def _base_branches(directory: str) -> set[str]:
    """origin/HEAD's branch when known, else main, else master."""
    head = _git_out(directory, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if head and head.startswith("refs/remotes/origin/"):
        return {head[len("refs/remotes/origin/"):]}
    for name in ("main", "master"):
        if _git_out(directory, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"):
            return {name}
    return {"main"}


def _same_revision(found: object, wanted: str) -> bool:
    """Equal SHAs, or one a prefix of the other of at least
    REVISION_MIN_CHARS characters (#267)."""
    if not isinstance(found, str):
        return False
    found, wanted = found.strip().lower(), wanted.strip().lower()
    return min(len(found), len(wanted)) >= REVISION_MIN_CHARS and (found.startswith(wanted) or wanted.startswith(found))


CRITIC_TRANSCRIPT_MAX_BYTES = 50 * 1024 * 1024  # read at most the last 50 MB of a Critic transcript (#264)
CRITIC_TRANSCRIPT_SECONDS = 5.0  # and spend at most this long confirming PASS rows


def _claude_projects_dirs() -> list[str]:
    """Where Claude Code writes session transcripts: ~/.claude/projects, or
    $CLAUDE_CONFIG_DIR/projects."""
    roots = [os.path.join(os.path.expanduser("~"), ".claude")]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        roots.append(os.environ["CLAUDE_CONFIG_DIR"])
    return [os.path.realpath(os.path.join(root, "projects")) for root in roots]


def _transcript_confirms(row: dict, revision: str, deadline: float) -> bool:
    """#264: whether the Critic run that wrote this PASS row handed back a PASS
    for `revision`, per its own subagent transcript. The row's session
    transcript must sit under Claude Code's projects directory, which the
    sandbox keeps unwritable for Bash; a row without one confirms nothing."""
    transcript = row.get("transcript")
    if not isinstance(transcript, str) or not transcript:
        return False
    roots = _claude_projects_dirs()

    def contained(candidate: str) -> bool:
        return any(os.path.realpath(candidate).startswith(root + os.sep) for root in roots)

    # Resolve first and use only the resolved path, then check the located
    # subagent file and its sidecar too, so no symlink at any level can point
    # the read outside the projects directory (#266 Critic B1).
    real = os.path.realpath(transcript)
    if not contained(real):
        return False
    payload = {"transcript_path": real, "agent_id": row.get("agent_id")}
    path = _subagent_transcript(payload)
    if path is None or not contained(path):
        return False
    path = os.path.realpath(path)
    # The run must have been an agency-critic, per the agent-<id>.meta.json
    # Claude Code writes beside every subagent transcript (#266 Critic N1).
    meta = path[: -len(".jsonl")] + ".meta.json"
    try:
        if not contained(meta):
            return False
        with open(meta, encoding="utf-8") as handle:
            if json.load(handle).get("agentType") != CRITIC_AGENT:
                return False
    except (OSError, ValueError, AttributeError):
        return False
    brief = _strip_fenced_blocks(_subagent_brief(payload) or "", keep_unclosed=True)
    markers = set(WORK_ORDER_ID_LINE.findall(brief))
    work_id = markers.pop() if len(markers) == 1 else None
    criterion_ids = list(dict.fromkeys(_CRITERION_ID_RE.findall(brief))) if work_id else []
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if size > CRITIC_TRANSCRIPT_MAX_BYTES:
                handle.seek(size - CRITIC_TRANSCRIPT_MAX_BYTES)
                handle.readline()  # drop the partial first line
            for line in handle:
                if time.monotonic() > deadline:
                    return False
                if HANDBACK_TOOL.encode() not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant":
                    continue
                content = _record_content(record)
                for item in content if isinstance(content, list) else []:
                    if not (isinstance(item, dict) and item.get("type") == "tool_use"
                            and item.get("name") == HANDBACK_TOOL and isinstance(item.get("input"), dict)):
                        continue
                    result = _specialist_result(item["input"].get("message"))
                    # Only a handback the Critic gate would accept confirms (#266 Critic N1).
                    if (result and result.get("verdict") == "PASS" and _same_revision(
                            result.get("reviewed_revision") or result.get("verified_revision"), revision)
                            and not _critic_problems(result, work_id, criterion_ids)):
                        return True
    except (OSError, ValueError):
        return False
    return False


def _critic_passed(cwd: str, revision: str) -> bool:
    """A PASS row for `revision` that the Critic's own transcript confirms. A
    short SHA (`gh pr merge --match-head-commit abc1234`) is compared as the
    full SHA it resolves to in this repository; one that does not resolve
    stays short and matches nothing (#267)."""
    revision = revision.strip()
    if re.fullmatch(r"[0-9a-fA-F]{4,%d}" % (REVISION_MIN_CHARS - 1), revision):
        full = _git_out(cwd, "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}")
        if full and full.lower().startswith(revision.lower()):  # a SHA prefix, not a hex-named ref
            revision = full
    deadline = time.monotonic() + CRITIC_TRANSCRIPT_SECONDS
    return any(row.get("verdict") == "PASS" and _same_revision(row.get("revision"), revision)
               and _transcript_confirms(row, revision, deadline) for row in _critic_rows(cwd))


# #253: wrappers that run the rest of their argv; the value-taking options of each.
_PREFIX_WRAPPERS = {
    "nohup": set(), "builtin": set(), "command": set(), "exec": {"-a"},
    "time": {"-f", "-o", "--format", "--output"}, "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"}, "env": {"-u", "--unset", "-C", "--chdir"},
}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
_GRAPHQL_MERGE_RE = re.compile(r"mergePullRequest|enablePullRequestAutoMerge|mergeBranch|enqueuePullRequest")
def _decode_ansi(text: str) -> str:
    """Text as the shell would spell it after $'...' processing, for name
    matching only: \\x, \\u, \\U and octal escapes are decoded and a $ before a
    quote is dropped, so pu$'s'h reads push and $'\\x63' reads c (#256)."""
    def code(match: re.Match) -> str:
        try:
            return chr(int(match.group(2), 8 if match.group(1) == "" else 16))
        except (ValueError, OverflowError):
            return match.group(0)
    text = re.sub(r"\\(x|u|U|)([0-9a-fA-F]{1,8})", lambda m: code(m) if (
        (m.group(1) == "" and re.fullmatch(r"[0-7]{1,3}", m.group(2))) or
        (m.group(1) == "x" and len(m.group(2)) <= 2) or (m.group(1) == "u" and len(m.group(2)) <= 4) or
        m.group(1) == "U") else m.group(0), text)
    return re.sub(r"\$(?=['\"])", "", text)


_TRIGGER_RE = re.compile(r"\b(merge|push|gh|git)\b|graphql", re.IGNORECASE)
_MERGE_WORDS_RE = re.compile(r"\b(merge|push)\b|" + _GRAPHQL_MERGE_RE.pattern)


def _strip_wrapper(name: str, args: list[str]) -> list[str]:
    """The command a prefix wrapper runs: its argv after the wrapper's own options."""
    index = 0
    while index < len(args) and args[index].startswith("-") and args[index] != "-":
        option = args[index]
        if option == "--":
            index += 1
            break
        if name == "command" and option in ("-v", "-V"):
            return []  # a lookup, not an execution
        if name == "env" and option in ("-S", "--split-string") and index + 1 < len(args):
            try:
                return shlex.split(args[index + 1]) + args[index + 2:]
            except ValueError:
                return args[index + 1:]
        index += 2 if option.split("=", 1)[0] in _PREFIX_WRAPPERS[name] and "=" not in option else 1
    if name == "env":
        while index < len(args) and (args[index] == "-" or _ENV_ASSIGNMENT_RE.match(args[index])):
            index += 1
    if name == "timeout" and index < len(args):
        index += 1  # the duration
    return args[index:]


def _expand_command(argv: list[str], depth: int = 0, cwd: str = "") -> tuple[list[list[str]], bool]:
    """(the simple commands argv actually runs, unresolvable). Prefix wrappers
    are stripped, `sh -c`/`eval` strings are split into their own commands
    (two levels deep), and a runner (xargs, parallel, find -exec) that would
    build a git/gh merge or push at run time is unresolvable (#253)."""
    while argv and os.path.basename(argv[0]).lower() in _PREFIX_WRAPPERS:
        argv = _strip_wrapper(os.path.basename(argv[0]).lower(), argv[1:])
    if not argv:
        return [], False
    name = os.path.basename(argv[0]).lower()  # GIT, BASH: case-insensitive filesystems (#256)
    text = None
    if name == "eval":
        text = " ".join(argv[1:])
    elif name in _SHELLS:
        # Positive model: SHELL [options] -c STRING [args], or SHELL FILE with
        # FILE an existing script (documented as not seen). Anything else --
        # stdin, a here-string or redirect, an operand that is not a file --
        # cannot be checked (#253).
        index, command_mode, stdin = 1, False, False
        while index < len(argv):
            arg = argv[index]
            if arg in ("--", "-"):
                index += 1
                stdin = stdin or (arg == "-" and not command_mode)
                break
            if arg in ("--rcfile", "--init-file"):
                index += 2
                continue
            if arg.startswith("--"):
                index += 1
                continue
            if arg[:1] in "-+" and len(arg) > 1:
                index += 1
                for letter in arg[1:]:
                    if letter == "c":
                        command_mode = True
                    elif letter == "s":
                        stdin = True
                    elif letter in "oO":
                        index += 1  # each o/O takes the next word as its value
                continue
            break
        operands = argv[index:]
        if command_mode:
            text = operands[0] if operands else ""
        elif stdin or not operands:
            return [], True
        elif os.path.isfile(os.path.join(cwd or os.getcwd(), operands[0])):
            return [argv], False
        else:
            return [], True
    elif re.match(r"(?:sh|bash|zsh|dash|ksh)[<>]", name):
        return [], True  # bash<<<'...': a redirect glued to the shell name
    if text is not None:
        if depth >= 2:
            return [], True
        segments = _shell_segments(text)
        if segments is None:
            return [], True
        expanded: list[list[str]] = []
        for segment in segments:
            inner, unresolvable = _expand_command(segment, depth + 1, cwd)
            expanded += inner
            if unresolvable:
                return expanded, True
        return expanded, False
    runner = name in ("xargs", "parallel") or (
        name == "find" and any(a in ("-exec", "-execdir", "-ok", "-okdir") for a in argv))
    if runner:
        rest = " ".join(argv[1:])
        return [argv], bool(re.search(r"\b(git|gh)\b", rest, re.IGNORECASE) and _MERGE_WORDS_RE.search(rest))
    return [argv], False


# #260: options that take the next word as their value, for finding the
# command words of gh and git past any flags placed before them.
_GH_VALUED = {"-R", "--repo", "--hostname", "-X", "--method", "-H", "--header", "-f", "--raw-field",
              "-F", "--field", "-q", "--jq", "-t", "--template", "--input", "-p", "--preview", "--cache",
              "-b", "--body", "--body-file", "--subject", "-A", "--author-email", "--match-head-commit"}
# git 2.55's value-taking global options, plus --super-prefix from git < 2.45.
_GIT_VALUED = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source",
               "--shallow-file", "--super-prefix"}


def _gh_words(args: list[str]) -> list[str]:
    """The positional words of a gh call (its command path first), skipping
    flags and the values of value-taking flags wherever they appear."""
    words, index = [], 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            words += args[index + 1:]
            break
        if arg.startswith("-") and len(arg) > 1:
            index += 2 if arg in _GH_VALUED else 1
            continue
        words.append(arg)
        index += 1
    return words


def _git_subcommand_index(args: list[str]) -> int:
    """Index in args of git's subcommand, past global options and their values."""
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in _GIT_VALUED else 1
    return index


def _repo_slug(value: str) -> str | None:
    """OWNER/REPO, lower-cased, from OWNER/REPO, HOST/OWNER/REPO or a git URL."""
    value = re.sub(r"\.git/?$", "", value.strip().rstrip("/"))
    parts = [p for p in re.split(r"[/:]", value) if p]
    return "/".join(parts[-2:]).lower() if len(parts) >= 2 else None


def _origin_repo(cwd: str) -> str | None:
    url = _git_out(cwd, "remote", "get-url", "origin")
    return _repo_slug(url) if url else None


def _gh_repo_flag(argv: list[str], assigned: str | None = None) -> str | None:
    """The repository a gh call is pointed at by -R/--repo, a GH_REPO
    assignment in the command, or GH_REPO in the environment; else None."""
    for index, arg in enumerate(argv):
        if arg in ("-R", "--repo") and index + 1 < len(argv):
            return _repo_slug(argv[index + 1])
        if arg.startswith(("--repo=", "-R=")):
            return _repo_slug(arg.split("=", 1)[1])
        if arg.startswith("-R") and len(arg) > 2:
            return _repo_slug(arg[2:])
    value = assigned or os.environ.get("GH_REPO")
    if not value:
        return None
    if any(c in value for c in "$`") or _repo_slug(value) is None:
        return "an unresolved GH_REPO value"  # fail closed: compared below, never equal to origin
    return _repo_slug(value)


def _merge_gate_reason(argv: list[str], cwd: str, gh_repo: str | None = None) -> str | None:
    """Why this one command may not put a commit on the base branch, or None."""
    if argv:
        # /usr/bin/git is git; GIT is git on a case-insensitive filesystem (#256)
        argv = [os.path.basename(argv[0]).lower(), *argv[1:]]
    words = _gh_words(argv[1:]) if argv[:1] == ["gh"] else []
    if words[:1] == ["api"] and any(re.search(r"/pulls/[^/]+/merge/?(?:[?#]|$)", a) for a in argv[1:]):
        return ("!`gh api …/pulls/<n>/merge` merges without naming the reviewed head; use "
                "`gh pr merge <n> --match-head-commit <sha>`")
    if words[:2] == ["api", "graphql"]:
        texts = list(argv[1:])
        for index, arg in enumerate(argv[1:], 1):
            if "$(" in arg or "`" in arg:
                return "?the GraphQL document is built by command substitution"
            path = None
            if arg == "--input" and index + 1 < len(argv):
                path = argv[index + 1]
            elif arg.startswith("--input="):
                path = arg.split("=", 1)[1]
            elif "=@" in arg:
                path = arg.split("=@", 1)[1]
            if path is None:
                continue
            if path == "-":
                return "?the GraphQL document comes from stdin"
            try:
                with open(os.path.join(cwd, path), encoding="utf-8", errors="replace") as handle:
                    document = handle.read((1 << 20) + 1)
            except OSError:
                return f"?the GraphQL document {path!r} cannot be read"
            if len(document) > 1 << 20:
                return f"?the GraphQL document {path!r} is over 1 MB"
            texts.append(document)
        if any(_GRAPHQL_MERGE_RE.search(text) for text in texts):
            return ("!a GraphQL merge mutation (`mergePullRequest`, `enablePullRequestAutoMerge`, "
                    "`mergeBranch` or `enqueuePullRequest`) merges without naming the reviewed head; "
                    "use `gh pr merge <n> --match-head-commit <sha>`")
        return None
    if words[:2] == ["pr", "merge"]:
        target = _gh_repo_flag(argv, gh_repo)
        if target is not None:
            local = _origin_repo(cwd)
            if local is None or target != local:
                return (f"!`gh pr merge` targets another repository ({target}, not {local or 'an unknown origin'}), "
                        "whose Critic ledger is not here; merge it from that repository's checkout")
        head = None
        for index, token in enumerate(argv):
            if token == "--match-head-commit" and index + 1 < len(argv):
                head = argv[index + 1]
            elif token.startswith("--match-head-commit="):
                head = token.split("=", 1)[1]
        if not head:
            return ("`gh pr merge` must name the reviewed head with --match-head-commit <sha>, so "
                    "the PR cannot merge a commit the Critic never saw")
        if not _critic_passed(cwd, head):
            short = (f"; a head shorter than {REVISION_MIN_CHARS} characters counts only when it resolves "
                     f"to a commit in this repository, so give at least {REVISION_MIN_CHARS} characters or fetch it"
                     if len(head.strip()) < REVISION_MIN_CHARS else "")
            return (f"`gh pr merge` would merge {head}, but the Critic ledger has no PASS for it that the "
                    f"Critic's own transcript confirms{short}")
        return None
    if not argv or argv[0] != "git":
        return None
    directory, index = cwd, 1
    while index < len(argv) and argv[index].startswith("-"):
        option = argv[index]
        if option in _GIT_VALUED and index + 1 < len(argv):
            if option == "-C":
                directory = os.path.join(directory, argv[index + 1])
            index += 2
        else:
            index += 1
    if index >= len(argv) or argv[index].lower() not in ("merge", "push"):
        return None
    subcommand, args = argv[index].lower(), argv[index + 1:]
    if not os.path.isdir(directory):
        return None
    bases = _base_branches(directory)
    current = _git_out(directory, "symbolic-ref", "--quiet", "--short", "HEAD")

    def check(source: str, what: str, base: str) -> str | None:
        sha = _git_out(directory, "rev-parse", "--verify", "--quiet", f"{source}^{{commit}}")
        if sha is None:
            return f"{what} targets {base} but {source!r} does not resolve to a commit"
        if not _critic_passed(directory, sha):
            return (f"{what} would put {sha} on {base}, but the Critic ledger has no PASS for {sha} that "
                    "the Critic's own transcript confirms")
        return None

    if subcommand == "merge":
        if any(a in ("--abort", "--continue", "--quit", "--skip") for a in args) or current not in bases:
            return None
        valued = {"-m", "-s", "-X", "-F", "--file", "--strategy", "--strategy-option", "--into-name"}
        refs, skip = [], False
        for arg in args:
            if skip:
                skip = False
            elif arg in valued:
                skip = True
            elif not arg.startswith("-"):
                refs.append(arg)
        for ref in refs:
            if any(c in ref for c in "$`{}*?["):
                return f"?`git merge {ref}` names its commit through an expansion"
            reason = check(ref, f"`git merge {ref}` on {current}", current)
            if reason:
                return reason
        return None

    valued = {"--repo", "--receive-pack", "--exec", "-o", "--push-option"}
    flags, positional, skip = [], [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in valued:
            skip = True
        elif arg.startswith("-"):
            flags.append(arg)
        else:
            positional.append(arg)
    if any(f in ("--dry-run", "-n") for f in flags):
        return None
    if any(f in ("--all", "--mirror", "--branches") for f in flags):
        return f"!`git push {' '.join(flags)}` pushes every branch, including {', '.join(sorted(bases))}"
    deleting = any(f in ("--delete", "-d") for f in flags)
    refspecs = positional[1:]
    if not refspecs and current in bases:
        refspecs = [current]
    for refspec in refspecs:
        if any(c in refspec for c in "$`{}*?["):
            return f"?`git push {refspec}` names its refspec through an expansion"
        spec = refspec[1:] if refspec.startswith("+") else refspec
        source, _, target = spec.partition(":") if ":" in spec else (spec, "", spec)
        target = target[len("refs/heads/"):] if target.startswith("refs/heads/") else target
        if target == "HEAD":
            target = current or "HEAD"
        if target not in bases:
            continue
        if deleting or not source:
            return f"!`git push` would delete the base branch {target}"
        reason = check(source, f"`git push {refspec}`", target)
        if reason:
            return reason
    return None


def _lenient_merge_capable(command: str) -> bool:
    """For a command the scan cannot model: after a plain lex (quotes and
    backslashes removed, backticks and $'...' taken as text), does any word
    position -- inside a substitution too -- start a merge-capable call?
    git ... merge|push, gh pr merge, or any gh api call. If even the plain
    lex fails, any git/gh word counts (#259 Critic delta 6)."""
    lexer = shlex.shlex(re.sub(r"\\\r?\n", " ", _decode_ansi(command)), posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = [token.strip("`$()") for token in lexer]
    except ValueError:
        return bool(re.search(r"\b(git|gh)\b", command, re.IGNORECASE))
    for index, token in enumerate(tokens):
        name, rest = os.path.basename(token).lower(), tokens[index + 1:]
        words = _gh_words(rest) if name == "gh" else []
        if words[:2] == ["pr", "merge"] or words[:1] == ["api"]:
            return True
        if name == "git":
            position = _git_subcommand_index(rest)
            if position < len(rest) and rest[position].lower() in ("merge", "push"):
                return True
    return False


def _merge_gate(payload: dict) -> str | None:
    """#241: block a Bash command that would put an unreviewed commit on the
    base branch, in every session. The Operator's GitHub UI is untouched."""
    if os.environ.get(MERGE_GATE_ENV) == "off":
        return None
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    cwd = _normalize_cwd(payload.get("cwd"))
    if isinstance(command, str) and len(command) > MAX_COMMAND_CHARS:
        return (f"MERGE GATE: this command is over {MAX_COMMAND_CHARS // 1024} KB, too long to check. "
                "Put long content in a file and pass the file instead (e.g. -F <file>), and retry.\n")
    # The trigger also reads the text with quotes and backslashes removed and
    # case folded, so GIT, g\\it and gi't' wake the gate (#256).
    flat = re.sub(r"[\"'\\]", "", _decode_ansi(command)) if isinstance(command, str) else ""
    if not isinstance(command, str) or cwd is None or not (
            _MERGE_WORDS_RE.search(command) or "graphql" in command
            or _TRIGGER_RE.search(command) or _TRIGGER_RE.search(flat)):
        return None
    segments = _shell_segments(command)
    if segments is None:
        if not (_MERGE_WORDS_RE.search(command) or "graphql" in command or _lenient_merge_capable(command)):
            return None  # a gh command that cannot merge or push (#259 Critic delta 5)
        return ("MERGE GATE: this command mentions merge/push but has an unbalanced quote or uses "
                "$'...'/$\"...\" quoting, backticks, =(...) or a heredoc it cannot close, so it cannot be checked. Use plain quotes "
                "and $(...) (or pass a long message with -F <file>) and retry.\n")
    commands: list[list[str]] = []
    for argv in segments:
        inner, unresolvable = _expand_command(argv, 0, cwd)
        if unresolvable:
            return ("MERGE GATE: this command runs a git/gh merge or push through xargs, parallel, "
                    "find -exec, a shell reading stdin or a nested shell string, or runs a shell script "
                    "the gate cannot find from the session directory, so it cannot be checked. Run "
                    "the merge or push as a plain command (or the script by a path that exists from "
                    "the session directory) and retry.\n")
        commands += inner
    if "$(" in command and any(
            argv and os.path.basename(argv[0]).lower() == "gh" and _gh_words(argv[1:])[:2] == ["api", "graphql"]
            for argv in commands):
        # The lexer splits an unquoted $(...) out of the gh argv, so the
        # per-argv check cannot see it: decide on the lexed command instead.
        return ("MERGE GATE: this `gh api graphql` command uses command substitution, so its "
                "GraphQL document cannot be checked. Pass the document inline or as a readable file, "
                "or use `gh pr merge <n> --match-head-commit <sha>`.\n")
    # A GH_REPO=… assignment anywhere in the command retargets its gh calls;
    # _shell_segments drops assignments, so read it from the text (#263).
    assigned = re.findall(r"\bGH_REPO=([^\s;&|()]+)", flat)
    for argv in commands:
        reason = _merge_gate_reason(argv, cwd, assigned[-1] if assigned else None)
        if reason and reason.startswith("?"):
            return (f"MERGE GATE: {reason[1:]}, so this command cannot be checked. Spell the branch, "
                    "commit or GraphQL document out (inline, or as a readable file) instead of a "
                    "variable, substitution or stdin, or use `gh pr merge <n> --match-head-commit "
                    "<sha>`.\n")
        if reason and reason.startswith("!"):
            return (f"MERGE GATE: {reason[1:]}. Agents may not do this; the Operator can, in GitHub, "
                    f"or set {MERGE_GATE_ENV}=off for a project that does not use the Critic.\n")
        if reason:
            return (
                f"MERGE GATE: {reason}. Run a fresh agency-critic on that exact revision (its verdict "
                "is recorded when it hands back), then retry. The Operator can still merge in the "
                f"GitHub UI, or set {MERGE_GATE_ENV}=off for a project that does not use the Critic.\n"
            )
    return None


def _subagent_brief(payload: dict) -> str | None:
    """The delegated brief: the first user record of this subagent's own transcript."""
    transcript, agent_id = payload.get("transcript_path"), payload.get("agent_id")
    if not isinstance(transcript, str) or not transcript.endswith(".jsonl"):
        return None
    if not isinstance(agent_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", agent_id):
        return None
    root = os.path.join(transcript[: -len(".jsonl")], "subagents")
    name = f"agent-{agent_id}.jsonl"
    path = os.path.join(root, name)
    if not os.path.isfile(path):
        path = next((os.path.join(d, name) for d, _, files in os.walk(root) if name in files), "")
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "user":
                    continue
                message = record.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    return "\n".join(
                        block["text"] for block in content
                        if isinstance(block, dict) and block.get("type") == "text"
                        and isinstance(block.get("text"), str)
                    )
                return None
    except OSError:
        return None
    return None


def _specialist_result(message: object) -> dict | None:
    """The whole message as one JSON object, else its last ```json block."""
    if not isinstance(message, str):
        return None
    try:
        parsed = json.loads(message)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        blocks = _JSON_FENCE_RE.findall(message)
        if not blocks:
            return None
        try:
            parsed = json.loads(blocks[-1])
        except ValueError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _claim_problems(claims: object, criterion_ids: list[str]) -> list[str]:
    if not isinstance(claims, list):
        return [f"acceptance_claims must list one claim per criterion id {criterion_ids}"]
    problems, seen = [], set()
    for claim in claims:
        cid = claim.get("id") if isinstance(claim, dict) else None
        cid = cid.strip() if isinstance(cid, str) else ""
        if cid not in criterion_ids:
            problems.append(f"claim {cid or claim!r} names no criterion in the brief")
            continue
        if cid in seen:
            problems.append(f"criterion {cid} has more than one claim")
            continue
        seen.add(cid)
        status = claim.get("status")
        if status == "not_done":
            problems.append(f"criterion {cid} is not_done: finish it, or hand back with status blocked")
        elif status != "done":
            problems.append(f"criterion {cid} claim status is {status!r}, not 'done'")
        evidence = claim.get("evidence")
        if not (isinstance(evidence, list) and evidence
                and all(isinstance(e, str) and e.strip() for e in evidence)):
            problems.append(f"criterion {cid} claim has no evidence list")
    missing = [cid for cid in criterion_ids if cid not in seen]
    if missing:
        problems.append(f"no claim for criteria {missing}")
    return problems


def _dirty_tree(cwd: object) -> str | None:
    """None when `git status --porcelain` in cwd is empty, else why it is not clean."""
    path = _normalize_cwd(cwd)
    if path is None or not os.path.isdir(path):
        return "cannot verify the worktree is clean: cwd is missing or unusable"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        probe = subprocess.run(
            ["git", "status", "--porcelain"], cwd=path, capture_output=True,
            text=True, timeout=GIT_PROBE_TIMEOUT_SECONDS, env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return "cannot verify the worktree is clean: git status did not run"
    if probe.returncode != 0:
        return "cannot verify the worktree is clean: git status failed"
    dirty = [line[3:] for line in probe.stdout.splitlines() if line.strip()]
    if dirty:
        shown = ", ".join(dirty[:5]) + (f" and {len(dirty) - 5} more" if len(dirty) > 5 else "")
        return f"the worktree is not clean (commit or remove: {shown})"
    return None


def _finish_verdict(result: dict | None, work_id: str, criterion_ids: list[str],
                    cwd: object) -> tuple[str, list[str]]:
    """("allow" | "escape" | "deny", reasons): every failing contract rule, in rule order.

    One deny names all problems so a specialist can fix them in one round
    instead of spending the three-block budget on one rule at a time.
    """
    reasons: list[str] = []
    status = None
    if result is None:
        reasons.append("the handback must contain the specialist-result JSON object "
                       "(as the whole message or a ```json block)")
    else:
        if result.get("work_id") != work_id:
            reasons.append(f"result work_id {result.get('work_id')!r} is not this work order {work_id!r}")
        status = result.get("status")
        if status in ("blocked", "failed"):
            summary = result.get("summary")
            if not (isinstance(summary, str) and summary.strip()):
                return "deny", reasons + [f"status {status} needs a non-blank summary saying why"]
            if not reasons:
                return "escape", [f"status {status}: {summary.strip()[:200]}"]
            return "deny", reasons
        if status != "completed":
            reasons.append(f"result status {status!r} must be completed, blocked or failed")
        if criterion_ids:
            reasons.extend(_claim_problems(result.get("acceptance_claims"), criterion_ids))
    dirty = _dirty_tree(cwd)
    if dirty:
        reasons.append(dirty)
    return ("deny", reasons) if reasons else ("allow", [])


def _ledger_path(session_id: object) -> str:
    base = os.environ.get(FINISH_GATE_LEDGER_ENV) or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"),
        "agency-workflow-kit", "finish-gate",
    )
    name = re.sub(r"[^A-Za-z0-9._-]", "", session_id if isinstance(session_id, str) else "")
    return os.path.join(base, f"{name or 'unknown-session'}.jsonl")


def _ledger_usable(path: str) -> bool:
    """A missing file or a regular file; anything else (a FIFO, a directory) would block or fail."""
    return not os.path.lexists(path) or os.path.isfile(path)


def _prior_denies(path: str, agent_id: object) -> int:
    if not _ledger_usable(path):
        return 0
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
    except (OSError, ValueError):
        return 0
    return sum(1 for r in rows if isinstance(r, dict) and r.get("decision") == "deny"
               and r.get("agent_id") == agent_id)


def _append_ledger(path: str, record: dict) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not _ledger_usable(path):
            return
        # O_NONBLOCK: a FIFO swapped in after the check fails fast instead of hanging.
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NONBLOCK, 0o644)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    except OSError:
        pass  # a ledger failure never changes the decision


def _check_base(path: str) -> str | None:
    """The merge-base of HEAD with the base branch (origin's, else local),
    computed with replace refs off (#228 Critic round 2)."""
    for name in sorted(_base_branches(path)):
        for ref in (f"origin/{name}", name):
            base = _git_out(path, "--no-replace-objects", "merge-base", "HEAD", ref)
            if base:
                return base
    return None


def _finish_checks(cwd: object) -> tuple[list[str], dict]:
    """(deny reasons, ledger record) for the project's local checks on the
    handback's worktree, judged by the base revision's commands (#228). Only
    a completed run that did not pass gives reasons; a timeout, a missing
    runtime or a checker error is recorded, told to the Operator and lets the
    handback through, since the Director's own checks still run before push."""
    record: dict = {"ran": False, "timed_out": False}

    def skipped(why: str) -> tuple[list[str], dict]:
        record["error"] = why
        _OPERATOR_NOTICES.append(f"FINISH GATE: the project checks could not run ({why}), so this handback "
                                 "was not checked; run them before review.")
        return [], record

    path = _normalize_cwd(cwd)
    if path is None or not os.path.isdir(path):
        return skipped("the handback's cwd is missing or unusable")
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "runtime", "studio_ci_budget.py")
    if not os.path.isfile(script):
        return skipped(f"{script} is missing")
    base = _check_base(path)
    if base is None:
        return skipped("no base revision found")
    record["base"] = base
    if base == _git_out(path, "--no-replace-objects", "rev-parse", "HEAD"):
        # A base ref moved onto the branch (git update-ref, set-head) would let
        # the branch judge itself by its own commands (#228 Critic round 1).
        return skipped(f"the base revision {base[:12]} is the branch's own HEAD, so its commands "
                       "cannot be trusted")
    try:
        seconds = float(os.environ.get(FINISH_CHECKS_SECONDS_ENV) or FINISH_CHECKS_DEFAULT_SECONDS)
        if not 0 < seconds <= FINISH_CHECKS_MAX_SECONDS:
            raise ValueError
    except ValueError:
        seconds = FINISH_CHECKS_DEFAULT_SECONDS
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        proc = subprocess.Popen([sys.executable, "-I", script, "--project", path, "--local-checks",
                                 "--config-from-rev", base], cwd=path, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
    except OSError as error:
        return skipped(f"the checker did not start: {error}")
    try:
        out, err = proc.communicate(timeout=seconds)
    except (subprocess.TimeoutExpired, OverflowError):
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # the checker and every command it started
        except OSError:
            pass
        proc.communicate()
        record["timed_out"] = True
        _OPERATOR_NOTICES.append(f"FINISH GATE: the project checks did not finish within {seconds:g} s, so "
                                 f"this handback was not checked; run them before review, or raise "
                                 f"{FINISH_CHECKS_SECONDS_ENV} and the SubagentHandback hook timeout.")
        return [], record
    try:
        result = json.loads(out)
    except ValueError:
        result = None
    if not (isinstance(result, dict) and isinstance(result.get("checks"), list)):
        tail = (err or "").strip().splitlines()[-1:] or ["no output"]
        return skipped(f"the checker failed: {tail[0][:200]}")
    checks = [c for c in result["checks"] if isinstance(c, dict)]
    missing = result.get("missing") if isinstance(result.get("missing"), list) else []
    record.update(ran=True, passed=bool(result.get("passed")), head=result.get("head"), mode=result.get("mode"),
                  results=[{"name": c.get("name"), "passed": bool(c.get("passed"))} for c in checks],
                  missing=missing)
    if record["passed"]:
        return [], record
    reasons = []
    for check in checks:
        if not check.get("passed"):
            tail = " | ".join(str(check.get("output_tail") or "").splitlines()[-10:])
            reasons.append(f"project check {check.get('name')} failed (exit {check.get('exit_code')})"
                           + (f": {tail}" if tail else ""))
    if not checks:
        reasons.append("no project checks are configured (lint, typecheck, test, build) at the base revision; "
                       f"set them in _studio/project.json commands, or turn {FINISH_CHECKS_ENV} off")
    elif not reasons and missing:
        reasons.append(f"strict mode needs every project check; missing {missing} at the base revision")
    return reasons, record


def _finish_gate(payload: dict, held: bool = False) -> int:
    """`held`: another handback gate already denied this call, so a passing
    verdict or a loop-guard release is recorded as `held`."""
    mode = os.environ.get(FINISH_GATE_ENV)
    if mode == "off":
        return 0
    if mode != "enforce":
        mode = "shadow"
    agent_type = payload.get("agent_type")
    if agent_type not in WRITE_CLASS_AGENTS:
        return 0
    # Same marker reading as the Stop gate: a closed fence hides example ids and criteria.
    brief = _strip_fenced_blocks(_subagent_brief(payload) or "", keep_unclosed=True)
    markers = set(WORK_ORDER_ID_LINE.findall(brief))
    if len(markers) != 1:
        return 0
    work_id = markers.pop()
    criterion_ids = list(dict.fromkeys(_CRITERION_ID_RE.findall(brief)))
    tool_input = payload.get("tool_input")
    message = tool_input.get("message") if isinstance(tool_input, dict) else None
    verdict, reasons = _finish_verdict(_specialist_result(message), work_id, criterion_ids,
                                       payload.get("cwd"))
    checks = None
    if verdict == "allow" and mode == "enforce" and not held and os.environ.get(FINISH_CHECKS_ENV) == "on":
        check_reasons, checks = _finish_checks(payload.get("cwd"))
        if check_reasons:
            verdict, reasons = "deny", check_reasons
    ledger = _ledger_path(payload.get("session_id"))
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "session_id": payload.get("session_id"), "agent_id": payload.get("agent_id"),
        "agent_type": agent_type, "work_id": work_id, "mode": mode, "reasons": reasons,
        **({"checks": checks} if checks is not None else {}),
    }
    if verdict != "deny":
        _append_ledger(ledger, {**record, "decision": "held" if held else verdict})
        return 0
    if mode == "shadow":
        _append_ledger(ledger, {**record, "decision": "would_deny"})
        return 0
    denies = _prior_denies(ledger, payload.get("agent_id"))
    if denies >= FINISH_GATE_MAX_DENIES:
        _append_ledger(ledger, {**record, "decision": "held" if held else "loop_guard_release"})
        _OPERATOR_NOTICES.append(
            f"FINISH GATE gave up after {FINISH_GATE_MAX_DENIES} denies and let {agent_type} hand "
            f"back work order {work_id} unfinished: {'; '.join(reasons)}. Check it before relying on it."
        )
        return 0
    _append_ledger(ledger, {**record, "decision": "deny"})
    sys.stderr.write(
        f"FINISH GATE: {agent_type} cannot hand back work order {work_id} yet: "
        + "; ".join(reasons)
        + '. Fix this and hand back again, or hand back with status "blocked" and a '
        f"summary saying why (block {denies + 1} of {FINISH_GATE_MAX_DENIES}).\n"
    )
    return 2


def _repo_key(cwd: object) -> str | None:
    """sha256(main repository root)[:20]: identical from the primary checkout
    and every linked worktree, since they share one git common dir."""
    path = _normalize_cwd(cwd)
    if path is None or not os.path.isdir(path):
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        probe = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=path, capture_output=True,
                               text=True, timeout=GIT_PROBE_TIMEOUT_SECONDS, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    if probe.returncode != 0 or not probe.stdout.strip():
        return None
    common = os.path.realpath(os.path.join(path, probe.stdout.strip()))
    root = os.path.dirname(common) if os.path.basename(common) == ".git" else common
    return hashlib.sha256(root.encode("utf-8")).hexdigest()[:20]


def _critic_ledger_dir() -> str:
    return os.environ.get(CRITIC_LEDGER_ENV) or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"),
        "agency-workflow-kit", "critic-ledger",
    )


def _critic_ledger_path(cwd: object) -> str | None:
    key = _repo_key(cwd)
    if key is None:
        return None
    return os.path.join(_critic_ledger_dir(), f"{key}.jsonl")


def _critic_rows(cwd: object) -> list[dict]:
    """Every recorded Critic verdict for this repository; [] when unreadable.
    A line that is not a JSON object is skipped, not fatal (#254)."""
    path = _critic_ledger_path(cwd)
    if path is None or not os.path.isfile(path):
        return []
    rows: list[dict] = []
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), encoding="utf-8",
                       errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        return []
    return rows


def _row_is_stale(row: dict, now: float) -> bool:
    """True for a row whose `ts` is older than the retention window; a row
    without a readable `ts` is kept."""
    try:
        recorded = calendar.timegm(time.strptime(str(row.get("ts")), "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, OverflowError):
        return False
    return now - recorded > CRITIC_LEDGER_RETENTION_DAYS * 86400


def _ledger_dirs() -> list[str]:
    """The configured ledger directory and the default one (protected too)."""
    default = os.path.join(os.path.expanduser("~"), ".local", "state", "agency-workflow-kit", "critic-ledger")
    return list(dict.fromkeys((_critic_ledger_dir(), default)))


_LEDGER_GLOB_BUDGET = 64  # glob words expanded per command before failing closed (#256)
_LEDGER_GLOB_SECONDS = 1.0  # and the time spent expanding them (#263)


_LEDGER_COMPONENT_MAX = 1024  # a longer glob component fails closed instead of a slow fnmatch (#263)


def _pattern_reaches(pattern: str, directories: list[str], deadline: float,
                     parents: bool = False) -> bool | None:
    """Whether a glob pattern can match a ledger directory or a path inside it,
    compared component by component and case-insensitively, with no
    filesystem access (#263). A ** component matches any number of
    directories, as zsh and bash's globstar expand it. With `parents`, whether
    it matches a parent of a ledger directory exactly (not the root), where,
    as in the shell, only a component that starts with "." matches a
    dot-directory (#267 Critic round 2 N4). None when a component is longer
    than _LEDGER_COMPONENT_MAX or the deadline passes."""
    parts = [p for p in os.path.normpath(pattern).split(os.sep) if p]
    if any(len(p) > _LEDGER_COMPONENT_MAX for p in parts):
        return None
    # Collapse runs of ** (equivalent) so a crafted token cannot blow up the
    # search; the search itself is an iterative walk over (part, target)
    # states, never recursion (#263 Critic round 3 B1).
    parts = [p for i, p in enumerate(parts) if not (p == "**" and i and parts[i - 1] == "**")]

    def reaches(target: list[str]) -> bool:
        stack, seen = [(0, 0)], set()
        while stack:
            if time.monotonic() > deadline:
                raise TimeoutError
            pi, ti = stack.pop()
            if (pi, ti) in seen:
                continue
            seen.add((pi, ti))
            if ti == len(target):
                if not parents or all(p == "**" for p in parts[pi:]):
                    return True  # the ledger itself; later parts name paths inside it
                continue
            if pi == len(parts):
                continue
            hidden = parents and target[ti].startswith(".")
            if parts[pi] == "**":
                stack.append((pi + 1, ti))
                if not hidden:
                    stack.append((pi, ti + 1))
            elif (not hidden or parts[pi].startswith(".")) and fnmatch.fnmatchcase(
                    target[ti].casefold(), parts[pi].casefold()):
                stack.append((pi + 1, ti + 1))
        return False

    try:
        for directory in directories:
            for form in {os.path.abspath(directory), os.path.realpath(directory)}:
                components = [p for p in form.split(os.sep) if p]
                targets = [components[:k] for k in range(1, len(components))] if parents else [components]
                if any(reaches(target) for target in targets):
                    return True
    except TimeoutError:
        return None
    return False


def _bounded_glob(pattern: str, deadline: float, limit: int = 200) -> list[str] | None:
    """Expand a glob pattern like the shell, one directory level at a time,
    checking the deadline on every directory entry, so a pattern that matches
    nothing cannot run unbounded either. A `**` component spans zero or more
    directory levels, as zsh and bash's globstar expand it; symlinked
    directories are followed only on the first level below it (#264). None
    when the deadline passes (#263)."""
    parts = pattern.split(os.sep)
    current = [os.sep if pattern.startswith(os.sep) else ""]
    for index, part in enumerate(parts):
        if not part:
            continue
        last = index == len(parts) - 1 or not any(parts[index + 1:])
        if not any(c in part for c in "*?["):
            current = [os.path.join(base, part) for base in current]
            continue
        matched: list[str] = []
        if part == "**":
            for base in current:
                if time.monotonic() > deadline:
                    return None
                matched.append(base)  # zero levels
                frontier = [(base, 0)]
                while frontier:
                    if time.monotonic() > deadline:
                        return None
                    directory, depth = frontier.pop()
                    try:
                        entries = os.scandir(directory or ".")
                    except (OSError, ValueError):
                        continue
                    with entries:
                        for entry in entries:
                            if time.monotonic() > deadline:
                                return None
                            if entry.name.startswith("."):
                                continue
                            try:
                                is_dir, is_link = entry.is_dir(), entry.is_symlink()
                            except (OSError, ValueError):
                                continue  # a symlink loop or vanished entry is no directory
                            if not (is_dir or last):
                                continue
                            path = os.path.join(directory, entry.name)
                            matched.append(path)
                            if is_dir and not (is_link and depth > 0):
                                frontier.append((path, depth + 1))
            current = matched
            continue
        for base in current:
            if time.monotonic() > deadline:
                return None
            try:
                entries = os.scandir(base or ".")
            except (OSError, ValueError):
                continue  # unreadable, NUL or unencodable: nothing the shell could expand
            with entries:
                for entry in entries:
                    if time.monotonic() > deadline:
                        return None
                    if entry.name.startswith(".") and not part.startswith("."):
                        continue
                    if fnmatch.fnmatchcase(entry.name, part.replace("**", "*")):
                        try:
                            keep = last or entry.is_dir()
                        except (OSError, ValueError):
                            keep = False  # a symlink loop or vanished entry is no directory
                        if keep:
                            matched.append(os.path.join(base, entry.name))
                    if last and len(matched) >= limit:
                        return matched
        current = matched
    return current


_VAR_RUN_RE = re.compile(r"\$\{[^}]*\}|\$\w+")  # a $NAME or ${…} run, for the ledger guard (#264)
_ASSIGNMENT_TOKEN_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", re.S)
_SHELL_OPERATOR_CHARS = set(";&|()<>")


_BRACE_WORD_LIMIT = 256  # words one brace expansion may produce before failing closed (#267)
_BRACE_SEQ_RE = re.compile(r"(-?\d+)\.\.(-?\d+)(?:\.\.(-?\d+))?|([A-Za-z])\.\.([A-Za-z])")
_EXTGLOB_RE = re.compile(r"([@?+*!])\(([^()]*)\)")
_EXTGLOB_PASSES = 64  # nesting levels of extglob modelled before the rest reads as `*` (#267)
_BRACE_TOTAL_CHARS = 8 * 1024 * 1024  # total text one brace expansion may produce (#267)


def _extglob_to_braces(command: str) -> str:
    """Extglob groups as the ledger guard models them (#267 Critic round 2):
    @(a|b) and ?(a|b) become brace alternatives ({a,b}, {,a,b}); +(…), *(…)
    and !(…) become `*`. Text only, for path matching."""
    def convert(match: re.Match) -> str:
        kind, alternatives = match.group(1), match.group(2).split("|")
        if kind == "@":
            return "{" + ",".join(alternatives + ([""] if len(alternatives) == 1 else [])) + "}"
        if kind == "?":
            return "{," + ",".join(alternatives) + "}"
        return "*"
    # Innermost groups first, until none is left, so nested groups are read
    # too (#267 Critic round 3 B4); past the pass cap the rest of a word with
    # a group left in it reads as `*`.
    for _ in range(_EXTGLOB_PASSES):
        converted = _EXTGLOB_RE.sub(convert, command)
        if converted == command:
            return command
        command = converted
    return re.sub(r"[@?+*!]\([^\s;&|<>]*", "*", command)


_ANSI_SIMPLE = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r",
                "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
_ANSI_HEX = {"x": 2, "u": 4, "U": 8}


def _ansi_c_value(body: str) -> str:
    """The text of a $'...' body as bash produces it: escapes decoded, the
    string ending at the first NUL (#267 Critic round 6)."""
    out, index = [], 0
    while index < len(body):
        char = body[index]
        if char != "\\" or index + 1 >= len(body):
            out.append(char)
            index += 1
            continue
        code = body[index + 1]
        if code in _ANSI_SIMPLE:
            value, index = _ANSI_SIMPLE[code], index + 2
        elif code in _ANSI_HEX:
            digits = re.match(r"[0-9a-fA-F]{1,%d}" % _ANSI_HEX[code], body[index + 2:])
            if not digits:
                out.append(body[index:index + 2])
                index += 2
                continue
            try:
                value = chr(int(digits.group(0), 16))
            except (ValueError, OverflowError):
                value = ""
            index += 2 + len(digits.group(0))
        elif code in "01234567":
            digits = re.match(r"[0-7]{1,3}", body[index + 1:]).group(0)
            value, index = chr(int(digits, 8) & 0xFF), index + 1 + len(digits)  # one byte, as bash
        elif code == "c" and index + 2 < len(body):
            value, index = chr(ord(body[index + 2].upper()) ^ 0x40), index + 3
        else:
            value, index = body[index:index + 2], index + 2
        if value == "\x00":
            break  # bash ends a $'...' string at a NUL
        out.append(value)
    return "".join(out)


def _expand_ansi_strings(command: str) -> str:
    """`command` with every $'...' string replaced by its value in single
    quotes and $"..." read as "...", walking quotes and backslashes as the
    shell does, so escapes are decoded only where bash decodes them (#267
    Critic round 6). An unclosed $'... is left as written."""
    out, index, size = [], 0, len(command)
    while index < size:
        char = command[index]
        if char == "\\" and command.startswith("\n", index + 1):
            index += 2  # a line continuation: bash removes it and joins the word (#267 round 7)
        elif char == "\\":
            out.append(command[index:index + 2])
            index += 2
        elif char == "'":
            close = command.find("'", index + 1)
            close = size - 1 if close < 0 else close
            out.append(command[index:close + 1])
            index = close + 1
        elif char == '"':
            position = index + 1
            while position < size and command[position] != '"':
                position += 2 if command[position] == "\\" else 1
            out.append(command[index:position + 1].replace("\\\n", ""))  # continuations here too
            index = position + 1
        elif char == "$" and command.startswith("$'", index):
            position = index + 2
            while position < size and command[position] != "'":
                position += 2 if command[position] == "\\" else 1
            if position >= size:
                out.append(command[index:])
                break
            value = _ansi_c_value(command[index + 2:position])
            out.append("'" + value.replace("'", "'\\''") + "'")
            index = position + 1
        elif char == "$" and command.startswith('$"', index):
            index += 1  # $"..." is a locale string: read as "..."
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _brace_group(word: str) -> tuple[int, int, list[str]] | None:
    """The first brace group bash would expand in `word`: (start, end, the
    alternatives), or None. `${…}` is a variable, not a group. One pass pairs
    every brace, so unclosed braces cost linear time (#267 Critic round 3 B3)."""
    stack: list[list] = []  # [position, is a ${…} variable, top-level commas]
    pairs: dict[int, tuple[int, list[int]]] = {}
    for index, char in enumerate(word):
        if char == "{":
            stack.append([index, index > 0 and word[index - 1] == "$", []])
        elif char == "}" and stack:
            start, variable, commas = stack.pop()
            if not variable:
                pairs[start] = (index, commas)
        elif char == "," and stack:
            stack[-1][2].append(index)
    for start in sorted(pairs):
        end, commas = pairs[start]
        if commas:
            cuts = [start + 1, *[c + 1 for c in commas]]
            stops = [*commas, end]
            return start, end, [word[a:b] for a, b in zip(cuts, stops)]
        seq = _BRACE_SEQ_RE.fullmatch(word[start + 1:end]) if end - start <= 64 else None  # sequences are short
        if seq and seq.group(1) is not None:
            first, last = int(seq.group(1)), int(seq.group(2))
            step = abs(int(seq.group(3) or 1)) or 1
            if abs(last - first) // step >= _BRACE_WORD_LIMIT:
                return start, end, ["*"] * (_BRACE_WORD_LIMIT + 1)
            values = range(first, last + (1 if last >= first else -1), step if last >= first else -step)
            return start, end, [str(v) for v in values]
        if seq:
            a, b = ord(seq.group(4)), ord(seq.group(5))
            return start, end, [chr(c) for c in (range(a, b + 1) if b >= a else range(a, b - 1, -1))]
    return None


def _expand_braces(word: str, deadline: float | None = None) -> list[str] | None:
    """`word` after bash brace expansion, nested groups included; None when it
    would produce more than _BRACE_WORD_LIMIT words or _BRACE_TOTAL_CHARS of
    text, or the deadline passes (#267 Critic round 2 B1, round 3 B3)."""
    done, todo = [], [word]
    while todo:
        if deadline is not None and time.monotonic() > deadline:
            return None
        if sum(map(len, todo)) + sum(map(len, done)) > _BRACE_TOTAL_CHARS:
            return None
        current = todo.pop()
        group = _brace_group(current)
        if group is None:
            done.append(current)
        else:
            start, end, alternatives = group
            if (len(done) + len(todo) + len(alternatives) > _BRACE_WORD_LIMIT
                    or len(current) * len(alternatives) > _BRACE_TOTAL_CHARS):
                return None
            todo += [current[:start] + alt + current[end + 1:] for alt in alternatives]
        if len(done) + len(todo) > _BRACE_WORD_LIMIT:
            return None
    return done


def _expand_known(text: str, env: dict) -> str:
    """$NAME and ${NAME} replaced from `env`; anything else left as written."""
    def value(match: re.Match) -> str:
        run = match.group(0)
        name = run[2:-1] if run.startswith("${") else run[1:]
        return env[name] if name in env else run
    return _VAR_RUN_RE.sub(value, text)


def _unresolved_reaches(token: str, cwd: str, dirs: list[str], distinctive: set[str],
                        deadline: float) -> bool | None:
    """#264 B3: a token that still holds a variable after expansion, as a
    pattern: `**` for a component that is only a variable, `*` for a variable
    run inside one. It reaches the ledger when the pattern can match a ledger
    path and a component with literal text matches a distinctive ledger
    component, so `$f` or `$OUT/` alone never does. A token that starts with a
    variable may be absolute, so it is anchored at the root, not the cwd."""
    path = os.sep + token if token.startswith("$") else (
        token if os.path.isabs(token) else os.path.join(cwd or os.getcwd(), token))
    parts = ["**" if _VAR_RUN_RE.fullmatch(p) else _VAR_RUN_RE.sub("*", p) for p in path.split(os.sep)]
    reach = _pattern_reaches(os.sep.join(parts), dirs, deadline)
    if reach is None:
        return None
    literal = [p.casefold() for p in parts if p.strip("*?")]
    if reach and any(fnmatch.fnmatchcase(name, p) for p in literal for name in distinctive):
        return True
    if parts[-1].strip("*?"):
        # A parent, when the word ends in a literal component (`$X/.local/state`;
        # `$f` alone never does), whatever the ledger probe said: #267 Critic
        # round 3 B1, round 4 B3.
        return _pattern_reaches(os.sep.join(parts), [d for d in dirs if os.path.isdir(d)],
                                deadline, parents=True)
    return False


def _physical_prefix(path: str) -> str:
    """`path` with its glob-free leading directories resolved physically
    (symlinks and `..` as the shell resolves them, #264 B2)."""
    parts = path.split(os.sep)
    cut = next((i for i, p in enumerate(parts) if any(c in p for c in "*?[")), len(parts))
    prefix = os.sep.join(parts[:cut]) or os.sep
    try:
        return os.path.join(os.path.realpath(prefix), *parts[cut:])
    except (OSError, ValueError):
        return path


def _names_ledger(command: str, cwd: str) -> str:
    """How a Bash command names a Critic ledger directory: "named" when it does,
    however it is spelled -- by name after \\x/octal escapes are decoded, quotes,
    backslashes, braces and commas are removed and case is folded, or by a path
    (with ~, $VAR, globs, .. or symlinks) that resolves into it; "budget" when it
    has more glob words than the gate expands; "" otherwise. Variables are
    expanded from the hook environment plus the command's own literal
    assignments, and a link made by `ln` earlier in the command is followed
    (#264)."""
    dirs = _ledger_dirs()
    # Line continuations removed first, as bash does, so a name split across
    # lines still matches (#267 Critic round 7 B2).
    decoded = _decode_ansi(re.sub(r"\\\r?\n", "", command))
    names = {"critic-ledger", CRITIC_LEDGER_ENV.casefold()}
    for directory in dirs:
        names |= {directory.casefold(), os.path.realpath(directory).casefold()}
    # The name also counts with every $NAME/${…} run dropped, as an unset
    # variable expands to nothing: critic-${NOPE}ledger (#264 B3).
    for text in (decoded, _VAR_RUN_RE.sub("", decoded)):
        if any(name in re.sub(r"[\"'\\{},]", "", text).casefold() for name in names):
            return "named"
    existing = [d for d in dirs if os.path.isdir(d)]
    if not existing and "$" not in decoded:
        return ""
    distinctive = {"critic-ledger", "agency-workflow-kit"} | {os.path.basename(d).casefold() for d in dirs}
    flat = re.sub(r"[\"'\\{},]", "", decoded).casefold()
    try:
        # Lexed as the shell would spell it after $'...' decoding, so a path
        # component like $'\x73'tate reads `state` (#267 Critic round 3 B1).
        # Escapes decoded only inside $'...', which ends at a NUL, as bash does;
        # a raw NUL byte is dropped, never passed on to stat (#267 Critic round
        # 4 B2, rounds 5 and 6).
        lexable = _expand_ansi_strings(command).replace("\x00", "")
        lexer = shlex.shlex(_extglob_to_braces(lexable), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        tokens = _extglob_to_braces(flat.replace("\x00", "")).split()
    env, links = dict(os.environ), {}
    globs, deadline = 0, time.monotonic() + _LEDGER_GLOB_SECONDS
    # #267: from a working directory that is a ledger parent or inside a ledger,
    # a bare word is a relative path too (`rm -rf state` in ~/.local).
    here = cwd or os.getcwd()
    near = bool(existing) and (_ledger_ancestor(here, existing)
                               or _path_reaches_ledger(here, False, existing, deadline) != "")
    for index, token in enumerate(tokens):
        assignment = _ASSIGNMENT_TOKEN_RE.fullmatch(token)
        if assignment:
            name, value = assignment.groups()
            if "$(" in value or "`" in value:
                env.pop(name, None)  # computed at run time: leave it unresolved
            else:
                env[name] = _expand_known(os.path.expanduser(value), env)
            token = value  # the value is a path too: dd of=…, X=… cmd
        if os.path.basename(token) == "ln":
            operands = []
            for word in tokens[index + 1:]:
                if word and set(word) <= _SHELL_OPERATOR_CHARS:
                    break
                if not word.startswith("-"):
                    operands.append(os.path.expanduser(_expand_known(word, env)))
            if len(operands) >= 2:
                *targets, link = operands
                link = link if os.path.isabs(link) else os.path.join(cwd or os.getcwd(), link)
                for target in targets:
                    for name in {link.rstrip(os.sep) or os.sep, os.path.join(link, os.path.basename(target))}:
                        links[name.replace(os.sep + "." + os.sep, os.sep)] = (
                            target if os.path.isabs(target) else os.path.join(os.path.dirname(name), target))
        if not any(c in token for c in "/~*?[$") and not token.startswith(".") and not (near and token):
            # A bare word, unless it names a symlink in the cwd (#267 N1).
            words = _expand_braces(token, deadline) if "{" in token else [token]
            if words is None:
                # Too many words to list: fail closed only when a symlink here
                # that the word could name leads to a ledger or a parent
                # (#267 Critic round 4 B1), so `echo {1..1000}` still runs.
                if _risky_link_matches(token, here, existing, deadline):
                    return "budget"
                continue
            if not any(word and os.path.islink(os.path.join(here, word)) for word in words):
                continue
        expanded = os.path.expanduser(_expand_known(token, env))
        if "$" in token and any(name in expanded.casefold() for name in names):
            return "named"
        if _VAR_RUN_RE.search(expanded):
            reach = _unresolved_reaches(expanded, cwd, dirs, distinctive, deadline)
            if reach is None:
                return "budget"
            if reach:
                return "named"
        if not existing:
            continue
        # The shell expands braces into separate words, each a path of its own
        # (#267 Critic round 2 B1); too many words fail closed.
        words = _expand_braces(expanded, deadline) if "{" in expanded else [expanded]
        if words is None:
            return "budget"
        for word in words:
            path = word if os.path.isabs(word) else os.path.join(cwd or os.getcwd(), word)
            is_glob = any(c in path for c in "*?[")
            globs += is_glob
            if globs > _LEDGER_GLOB_BUDGET:
                return "budget"
            if len(path) > 64 * _LEDGER_COMPONENT_MAX:
                return "budget"
            forms = [path]
            plain = path.replace(os.sep + "." + os.sep, os.sep)
            for link, target in links.items():
                if plain == link or plain.startswith(link + os.sep):
                    forms.append(target + plain[len(link):])
            for form in forms:
                how = _path_reaches_ledger(form, is_glob, existing, deadline)
                if how:
                    return how
    return ""


def _risky_link_matches(token: str, here: str, existing: list[str], deadline: float) -> bool:
    """Whether a symlink in `here` whose name the brace word `token` could
    produce (its braced part read as `*`) leads to a ledger directory or one
    of its parents (#267 Critic round 4 B1)."""
    first, last = token.find("{"), token.rfind("}")
    pattern = token[:first] + "*" + token[last + 1:] if 0 <= first < last else token
    try:
        entries = list(os.scandir(here or "."))
    except (OSError, ValueError):
        return False
    for entry in entries:
        if time.monotonic() > deadline:
            return True
        try:
            if not (entry.is_symlink() and fnmatch.fnmatchcase(entry.name, pattern)):
                continue
        except (OSError, ValueError):
            continue
        if _ledger_ancestor(entry.path, existing) or _path_reaches_ledger(entry.path, False, existing, deadline):
            return True
    return False


def _ledger_ancestor(path: str, existing: list[str]) -> bool:
    """#267: whether `path` resolves to a parent (at any depth) of a ledger
    directory. Deleting, moving or extracting over a parent deletes the audit
    trail and resets the round cap, so a write to one counts as naming the
    ledger. The filesystem root is left out: a bare `/` is a common argument
    (`tr / _`, `cut -d /`) and never a target worth guarding here.

    Decided by identity (os.path.samefile on every parent of each ledger
    path, as configured and as resolved), not by spelling, so case on a
    case-insensitive filesystem and a symlinked directory on the ledger path
    are both seen (#267 Critic round 1 B1)."""
    try:
        if not os.path.isdir(path) or os.path.samefile(path, os.sep):
            return False
    except (OSError, ValueError):
        return False
    for directory in existing:
        for start in dict.fromkeys((os.path.abspath(directory), os.path.realpath(directory))):
            probe = os.path.dirname(start)
            while probe != os.path.dirname(probe):  # every parent except the root
                try:
                    if os.path.samefile(probe, path):
                        return True
                except (OSError, ValueError):
                    pass
                probe = os.path.dirname(probe)
    return False


def _path_reaches_ledger(path: str, is_glob: bool, existing: list[str], deadline: float) -> str:
    """The filesystem half of _names_ledger for one absolute path: "named",
    "budget" or ""."""
    if is_glob:
        # The lexical match first, then the same pattern with its glob-free
        # prefix resolved physically, so a symlink there is seen (#264 B2).
        for form in dict.fromkeys((path, _physical_prefix(path))):
            for parents in (False, True):
                reach = _pattern_reaches(form, existing, deadline, parents=parents)
                if reach is None:
                    return "budget"
                if reach:
                    return "named"
        candidates = _bounded_glob(path, deadline)
        if candidates is None:
            return "budget"
    else:
        candidates = [path]
    for candidate in candidates or [path]:
        if _ledger_ancestor(candidate, existing):
            return "named"
        probe = candidate
        while True:
            if time.monotonic() > deadline:
                return "budget"
            try:
                hit = os.path.exists(probe) and any(os.path.samefile(probe, d) for d in existing)
            except (OSError, ValueError):
                hit = False
            if hit:
                return "named"
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
    return ""


def _ledger_guard(payload: dict) -> str | None:
    """#254: only the gate writes the Critic ledger. A Bash command from any
    agent or the main session that names a ledger directory (_names_ledger)
    is denied unless it is a provable read (the read-only allowlist)."""
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return None
    if len(command) > MAX_COMMAND_CHARS:
        return (f"CRITIC LEDGER: this command is over {MAX_COMMAND_CHARS // 1024} KB, too long to check "
                "that it does not write the Critic ledger. Put long content in a file and pass the file "
                "instead, and retry.\n")
    cwd = str(payload.get("cwd") or "")
    how = _names_ledger(command, cwd)
    if not how or _director_read_only(command, cwd):
        return None
    if how == "budget":
        return (f"CRITIC LEDGER: this command has more than {_LEDGER_GLOB_BUDGET} glob words, or globs "
                f"that take over {_LEDGER_GLOB_SECONDS:g} s to expand, so the gate cannot check that none "
                "of them reaches the Critic ledger. Use narrower patterns or split the command, and "
                "retry.\n")
    return ("CRITIC LEDGER: this command names the Critic ledger directory "
            f"({_critic_ledger_dir()}) or one of its parents. Only the gate writes it, from a Critic handback; a forged or "
            "deleted row would mislead the merge gate and the round cap. Inspect it with the "
            "Read tool (or plain cat/head/tail/ls); search for the name with the Grep tool, and "
            "put a commit message that mentions it in a file (git commit -F <file>).\n")


def _critic_problems(result: dict | None, work_id: str | None,
                     criterion_ids: list[str]) -> list[str]:
    """Every way this handback misses the Critic verdict contract, in rule order."""
    if result is None:
        return ["the handback must contain the Critic verdict JSON object "
                "(as the whole message or its last ```json block; roles/critic.md)"]
    problems: list[str] = []
    verdict = result.get("verdict")
    if verdict not in CRITIC_VERDICTS:
        problems.append(f"verdict {verdict!r} must be exactly one of {list(CRITIC_VERDICTS)}")
    revision = result.get("reviewed_revision") or result.get("verified_revision")
    if not (isinstance(revision, str) and _REVISION_RE.fullmatch(revision.strip())):
        problems.append("reviewed_revision must be the git revision (SHA) that was reviewed, "
                        f"at least {REVISION_MIN_CHARS} hex characters")
    found = result.get("work_id")
    if not (isinstance(found, str) and found.strip()):
        problems.append("work_id is missing")
    elif work_id is not None and found != work_id:
        problems.append(f"work_id {found!r} is not this work order {work_id!r}")
    results = result.get("acceptance_results")
    if not (isinstance(results, list) and results):
        problems.append("acceptance_results must list one result per acceptance criterion")
        return problems
    seen: set = set()
    outcomes: list = []
    for entry in results:
        if not isinstance(entry, dict):
            problems.append(f"acceptance result {entry!r} is not an object")
            continue
        cid = entry.get("id") if isinstance(entry.get("id"), str) else None
        label = (cid or entry.get("criterion") or "?") if isinstance(entry.get("criterion", ""), str) else "?"
        if criterion_ids:
            if cid not in criterion_ids:
                problems.append(f"acceptance result {label!r} names no criterion in the brief")
                continue
            if cid in seen:
                problems.append(f"criterion {cid} has more than one acceptance result")
                continue
            seen.add(cid)
        elif not (cid or (isinstance(entry.get("criterion"), str) and entry["criterion"].strip())):
            problems.append("an acceptance result names no criterion (id or criterion)")
        outcome = entry.get("result")
        outcomes.append(outcome)
        if outcome not in CRITIC_RESULTS:
            problems.append(f"criterion {label} result {outcome!r} must be one of {list(CRITIC_RESULTS)}")
        evidence = entry.get("evidence")
        if not (isinstance(evidence, list) and evidence
                and all(isinstance(e, str) and e.strip() for e in evidence)):
            problems.append(f"criterion {label} has no evidence list")
    missing = [cid for cid in criterion_ids if cid not in seen]
    if missing:
        problems.append(f"no acceptance result for criteria {missing}")
    if verdict == "PASS" and any(o != "pass" for o in outcomes):
        problems.append("PASS needs every criterion to pass; report FAIL or BLOCKED_INCONCLUSIVE")
    return problems


def _critic_gate(payload: dict, held: bool = False) -> int:
    """#243: hold an agency-critic handback that misses the verdict contract;
    ledger every valid verdict. Same mode and loop guard as the finish gate."""
    mode = os.environ.get(FINISH_GATE_ENV)
    if mode == "off":
        return 0
    if mode != "enforce":
        mode = "shadow"
    if payload.get("agent_type") != CRITIC_AGENT:
        return 0
    brief = _strip_fenced_blocks(_subagent_brief(payload) or "", keep_unclosed=True)
    markers = set(WORK_ORDER_ID_LINE.findall(brief))
    work_id = markers.pop() if len(markers) == 1 else None
    criterion_ids = list(dict.fromkeys(_CRITERION_ID_RE.findall(brief))) if work_id else []
    tool_input = payload.get("tool_input")
    message = tool_input.get("message") if isinstance(tool_input, dict) else None
    result = _specialist_result(message)
    reasons = _critic_problems(result, work_id, criterion_ids)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if not reasons:
        if not held:
            ledger = _critic_ledger_path(payload.get("cwd"))
            if ledger is not None:
                revision = (result.get("reviewed_revision") or result.get("verified_revision")).strip().lower()
                _append_ledger(ledger, {
                    "ts": stamp, "session_id": payload.get("session_id"),
                    "agent_id": payload.get("agent_id"), "work_id": result.get("work_id"),
                    # #255: True only when the brief's studio-work-order-id
                    # marker matched; an unmarked Critic declared its own id.
                    "marked": work_id is not None,
                    "verdict": result.get("verdict"), "revision": revision,
                    # #264: where the merge gate finds this Critic's transcript.
                    "transcript": payload.get("transcript_path"),
                })
        return 0
    finish_ledger = _ledger_path(payload.get("session_id"))
    record = {"ts": stamp, "session_id": payload.get("session_id"), "agent_id": payload.get("agent_id"),
              "agent_type": CRITIC_AGENT, "work_id": work_id, "mode": mode, "reasons": reasons}
    if mode == "shadow":
        _append_ledger(finish_ledger, {**record, "decision": "would_deny"})
        return 0
    denies = _prior_denies(finish_ledger, payload.get("agent_id"))
    if denies >= FINISH_GATE_MAX_DENIES:
        _append_ledger(finish_ledger, {**record, "decision": "held" if held else "loop_guard_release"})
        _OPERATOR_NOTICES.append(
            f"CRITIC GATE gave up after {FINISH_GATE_MAX_DENIES} denies and let agency-critic hand back "
            f"without a contract verdict ({'; '.join(reasons)}). Its review was not recorded; "
            "treat it as BLOCKED_INCONCLUSIVE."
        )
        return 0
    _append_ledger(finish_ledger, {**record, "decision": "deny"})
    sys.stderr.write(
        "CRITIC GATE: agency-critic cannot hand back yet: " + "; ".join(reasons)
        + ". Return the critic-verdict JSON (work_id, reviewed_revision, verdict, acceptance_results "
        f"with evidence per criterion, evidence) and hand back again (block {denies + 1} of "
        f"{FINISH_GATE_MAX_DENIES}).\n"
    )
    return 2


def _delegated_work_orders(transcript_path: object) -> list[str] | None:
    """Work ids, in first-delegation order, that this transcript's own
    Agent calls handed to a write-class specialist with a marker line.
    None when the transcript cannot be read (callers fail open)."""
    if not isinstance(transcript_path, str) or not transcript_path:
        return None
    found: list[str] = []
    try:
        with open(transcript_path, encoding="utf-8") as handle:
            for line in handle:
                if "studio-work-order-id:" not in line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant":
                    continue
                content = (record.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                for item in content:
                    if not (isinstance(item, dict) and item.get("type") == "tool_use"
                            and item.get("name") in (AGENT_TOOL, "Task")):
                        continue
                    tool_input = item.get("input")
                    if not isinstance(tool_input, dict):
                        continue
                    if tool_input.get("subagent_type") not in WRITE_CLASS_AGENTS:
                        continue
                    # A fenced example marker in a brief is not a delegation.
                    brief = _strip_fenced_blocks(str(tool_input.get("prompt") or ""), keep_unclosed=True)
                    for work_id in WORK_ORDER_ID_LINE.findall(brief):
                        if work_id not in found:
                            found.append(work_id)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return found


def _last_assistant_text(transcript_path: object) -> str:
    """Fallback when a payload has no last_assistant_message."""
    text = ""
    if not isinstance(transcript_path, str) or not transcript_path:
        return text
    try:
        with open(transcript_path, encoding="utf-8") as handle:
            for line in handle:
                if '"assistant"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant":
                    continue
                content = (record.get("message") or {}).get("content")
                if isinstance(content, list):
                    parts = [c.get("text", "") for c in content
                             if isinstance(c, dict) and c.get("type") == "text"]
                    if any(parts):
                        text = "\n".join(parts)
    except (OSError, ValueError, UnicodeDecodeError):
        return ""
    return text


def _open_work_orders(work_ids: list[str], final_message: str) -> list[str]:
    """Problems that keep the turn open: a delegated work order with no
    terminal status line, conflicting status lines, or a status outside the
    allowed set."""
    declared: dict[str, set[str]] = {}
    for work_id, status in WORK_ORDER_STATUS_LINE.findall(_strip_fenced_blocks(final_message or "")):
        declared.setdefault(work_id, set()).add(status)
    problems = []
    for work_id in work_ids:
        statuses = declared.get(work_id)
        if not statuses:
            problems.append(f"{work_id}: no status line")
        elif len(statuses) > 1:
            problems.append(f"{work_id}: conflicting statuses {sorted(statuses)}")
        elif (status := next(iter(statuses))) not in WORK_ORDER_TERMINAL_STATUSES:
            problems.append(f"{work_id}: unknown status {status!r}")
    return problems


def _stop_counter_path(payload: dict, gate: str) -> str:
    # The gate name is part of the key, so each gate keeps its own cap even
    # when two gates ever see the same session and agent.
    key = f"{gate}:{payload.get('session_id')}:{payload.get('agent_id')}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return os.path.join(tempfile.gettempdir(), "agency-workflow-kit-stop-gate", digest)


def _subagent_transcript(payload: dict) -> str | None:
    """A subagent's own transcript: a PreToolUse payload names the session's
    transcript, and the subagent's sits at <stem>/subagents/agent-<id>.jsonl."""
    transcript, agent_id = payload.get("transcript_path"), payload.get("agent_id")
    if not isinstance(transcript, str) or not transcript.endswith(".jsonl"):
        return None
    if not isinstance(agent_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", agent_id):
        return None
    root = os.path.join(transcript[: -len(".jsonl")], "subagents")
    name = f"agent-{agent_id}.jsonl"
    path = os.path.join(root, name)
    if os.path.isfile(path):
        return path
    return next((os.path.join(d, name) for d, _, files in os.walk(root) if name in files), None)


def _project_root(cwd: str) -> str:
    """The git top level of `cwd` (sanitized environment, as in _is_isolated),
    or `cwd` itself when git cannot say."""
    probe_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        probe = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True,
            text=True, timeout=GIT_PROBE_TIMEOUT_SECONDS, env=probe_env,
        )
        top = probe.stdout.strip()
        if probe.returncode == 0 and top and "\n" not in top:
            return top
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return cwd


def _record_content(record: object) -> object:
    """A transcript record's message content, or None when the record or its
    message is not an object (a crash here would exit 1 and fail open)."""
    message = record.get("message") if isinstance(record, dict) else None
    return message.get("content") if isinstance(message, dict) else None


def _made_file_edits(transcript_path: object, cwd: str) -> bool | None:
    """Whether this transcript's own Edit/Write-family calls changed any file
    other than <project root>/docs/LEARNINGS.md, with relative paths resolved
    against `cwd`. None when the transcript cannot be read."""
    if not isinstance(transcript_path, str) or not transcript_path:
        return None
    lessons_file = os.path.realpath(os.path.join(_project_root(cwd), LESSONS_FILE))
    try:
        with open(transcript_path, encoding="utf-8") as handle:
            for line in handle:
                if '"tool_use"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant":
                    continue
                content = _record_content(record)
                if not isinstance(content, list):
                    continue
                for item in content:
                    if not (isinstance(item, dict) and item.get("type") == "tool_use"
                            and item.get("name") in EDIT_TOOLS):
                        continue
                    tool_input = item.get("input") if isinstance(item.get("input"), dict) else {}
                    path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
                    if os.path.realpath(os.path.join(cwd, path)) != lessons_file:
                        return True
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return False


def _missing_lesson_fields(final_message: str) -> list[str]:
    """What the final message lacks of a lessons entry: its heading or any
    labelled line. Bullets, bold and code fences around the entry are fine."""
    text = final_message or ""
    missing = [] if LESSON_HEADING.search(text) else ["`### L<n> ...` heading"]
    for field in LESSON_FIELDS:
        if not re.search(rf"(?m)^[ \t>*_-]*(?:\*\*)?{field}:(?:\*\*)?[ \t]*\S", text):
            missing.append(f"`{field}:`")
    return missing


def _prior_handbacks(transcript_path: object, current_id: object) -> int:
    """SubagentHandback calls in this transcript other than `current_id`."""
    seen: set[str] = set()
    if not isinstance(transcript_path, str) or not transcript_path:
        return 0
    try:
        with open(transcript_path, encoding="utf-8") as handle:
            for line in handle:
                if HANDBACK_TOOL not in line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                content = _record_content(record)
                for item in content if isinstance(content, list) else []:
                    if (isinstance(item, dict) and item.get("type") == "tool_use"
                            and item.get("name") == HANDBACK_TOOL and item.get("id") != current_id):
                        seen.add(str(item.get("id")))
    except (OSError, ValueError, UnicodeDecodeError):
        return 0
    return len(seen)


def _block_with_cap(payload: dict, gate: str, problems: list[str], message: str,
                    continuing: bool, fallback_blocks=None) -> int:
    """Exit 2 with `message` while `problems` remain, at most MAX_STOP_BLOCKS
    consecutive times per gate, session and agent. `continuing` says this attempt
    follows a block, so the stored count applies. When the counter cannot be
    written, `fallback_blocks()` (if given) supplies the count instead of
    failing open."""
    counter = _stop_counter_path(payload, gate)

    def give_up() -> int:
        _OPERATOR_NOTICES.append(
            f"{GATE_LABELS.get(gate, gate)} gave up and let this through with problems left: "
            f"{'; '.join(problems)}. Check it before relying on it."
        )
        return 0

    blocks = 0
    if continuing:
        try:
            with open(counter, encoding="utf-8") as handle:
                blocks = int(handle.read().strip() or 0)
        except (OSError, ValueError):
            blocks = 0
    if not problems or blocks >= MAX_STOP_BLOCKS:
        try:
            os.remove(counter)
        except OSError:
            pass
        return give_up() if problems else 0
    try:
        os.makedirs(os.path.dirname(counter), exist_ok=True)
        with open(counter, "w", encoding="utf-8") as handle:
            handle.write(str(blocks + 1))
    except OSError:
        if fallback_blocks is not None:
            if fallback_blocks() >= MAX_STOP_BLOCKS:
                return give_up()
        elif continuing:
            return give_up()  # cannot count consecutive blocks; never risk an endless loop
    sys.stderr.write(message)
    return 2


def _report_texts(report: str) -> list[str]:
    """The report, then every string inside its specialist-result JSON, so an
    entry kept in a JSON field (escaped newlines) is read line by line too.
    Each is judged on its own: an entry is never assembled across fields."""
    parts, stack = [report], [_specialist_result(report)]
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return parts


def _check_resolver_lesson(payload: dict) -> int:
    """PreToolUse:SubagentHandback for agency-resolver: deny a report that
    lacks the lessons entry once the Resolver has changed files."""
    if payload.get("agent_type") != LESSON_AGENT:
        return 0
    tool_input = payload.get("tool_input")
    report = tool_input.get("message") if isinstance(tool_input, dict) else None
    cwd = payload.get("cwd")
    if not isinstance(report, str) or not isinstance(cwd, str) or not cwd:
        return 0
    transcript = _subagent_transcript(payload)
    if not _made_file_edits(transcript, cwd):
        return 0
    results = [_missing_lesson_fields(text) for text in _report_texts(report)]
    # Name what the closest text lacks, so the Resolver fixes the right lines.
    missing = min(results, key=len)
    # Every handback after a deny is the next attempt, so the count always applies.
    # Without a writable counter, earlier handback calls in the transcript count.
    return _block_with_cap(payload, LESSONS_GATE, missing, (
        "LESSONS GATE: you changed files but your report carries no complete "
        f"{LESSONS_FILE} entry (missing: {', '.join(missing)}). Hand back again with the "
        f"entry you appended to the `## Log` of {LESSONS_FILE}, or the entry you return when "
        "that file is outside owned_paths: a `### L<n> · <YYYY-MM-DD> · <work_id> · <kind>` "
        "heading, then `FAILURE:`, `ROOT CAUSE:`, `FIX:`, `LESSON:` and `TAGS:` lines.\n"
    ), continuing=True,
        fallback_blocks=lambda: _prior_handbacks(transcript, payload.get("tool_use_id")))


def _check_stop(payload: dict) -> int:
    if payload.get("hook_event_name") == "SubagentStop":
        if payload.get("agent_type") != GATED_AGENT:
            return 0
        transcript = payload.get("agent_transcript_path")
    else:
        transcript = payload.get("transcript_path")
        if (payload.get("agent_type") != GATED_AGENT
                and _root_agent_type(transcript) != GATED_AGENT):
            return 0

    work_ids = _delegated_work_orders(transcript)
    if not work_ids:
        return 0
    final_message = payload.get("last_assistant_message")
    if not isinstance(final_message, str):
        final_message = _last_assistant_text(transcript)
    problems = _open_work_orders(work_ids, final_message)
    statuses = "|".join(WORK_ORDER_TERMINAL_STATUSES)
    return _block_with_cap(payload, STOP_GATE, problems, (
        "WORK ORDER GATE: you delegated work orders that your final message does not "
        f"close ({'; '.join(problems)}). Finish the open work, or end your final message "
        f"with one line per work order: `studio-work-order-status: <work_id> <{statuses}>`, "
        f"{CLOSING_LINE_RULE}. "
        "Use DONE only when its acceptance criteria are met with evidence, BLOCKED with the "
        "blocker stated, OPERATOR_INPUT_REQUIRED with the exact decision needed.\n"
    ), continuing=payload.get("stop_hook_active") is True)


def _run_gate(gate, payload: dict, **kwargs) -> int:
    """One handback gate; an unexpected error counts as allow for that gate
    only, so the other gate's deny still holds the handback. The error is
    written to stderr so a broken gate is visible."""
    try:
        return gate(payload, **kwargs)
    except Exception as error:  # noqa: BLE001 - a gate bug must not fail the other gate open
        try:
            sys.stderr.write(f"GATE ERROR: {gate.__name__} failed and allowed this handback: "
                             f"{type(error).__name__}: {error}\n")
        except Exception:  # noqa: BLE001 - an unwritable stderr changes nothing
            pass
        return 0


def main() -> int:
    code = _dispatch()
    if _OPERATOR_NOTICES:
        try:
            sys.stdout.write(json.dumps({"systemMessage": " ".join(_OPERATOR_NOTICES)}) + "\n")
        except Exception:  # noqa: BLE001 - an unwritable stdout never changes the decision
            pass
    return code


def _dispatch() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return 0

    if not isinstance(payload, dict):
        return 0
    switch = os.environ.get(KIT_SWITCH_ENV)
    if switch == "off":
        return 0
    if switch not in (None, "", "on"):
        _OPERATOR_NOTICES.append(f"{KIT_SWITCH_ENV}={switch!r} is not 'off' or 'on', so the Kit's gates stay on.")
    if payload.get("hook_event_name") in STOP_EVENTS:
        return _check_stop(payload)
    if payload.get("tool_name") == AGENT_TOOL:
        reason = _agent_model_override(payload) or _critic_round_cap(payload)
        if reason is None:
            return 0
        sys.stderr.write(reason)
        return 2
    if payload.get("tool_name") == HANDBACK_TOOL:
        # Both handback gates always run, so one deny carries every reason. The
        # lessons gate goes first so the finish ledger records a held call as
        # `held`, never `allow`.
        lessons = _run_gate(_check_resolver_lesson, payload)
        finish = _run_gate(_finish_gate, payload, held=lessons == 2)
        critic = _run_gate(_critic_gate, payload, held=2 in (lessons, finish))
        if 2 in (lessons, finish, critic):
            # A gate that gave up let nothing through: the other gate held the call.
            _OPERATOR_NOTICES.clear()
            return 2
        return 0
    if payload.get("tool_name") != GATED_TOOL:
        return 0
    try:
        merge_block = _ledger_guard(payload) or _merge_gate(payload)
    except Exception as error:  # noqa: BLE001 - a merge-gate bug must not skip the isolation gate
        if os.environ.get(MERGE_GATE_ENV) != "off":
            # A guard that cannot judge a command denies it, so a crash is never a
            # bypass, however the command is spelled (#263 Critic round 4 B1-a).
            merge_block = (f"MERGE GATE: the ledger guard or merge gate failed on this command "
                           f"({type(error).__name__}: {error}), so it is blocked. Simplify the command "
                           f"and retry; the Operator can set {MERGE_GATE_ENV}=off to let commands run when the gates fail.\n")
        else:
            sys.stderr.write(f"GATE ERROR: the ledger guard or merge gate failed and allowed this command: "
                             f"{type(error).__name__}: {error}\n")
            merge_block = None
    if merge_block:
        sys.stderr.write(merge_block)
        return 2

    agent_type = payload.get("agent_type")
    is_write_class = agent_type in WRITE_CLASS_AGENTS

    # Resolve director ancestry only when not already write-class (same
    # cost ordering as before). Write-class / director sessions are gated;
    # everything else still fails open.
    is_director = False
    if not is_write_class:
        is_director = agent_type == GATED_AGENT
        if not is_director:
            is_director = _root_agent_type(payload.get("transcript_path")) == GATED_AGENT
        if not is_director:
            is_director = _root_agent_type_via_sidecar(payload.get("transcript_path")) == GATED_AGENT
    if not is_write_class and not is_director:
        return 0

    raw_cwd = payload.get("cwd")
    cwd = _normalize_cwd(raw_cwd)
    if cwd is None:
        # Write-class: never fail-open on malformed/missing cwd.
        # Director: preserve historical fail-open only when cwd is absent/empty;
        # a present but unusable cwd (e.g. containing '..') is never treated as safe.
        if is_write_class:
            sys.stderr.write(
                f"ISOLATION GATE: Bash is blocked for {agent_type}: malformed or "
                "unusable cwd (refusing fail-open for write-class).\n"
            )
            return 2
        if isinstance(raw_cwd, str) and raw_cwd.strip():
            sys.stderr.write(
                "ISOLATION GATE: Bash is blocked for agency-director: malformed "
                "cwd (refusing to treat unusable cwd as safe).\n"
            )
            return 2
        return 0

    command = _extract_bash_command(payload)
    if is_director and _director_read_only(command, cwd):
        return 0
    retarget = _command_retargets_scm(command, cwd)
    if retarget is not None:
        who = agent_type if is_write_class else GATED_AGENT
        sys.stderr.write(
            f"ISOLATION GATE: Bash is blocked for {who}: {retarget}.\n"
        )
        return 2

    if _is_isolated(cwd):
        return 0

    if is_write_class:
        sys.stderr.write(
            f"ISOLATION GATE: Bash is blocked in the shared checkout for {agent_type}. "
            "This agent cannot self-isolate -- stop and report to whoever delegated you "
            'that you must be spawned with isolation: "worktree" (e.g. via '
            'Agent(..., isolation="worktree")).\n'
        )
        return 2

    sys.stderr.write(
        "ISOLATION GATE: Bash is blocked in the shared checkout for "
        "agency-director. Call the EnterWorktree tool before any shell "
        "command.\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
