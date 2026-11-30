# Experimental D variant: explicit verified completion reporting

This is an opt-in development variant, selected with `d_toolset: explicit_completion` for architecture D. The original D remains `d_toolset: baseline`; A/B/C cannot select the new toolset. No existing results, frozen definitions or safety thresholds are rewritten. Changes to the common schema/source invalidate previous source locks; run new comparisons on this same source before considering a new freeze.

## Why this variant exists

Current D already completes tasks automatically from observed final waypoint arrivals. Its `report_target` tool concerns target discovery, not sector completion. Consequently the earlier fixed-time failures cannot be attributed to a missing completion tool without tracing their exact execution path. This variant explicitly tests whether exposing completion reporting as a separate structured decision helps the model distinguish executing a sweep from finishing its task. It is not a demonstrated performance fix.

The new tool is:

```json
{"selected_tool": "report_task_complete", "parameters": {"task_id": "SEARCH_SECTOR_A", "task_version": 1}}
```

The usual assessment, outgoing_messages and confidence fields are still required. No arbitrary code, AirSim operation, claimed completion percentage or model-supplied physical evidence is accepted.

## Behavior

1. `start_search` authorizes the normal guarded route executor. Repeating it for the same active authorization does not reset progress, dispatch another command or overwrite its authorization source.
2. On the final observed waypoint of a current owned epoch, the executor saves verified traversal evidence/checkpoint and reports a conservative nonterminal progress checkpoint to peers while retaining the verified final visit locally. It **defers TASK_COMPLETE** to the new tool. This is a deliberate change from baseline D.
3. The prompt exposes `completion_reporting.pending`, offers `report_task_complete` and includes its example. `start_search` is no longer offered for that swept task. Direct attempts to restart it are rejected.
4. The tool checks the saved route evidence, route identity, task epoch, ownership, unexpired lease and checkpoint. Only then does the existing protocol mark the task complete, send TASK_COMPLETE and publish its completion fact. Repeating a successful report is idempotent.
5. Completion frees capacity for bids on other eligible tasks. A target report is never interpreted as sector completion.
6. If inference fails while verified completion is awaiting reporting, deterministic fallback can submit the same validated report. The event records `source: deterministic_fallback` and does not grant LLM decision credit. Waiting for inference does not continually renew the lease.

A complete route can therefore remain unreported until a valid decision or fallback occurs. Requests delayed beyond the lease cannot report an old epoch. A reassigned epoch re-observes the final visit instead of inheriting reporting authority or replaying the whole sweep. This extra decision can increase mission latency; compare it fairly with baseline rather than assuming more tools improve speed.

All movement retains the same guardian, peer occupancy, approach planning and bounded commands. This change does not repair the separate D startup delay or prove safe A/C takeover near a stopped physical drone.

## Offline regression and smoke test

```bash
python -m unittest discover -s tests -p 'test_explicit_completion.py' -v

python -u scripts/run_phase13_comparison.py \
  --config configs/phase13/d_explicit_completion.example.json \
  --output-dir results/phase17/d_explicit_completion_smoke_run1
```

The smoke configuration uses replay fixtures and simulated time. Its success establishes tool/protocol plumbing, not actual LLM reasoning. The replay provider explicitly selects the new report tool when available; unit tests independently reject fabricated, expired and wrong-version completion, and exercise repeated start, reporting, fallback attribution and subsequent bid eligibility.

## Small pinned-model comparison

Use the existing pinned local model and digest recorded in the new batch file; verify they match your local model first. Ollama must be running; CARLA-Air is not required. The fixture is the same tracked twelve-visits-per-task four-drone mission used by the fixed-time prechecks. Run serially and use fresh output folders.

First run the new two-case variant:

```bash
python -u scripts/run_phase14_experiments.py \
  --batch configs/phase18/d_explicit_completion_precheck.json \
  --output-dir results/phase17/d_explicit_completion_pinned_run1 \
  --evaluate
```

Then collect a baseline on the **same updated implementation**, with the same model and machine conditions:

```bash
python -u scripts/run_phase14_experiments.py \
  --batch results/phase17/fixed_time_v4_plan1/precheck_D.json \
  --output-dir results/phase17/d_baseline_completion_control_run1 \
  --evaluate
```

Do not mix these outcomes with historical source versions as if they were one frozen calibration. Begin with this development seed; do not consume held-out seeds or launch the full matrix yet.

Inspect `run/summary.json` for `d_toolset`, `completion_reports_by_source`, mission completion, productive model decisions, policy errors and fallbacks. In `run/Drone*/decision_history.jsonl`, follow `completion_report_ready` → model tool selection → `completion_report_applied`. A protocol `work_completed` event should occur once per task; `waypoint_arrivals.json` remains the physical-work evidence. Check time from final arrival to completion report, repeated starts, new bids and guarded execution of the next task. A fallback-completed task does not establish a productive model report.

Also repeat the original fault-exposure check: was Drone1 executing owned moving work just before 40 s? More explicit completion reporting cannot make a stationary fault a valid interrupted-motion case.

## Local validation

Fourteen focused tests pass, including two-drone/four-task and four-drone/four-task mock integrations. Additional replay checks using the actual V2 twelve-visit fixture complete the control (4/4 at 89.4 simulated seconds) but leave the fixed-time failure incomplete (3/4 at 239.8 simulated seconds). Both retain guarded dispatch and zero duplicate task completions. These checks confirm the new reporting path, not a fix for the blocked takeover or pinned-model latency.

## Fix for `task_route_already_traversed`

The first pinned explicit-completion attempt reported this unhandled error in both its control and failure runs. This is a software defect in the new variant, not evidence of poor model reasoning. Preserve those attempts as technical failures.

A local regression reproduces the failure: traverse a route, leave its explicit report pending until its lease expires, reannounce it, then compute a bid before calling the executor again. The previous implementation had set the shared resumable checkpoint to the full route length while still leaving the task incomplete. Cost calculation received an empty remaining route and raised `task_route_already_traversed`. Immediate-report replay fixtures had missed the delayed-report/lease-expiry path.

The fix keeps the resumable checkpoint at the final uncommitted visit until the report succeeds. Verified full traversal is retained separately in `completion_evidence`. Only `report_task_complete` commits the terminal checkpoint and task completion. A replacement re-observes the final visit without repeating the whole sweep; an expired epoch still cannot report completion. The prompt no longer offers `compute_task_cost` for the verified swept task awaiting its report. No exception is suppressed, lease enlarged, or safety bound changed.

Regression coverage now includes delayed reporting through expiry/reannouncement and the actual composed V2 protocol's deadline bidding/context construction. A fresh pinned attempt is required after installing this correction:

```bash
python -u scripts/run_phase14_experiments.py \
  --batch configs/phase18/d_explicit_completion_precheck.json \
  --output-dir results/phase17/d_explicit_completion_pinned_run2 \
  --evaluate
```

The earlier `run1` evidence should remain unchanged. An evaluator reporting zero evidence issues does not override the manifest's runtime-error status; those runs are not technically valid completed experiment replications.
