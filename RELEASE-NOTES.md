# Release notes

## 1.4.0: stable release

This is the third stable release of Agency Workflow Kit. It follows the `1.3.0` stable release and carries everything from the two `1.4.0-rc.1` and `1.4.0-rc.2` public betas. Its runtime code is identical to the published `1.4.0-rc.2` (only the kit manifest and the public version files differ). Before this release, eight live task-matrix rows ran twice each on `1.3.0` and on `1.4.0-rc.2`, on copies of the same project with only the Kit changed: 32 of 32 sessions passed, with no regressions. A planned week of real-project use of `1.4.0-rc.2` (2026-12-02 to 2026-12-09) recorded no Kit runs, and the maintainer waived that criterion on 2026-12-14. One defect was reported in that week; it is older than this line and is listed under Known limitations (`kitVersion`).

### New since 1.3.0

- **Authorize a gated run from your session.** A governed run that stops `GATED` at a prepared gate action now saves its payload, and the Director reports the action and returns. When you authorize that action, your session runs the installed Front Door with `--authorize <task_id>`, which releases the saved run. The Director is not resumed for it. `DONE` records the release; merging stays yours.
- **Critic verdicts have a fixed shape.** An `agency-critic` handback must end with a verdict JSON block: one `PASS`, `FAIL` or `BLOCKED_INCONCLUSIVE`, the reviewed commit, the work id, and one result with evidence per acceptance criterion. A `PASS` needs every result to pass. A handback missing any of these is sent back with the list of what is missing. The check follows the finish check's `STUDIO_FINISH_GATE` setting and stops blocking after three attempts.
- **Critic revisions need at least 12 characters.** The Critic gate holds a verdict whose `reviewed_revision` is shorter than 12 hex characters, and a ledger `PASS` matches a commit only by a prefix of at least 12 characters. A shorter `--match-head-commit` SHA counts only when it is the prefix of a commit in the repository.
- **Critic ledger.** Every valid verdict is appended to a ledger for the repository, under `~/.local/state/agency-workflow-kit/critic-ledger/` by default (`$XDG_STATE_HOME` or `STUDIO_CRITIC_LEDGER_DIR` change the location). To keep other agents from writing it, a Bash command that names the ledger directory is blocked unless it is a plain read, and activation adds the `permissions.deny` rule `Edit(~/.local/state/agency-workflow-kit/critic-ledger/**)`. The check resolves variables the command itself sets (`NAME=value`, `export NAME=value`), treats a variable it cannot resolve as a wildcard when the rest of the path names the ledger, and lets `**` span any number of directory levels. The guard also covers the ledger's parent directories: a Bash command that writes to any parent of a ledger directory is blocked unless the whole command is a plain read: `ls ~/.local/state` still runs, while `rm -rf`, `mv` or `tar -C` on a parent, and reads that are not on the allowlist such as `find` or `du`, are blocked. Your home directory is a parent of the default ledger, so `cd ~ && …`, `cp f ~/` and `chmod 700 ~` are blocked too: `cd` into the project, or name a path below the home directory. A literal `~` word counts as the home directory (`grep -rn '~' .` is blocked). A custom `STUDIO_CRITIC_LEDGER_DIR` protects every parent up to the filesystem root the same way, so keep it in a directory of its own.
- **Critic round cap.** Once three Critic runs have returned `FAIL` for the same work order since its last `PASS`, the next Critic call for that work order is blocked and the Director is told to escalate to you. Only Critic briefs that carry the work order's `studio-work-order-id:` line count. `STUDIO_CRITIC_ROUND_CAP=off` turns the cap off.
- **Merge gate.** In every session of an activated project, a command that would put a commit on the base branch (`gh pr merge`, `git merge` with the base checked out, or a `git push` to the base) is blocked unless the Critic ledger has a `PASS` for that exact commit that the Critic's own transcript confirms (next item). `gh pr merge` must also name the reviewed head with `--match-head-commit <sha>`. Shell wrappers such as `bash -c`, `eval` and `env`, flags placed before the `gh` subcommand, and GraphQL merge calls are checked too. A merge-relevant command the gate cannot parse, or a failure inside the gate itself, blocks the command. `STUDIO_MERGE_GATE=off` turns the gate off, for a project that does not use the Critic.
- **A `PASS` counts only when the Critic's own transcript confirms it.** Each ledger row records the session transcript, which must lie under `~/.claude/projects` (or `$CLAUDE_CONFIG_DIR/projects`). The merge gate then reads the Critic's subagent transcript next to it: the `agent-<id>.meta.json` file Claude Code writes beside it must name `agency-critic`, and the Critic's handback there must carry that `PASS` for that commit and pass the Critic check against the Critic's own brief. A row that is not confirmed this way unlocks nothing.
- **Sandbox warning.** Activation and `--check-only` print a warning when Claude Code's sandbox is off or not set, and report it as `sandbox` in their JSON. They do not change any sandbox setting. Turn the sandbox on with `/sandbox` or `"sandbox": {"enabled": true}` in your settings.
- **Long commands are denied.** In every session of an activated project, a Bash command over 256 KB is denied as too long to check. Put long content in a file and pass the file instead.
- **Read-only Director commands pass the worktree gate.** In the shared checkout, a Director-led Bash command made only of read-only commands (`pwd`, `ls`, `cat`, `git status`, `git log`, `git diff` and similar) is no longer blocked. Any other command still needs a linked worktree.
- **Agents pinned to the 5.5 models.** `agency-director` and `agency-critic` now pin `claude-opus-5-5`; `agency-researcher`, `agency-coder` and `agency-resolver` pin `claude-sonnet-5-5`.
- **Turn the Kit off in one project.** `python3 studio_activation.py --project <project> --deactivate` writes only `.claude/settings.local.json`: `STUDIO_KIT=off`, which every Kit gate checks first, an exclude for the Front Door rule, and deny rules that hide the Kit agents and skills in that project. No file is deleted; what was added is recorded in `.claude/.studio-deactivation.json`. The `.env` deny rules and the attribution policy stay on. Start a new session to pick it up. `--reactivate` removes exactly what deactivation added: an unedited `settings.local.json` is restored byte for byte, and edits you made in between are kept. While the project is deactivated, `--check-only` still reports `ACTIVATED`, because the Kit is installed, and says the project is deactivated. A `STUDIO_KIT` value other than `off` or `on` keeps every gate on and prints a notice. The `/agency-workflow-kit:activate` skill knows both commands.
- **Local checks before a handback (opt-in).** Set `STUDIO_FINISH_CHECKS=on` in `.claude/settings.local.json` `"env"`, and with the finish gate in `enforce` it runs the project's lint, typecheck, test and build (`studio_ci_budget.py --local-checks`) before a coder or resolver can hand work back. The check commands come from the commit the branch started from (its merge-base with the base branch), so a branch that edits its own `commands` is still judged by the base commands. A failing check denies the handback with the check named and the last lines of its output. A run that does not finish within `STUDIO_FINISH_CHECKS_SECONDS` (default 50), a missing runtime, a checker error or no usable base revision lets the handback through, records it and tells you. A project with no check commands is denied, so leave the switch off there.
- **Check the `docs/LEARNINGS.md` Rules against the code.** `python3 .claude/runtime/studio_learnings_check.py --project .` reads the backticked file paths and code symbols in each Rule and reports the Rule as `OUTDATED` (a named path or symbol is gone, with the commit that deleted or last changed it), `CURRENT` (every named path and symbol still appears in the tracked files, which does not prove the Rule is still right) or `UNPROVEN` (nothing it can test). It never edits the file. The Director runs it when you ask, or after a Resolver adds or changes a Rule, has a fresh Researcher compare the other Rules with the code, and reports any conflict to you. A Rule is retired only with your approval through `studio-gate` (`--retire R<n> --approval "<record>"`), into a `## Retired Rules` section; `## Log` entries are never edited or deleted. The checker is installed in every activated project's `.claude/runtime/`.

### Changed since 1.3.0

- **The installed kit manifest drops two release fields.** `_studio/kit/manifest.json` no longer carries `manifest_status` or `release_gate`. They recorded the maintainers' release decisions, not anything the Kit does.

### Fixed since 1.3.0

- **A missing gate script no longer blocks every call.** The hook command looks for `studio_worktree_gate.py` under `$CLAUDE_PROJECT_DIR`, then under the repository's top level. If neither exists, it prints a warning and lets the call through, instead of failing every gated call.
- **YAML comments no longer change the CI-minute risk report.** The activation check now ignores whole-line comments in a workflow file, so a commented-out step neither raises nor hides a risk.

### Updating from 1.4.0-rc.2

Plugin route: `claude plugin marketplace remove agency-workflow-kit && claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.4.0 && claude plugin install agency-workflow-kit@agency-workflow-kit`, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. The set of installed files and a project's settings do not change. A project activated from `1.4.0-rc.2` still reports `ACTIVATED` after the update, without activating it again. From `1.4.0-rc.1`, the update also adds `runtime/studio_learnings_check.py` at user-global and project scope, likewise without activating again.

### Updating from 1.3.0

Use the same commands as above. The update adds one installed file, `runtime/studio_learnings_check.py`, at user-global and project scope. Updating does not change a project's settings: the new hook command and the Critic ledger `deny` rule are written only when you activate the project again. Until then it reports as not `ACTIVATED`. Files you own are not changed.

### Included

- Five Kit agents: `agency-director`, `agency-researcher`, `agency-coder`, `agency-resolver`, `agency-critic`. Each pins its model and effort in its frontmatter.
- Core skills, the Front Door entry rule, and the Front Door runtime that selects `DIRECT`, `DELEGATE` or `DIRECTOR`.
- A worktree gate hook, plus worktree-isolation settings composed at project scope.
- Commands to activate, inspect, preview, authorize, update, recover and uninstall, all journaled and fail-closed.

### Supported runtime

- Claude Code CLI `2.1.301`: formally qualified.
- Claude Code CLI `2.1.302`: real-project dogfood evidence.
- Claude Code CLI `2.1.308`, `2.1.309`, `2.1.310`: observed in release certification and real-project dogfood, not formally qualified.
- Claude Code CLI `2.1.328`, `2.1.333`: observed in `1.4.0` release certification and evaluation, not formally qualified.
- Other newer patch versions: not formally qualified yet.
- Python 3.12 or newer, with git, on macOS or Linux.

### Known limitations

- **Plugin route.** It does not use the preview, authorize and update records of Quick Start step 8, which need a clone. A pinned plugin cannot be re-pinned in place: remove the marketplace and install the new tag. Uninstalling the plugin does not remove the files activation wrote. A folder Claude Code has not seen before asks you to trust it first.
- **`.env` protection is Read-only.** The `permissions.deny` rules block only Claude Code's Read tool; they are not a sandbox, and a shell command can still read a `.env` file.
- **Claude Code only.** Cursor and Codex are not supported.
- **Session location.** You must start Claude Code inside the activated project or worktree. A session started in another checkout does not load the Kit rule or hooks, and its native worktree isolation can root in the wrong clone.
- **Verification coverage.** Real-project use was on macOS. Linux is covered only by the unit suite. Windows is not supported. The Claude Code Desktop app is not verified.
- **No public test suite.** The test suite and certification evidence stay with the upstream development source. This repository contains the installable Kit only.
- **No global uninstall command.** Per-project uninstall exists. Remove the user-global files by hand (see the Quick Start).
- **Open follow-ups:** provider-neutral runtime and model routing; capture of Critic startup failures in real use.
- **Model access.** Pinned specialist models must be available to your Claude Code account.
- **The ledger guard still reads the command text.** With Claude Code's sandbox off, these can still write the ledger: a script or command substitution that computes the path when it runs; a variable set by anything other than a literal assignment in the same command; a relative path after a `cd` into an unguarded directory; and a parent named inside an inline shell command such as `bash -c '…'`. The reliable control is Claude Code's sandbox. The residual cases are listed in the [Claude Code adapter README](_studio/kit/adapters/claude-code/README.md).
- **Forging a confirmed `PASS` needs the sandbox off.** With the sandbox off, an agent that can write both the ledger and a transcript under `~/.claude/projects` can still forge a `PASS`; with the sandbox on, sandboxed Bash can write neither.
- **The confirmation depends on a Claude Code file.** It needs the `agent-<id>.meta.json` file that Claude Code writes beside each subagent transcript. Without it, no `PASS` is confirmed and the merge gate blocks.
- **The merge gate reads the command text.** It does not see the contents of a script run by a shell, aliases, `hub`, a command name held in a variable, or merges in the GitHub web UI.
- **A local sync on the base branch is blocked.** `git merge origin/main` with the base checked out needs a confirmed Critic `PASS` for that commit like any other merge, or `STUDIO_MERGE_GATE=off`.
- **Local checks at handback guard against accidents, not a hostile agent.** The base revision and its files are read from the branch's own repository, which Bash in the worktree can change. The Critic and the merge gate still apply. A check that rewrites files, such as a formatter, leaves them in the worktree, so the next handback is denied as not clean.
- **Deactivation needs this version's gate script.** `STUDIO_KIT=off` takes effect only with a project gate script from a Kit version that checks it, so update the project before you deactivate it.
- **`kitVersion` in `_studio/project.json` is not updated.** Activation writes it once, at first activation, and never changes it, so after an update it can still name the version the project started on. The installed version is `kit.version` in the installed kit manifest.

### Feedback

Open an issue for bugs. Report security problems as described in [SECURITY.md](SECURITY.md).

## 1.4.0-rc.2: public beta

Superseded by `1.4.0`. As published:

This public beta follows `1.4.0-rc.1` on the `1.4.0` line. It lets you switch the Kit off in one project without removing it, can run your project's local checks before a coder or resolver hands work back, checks the Rules in `docs/LEARNINGS.md` against the code, and extends the Critic ledger guard to the ledger's parent directories. `1.3.0` stays the stable release.

### New

- **Turn the Kit off in one project.** `python3 studio_activation.py --project <project> --deactivate` writes only `.claude/settings.local.json`: `STUDIO_KIT=off`, which every Kit gate checks first, an exclude for the Front Door rule, and deny rules that hide the Kit agents and skills in that project. No file is deleted; what was added is recorded in `.claude/.studio-deactivation.json`. The `.env` deny rules and the attribution policy stay on. Start a new session to pick it up. `--reactivate` removes exactly what deactivation added: an unedited `settings.local.json` is restored byte for byte, and edits you made in between are kept. While the project is deactivated, `--check-only` still reports `ACTIVATED`, because the Kit is installed, and says the project is deactivated. A `STUDIO_KIT` value other than `off` or `on` keeps every gate on and prints a notice. The `/agency-workflow-kit:activate` skill knows both commands.
- **Local checks before a handback (opt-in).** Set `STUDIO_FINISH_CHECKS=on` in `.claude/settings.local.json` `"env"`, and with the finish gate in `enforce` it runs the project's lint, typecheck, test and build (`studio_ci_budget.py --local-checks`) before a coder or resolver can hand work back. The check commands come from the commit the branch started from (its merge-base with the base branch), so a branch that edits its own `commands` is still judged by the base commands. A failing check denies the handback with the check named and the last lines of its output. A run that does not finish within `STUDIO_FINISH_CHECKS_SECONDS` (default 50), a missing runtime, a checker error or no usable base revision lets the handback through, records it and tells you. A project with no check commands is denied, so leave the switch off there.
- **Check the `docs/LEARNINGS.md` Rules against the code.** `python3 .claude/runtime/studio_learnings_check.py --project .` reads the backticked file paths and code symbols in each Rule and reports the Rule as `OUTDATED` (a named path or symbol is gone, with the commit that deleted or last changed it), `CURRENT` (every named path and symbol still appears in the tracked files, which does not prove the Rule is still right) or `UNPROVEN` (nothing it can test). It never edits the file. The Director runs it when you ask, or after a Resolver adds or changes a Rule, has a fresh Researcher compare the other Rules with the code, and reports any conflict to you. A Rule is retired only with your approval through `studio-gate` (`--retire R<n> --approval "<record>"`), into a `## Retired Rules` section; `## Log` entries are never edited or deleted. The checker is installed in every activated project's `.claude/runtime/`.

### Changed since 1.4.0-rc.1

- **The Critic ledger guard covers the ledger's parent directories.** In `1.4.0-rc.1`, deleting or moving a parent of the ledger directory could still remove the ledger. A Bash command that writes to any parent of a ledger directory is now blocked unless the whole command is a plain read: `ls ~/.local/state` still runs, while `rm -rf`, `mv` or `tar -C` on a parent, and reads that are not on the allowlist such as `find` or `du`, are blocked. Your home directory is a parent of the default ledger, so `cd ~ && …`, `cp f ~/` and `chmod 700 ~` are blocked too: `cd` into the project, or name a path below the home directory. A literal `~` word counts as the home directory (`grep -rn '~' .` is blocked). A custom `STUDIO_CRITIC_LEDGER_DIR` protects every parent up to the filesystem root the same way, so keep it in a directory of its own.
- **Critic revisions need at least 12 characters.** The Critic gate holds a verdict whose `reviewed_revision` is shorter than 12 hex characters, and a ledger `PASS` matches a commit only by a prefix of at least 12 characters (`1.4.0-rc.1` accepted 7). A shorter `--match-head-commit` SHA counts only when it is the prefix of a commit in the repository.
- **The installed kit manifest drops two release fields.** `_studio/kit/manifest.json` no longer carries `manifest_status` or `release_gate`. They recorded the maintainers' release decisions, not anything the Kit does.

### Updating from 1.4.0-rc.1

Plugin route: `claude plugin marketplace remove agency-workflow-kit && claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.4.0-rc.2 && claude plugin install agency-workflow-kit@agency-workflow-kit`, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. The update adds one installed file, `runtime/studio_learnings_check.py`, at user-global and project scope, and does not change a project's settings. A project activated from `1.4.0-rc.1` still reports `ACTIVATED` after the update, without activating it again. Updating from `1.3.0` works as described for `1.4.0-rc.1` below: activate each project again after the update.

### Known limitations

The `1.4.0-rc.1` limitations below still apply, except the ledger-guard item, which the first item here replaces. Also:

- **The ledger guard still reads the command text.** With Claude Code's sandbox off, these can still write the ledger: a script or command substitution that computes the path when it runs; a variable set by anything other than a literal assignment in the same command; a relative path after a `cd` into an unguarded directory; and a parent named inside an inline shell command such as `bash -c '…'`. The reliable control is Claude Code's sandbox. The residual cases are listed in the [Claude Code adapter README](_studio/kit/adapters/claude-code/README.md).
- **Local checks at handback guard against accidents, not a hostile agent.** The base revision and its files are read from the branch's own repository, which Bash in the worktree can change. The Critic and the merge gate still apply. A check that rewrites files, such as a formatter, leaves them in the worktree, so the next handback is denied as not clean.
- **Deactivation needs this version's gate script.** `STUDIO_KIT=off` takes effect only with a project gate script from a Kit version that checks it, so update the project before you deactivate it.

## 1.4.0-rc.1: public beta

This public beta starts the `1.4.0` line after the `1.3.0` stable release. It records each Critic verdict, stops commits without a confirmed Critic `PASS` from landing on the base branch, caps repeated Critic failures, and lets your session release a gated run without resuming the Director. It changes the runtime, the agents and the settings that activation writes, so it ships as a prerelease first. `1.3.0` stays the stable release.

### New

- **Authorize a gated run from your session.** A governed run that stops `GATED` at a prepared gate action now saves its payload, and the Director reports the action and returns. When you authorize that action, your session runs the installed Front Door with `--authorize <task_id>`, which releases the saved run. The Director is not resumed for it. `DONE` records the release; merging stays yours.
- **Critic verdicts have a fixed shape.** An `agency-critic` handback must end with a verdict JSON block: one `PASS`, `FAIL` or `BLOCKED_INCONCLUSIVE`, the reviewed commit, the work id, and one result with evidence per acceptance criterion. A `PASS` needs every result to pass. A handback missing any of these is sent back with the list of what is missing. The check follows the finish check's `STUDIO_FINISH_GATE` setting and stops blocking after three attempts.
- **Critic ledger.** Every valid verdict is appended to a ledger for the repository, under `~/.local/state/agency-workflow-kit/critic-ledger/` by default (`$XDG_STATE_HOME` or `STUDIO_CRITIC_LEDGER_DIR` change the location). To keep other agents from writing it, a Bash command that names the ledger directory is blocked unless it is a plain read, and activation adds the `permissions.deny` rule `Edit(~/.local/state/agency-workflow-kit/critic-ledger/**)`. The check resolves variables the command itself sets (`NAME=value`, `export NAME=value`), treats a variable it cannot resolve as a wildcard when the rest of the path names the ledger, and lets `**` span any number of directory levels.
- **Critic round cap.** Once three Critic runs have returned `FAIL` for the same work order since its last `PASS`, the next Critic call for that work order is blocked and the Director is told to escalate to you. Only Critic briefs that carry the work order's `studio-work-order-id:` line count. `STUDIO_CRITIC_ROUND_CAP=off` turns the cap off.
- **Merge gate.** In every session of an activated project, a command that would put a commit on the base branch (`gh pr merge`, `git merge` with the base checked out, or a `git push` to the base) is blocked unless the Critic ledger has a `PASS` for that exact commit that the Critic's own transcript confirms (next item). `gh pr merge` must also name the reviewed head with `--match-head-commit <sha>`. Shell wrappers such as `bash -c`, `eval` and `env`, flags placed before the `gh` subcommand, and GraphQL merge calls are checked too. A merge-relevant command the gate cannot parse, or a failure inside the gate itself, blocks the command. `STUDIO_MERGE_GATE=off` turns the gate off, for a project that does not use the Critic.
- **A `PASS` counts only when the Critic's own transcript confirms it.** Each ledger row records the session transcript, which must lie under `~/.claude/projects` (or `$CLAUDE_CONFIG_DIR/projects`). The merge gate then reads the Critic's subagent transcript next to it: the `agent-<id>.meta.json` file Claude Code writes beside it must name `agency-critic`, and the Critic's handback there must carry that `PASS` for that commit and pass the Critic check against the Critic's own brief. A row that is not confirmed this way unlocks nothing.
- **Sandbox warning.** Activation and `--check-only` print a warning when Claude Code's sandbox is off or not set, and report it as `sandbox` in their JSON. They do not change any sandbox setting. Turn the sandbox on with `/sandbox` or `"sandbox": {"enabled": true}` in your settings.
- **Long commands are denied.** In every session of an activated project, a Bash command over 256 KB is denied as too long to check. Put long content in a file and pass the file instead.
- **Read-only Director commands pass the worktree gate.** In the shared checkout, a Director-led Bash command made only of read-only commands (`pwd`, `ls`, `cat`, `git status`, `git log`, `git diff` and similar) is no longer blocked. Any other command still needs a linked worktree.
- **Agents pinned to the 5.5 models.** `agency-director` and `agency-critic` now pin `claude-opus-5-5`; `agency-researcher`, `agency-coder` and `agency-resolver` pin `claude-sonnet-5-5`.

### Fixed since 1.3.0

- **A missing gate script no longer blocks every call.** The hook command looks for `studio_worktree_gate.py` under `$CLAUDE_PROJECT_DIR`, then under the repository's top level. If neither exists, it prints a warning and lets the call through, instead of failing every gated call.
- **YAML comments no longer change the CI-minute risk report.** The activation check now ignores whole-line comments in a workflow file, so a commented-out step neither raises nor hides a risk.

### Updating from 1.3.0

Plugin route: `claude plugin marketplace remove agency-workflow-kit && claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.4.0-rc.1 && claude plugin install agency-workflow-kit@agency-workflow-kit`, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. The set of installed files does not change. A ledger row that does not record the Critic's transcript does not unlock a merge; the ledger is new in this release, so a project updating from `1.3.0` has no such rows. Updating does not change a project's settings: the new hook command and the Critic ledger `deny` rule are written only when you activate the project again. Until then it reports as not `ACTIVATED`.

### Known limitations

The `1.3.0` limitations below still apply, except two open follow-ups this release closes: the Critic model pin was revisited, and read-only Director commands now have an allowlist. The open follow-ups are provider-neutral runtime and model routing, and capture of Critic startup failures in real use. Also:

- **Prerelease.** Dogfood on the `1.4.0` baseline has not started, and this release changes the runtime, so the `1.3.0` dogfood result below does not carry over. Interfaces, files and commands may change before `1.4.0`.
- **The ledger guard reads the command text.** It predicts shell expansion from what the command says. With Claude Code's sandbox off, these can still write the ledger: a script or command substitution that computes the path when it runs; a variable set by anything other than a literal assignment in the same command (`read`, `source`, a loop variable, an earlier command); a relative path after a `cd` into a custom ledger location not named `critic-ledger`, or into the default ledger's parent followed by a glob; and deleting or moving a parent of the ledger directory. The reliable control is Claude Code's sandbox: with it on, the `deny` rule above blocks writes to the default ledger location at the OS level. A custom ledger location has no `deny` rule, and the sandbox protects it only when it lies outside the directories sandboxed Bash may write (the working directory, the temp directory and directories you add). The residual cases are listed in the [Claude Code adapter README](_studio/kit/adapters/claude-code/README.md).
- **Forging a confirmed `PASS` needs the sandbox off.** With the sandbox off, an agent that can write both the ledger and a transcript under `~/.claude/projects` can still forge a `PASS`; with the sandbox on, sandboxed Bash can write neither.
- **The confirmation depends on a Claude Code file.** It needs the `agent-<id>.meta.json` file that Claude Code writes beside each subagent transcript. Without it, no `PASS` is confirmed and the merge gate blocks.
- **The merge gate reads the command text.** It does not see the contents of a script run by a shell, aliases, `hub`, a command name held in a variable, or merges in the GitHub web UI.
- **A local sync on the base branch is blocked.** `git merge origin/main` with the base checked out needs a confirmed Critic `PASS` for that commit like any other merge, or `STUDIO_MERGE_GATE=off`.

## 1.3.0: stable release

This is the second stable release of Agency Workflow Kit. It follows the `1.2.0` stable release and carries everything from the four `1.3.0-rc.1`..`1.3.0-rc.4` public betas, now certified stable. The dogfood task matrix ran on the published `1.3.0-rc.4` candidate, whose runtime code is identical to this stable release (only the kit manifest and the public version files differ): 12/12 rows PASS, fleet 4/4 ACTIVATED.

### New since 1.2.0

- **Install as a Claude Code plugin.** `claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.3.0 && claude plugin install agency-workflow-kit@agency-workflow-kit` installs the Kit once per machine, pinned to the tag. Then `/agency-workflow-kit:activate` inside a project runs the preflight, activation and check for you, and stops at the first blocker. The [Quick Start](QUICKSTART.md#2-install-the-kit-source) covers update and removal for this route.
- **Risk-tiered review.** A work order can carry `risk` (`low`, `medium` or `high`). The Director sets it by what a shipped defect would do to a user. For `high`, the Critic requires runtime or rendered proof and probes misuse, boundary and failure paths. Blocking Critic findings open with a kind label, such as `missing-validation:`, so the same class of defect can be fixed everywhere it occurs.
- **Durable run evidence.** A governed `--execute-json` run records its terminal outcome and per-work-order release evidence in a durable run event log. The evidence survives removal of the linked worktree it ran in.
- **Clearer errors and first run.** Activation and Front Door errors say what went wrong and what to do, instead of a traceback. Activation prints `ACTIVATED` and the next command on success, or the state that stopped it. It finds its Kit relative to its own location, so `--kit` is optional.
- **Evidence for every acceptance criterion.** When a work order's acceptance criteria carry IDs, or the Critic reports per-criterion results, the work order is not DONE until the Critic records one evidenced pass for each criterion.
- **Open work orders stop the Director from finishing.** A Director turn cannot end while a work order it delegated is still open.
- **You are told when a gate gives up.** The finish check, the open-work-order check and the lessons check each stop blocking after three attempts, so a session is never stuck; each then shows a message naming the gate and the failing rule.
- **Finish check for Coder and Resolver handbacks.** A Coder or Resolver handback is checked for a claim per criterion and a clean working tree. Activation adds `STUDIO_FINISH_GATE=enforce` to the project's `.claude/settings.json`, so a handback missing either is sent back. Set `STUDIO_FINISH_GATE=shadow` in `.claude/settings.local.json` to record without blocking.
- **No reading of `.env` files.** Activation adds `permissions.deny` `Read` rules for `.env` and `.env.*` files. Your own permission entries are kept. This blocks only Claude Code's Read tool; it is not a sandbox, and a shell command can still read the file.
- **Lessons file.** After each correction cycle the Resolver appends one entry to the project's `docs/LEARNINGS.md`: the failure, the root cause, the fix and the lesson. The Coder reads the file's Rules before editing, and the Critic reports a change that breaks a Rule.
- **Tool state stays out of git.** Activation adds a `.abide/` line under a marker in the repository's `info/exclude`, unless git already ignores it; uninstall removes only that marked line.
- **CI budget.** Kit-driven runs spend as few GitHub Actions minutes as possible: all local checks green before one push, pull requests open as drafts until local evidence is complete, no empty or retrigger commits, and a required check that never started (billing, quota, runner unavailable) is reported at the gate as an infrastructure block instead of being retried with another push. The helper is `.claude/runtime/studio_ci_budget.py`; `ciBudget` in `_studio/project.json` configures it; the activation check reports a CI-minute risk, report only; see [Quick Start: Saving CI minutes](QUICKSTART.md#saving-ci-minutes).
- **CI templates.** A pull-request workflow and a pre-push hook, rendered for each project and applied only by a task run, as a pull request.

### Fixed since 1.2.0

- **`.env` rules survive a `cd`.** The first two `.env` deny rules were anchored only at the session's current directory, so they stopped covering the project's `.env` once a session moved into a subdirectory. Activation now also adds four more rules anchored at the project root, covering `.env` files at any depth (six rules total).
- **Gated runs are checked before the Operator is asked.** A gated `director` run that cannot reach `DONE` once released — a missing worktree identity, no execute or verify phases declared, or an owned-path scope violation — is now rejected before the Operator is asked to authorize, instead of after.
- **A verify-only workstream states why it is incomplete.** A workstream with verify phases but no execute phases is now recorded incomplete with a reason, like the other missing-phase shapes, instead of failing with no stated cause.
- **An incomplete non-gated run ends `BLOCKED` with a stated cause.** A `delegate` or `director` run that cannot complete with its declared phases now ends `BLOCKED`, naming each incomplete work id and why at the top level, instead of `EXECUTING`/`admission_incomplete` with no blocker for the Director to report.

### Updating from 1.2.0

Plugin route: install the plugin as above, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. The project runtime gains exactly two modules (`studio_run_events.py`, added in `1.3.0-rc.1`; `studio_ci_budget.py`, added in `1.3.0-rc.4`) and two templates (added in `1.3.0-rc.4`) since `1.2.0`: 22 → 26 project files; until you update, `--check-only` reports the new runtime files as missing. Re-activation (not just update) is needed to write the new `.env` deny rules and `STUDIO_FINISH_GATE` setting into a project's settings; until then it reports as not `ACTIVATED`. Files you own are not changed.

### Included

- Five Kit agents: `agency-director`, `agency-researcher`, `agency-coder`, `agency-resolver`, `agency-critic`. Each pins its model and effort in its frontmatter.
- Core skills, the Front Door entry rule, and the Front Door runtime that selects `DIRECT`, `DELEGATE` or `DIRECTOR`.
- A worktree gate hook, plus worktree-isolation settings composed at project scope.
- Commands to activate, inspect, preview, authorize, update, recover and uninstall, all journaled and fail-closed.

### Supported runtime

- Claude Code CLI `2.1.301`: formally qualified.
- Claude Code CLI `2.1.302`: real-project dogfood evidence.
- Claude Code CLI `2.1.308`, `2.1.309`, `2.1.310`: observed in release certification and real-project dogfood, not formally qualified.
- Other newer patch versions: not formally qualified yet.
- Python 3.12 or newer, with git, on macOS or Linux.

### Known limitations

- **Plugin route.** It does not use the preview, authorize and update records of Quick Start step 8, which need a clone. A pinned plugin cannot be re-pinned in place: remove the marketplace and install the new tag. Uninstalling the plugin does not remove the files activation wrote. A folder Claude Code has not seen before asks you to trust it first.
- **`.env` protection is Read-only.** The `permissions.deny` rules block only Claude Code's Read tool; they are not a sandbox, and a shell command can still read a `.env` file.
- **Claude Code only.** Cursor and Codex are not supported.
- **Session location.** You must start Claude Code inside the activated project or worktree. A session started in another checkout does not load the Kit rule or hooks, and its native worktree isolation can root in the wrong clone.
- **Verification coverage.** Real-project use was on macOS. Linux is covered only by the unit suite. Windows is not supported. The Claude Code Desktop app is not verified.
- **No public test suite.** The test suite and certification evidence stay with the upstream development source. This repository contains the installable Kit only.
- **No global uninstall command.** Per-project uninstall exists. Remove the user-global files by hand (see the Quick Start).
- **Open follow-ups:** provider-neutral runtime and model routing; a revisit of the Critic model pin after future model releases; a kit-repo-only read-only command allowlist; capture of Critic startup failures in real use.
- **Model access.** Pinned specialist models must be available to your Claude Code account.

### Feedback

Open an issue for bugs. Report security problems as described in [SECURITY.md](SECURITY.md).

## 1.3.0-rc.4: public beta

Superseded by `1.3.0`. As published:

This public beta follows `1.3.0-rc.3`. It adds a CI-minutes budget for governed pushes and closes three gaps where a gated or incomplete run reached the Operator, or ended, without a stated reason. `1.2.0` stays the stable release.

### New

- **CI budget.** Kit-driven runs spend as few GitHub Actions minutes as possible: all local checks green before one push, pull requests open as drafts until local evidence is complete, no empty or retrigger commits, and a required check that never started (billing, quota, runner unavailable) is reported at the gate as an infrastructure block instead of being retried with another push. The helper is `.claude/runtime/studio_ci_budget.py`; see [Quick Start: Saving CI minutes](QUICKSTART.md#saving-ci-minutes).
- **`ciBudget` in `_studio/project.json`** (optional): `mode` (`strict`, the default, or `normal`), `prBuildHost` and `requiredChecks`. Check commands stay in `commands`.
- **CI-minute risk report** in the activation check. Report only.
- **CI templates**: a pull-request workflow and a pre-push hook, rendered for each project and applied only by a task run, as a pull request.

### Fixed

- **Gated runs are checked before the Operator is asked.** A gated `director` run that cannot reach `DONE` once released — a missing worktree identity, no execute or verify phases declared, or an owned-path scope violation — is now rejected before the Operator is asked to authorize, instead of after.
- **A verify-only workstream states why it is incomplete.** A workstream with verify phases but no execute phases is now recorded incomplete with a reason, like the other missing-phase shapes, instead of failing with no stated cause.
- **An incomplete non-gated run ends `BLOCKED` with a stated cause.** A `delegate` or `director` run that cannot complete with its declared phases now ends `BLOCKED`, naming each incomplete work id and why at the top level, instead of `EXECUTING`/`admission_incomplete` with no blocker for the Director to report.

### Updating from 1.3.0-rc.3

Plugin route: `claude plugin marketplace remove agency-workflow-kit && claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.3.0-rc.4 && claude plugin install agency-workflow-kit@agency-workflow-kit`, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. The project runtime gains one module and two templates (26 project files, up from 23); until you update, `--check-only` reports the new runtime files as missing. The gated-run and incomplete-run fixes land in the existing Front Door runtime files; no settings change is needed for them.

### Known limitations

The `1.3.0-rc.1` limitations below still apply. `Read` rules do not stop a shell command from reading a `.env` file.

## 1.3.0-rc.3: public beta

This public beta follows `1.3.0-rc.2`. It keeps the `.env` rules working after a session changes directory, turns the finish check on, and adds a lessons file that the Resolver writes and the other agents read. `1.2.0` stays the stable release.

### Fixed

- **`.env` rules survive a `cd`.** The two rules `1.3.0-rc.2` added, `Read(./.env)` and `Read(./.env.*)`, are anchored at the session's current directory. Once a session moved into a subdirectory they no longer covered the project's `.env`. Activation now also adds `Read(/.env)`, `Read(/.env.*)`, `Read(/**/.env)` and `Read(/**/.env.*)`, which are anchored at the project root and cover `.env` files at any depth. The rules also match files a project may keep on purpose, such as `.env.example`. Your own permission entries are kept. This still blocks only Claude Code's Read tool; it is not a sandbox, and a shell command can still read the file.

### New

- **The finish check now blocks.** Activation adds `STUDIO_FINISH_GATE=enforce` to the `env` of the project's `.claude/settings.json`. A Coder or Resolver handback for a delegated work order is sent back when it lacks a claim per criterion or leaves uncommitted changes. To record without blocking, set `STUDIO_FINISH_GATE` to `shadow` in `.claude/settings.local.json`, which takes precedence. A different value already in `settings.json` is kept and reported as a conflict.
- **You are told when a gate gives up.** The finish check, the open-work-order check and the lessons check each stop blocking after three attempts, so a session is never stuck. Each now shows a message naming the gate and the failing rule when it lets a turn through that way.
- **Lessons file.** After each correction cycle the Resolver appends one entry to the project's `docs/LEARNINGS.md`: the failure, the root cause, the fix and the lesson. The Coder reads the file's Rules before editing, and the Critic reports a change that breaks a Rule. A Resolver that changed files cannot hand back until its report carries that entry.
- **Uninstall removes the `.abide/` exclude line.** Activation writes that line under a `# agency-workflow-kit` marker in the repository's `info/exclude`, and uninstall removes only the marked line.

### Updating from 1.3.0-rc.2

Plugin route: `claude plugin marketplace remove agency-workflow-kit && claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.3.0-rc.3 && claude plugin install agency-workflow-kit@agency-workflow-kit`, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. Updating does not change a project's settings: the new `.env` rules and the finish-check setting are written only when you activate the project again. Until then it reports as not `ACTIVATED`.

### Known limitations

The `1.3.0-rc.1` limitations below still apply. `Read` rules do not stop a shell command from reading a `.env` file.

## 1.3.0-rc.2: public beta

This public beta follows `1.3.0-rc.1`. It adds evidence checks around delegated work and keeps agents away from `.env` files. `1.2.0` stays the stable release.

### New

- **Evidence for every acceptance criterion.** When a work order's acceptance criteria carry IDs, or the Critic reports per-criterion results, the work order is not DONE until the Critic records one evidenced pass for each criterion. A missing, blank or mismatched result fails the check. Older work orders with plain-text criteria and no per-criterion results keep the previous single verdict.
- **Open work orders stop the Director from finishing.** A Director turn cannot end while a work order it delegated is still open. After three blocked attempts the turn ends anyway, so a confused session is never stuck.
- **Finish check for Coder and Resolver handbacks (shadow).** A Coder or Resolver handback is checked for a claim per criterion and a clean working tree. In this release the check only records; it does not block. Set `STUDIO_FINISH_GATE=enforce` to have it block.
- **No reading of `.env` files.** Activation adds `Read(./.env)` and `Read(./.env.*)` to the project's `permissions.deny`. Your own permission entries are kept. This blocks Claude Code's Read tool; it is not a sandbox, and a shell command can still read the file.
- **Clearer errors.** Activation and Front Door errors say what went wrong and what to do, instead of a traceback.
- **Tool state stays out of git.** Activation adds a `.abide/` line to `.git/info/exclude`, unless git already ignores it.
- **Install commands corrected.** The plugin is installed in two steps: `claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.3.0-rc.2`, then `claude plugin install agency-workflow-kit@agency-workflow-kit`. The one-line `--marketplace` form in the `1.3.0-rc.1` notes below is rejected by Claude Code.

### Updating from 1.3.0-rc.1

Plugin route: `claude plugin marketplace remove agency-workflow-kit && claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.3.0-rc.2 && claude plugin install agency-workflow-kit@agency-workflow-kit`, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. Activated projects report as not `ACTIVATED` until you activate them again, because their settings do not yet carry the new `.env` rules.

### Known limitations

The `1.3.0-rc.1` limitations below still apply. The finish check does not block unless you turn it on.

## 1.3.0-rc.1: public beta

This public beta follows the `1.2.0` stable release. It adds a Claude Code plugin install, and it changes the runtime, so it ships as a prerelease first. `1.2.0` stays the stable release.

### New

- **Install as a Claude Code plugin.** `claude plugin install agency-workflow-kit --marketplace agency-workflow-kit/agency-workflow-kit#v1.3.0-rc.1` installs the Kit once per machine, pinned to the tag. Then `/agency-workflow-kit:activate` inside a project runs the preflight, activation and check for you, and stops at the first blocker. The [Quick Start](QUICKSTART.md#2-install-the-kit-source) covers update and removal for this route.
- **Risk-tiered review.** A work order can carry `risk` (`low`, `medium` or `high`). The Director sets it by what a shipped defect would do to a user. For `high`, the Critic requires runtime or rendered proof and probes misuse, boundary and failure paths. Blocking Critic findings open with a kind label, such as `missing-validation:`, so the same class of defect can be fixed everywhere it occurs.
- **Durable run evidence.** A governed `--execute-json` run records its terminal outcome and per-work-order release evidence in a durable run event log. The evidence survives removal of the linked worktree it ran in. Critic-authored evidence is kept apart from metadata the runtime observed.
- **Clearer first run.** Activation prints `ACTIVATED` and the next command on success, or the state that stopped it. It refuses a Python older than 3.12 with a one-line message instead of a traceback. It finds its Kit relative to its own location, so `--kit` is optional.

### Updating from 1.2.0

Plugin route: install the plugin as above, then run `/agency-workflow-kit:activate` in each project. Clone route: follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. Files you own are not changed. `--check-only` should report `ACTIVATED`; if it does not, run activation again (Quick Start step 4).

### Supported runtime

- Claude Code CLI `2.1.301`: formally qualified.
- Claude Code CLI `2.1.302`: real-project dogfood evidence.
- Newer patch versions: not formally qualified yet.
- Python 3.12 or newer, with git, on macOS or Linux.

### Known limitations

- **Prerelease.** Dogfood on the `1.3.0` baseline has not started. Interfaces, files and commands may change before `1.3.0`.
- **Plugin route.** It does not use the preview, authorize and update records of Quick Start step 8, which need a clone. A pinned plugin cannot be re-pinned in place: remove the marketplace and install the new tag. Uninstalling the plugin does not remove the files activation wrote. A folder Claude Code has not seen before asks you to trust it first.
- **Claude Code only.** Cursor and Codex are not supported.
- **Session location.** You must start Claude Code inside the activated project or worktree. A session started in another checkout does not load the Kit rule or hooks, and its native worktree isolation can root in the wrong clone.
- **Verification coverage.** Real-project use was on macOS. Linux is covered only by the unit suite. Windows is not supported. The Claude Code Desktop app is not verified.
- **No public test suite.** The test suite and certification evidence stay with the upstream development source. This repository contains the installable Kit only.
- **No global uninstall command.** Per-project uninstall exists. Remove the user-global files by hand (see the Quick Start).
- **Model access.** Pinned specialist models must be available to your Claude Code account.

### Feedback

Open an issue for bugs. Report security problems as described in [SECURITY.md](SECURITY.md).

## 1.2.0: stable release

This is the first stable release of Agency Workflow Kit. It follows the `1.2.0-rc.2` public beta and carries two runtime fixes.

### Fixed

- **No bytecode written into your project.** The Front Door router command in the entry rule and in the `studio-run-engine` skill now runs `python3 -B`. Routing no longer writes `__pycache__` files under `<project>/.claude/runtime/`. The Kit does not remove bytecode that an earlier release already wrote there.
- **Updates keep the Kit agents global.** An update now recognizes a project that an older Kit release activated, even when that release activated a different set of files. It no longer copies the five Kit agents and the `studio-run-engine` skill into that project's `.claude`, where they would shadow the user-global catalog.

### Updating from the public beta

Follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. The update replaces the managed Front Door rule in each project and the managed `studio-run-engine` skill in the user-global catalog. Files you own are not changed. No re-activation is needed; `--check-only` should report `ACTIVATED`.

### Included

- Five Kit agents: `agency-director`, `agency-researcher`, `agency-coder`, `agency-resolver`, `agency-critic`. Each pins its model and effort in its frontmatter.
- Core skills, the Front Door entry rule, and the Front Door runtime that selects `DIRECT`, `DELEGATE` or `DIRECTOR`.
- A worktree gate hook, plus worktree-isolation settings composed at project scope.
- Commands to activate, inspect, preview, authorize, update, recover and uninstall, all journaled and fail-closed.

### Supported runtime

- Claude Code CLI `2.1.301`: formally qualified.
- Claude Code CLI `2.1.302`: real-project dogfood evidence.
- Claude Code CLI `2.1.308`, `2.1.309`, `2.1.310`: observed in release certification and real-project dogfood, not formally qualified.
- Other newer patch versions: not formally qualified yet.
- Python 3.12 or newer, with git, on macOS or Linux.

### Known limitations

- **Session location.** You must start Claude Code inside the activated project or worktree. A session started in another checkout does not load the Kit rule or hooks, and its native worktree isolation can root in the wrong clone.
- **Verification coverage.** Real-project use was on macOS. Linux is covered only by the unit suite. Windows is not supported. The Claude Code Desktop app is not verified.
- **No public test suite.** The test suite and certification evidence stay with the upstream development source. This repository contains the installable Kit only.
- **Updates need git.** `authorize`/`update` run only from a clean linked git worktree of the Kit.
- **No global uninstall command.** Per-project uninstall exists. Remove the user-global files by hand (see the Quick Start).
- **Legacy identifiers.** Some preflight blocker identifiers and messages refer to a legacy internal agent contract by its internal name. They are kept unchanged in this release.
- **Update ergonomics.** The user-global update needs an empty directory as its `--project` argument (see the Quick Start).
- **Open follow-ups:** provider-neutral runtime and model routing; a revisit of the Critic model pin after future model releases; a kit-repo-only read-only command allowlist; capture of Critic startup failures in real use.
- **Model access.** Pinned specialist models must be available to your Claude Code account.

### Feedback

Open an issue for bugs. Report security problems as described in [SECURITY.md](SECURITY.md).

## 1.2.0-rc.2: public beta

Superseded by `1.2.0`. As published:

**Pre-release. Not stable.** This is the second public beta of Agency Workflow Kit. It replaces the previous public beta prerelease and carries one runtime fix.

### Fixed

- **Front Door router lookup.** Before delegating, the session runs the installed Front Door router. The entry rule and the `studio-run-engine` skill located it through `$CLAUDE_PROJECT_DIR`, which Claude Code exports to hooks but not reliably to Bash tool calls. When the variable was absent, the command resolved to `/.claude/runtime/studio_front_door.py` and failed. The command now starts at `$CLAUDE_PROJECT_DIR` when it is set, otherwise at the current directory, and walks up to the nearest activated project. It runs that project's installed router, so it works from the project root, a nested directory or a linked worktree. With no activated project it prints `studio_front_door.py not found` and exits non-zero without routing anything.

### Updating from the previous public beta

Follow [Quick Start step 8](QUICKSTART.md#8-update) from a linked worktree of the new tag, user-global scope first, then each project. The update replaces the managed Front Door rule in each project and the managed `studio-run-engine` skill in the user-global catalog. Files you own are not changed. No re-activation is needed; `--check-only` should report `ACTIVATED`.

### Included

- Five Kit agents: `agency-director`, `agency-researcher`, `agency-coder`, `agency-resolver`, `agency-critic`. Each pins its model and effort in its frontmatter.
- Core skills, the Front Door entry rule, and the Front Door runtime that selects `DIRECT`, `DELEGATE` or `DIRECTOR`.
- A worktree gate hook, plus worktree-isolation settings composed at project scope.
- Commands to activate, inspect, preview, authorize, update, recover and uninstall, all journaled and fail-closed.

### Supported runtime

- Claude Code CLI `2.1.301`: formally qualified.
- Claude Code CLI `2.1.302`: real-project dogfood evidence.
- Newer patch versions: not formally qualified yet.
- Python 3.12 or newer, with git, on macOS or Linux.

### Known limitations

- **Beta.** File layout, commands and output may change before `1.2.0`.
- **Session location.** You must start Claude Code inside the activated project or worktree. A session started in another checkout does not load the Kit rule or hooks, and its native worktree isolation can root in the wrong clone.
- **Verification coverage.** Real-project use was on macOS. Linux is covered only by the unit suite. Windows is not supported. The Claude Code Desktop app is not verified.
- **No public test suite.** The test suite and certification evidence stay with the upstream development source. This repository contains the installable Kit only.
- **Updates need git.** `authorize`/`update` run only from a clean linked git worktree of the Kit.
- **No global uninstall command.** Per-project uninstall exists. Remove the user-global files by hand (see the Quick Start).
- **Legacy identifiers.** Some preflight blocker identifiers and messages refer to a legacy internal agent contract by its internal name. They are kept unchanged in this beta.
- **Update ergonomics.** The user-global update needs an empty directory as its `--project` argument (see the Quick Start).
- **Open follow-ups:** provider-neutral runtime and model routing; a revisit of the Critic model pin after future model releases; a kit-repo-only read-only command allowlist; capture of Critic startup failures in real use.
- **Model access.** Pinned specialist models must be available to your Claude Code account.

### Feedback

Open an issue for bugs. Report security problems as described in [SECURITY.md](SECURITY.md).

## 1.2.0-rc.1: public beta

Superseded by `1.2.0-rc.2`. As published:

**Pre-release. Not stable.** This is the first public release of Agency Workflow Kit. It is the same runtime that was used in controlled internal releases and real-project dogfood, packaged for public use. It has no runtime behavior changes from the last internal release.

Its Included, Supported runtime, Known limitations and Feedback sections were the same as those of `1.2.0-rc.2`.
