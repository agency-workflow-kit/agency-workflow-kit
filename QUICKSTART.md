# Quick Start

This guide is for Agency Workflow Kit `1.4.0`, the stable release. In the commands below, `<project>` is the absolute path of the project you want to activate.

## 1. Requirements

| Item | Requirement |
|---|---|
| Platform | macOS: verified on real projects. Linux: the unit suite runs in CI. Windows: not supported. |
| Claude Code CLI | `2.1.301`: formally qualified. `2.1.302`: real-project dogfood evidence. `2.1.308`, `2.1.309`, `2.1.310`: observed in release certification and real-project dogfood, not formally qualified. `2.1.328`, `2.1.333`: observed in `1.4.0` release certification and evaluation, not formally qualified. Other newer patch versions: not formally qualified yet. Check yours with `claude --version`. |
| Python | 3.12 or newer, run as a normal (non-root) user. Standard library only. |
| git | Required. Updates refuse to run from anything but a linked git worktree of the Kit, so a source zip cannot be updated. |

## 2. Install the Kit source

**As a Claude Code plugin (simplest).** Install once per machine, pinned to the release tag. The first command adds the Kit's marketplace at that tag, the second installs the plugin from it:

```bash
claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#v1.4.0
claude plugin install agency-workflow-kit@agency-workflow-kit
```

Then, inside each project, start Claude Code and run `/agency-workflow-kit:activate`. It runs the preflight, activation and `--check-only` from step 4 for you, from the plugin's copy of the Kit, and stops at the first blocker. Start a new session afterwards so the Front Door rule and hooks load. To move to a newer release, replace the pin (a pinned marketplace cannot be re-pinned in place), then run `/agency-workflow-kit:activate` again in each project. Activation updates the shared `~/.claude` install in place. This route does not use the preview, authorize and update records of step 8, which need a clone:

```bash
claude plugin marketplace remove agency-workflow-kit && claude plugin marketplace add agency-workflow-kit/agency-workflow-kit#<new-tag> && claude plugin install agency-workflow-kit@agency-workflow-kit
```

To remove the Kit from a project, ask for it in that project: `/agency-workflow-kit:activate remove the Kit from this project` runs the step 9 uninstall. Then, once no project uses it, `claude plugin uninstall agency-workflow-kit@agency-workflow-kit` removes the plugin. Uninstalling the plugin does not remove the files activation wrote.

**From a clone.** Clone the repository, then add a linked worktree at the release tag. Run every Kit command from that worktree.

```bash
git clone https://github.com/agency-workflow-kit/agency-workflow-kit.git
cd agency-workflow-kit
git worktree add ../awk-1.4.0 v1.4.0
cd ../awk-1.4.0
```

## 3. What the Kit writes

- **User-global, in `~/.claude`:** the five Kit agents (`agency-director`, `agency-researcher`, `agency-coder`, `agency-resolver`, `agency-critic`), the core Kit skills, their runtime, and the worktree gate hook `hooks/studio_worktree_gate.py`. Every project on the machine shares these.
- **Per project, in `<project>/.claude`:** the worktree gate hook `hooks/studio_worktree_gate.py`, the Front Door entry rule `rules/agency-workflow-kit.md`, the Front Door runtime under `runtime/`, and the worktree-isolation keys composed into `settings.json`. The Kit journals every file it installs.
- **Per project, in `<project>/_studio/project.json`:** the project manifest.
- **Per git project, in the repository's `info/exclude`:** a `.abide/` line under a `# agency-workflow-kit` marker, unless git already ignores it, so tool state never dirties a worktree. Uninstall removes it.
- Activation never writes your root `CLAUDE.md`. It does not install agents or core skills at project scope either.

## 4. Activate your first project

Set your project's absolute path once, so the commands below paste as they are:

```bash
PROJECT=/absolute/path/to/your/project
```

Check first. This step is read-only and exits non-zero on a blocker:

```bash
python3 studio_activation.py --kit _studio/kit --project "$PROJECT" --preflight
```

Activate. It prints `ACTIVATED` and the next command on success:

```bash
python3 studio_activation.py --kit _studio/kit --project "$PROJECT"
```

Verify. This exits 0 only when the state is `ACTIVATED`:

```bash
python3 studio_activation.py --kit _studio/kit --project "$PROJECT" --check-only
```

If any other state comes back (`NOT_ACTIVATED`, `STALE_GLOBAL_INSTALL`, `PROJECT_CONFIGURATION_MISSING`), the JSON output says what is missing. Fix that and run activation again. `--global-root` defaults to `~/.claude`.

## 5. Start Claude Code inside the activated project

**Important:** start the Claude Code session *inside* the activated project directory. If you work in a git worktree, the worktree itself must be activated, and the session must start inside it.

```bash
cd "$PROJECT"
claude
```

A session started in another checkout (a different clone, or the primary checkout of a worktree) does not load the project's `.claude/rules/agency-workflow-kit.md` or its hooks. Its native worktree isolation can also root in the wrong clone. In real-project use, a session started inside the activated worktree loaded the Front Door rule as expected; a session started in a sibling clone did not.

A linked worktree does not inherit activation from its primary checkout. Activate each worktree you work in and run `--check-only` there.

## 6. Your first workflow

In the activated session, ask for a small, real, bounded task, for example:

> Fix the security advisory in dependency X. Change only package.json and the lockfile, run the build and tests, and have the result independently reviewed.

The session is the Front Door. It does a clear task directly. To delegate, it writes a small decomposition and runs the installed router `.claude/runtime/studio_front_door.py`, which picks `DIRECT`, `DELEGATE` or `DIRECTOR`. For acceptance, a fresh `agency-critic` reviews the exact revision. You decide when to merge or deploy.

### Saving CI minutes

GitHub Actions minutes are spent only after local evidence is green. In an activated project every push goes through `.claude/runtime/studio_ci_budget.py`; the Kit's entry rule tells the session how:

- `--local-checks` runs lint, typecheck, test and build: `_studio/project.json` `commands`, or package.json scripts where a command is not set.
- Optional: set `STUDIO_FINISH_CHECKS=on` in `.claude/settings.local.json` `"env"` and the finish gate also runs these checks, with the commands of the commit the branch started from (its merge-base with the base branch), before a coder or resolver can hand work back. Leave it off in a project with no check commands.
- `--ship --base main --title <title> --body-file <file>` refuses uncommitted changes, empty commits and an already-pushed HEAD, reruns the checks, pushes once and opens the pull request as a draft.
- `--ready --evidence <ship output>` marks it ready only for passing evidence of the pushed HEAD.
- `--classify-checks` reads `gh pr checks`, waiting up to `--wait-seconds` (default 300) for the required checks to appear. A required check that never started, or failed with no run behind it (billing, spending limit, quota, no runner), is an `infrastructure_block`: the session stops pushing and reports it at the gate with the local evidence.

Optional settings in `_studio/project.json`:

```json
"ciBudget": {
  "mode": "strict",
  "prBuildHost": "vercel",
  "requiredChecks": ["verify"]
}
```

- `mode`: `strict` (the default) needs all four check commands; `normal` runs the ones that exist and reports the rest.
- `prBuildHost`: the host that already builds pull requests. The CI template leaves the build to it, and the check flags a workflow that builds again.
- `requiredChecks`: the check names a pull request needs. A missing one counts as never started.

Without the block the helper detects defaults: mode `strict`, the host from `vercel.json`, `.vercel/project.json` or `netlify.toml`, and required checks from the pull-request workflows. It holds names only, never secrets. `python3 .claude/runtime/studio_ci_budget.py --project . --config` prints the values in effect.

Checking the project (`/agency-workflow-kit:activate` asked to check, or `--check-only`) lists CI-minute risks: push triggers on feature branches, no concurrency cancel, no draft skip, no dependency cache, and a build the PR host already does. It never edits a workflow.

To adopt the CI templates, ask for a normal task, for example "apply the Kit's CI-minutes templates as a PR". The task runs `python3 .claude/runtime/studio_ci_budget.py --project . --render-templates .`, which writes `.github/workflows/ci.yml` (pull_request opened, synchronize, reopened and ready_for_review; draft skip; concurrency cancel; a docs-only skip that still reports the `verify` check; package-manager cache; a commented self-hosted runner) and a pre-push hook (`.husky/pre-push`, `scripts/pre-push.sh` for simple-git-hooks, or `.githooks/pre-push`). It supports npm, pnpm and yarn and never overwrites a file: an existing workflow is replaced or merged on purpose in that task. Activation never applies the templates. If branch protection requires an older check name, change it to `verify` after the merge.

## 7. Permissions and safety model

- The Operator, you, is the only authority for merges, deploys, publication and anything irreversible. The Kit asks; it does not decide.
- Specialists have bounded roles. The Critic reviews; it does not implement. Researchers do not mutate code.
- Acceptance needs an independent Critic PASS bound to the exact revision. A self-review does not count.
- The worktree gate hook blocks specialist writes from a shared or main checkout.
- The Kit adds no tools, MCP servers or approvals beyond what you already allow in Claude Code. Your Claude Code permission settings still apply.

## 8. Update

From a linked worktree of the new release tag, update the user-global catalog first, then each project. Each update is preview → authorize → update. `authorize` prints the path of the authorization record that `update` needs.

User-global scope. `<empty-dir>` is any empty directory; it stands in for "no project":

```bash
python3 studio_update.py --kit _studio/kit --target ~/.claude --project <empty-dir> --global-root ~/.claude preview
python3 studio_update.py --kit _studio/kit --target ~/.claude --project <empty-dir> --global-root ~/.claude authorize --requested-by <your-name>
python3 studio_update.py --kit _studio/kit --target ~/.claude --project <empty-dir> --global-root ~/.claude update --authorization-file <record> --executed-by <your-name>
```

Each project: the same three commands, with `--target <project>/.claude --project <project> --global-root ~/.claude`. Then run `studio_activation.py --kit _studio/kit --project <project> --check-only`. If it is not `ACTIVATED`, run activation again (step 4).

`authorize` and `update` refuse a dirty, locked, shared or main checkout of the Kit. Use a clean linked worktree. If an update is interrupted, run `recover` with the same `--target`/`--project`.

## 9. Uninstall

To turn the Kit off in one project without removing it:

```bash
python3 studio_activation.py --project <project> --deactivate
```

This writes only `.claude/settings.local.json`: `STUDIO_KIT=off`, which every Kit gate checks first, an exclude for the Front Door rule, and deny rules that hide the Kit agents and skills there. No file is deleted; what was added is recorded in `.claude/.studio-deactivation.json`. The `.env` deny rules and the attribution policy stay on. Start a new session to pick it up. `--reactivate` restores your `settings.local.json` exactly, keeping any edits you made in between. The project's gate script must be from a Kit version that has the check.

To remove the Kit, per project:

```bash
python3 studio_activation.py --project <project> --uninstall
```

This removes the Kit files that still match the journal and the gate hook entries the Kit composed. It keeps any file you modified and reports it. It keeps `_studio/project.json`, the rest of `settings.json` and `.studio-backups/`. A rerun is a no-op.

Uninstall never touches the user-global catalog, because other projects share it. Once no project uses the Kit, remove the global files by hand: `~/.claude/agents/agency-*.md`, the Kit skills under `~/.claude/skills/studio-*`, the Kit runtime under `~/.claude/runtime/`, and the worktree gate hook `~/.claude/hooks/studio_worktree_gate.py`. Then remove the Kit's own records there: the install journal `~/.claude/.studio-install.json` and, if present, `~/.claude/.studio-backups/`, `~/.claude/.studio-update-authorization/` and `~/.claude/.studio-update-evidence/`. Check each path before you delete it.

## 10. Known limitations

See [RELEASE-NOTES.md](RELEASE-NOTES.md#known-limitations).

## 11. Report a bug or a security problem

- Bugs: open a GitHub issue with the Kit version, `claude --version`, your OS, and the exact command and output. Never paste tokens, keys or private paths.
- Security: follow [SECURITY.md](SECURITY.md). Do not open a public issue.
