# Harness state API (P1)

The CLI remains the task's single state writer. Import `TaskStore` from
`harness` (with `scripts/` on `sys.path`) and keep all writes behind the start,
event, and finish handlers:

```python
store = TaskStore(task_root, task_id)
store.create(run_id=run_id, base_commit=base, initial_changes=changes,
             policy_version=policy, capabilities=capabilities,
             allowed_paths=allowed_paths, requirements=requirements)
state = store.append_event(event_id, "before-edit", {"paths": paths})
result = recover_task(store, run_id=run_id,
                      current_fingerprint=current_fingerprint,
                      policy_version=policy,
                      required_requirements=requirements)
```

`create` records the start contract once. `append_event` is idempotent by
`event_id` and can enforce an expected generation; `update` is for the main
entry point's projection changes and also requires the generation it read.
Events and projection are stored in one versioned JSON envelope with an atomic
replace. A duplicate event does not increment the generation. `finish` only
records the status supplied by the caller; recovery never invents a finish or
turns missing evidence into success. Capability values use `available`,
`unavailable`, or `unknown`; unknown is deliberately not equivalent to false
or zero.

The store does not run gates, inspect Git, decide tiers, or independently grant
`verified`. The `run_harness.py` CLI is the task entry point and the only writer
of its run record. It stores a versioned `execution_harness` member inside the
existing `docs/task-id/<task-id>/state.json`, preserving every pre-existing
top-level task field. State already containing an `execution_harness` member
is left untouched and rejected for manual migration. No parallel state file
is created.

## Local CLI (P2/P4/P5)

From the repository root:

```sh
python3 scripts/run_harness.py start my-task "Fix the local parser" --allow scripts/parser.py --allow scripts/test_parser.py
python3 scripts/run_harness.py before-edit my-task
python3 scripts/run_harness.py changed my-task
python3 scripts/run_harness.py finish my-task --run-tests --wording-compared
python3 scripts/run_harness.py attest-stage my-task plan docs/task-id/my-task/plan.md
```

`start` resolves the project from the invoking working directory, runs
deterministic intake, and stores the baseline. `before-edit --proposed path`
and `changed` re-read the Git tree, enforce the explicit allowlist, re-evaluate
risk from request, changed content, line count, and file count, and refresh
impact, contract checks, and test selection. Directory
allowlist entries must end in `/`. `finish` compares the final tree with the
start snapshot, including previously dirty files later reverted, runs every
selected built-in profile command when requested, and emits per-requirement
evidence states. Zero-test and all-skipped runs are incomplete; Python's local
test selection widens to repository discovery when it cannot establish coverage. Model
selection is descriptive; it does not make a model or agent call. The CLI does
not execute repository-provided shell snippets.

The first profiles are common Git plus Python, Rust, Go, TypeScript, and Java.
Python impact checks parse changed modules and inspect only their local sibling
imports; related tests run first, with repository unittest discovery as the
fallback when no local mapping is known.
Unsupported or ambiguous impact expands the analysis to repository scope and
keeps verification unverified when there is no safe profile command. L/XL
planning, adversarial review, and XL independent review remain explicit
mandatory stages; marking one complete is an assertion by the main session,
recorded with the run ID, a required evidence reference, and the matching
baseline fingerprint for plans or final change fingerprint for reviews. Finish
accepts `--completed-stage STAGE=EVIDENCE_REF` for the same attestation. `stats` and the
dashboard's `/api/harness-stats` are read-only aggregates; cost remains unknown
without usage evidence. `learning extract/evaluate/approve/rollback` is offline
and deterministic. Candidates must pass replay and receive explicit approval
before a bounded rule affects runtime routing; rollback restores the previous
approved rule file.
