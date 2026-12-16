---
name: runner-setup
description: Register, start, update, and verify an Artemis runner, the Artemis CLI run as a runner on the user's machine. Use when an end user needs to set up or manage a runner.
compatibility: Requires Artemis CLI 1.1.14+ (below 1.2.0) and Artemis Platform 3.1.0+.
metadata:
  artemis-cli-min: "1.1.14"
  artemis-cli-max: "1.2.0"
  artemis-platform-min: "3.1.0"
---

# Set up an Artemis runner

## At a glance

- **Problem:** Registers, starts, updates and verifies an Artemis runner on this machine, and checks it has the toolchain a project needs.
- **Must be available:** A safe machine with the repository's toolchains and adequate resources, a runner name, and the Artemis CLI signed in with `artemis login`.
- **Use / don't use:** Use when a runner is missing, offline, outdated, or unverified; skip it when this machine's runner is already online.
- **Next skill:** Return to the calling skill, or to `artemis` routing when invoked directly.

A runner executes a project's Script commands on the user's machine; for Discovery, these skills use a build, a test and a benchmark. The runner is the Artemis CLI itself, run as `artemis runner start`: nothing else to download, no key of its own, and its settings are the CLI's. Treat it as a machine-level service, not a project dependency.

## Requirements

- A machine where running code from the connected repositories is safe.
- The toolchains required by the projects assigned to this runner, installed on that machine: Artemis runs their commands as-is from the repository root.
- Enough disk, memory, and network access for builds.
- `git` on `PATH`. The runner keeps each project's code and build directories with it, so builds are incremental; without `git` it warns and downloads each version's code whole, which works but builds from scratch every time.
- The CLI at this skill's `artemis-cli-min` or newer, signed in to the target deployment (`cli-setup`). If `artemis runner start --help` fails, the CLI is too old: update it with `cli-setup`. The runner signs in with the deployment and key from `artemis login`, the ones `artemis status` names, so there is nothing to export.
- A meaningful runner name that identifies its owner or host, unique among the user's runners.

## Whose runner is that?

`runner list` shows the user's runners (an admin sees everyone's), on whatever machines they run. Reusing one means running this repository's commands on that machine, so only reuse a runner you can show belongs to **this** machine: a local `artemis runner start` process, named by its `--name`, else by `runner.name` in `artemis config show`, else by the hostname. Match that name against an online runner in the list. If nothing local matches, start one here rather than borrowing a name that happens to be online. The runner's version is the CLI's (`artemis --version`): when the CLI is updated, restart the runner (*Update or restart*).

## Register it

Before the first start, name the runner and register it, which also makes it show on the platform:

```bash
artemis runner configure --non-interactive --name <unique-name>
```

It prints `<name> is registered with <deployment>` and keeps the name in the CLI's settings (`runner.name`); without `--name` the runner registers under the hostname. A name another of the user's runners holds is refused with `the name "<name>" is taken by ...`: choose another. Without `--non-interactive`, `configure` opens an editor for every setting, which needs the user's own terminal.

Each setting is also a `configure` flag, and a `start` flag that applies to that start only (`artemis runner start --help`):

| Setting | Default | What it does |
|---|---|---|
| `runner.shell` | `sh` (`cmd` on Windows) | The shell commands run in |
| `runner.ram_limit_mb` | none | Memory cap for each command |
| `runner.build_dirs_per_project` | 4 | Build directories kept per project, so builds are incremental; 0 turns them off |
| `runner.remove_idle_projects_after_days` | 14 | Days a project goes unused before `start` removes its code and build directories; 0 keeps them |
| `runner.concurrent_validations` | 1 | Validations it runs at once |
| `runner.isolate_validations_by_discovery_run` | true | With more than one at once, only one Discovery run's validations at a time |
| `runner.isolate_benchmark_commands` | true | Each benchmark command runs with nothing else running on the runner |
| `runner.keep_workspaces` | false | Leaves each validation's folder on disk afterwards, for host-local diagnosis; validations then build from scratch |

Leave them at their defaults unless the user asks. Concurrency is how one runner takes more work; benchmark isolation keeps the measurements clean while it does. Runners never share a name, so a Discovery run's baseline and versions all measure on the one runner it is bound to.

## Start the runner

Before starting anything, check `artemis runner list` and the local processes so an existing runner is not duplicated. When this adds a runner to work that already has one, get the user's approval first, as `discovery-start` §1 describes.

**Do not offer a menu of ways to start it.** Say in one line what you are about to do, start it as a background process, and report the result. A first-time user has no basis to choose between a background process, a visible terminal and a tmux session, and asking turns setup into an interview. Use `tmux` only when the user has already asked for it.

State before starting: the runner is a long-lived process that executes this repository's commands on this machine, and it keeps running until stopped. Start it from its own folder, never the user's repository, so its log and PID file stay in one place:

```bash
mkdir -p <absolute-home>/artemis-runner && cd <absolute-home>/artemis-runner
nohup artemis runner start > runner.log 2>&1 &
echo $! > runner.pid   # stop: kill "$(cat runner.pid)"
i=0
while [ $i -lt 60 ] && kill -0 "$(cat runner.pid)" 2>/dev/null && ! grep -q "connected; waiting for work" runner.log; do sleep 1; i=$((i+1)); done
if kill -0 "$(cat runner.pid)" 2>/dev/null && grep -q "connected; waiting for work" runner.log; then echo "started"; else echo "did not start:"; tail -n 20 runner.log; fi
```

`<absolute-home>` is the expanded home path, such as `/home/alice`, never `~`. `started` means it reached the deployment, not yet that the platform counts it: run *Verify* next, and only once the runner shows online there, report the name, the PID, the log path, and the exact stop command. If the user would rather it were not running, they can stop it with that command, which also stops the commands it is running.

If it did not start, report the log lines rather than success:

- `the name "<name>" is taken by ...`: another of the user's runners holds the name; register this one under another (*Register it*).
- `<name> is already running on this machine`: this machine's runner is already up. Reuse it (*Whose runner is that?*); never pass `--force`, which stops it and the commands it is running.
- `not connected; retrying`, then `connected`: it reconnects by itself when the deployment restarts or the network drops; that is not a fault. When it never connects and the log repeats `the runner gateway refused the connection`, the deployment does not take runners: stop it and tell the user.
- `x509` or "unknown authority": see *Trust*.

The log is what the runner writes to stderr; it keeps no other. Use a visible terminal or a named `tmux` session only when the user asks for one; then check the session name is unused and say how to attach, detach and stop it. Ask separately before creating an operating-system service, even if the user already approved starting a process.

A second runner on the same machine is `artemis runner start --name <other-name>`, with its own state, only when the user asks for one.

### Trust

On a deployment whose certificate this machine does not trust, and only when TLS actually fails, the runner trusts what the CLI trusts. Store the user's CA bundle with `artemis config set network.ca_cert /absolute/path/to/ca-bundle.pem` (`cli-setup`'s *Deployments with a self-signed certificate*), then start the runner again. An `ARTEMIS_SSL_CERT_FILE` exported in the starting shell works too, but a runner restarted from another shell comes up without it. Use the absolute path the user gave you, never `~` or `$HOME`.

### Cut it off

The runner uses the CLI's key. To cut it off remotely, revoke that key at `<deployment-base-url>/settings/api-keys`; that signs the CLI out too, so log in again with a new key. Deleting the runner on the platform does not stop it: it registers again.

## Verify

The platform is authoritative; a running local process or its log alone is not proof. The runner logs `connected; waiting for work` as its connection opens, a moment before the platform counts it, so wait for the listing:

```bash
for i in $(seq 12); do
  artemis --output-format json runner list | python3 -c 'import json,sys; sys.exit(0 if any(r.get("name") == sys.argv[1] and r.get("numOnline", 0) > 0 for r in json.load(sys.stdin) or []) else 1)' "<runner-name>" && { echo "online"; break; }
  sleep 5
done
```

If it never shows online, check `runner.log`.

A project with no runner (`artemis project runner get --project "<project-id>"` says so) needs one picked once: the Web UI, and a `discovery create` without `--runner`, use it. Set this runner when the project has none; never replace one the project already has without asking:

```bash
artemis project runner set --project "<project-id>" --runner "<runner-name>"
```

The project's **Runner and Scripts** settings page (`<deployment-base-url>/settings/project/execution?projectId=<project-id>`; on older deployments `<deployment-base-url>/projects/<project-id>/settings/execution`) shows and sets the same.

For end-to-end verification, use `repo-command-setup` §5b to validate the project's starting commit (`--version original`) and confirm its commands execute on the intended runner.

### The runner's environment is not the user's shell

A runner inherits the environment of whatever shell started it, and keeps it for its whole life. A runner inside a container sees only what is installed or mounted in that container, whatever the host has. Tools installed under a home directory, a version manager, or a virtual environment are routinely on the user's `PATH` and absent from the runner's, so "I can run this command" is not evidence the runner can. Check the toolchain as the runner sees it, and when a tool is only reachable by an absolute path, either start the runner from an environment that has it or make the project's commands name it explicitly.

Before a project's commands are written, probe what the runner actually has, through the platform, on a branch of that project:

```bash
artemis project scripts create --project "<project-id>" --name "toolchain-probe" \
  --setup-cmd 'for t in python3 node cargo uv poetry cmake; do command -v "$t" >/dev/null && echo "$t: $("$t" --version 2>&1 | head -n1)" || echo "$t: MISSING"; done' --measure none
artemis changeset validate "<changeset-id>" --project "<project-id>" --version original \
  --script "<probe-script-id>" --runner "<runner-name>" --wait --timeout 9m
artemis changeset validation logs "<validation-id>" --project "<project-id>"
```

Just before the `--wait` validation, post the start block (`artemis`'s *Start block*): Validation started, and say what Artemis is doing (`artemis`'s *Waiting out loud*): checking which tools the runner has. The checks are quick; a long wait here is usually the runner picking the job up. Give that call a 10-minute shell timeout; exit 6 means it outlasted `--timeout`, so read `changeset validation get` before calling it failed. Use the branch the caller passed (quickstart's `artemis/measure`). Probe for the tools this repository needs. If one is missing, say which tool on which machine and let the user choose between installing it there and using another machine. Do not rewrite the project's commands to dodge it.

Report the runner name, host, and verification result, with the page where it shows as online: once a project exists, its **Runner and Scripts** settings page (above); before that, **Runners** (`<deployment-base-url>/settings/runners`), which can also list other people's runners, so keep it off a recorded screen. Do not claim success from a quiet process or log alone.

## Update or restart

Update the CLI with `cli-setup`, then stop the runner (`kill "$(cat runner.pid)"` from its folder, which stops the commands it is running), wait until that process has exited, start it again as in *Start the runner*, and repeat *Verify*. Report the version (`artemis --version`) before and after. A setting changed with `configure` takes effect at the next start.
