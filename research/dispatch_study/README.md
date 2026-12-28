# Dispatch study: code and results

Simulation behind the study "When does an imperfect wearable help flood-rescue dispatch?". It asks how much a wearable
alarm that is sometimes wrong shortens the wait of people in danger. A summary of the findings is in
[docs/DISPATCH_STUDY.md](../../docs/DISPATCH_STUDY.md).

People, requests and teams are simulated. Only the errors of the fall alarm are measured, on public recordings of acted
falls and of daily life. No real victim, wearable or rescue team was involved.

## Contents

| Files | What they are |
|---|---|
| `PROTOCOL.md` | What was fixed before the results were seen, and what was added later (exploratory) |
| `sim.py` | The simulator: people, alarms, the 17 dispatch rules, and all default settings (`BASE`, `RULES`) |
| `travel.py`, `travel.npz` | Driving-time tables from the platform's road graph, and the script that makes them |
| `pilot.py`, `tune_w.py`, `tune_b.py` | Choice of the number of teams and of the weights, on pilot days only |
| `experiment.py`, `uncertainty.py` | Main scenario, what-if scenarios, rule conditions removed, and 400 jointly varied input sets: `results_v2/` |
| `experiment3.py`, `surge.py`, `ceiling.py`, `impact_sim.py` | Priority class then nearest, surges, a perfect wearable, and a 6 g impact limit: `results_v3/` |
| `report.py`, `report3.py`, `unc_report.py`, `surge_report.py`, `ceiling_report.py`, `queue_time.py`, `summary.py` | Tables and confidence intervals from the results |
| `check_score.py`, `check_queue.py`, `check_path.py` | Checks of the simulator against the platform's own score and against queueing theory |
| `recount_heldout.py`, `recount_report.py`, `alarm_persistence.py`, `impact_rule.py`, `impact_report.py`, `impact_compare.py`, `alarm_counting.py` | Replay of the fall alarm on recordings |
| `heldout_false_alarms.csv`, `recount_report.txt`, `alarm_persistence.csv`, `alarm_persistence.json`, `impact_rule.csv` | Results of that replay |

## Read the results

Run everything from this folder.

```
pip install -r requirements.txt
python report.py results_v2
python unc_report.py results_v2
python report3.py results_v3
python surge_report.py results_v3
python ceiling_report.py results_v3
```

Each `.npz` result holds one array per scenario: simulated days x rules x measures. The rules are in the order of `RULES`
(or of `names` in the file) and the measures in the order of `COLS`, both in `sim.py`. `results_v2` was made before rules
R16 and R17 and the last eight measures were added.

## Run the simulation again

Every run is split into four parts (0 to 3) that can run at the same time. Write to a new folder, so that the stored
results are not overwritten:

```
mkdir out
python experiment.py 0 out
python uncertainty.py 0 out
```

`experiment3.py`, `surge.py`, `ceiling.py`, `impact_sim.py` and `tune_b.py` take the same two arguments. `experiment.py` and
`experiment3.py` both write `part0.npz` to `part3.npz`, so give them different folders. The random seeds are fixed: the same part gives
the same numbers.

`python travel.py ../.. travel_new.npz` rebuilds the driving times, and `python check_score.py ../..` compares the
simulator's score with `src/backend/app/services/triage.py`.

## Replay the alarm on recordings

These scripts also need `requirements-ml.txt`, the model files (Git LFS) and the recordings, which are not in this
repository: CAPTURE-24 (Oxford University Research Archive, CC BY 4.0) and HIFD (no licence stated). Download links are in
[docs/WEARABLE_ML_SUBPROJECT_CONTEXT.md](../../docs/WEARABLE_ML_SUBPROJECT_CONTEXT.md). The first lines of each script give its arguments.

## Sources and licences

The code is under the repository's MIT licence. `travel.npz` is derived from OpenStreetMap and Overture Maps data
(© OpenStreetMap contributors, ODbL). `heldout_false_alarms.csv` holds counts derived from CAPTURE-24 (CC BY 4.0).
`alarm_persistence.csv` and `impact_rule.csv` hold only this project's detection results on HIFD, not its recordings.
