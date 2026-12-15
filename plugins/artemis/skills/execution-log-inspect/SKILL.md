---
name: execution-log-inspect
description: Retrieve and interpret Artemis runner task logs through the platform when compile, test, benchmark, validation, or Discovery execution fails. It reads the task's own output through the platform, with or without access to the runner host.
compatibility: Requires Artemis CLI 1.1.8+ (below 1.2.0) and Artemis Platform 3.1.0+.
metadata:
  artemis-cli-min: "1.1.8"
  artemis-cli-max: "1.2.0"
  artemis-platform-min: "3.1.0"
---

# Inspect Artemis execution logs

## At a glance

- **Problem:** Finds the validation behind a failure, retrieves its logs without runner-host access, and identifies the first concrete failure.
- **Must be available:** An authenticated Artemis CLI and a Discovery version ID or the ID of a validation on a branch.
- **Use / don't use:** Use only for work dispatched to a runner. A `generation_failed` Discovery version has no task log; inspect its agent narration instead.
- **Next skill:** Return the evidence and diagnosis to `repo-command-setup`, `discovery-start`, or `discovery-inspect`.

The platform keeps what each command wrote, per repetition, and the reason a run failed outside its commands. That is distinct from the runner's own log on its host, which holds its connection and session messages.

## 1. Find the validation

For a Discovery version:

```bash
artemis --output-format json discovery versions get "<version-id>"
```

Read `failureReason` first when it is there: it is set when the agent set the version aside, its edits never landed, or the run stopped under it, and may make the log unnecessary. It is empty when the version's commands failed (`executionStatus` `failed`) or the user cancelled it; then the log is the reason. Then record `validationId`. If it is absent, confirm the version lifecycle. `generation_failed` means no runner task was created; use `artemis chat messages <agentRunId>` from `discovery-inspect`.

Prefer the version-native shortcut, which reads the version's validation:

```bash
artemis discovery versions logs "<version-id>"
```

For a validation on a branch, capture the validation `id` from the `changeset validate` response. A Discovery version's `validationId` works the same way. Do not substitute a per-command `logId`.

If a runner-executed failure has no validation, report that logs are unavailable instead of claiming they were checked.

## 2. Retrieve the log

```bash
artemis changeset validation logs "<validation-id>" --project "<project-uuid>"
```

It prints each command's output under a `<command>  #<repetition>` heading, then, when the run failed outside its commands, such as a workspace the runner could not prepare, the reason under `Run`. That reason is also `Error` in `changeset validation get`. Add `--tail <n>` to keep the last n lines of each command's output, where a failure usually is.

If these commands cannot retrieve the log, say so and point the user to the execution log in the Web UI. Do not call the API directly.

## 3. Diagnose the failure

Read the commands in the order they ran: setup, then each benchmark repetition, then teardown. Identify the last command that started and the first concrete failure.

Prefer direct evidence: the failed command and exit code, compiler or test output, `Traceback`, timeout, `Killed` or OOM, lost-runner messages, or a successful benchmark followed by missing or rejected metrics. Do not infer that later phases succeeded because an earlier command passed.

If the log ends without a failure in any command or under `Run`, use the runner's own log only when host access is available, to investigate connection or process-lifecycle problems.

## Report

Return the resource and validation ID, the last command reached, the first concrete failure, the minimum supporting log lines, the likely cause, and the next owning skill or action. State any log-access limitation and redact credential-like values.
