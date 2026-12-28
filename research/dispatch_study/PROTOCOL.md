# Simulation protocol (written before any dispatch result was seen, 2026-12-23)

Main measure: mean time from request to team arrival, truly critical victims (every run continues until all are reached).
Second measure: wrong moves per 100 requests (the receiving victim is not truly critical at that moment).
Also: 90th percentile and share of critical victims reached within 60 min; mean wait of everyone else; extra wait of
people whose team was taken; moves per 100 requests; the same main measure for critical victims who wear a band.

Rules: R1 first come first served; R2 nearest request; R3 Trident score, no wearable; R4 score + wearable, alarm shown
only while the engine reports it (as coded); R5 score + wearable, alarm held until a team arrives; R6 = R5 + move on any
held critical alarm; R7 Trident's full move rule as coded (live alarm); R8 same thresholds, alarm held; R9 relaxed rule
(risk >= 0.75, score >= 60, donors P3-P5), alarm held; R10 = R9 with a perfect wearable.
R5, R8 and "held" alarms were added after measuring that the fall alarm ends about 2 minutes after it starts, before any
dispatch run.

Success limits: rule prevents wrong moves if R8 or R9 has fewer than R6 with a 95% CI excluding 0; cost acceptable if
critical victims wait <= 2 min longer than under R6; wearable helps if R4 (as coded) or R5 (held) beats R3.
The number of teams is set only from how busy the teams are under R1 (target 85-95%), not from rule differences.
Runs: 30 pilot runs, then a fixed number for all scenarios. Paired differences between rules on the same victims.
Survival is not modelled: the published decline table available to us covers penetrating injuries only.

## Fixed after the pilot (30 runs, seeds 500-529), before the full runs
- 13 teams: the count whose R1 load (91.5%) falls inside the 85-95% target.
- 1,000 runs for the main scenario (paired SD about 7 min gives a 95% CI of about +-0.45 min), 400 for each one-at-a-time
  scenario, 200 for each cell of the joint sweep. Full runs use new seeds (1000 onward).
- ADDED AFTER SEEING THE PILOT, so exploratory: R11 and R12 = nearest request, but a request with a wearable alarm
  goes first (R11 alarm held, R12 live alarm). Reason: in the pilot, R2 gave the shortest waits of all rules.
- Ablation of the move rule (score, risk, 60 s, donor limits removed one at a time), alarm held.

## Revision after the internal review (written before any of the runs below; 2026-12-23)
Reason: the review found that the wearable adds nothing to nearest-first, that the combined distance-and-urgency rule was
never tested, and that measured and assumed inputs were not separated. These analyses are therefore exploratory.
- R13 / R14 / R15: the free team and request pair with the smallest (driving minutes - w x score); R13 no wearable, R14 alarm held,
  R15 alarm live. w was tuned on 400 pilot days (seeds 5000-5399, never used elsewhere) for the lowest mean wait of all critical
  people, separately with and without the wearable, over 14 values from 0 to 5; both gave w = 0.2 (tune_w.py). Evaluated on the
  same seeds as before (1000 onward). R1-R12 are unchanged and give the same results as the first run.
- New scenarios: falls only, other states only (1,000 runs each); emergency 5 or 15 min before the call on average, with alarms of
  the last hour kept on the record; 3 s time step. The 0.60 fall setting now has 1,000 runs.
- New measures: true busy share within the 24 h; waits of people already critical when the team arrives.
- Joint uncertainty (uncertainty.py): 400 input sets drawn together from the ranges in that file, 40 days each. Main reading:
  the share of input sets in which the held alarm lowers the mean wait of ALL critical people under R3 and under R13.
- Main measure stays the wait of all critical people. Wearers are reported second.

## Recount of false alarms on held-out people (added after the internal review)
`recount_heldout.py` runs the unchanged fall model and engine on the 55 held-out CAPTURE-24 people (1,403.35 h; source: Oxford University
Research Archive, CC BY 4.0). It reproduces the published engine rates exactly (0.735 and 1.197 per 8 h). `recount_report.py` then counts the
model's and the engine's alarms the same way, merging alarms less than 150 s apart: 1.88 and 0.61 per 8 h at 0.72, 68% fewer (59 to 76).
Intervals resample people. Counts per person: `heldout_false_alarms.csv`. `alarm_counting.py` is the earlier estimate on training-side people.
`queue_time.py` splits the wait into time before a team is assigned and driving time (main scenario, 1,000 days).

## Second review (written before any of the runs below; 2026-12-23)
Reasons: the main comparison used the platform's own weak order as the baseline; the dispatcher knew every travel time exactly; demand
was level over the day; the alarm's weight was tied to its 30 score points; only waiting time was measured. All of this is exploratory.
- R16 / R17: strict priority class, then the nearest request within the highest waiting class (usual ambulance practice); no wearable / held.
- Alarm bonus: cost = driving minutes - 0.2 x score without the alarm - b if a critical alarm is held. b from 9 values (0 to 60 min) is tuned
  on the pilot days (seeds 5000-5399); the best b is reported with its gain on the main days (seeds 1000 onward).
- New scenarios (400 runs): half of the day's requests in six hours; dispatcher plans with dry-road times while real roads are flooded;
  dispatcher's estimate of every trip off by a random log-normal factor (log sd 0.5); a system twice as large (25 requests/h, 26 teams).
- New measures: minutes a critical person has been critical when the team arrives; share of an initial chance kept if it falls as
  exp(-minutes/T) for T = 30, 60 and 120 min. The curves are hypothetical: they show whether a different aim changes the order of the rules.
- Fall alarm: the same stillness rule driven by a plain impact threshold instead of the fall model, on the same recordings (HIFD and the
  55 held-out people), over a range of thresholds.

### Upper limit (added after the runs above, before the runs below)
Question: is the small gain under the combined order caused by the wearable's errors or by the order itself?
- P1: combined rule with a perfect wearable (alarm from the moment a wearer becomes critical, no false alarms) at 6 min per alarm.
- P2: the same with a stronger alarm weight, tuned on the pilot days from the same nine values.
- Both for 30% and for 100% of people wearing a device, with 13 and 11 teams and with peaked demand (400 runs each).

### Fall model against a plain impact limit
The fair comparison is at settings that nobody chose on these recordings: the model at 0.72 and the 6 g "severe impact" limit that was already in the
engine's settings file (version 1.2.0). Other limits are shown as a curve only. The dispatch simulation is then repeated with the errors of the 6 g detector.

### Third review: is the surge result a product of one assumed surge? (written before the runs)
Share of requests moved into the six hours: 1/6, 1/3 (as before) and 1/2, i.e. peak rates of 1.5, 2 and 2.5 times the even rate; 13, 15 and 18 teams;
rules R3, R5, R13, R14, R16, R17; 400 runs each. Reported whatever the result.
