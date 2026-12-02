# Phase 15 evaluation
Definition: phase15.route_metrics.v1. Type: predeclared.

| Experiment | Success | Completed time (s) | Observation status | Route work | Continuity |
|---|---|---:|---|---:|---:|
| D_n2_nominal_control_s11_explicit_420s | True | 320.0002131809597 | completed | 1.0 | 1.0 |
| D_n2_nominal_control_s12_explicit_420s | True | 321.4002607539878 | completed | 1.0 | 1.0 |
| D_n2_nominal_loss_s11_explicit_420s | False | None | timeout | 0.75 | None |
| D_n2_nominal_loss_s12_explicit_420s | False | None | timeout | 0.75 | None |

Missing measurements and reference failures have explicit reasons in the per-run JSON. Successful times are never filled with timeout endpoints.
Route waypoint work is not area coverage
Absent collision/target/return sensing is not a zero measurement
Recovery acceptance is local ownership, not consensus or safe execution
Physical/between-sample safety is not certified
Retrospective analysis does not establish preregistration
