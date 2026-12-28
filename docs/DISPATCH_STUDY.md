# Dispatch study: when does an imperfect wearable help?

Results of the simulation and fall-alarm tests of 2026-12-23, for the paper. **The paper is a draft: it has not been
submitted or accepted.** The changes in §5 were tried only in the simulation. **They are not built into the platform.**

Nothing here comes from a real flood. No real wearable, victim or rescue team was involved, and no rescue officer has
reviewed the assumed inputs. The simulation code, protocol and raw results are in
[research/dispatch_study](../research/dispatch_study/README.md).

## 1. In short

- **Travel time matters most.** Choosing the next request by distance saved critical people 18 to 22 minutes compared with
  the platform's score order, without any wearable.
- **The wearable helps mainly when queues build up.** With even demand and a distance-aware order it added at most
  0.1 minutes for all critical people, and a perfect wearable no more. In a six-hour surge it saved critical wearers 7.8 minutes or more.
- **A plain 6 g impact limit beat the trained fall model** inside the complete alarm, on acted falls.
- **The fall alarm ends after about two minutes**, usually before a team is free.
- **The extreme-case automatic move almost never acts:** 3 moves in 1,000 simulated days.

## 2. The fall-and-stillness alarm

The unchanged engine was replayed on 1,403 h of daily life from 55 held-out people (CAPTURE-24), and on HIFD (104 acted falls,
245 everyday actions). HIFD recordings stop soon after the fall, so 60 s of stillness were added: a best case.

| Alarm (each with the same stillness rule) | Falls detected | Everyday actions that raised it | False alarms per 8 h |
|---|---|---|---|
| Fall model at 0.72 (fixed on training-side data; the paper's main result) | 61.5 % (95 % CI 49.5–72.8) | 3.7 % | 0.735 (0.51–0.99) |
| Fall model at 0.60 (**what the platform uses**; chosen by looking at these recordings) | 84.6 % | 6.9 % | 1.197 (0.91–1.52) |
| Impact limit of 6 g instead of the model | 80.8 % (74.3–87.3) | 8.2 % | 0.701 (0.53–0.88) |

- **Quote 0.72 as the independent result.** The 0.60 figures are tuned and are not independent evidence.
- **The stillness rule does most of the work.** Counted the same way (alarms under 150 s apart merged), it removed 68 % of the
  model's false alarms (59–76 %).
- **Without that rule the model is far better than the limit:** 2.1 against 10.1 false alarms per 8 h. The rule then removes most hard
  knocks anyway. At 0.60 the model and the limit are about equal.
- **Do not claim that a limit is better in the field.** Acted falls end in hard contact. Falls of older, ill or floating people may be softer.
- **Duration:** the alarm starts a median of 33 s after the impact and lasts a median of 121.5 s, because the rule needs an
  impact within the last 120 s. It then returned to STABLE in all 64 detected falls, with the person still lying there.

## 3. The simulation

- **Set-up:** 24 h of requests at 12.5 per hour, one in ten truly critical, three in ten wearing a device, 13 teams at five bases, travel
  times on Chennai's road graph with the streets marked as flooded in 2015 slowed down. 1,000 simulated days in the main scenario.
- **Measured inputs:** only the fall alarm's errors. The other emergencies are assumed to be caught 70 % of the time.
- **Compared:** 17 rules for the order of service, the wearable and team moves, on the same simulated people.

| Order of service (main scenario) | Mean wait, all critical people | Critical people reached in 60 min |
|---|---|---|
| First come, first served | 59.4 min | 60.6 % |
| Trident score, no wearable | 55.3 min | 68.6 % |
| Trident score, live alarm (closest to the platform today) | 53.4 min | 70.1 % |
| Trident score, alarm held until a team arrives | 53.1 min | 70.6 % |
| Highest priority class, then nearest | 37.2 min | 86.4 % |
| Nearest request | 33.3 min | 91.5 % |
| Driving time combined with the score | 33.1 min | 91.7 % |

**What a held alarm saves, in minutes (95 % CI):**

| Scenario | Order | All critical people | Critical wearers |
|---|---|---|---|
| Even demand | Score | 2.2 (1.7–2.8) | 9.4 (8.0–10.9) |
| Even demand | Driving time and score | 0.1 (0.0–0.2) | 0.4 (0.2–0.6) |
| Request rate doubled for six hours | Score | 11.8 (9.8–13.8) | 69.1 (62.7–75.8) |
| Request rate doubled for six hours | Class, then nearest | 2.4 (1.3–3.4) | 24.1 (21.0–27.2) |
| Request rate doubled for six hours | Driving time and score | 1.1 (0.5–1.6) | 7.8 (6.6–9.1) |

- **Others pay for part of it.** Under the score order, critical people without a device waited 1.0 min longer (0.6–1.5) with even demand
  and 13.4 min longer in the surge.
- **Moving a team on any critical alarm** sent it to someone who was not critical in 58 % of moves (56–60).
- **The extreme-case rule (`sos._extreme`)** avoids wrong moves mainly by not moving. Its score limit and its P4/P5 donor limit block it
  together: such a request rarely has a team when someone more urgent is waiting.

## 4. Limits to state

- Simulated people and assumed demand; only the fall errors are measured, on acted falls with added stillness.
- Dry recordings. Moving water could keep an unconscious person's wrist moving and stop the alarm.
- Only people who have already asked for help are simulated.
- Waiting time is not survival. Make no claim about lives saved.
- The distance-aware rules with score or class, the surge, the perfect wearable under them and the impact limit were added after the
  first results, so they are exploratory.
- The simulation leaves out some platform details, such as teams that carry several requests and the points for advisory and offline devices.

## 5. Changes suggested for the platform (not built)

1. Use travel time when choosing **which request** is served next. Today it is used only to choose the team.
2. Keep a critical alarm attached to the request until a person clears it.
3. Give an alarm more weight when a queue builds up.
4. Compare the fall model with a plain impact limit on real falls before relying on either.
5. Make the extreme-case move a suggestion, or redesign its donor condition and test it again.
6. Show dispatchers that people without a device can wait longer when wearables add priority.
