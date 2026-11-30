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
6. If inference fails while verified completion is awaiting reporting, deterministic fallback can submit the same validated report. Reporting also has a deadline of at most one inference-timeout interval after the verified final arrival, including model admission wait, and always before the current lease expires. The event records `source: deterministic_fallback` and does not grant LLM decision credit. Waiting for inference does not continually renew the lease.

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

Twenty focused tests pass, including two-drone/four-task and four-drone/four-task mock integrations. Additional replay checks using the actual V2 twelve-visit fixture complete the control (4/4 at 89.4 simulated seconds) but leave the fixed-time failure incomplete (3/4 at 239.8 simulated seconds). Both retain guarded dispatch and zero duplicate task completions. These checks confirm the new reporting path, not a fix for the blocked takeover or pinned-model latency.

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

## Pinned run2 diagnosis and bounded reporting update

Inspected uploaded commit `876ecc7` and `results/phase17/d_explicit_completion_pinned_run2`. Both runs finished without an unhandled error, but recorded zero task completions and zero completion reports. This was not primarily a route-traversal failure:

| Case | Distinct required waypoint visits | Verified sweeps | Applied completion reports | Mission complete |
|---|---:|---|---:|---|
| Control | 48/48 | A, B, C, D | 0 | No |
| Fixed-time failure | 36/48 | B, C, D | 0 | No |

The control records `completion_report_ready` for A at 102.0 s, B at 117.8 s, C at 134.4 s and D at 153.2 s. The recorded model choices afterward are other-task `compute_task_cost` or `hold`, not `report_task_complete`. The pending-report prompt still offered those unrelated costs. Completion leases subsequently expired, causing new auctions; Drone1 re-observed its final visit in a new epoch at 223.2 s rather than committing the original report. Immediate-report replay success had not covered this valid-but-unproductive policy behavior.

Across both runs, 23 stored responses took approximately 14.2–20.2 s; the summaries record no inference-timeout policy errors. Increasing the inference timeout alone does not address the observed deferral. Shared single-slot admission also adds wait time, so a reporting budget must include queueing, not just request latency.

The failure run **does demonstrate interrupted owned motion** in this seed: Drone1's 39.8 s sample has speed 1 m/s, an owned Sector A task and an active MOVE. It stops around `[3.6, 0, -3]`, before its first required arrival. Its original lease expires around 111.6 s. Survivors finish their own sweeps at 116.8, 135.0 and 153.6 s, but unreported completion keeps them occupied and delays productive takeover. This improvement in exposure is a single-run observation, not a fixed-time calibration across seeds.

The following updates are restricted to the explicit-completion variant:

- While verified completion is pending, offer only `report_task_complete`, a short `hold`, and `request_help`. Costing other sectors, releasing completed work and initiating new motion are not applicable actions for this phase.
- Put `report_task_complete` first in the pending-phase decision schema's branches and tool enumeration. Retain valid deferral alternatives and the normal validator; do not rewrite a model response into the preferred tool.
- Add a reporting deadline derived from the existing inference budget and current lease, with a lease-expiry margin. The execution loop checks it even while an inference request is waiting or running. Waiting does not extend the lease.
- If that deadline is reached, use the same verified completion-report fallback, with a separate `completion_report_deadline_reached` event and `deterministic_fallback` attribution. No model-decision credit is granted. A model response arriving after fallback is superseded rather than completing the task twice.

This is a declared deterministic liveness guard, not evidence that the model has learned to report. Inspect `completion_reports_by_source` in every new result. No motion constraints, peer occupancy, fault time, mission horizon, battery reserve or primary metric definition have changed. Safe takeover of Sector A still requires guarded execution; these changes do not guarantee it will finish within 240 s.

Regression coverage includes a model fixture that repeatedly selects HOLD after every sweep, lease-constrained deadlines, late reports after fallback, phase-specific offered tools/schema, expiry/reannouncement, and multi-task allocation. The broader regression run passed 341 tests; the final focused completion suite passed 20 tests. These are offline software checks, not new pinned-model outcomes. The saved run2 evidence remains unchanged. After installing the new source, use another fresh folder:

```bash
python -u scripts/run_phase14_experiments.py \
  --batch configs/phase18/d_explicit_completion_precheck.json \
  --output-dir results/phase17/d_explicit_completion_pinned_run3 \
  --evaluate
```

Check that `completion_report_ready` now leads to either an applied model report or a separately attributed deadline fallback before the lease expires. First establish control completion; then inspect failed-task acceptance and new waypoint arrivals in the failure run. Do not expand the calibration matrix based solely on replay tests.
