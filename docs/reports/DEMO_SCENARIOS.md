# Demo scenarios, run of 2026-12-23 15:19

43 of 43 passed. Bands ran at 10x.

Written by `python -m src.backend.app.tools.demo --report`. A pass means the platform reacted as designed. It is not
a measure of medical accuracy: "injected" scenarios replace signals of a real recording, because no recording of that
emergency was available.

## Health states, real recordings

| Scenario | Signals | Expected | Result | What was seen |
|---|---|---|---|---|
| Fall, then lying still | recorded | Concussive stasis alert once the wearer has been still for 30 s | passed | Alert CONCUSSIVE_STASIS (fall p=0.80 @ 24.5 g; immobile 30 s; severe impact (> 6 g or ~1 m drop)) |
| Fall seen by an ordinary watch | recorded | The same alert from another make of device, in real time | passed | Alert CONCUSSIVE_STASIS (fall p=0.80 @ 24.5 g; immobile 30 s; severe impact (> 6 g or ~1 m drop)) |
| Low blood oxygen in a hospital patient | recorded | Aspiration / hypoxia alert | passed | Alert ASPIRATION_HYPOXIA (SpO2 84 %; HR 81 not verified) |
| Patient with atrial fibrillation | recorded | A notice for staff, and no emergency alarm | passed | Notice "irregular heartbeat"; 15 s of readings assessed; No alert was raised |
| Device that only shares a heart rate | recorded | Shown as "not assessed", never as stable | passed | Readings arrive (85 bpm); Not assessed (NOT_ASSESSED); No risk number is shown |

## Health states, injected signals

| Scenario | Signals | Expected | Result | What was seen |
|---|---|---|---|---|
| Heart stops | injected | Cardiac arrest alert about 10 s after the last beat | passed | 150 s of ordinary readings accepted; No alert before the injection; Alert CARDIAC_ARREST (no beats 10 s with contact, immobile) |
| Very fast, irregular heartbeat | injected | Cardiac alert from the rhythm model and the rate together | passed | 150 s of ordinary readings accepted; No alert before the injection; Alert CARDIAC_ARREST (irregular rhythm p=0.87 with BPM 183; HR 183 trusted) |
| Oxygen falls | injected | Aspiration / hypoxia alert | passed | 150 s of ordinary readings accepted; No alert before the injection; Alert ASPIRATION_HYPOXIA (SpO2 87 %; HR 81 trusted) |
| Blood-loss shock | injected | Haemorrhagic shock alert: fast rising pulse at rest, cooling skin, sweating | passed | 150 s of ordinary readings accepted; No alert before the injection; Alert HEMORRHAGIC_SHOCK (HR 137 at rest rising, skin temp falling, EDA ×1.8; HR 137 trusted) |
| Trapped without a fall | injected | Crush / entrapment alert after 5 minutes still with a racing heart | passed | 150 s of ordinary readings accepted; No alert before the injection; Alert CRUSH_ENTRAPMENT (immobile 300 s, HR 124 (+43 vs baseline); HR 124 trusted) |
| Cold water | injected | Hypothermia alert: skin below 32 °C and falling, in water | passed | 150 s of ordinary readings accepted; No alert before the injection; Alert HYPOTHERMIA_RISK (skin 29.8 °C falling; HR 79 trusted) |
| Under water, oxygen falls | injected | Hypoxia alert with the higher risk for a submerged wearer | passed | 150 s of ordinary readings accepted; Alert ASPIRATION_HYPOXIA (SpO2 91 % (−2.2 % in 10 s); submerged (wet, pressure rising); HR 79 trusted); Recognised as submerged |
| Fall, then trapped | injected | First the fall alert, then crush / entrapment | passed | The recorded fall has happened; Alert CONCUSSIVE_STASIS (fall p=0.80 @ 24.5 g; immobile 30 s; severe impact (> 6 g or ~1 m drop)); Alert CRUSH_ENTRAPMENT (immobile 153 s after impact, HR 125 (+55 vs baseline); HR 125 trusted) |
| Panic without injury | injected | Elevated stress as advice only: no alert, no paging | passed | 150 s of ordinary readings accepted; State "elevated stress"; No alert was raised |

## Must not raise a false alarm

| Scenario | Signals | Expected | Result | What was seen |
|---|---|---|---|---|
| Ordinary stress study session | recorded | Ten minutes of a real person without an alarm | passed | 600 s of readings assessed; No alert was raised |
| Falls, then gets up and moves | injected | No alarm: the wearer is not lying still | passed | The recorded fall has happened; 120 s of readings assessed; No alert was raised |
| Band taken off while moving | injected | No cardiac alarm, and the sensor fault is shown | passed | 150 s of ordinary readings accepted; 120 s of readings assessed; No alert was raised; Staff see the sensor fault (SENSOR_FAULT: contact lost while moving or battery low - cardiac rules suppresse) |
| No heartbeat, but the battery is low | injected | Cardiac rule held back: a dying battery looks the same | passed | 150 s of ordinary readings accepted; 120 s of readings assessed; No alert was raised; Staff see the sensor fault (SENSOR_FAULT: contact lost while moving or battery low - cardiac rules suppresse) |
| Every body sensor fails | injected | Shown as "not assessed", not as stable | passed | 150 s of ordinary readings accepted; Not assessed |

## Requests for help

| Scenario | Signals | Expected | Result | What was seen |
|---|---|---|---|---|
| Request through the public form | none | Reference number, a priority with reasons, tracking for the caller | passed | The priority has reasons (P2: flood emergency, 2 injured, 4 people to rescue, elderly, water critical, age 72); The caller can follow it; Nobody can with a wrong code |
| Request by SMS | none | Free text becomes a request, and the sender gets an answer | passed | 3 people, 1 injured, flood, elderly; The answer names the request (TRIDENT: request SOS-44RYTR received, priority P3. Track: ht) |
| SOS button on the band | recorded | One request at the band's position, however often it repeats | passed | Readings arrive; The band gets its confirmation; At least P2, linked to the band (P2); Position from the band; Alert for the control room |
| The same person asks twice | none | Marked as a possible duplicate; no second team is sent | passed | Second request linked to the first (SOS-MPM5CB → SOS-P8NDQU); The first gets a team (Water & Supplies Unit); The second does not |
| A phone sends the same form again after an outage | none | One request, the same answer | passed | Same reference both times (SOS-NPQTS5) |
| Impossible or false information | none | Refused, or not trusted | passed | More injured than people is refused (HTTP 422: Request validation failed); Alert ASPIRATION_HYPOXIA (SpO2 84 %; HR 81 not verified); Naming someone else's wearable does not raise the priority (P4) |
| The person gets worse while waiting | injected | The request climbs in the queue by itself | passed | 60 s of ordinary readings accepted; Alert CARDIAC_ARREST (no beats 10 s with contact, immobile); Priority raised (P4 → P2); The reason is the measured state |

## Teams and routes

| Scenario | Signals | Expected | Result | What was seen |
|---|---|---|---|---|
| Urgent request gets a team and a route | none | The quickest free team, a road route to a hospital, an arrival time | passed | A team is assigned without a dispatcher (Water & Supplies Unit); Driving times were compared (Water & Supplies Unit 18 min, Chennai ROV Beta 24 min, Chennai ROV Alpha 25 min); Road route team → caller → hospital; The caller sees the team (Water & Supplies Unit) |
| No team is left | none | Flagged as waiting; a team goes as soon as one is free | passed | Request marked "awaiting resources"; The operations page says so (1 waiting); Dispatched (Medical Response North) |
| The only team is on a minor case | none | The move is suggested, and made only when a dispatcher agrees | passed | Suggestion shown (Chennai ROV Alpha from SOS-VVPEK4); Nothing moves by itself; Moved after the dispatcher confirms |
| Every signal says a life is at immediate risk | injected | The one case where a team is moved at once, with the evidence written down | passed | 60 s of ordinary readings accepted; Alert CARDIAC_ARREST (no beats 10 s with contact, immobile); Not moved yet: the state must last 60 s; Team moved automatically (Chennai ROV Alpha); The evidence is on the timeline () from SOS-JL4JDS to Chennai ROV Alpha: P1 98/100; wearable CARDIAC_ARREST risk 0.95 for 60 s; flood emergency) |
| Two dispatchers change the same request | none | The second one is told, and nothing is overwritten | passed | Second change refused (HTTP 409: This request was changed by someone else); The first change stands |
| ROV sent to a request (simulated unit) | none | The unit moves towards the caller and can be called back | passed | Moving towards the caller (ROV-001); Coming back |

## Faults and fallbacks

| Scenario | Signals | Expected | Result | What was seen |
|---|---|---|---|---|
| The band goes silent during an alarm | recorded | Lost contact alert after about 30 s | passed | Alert CONCUSSIVE_STASIS (fall p=0.80 @ 24.5 g; immobile 30 s; severe impact (> 6 g or ~1 m drop)); Alert LOST_CONTACT (last seen 48 s ago in CONCUSSIVE_STASIS) |
| The band loses its connection and comes back | injected | It keeps its readings and sends them later: none lost, none twice | passed | 150 s of ordinary readings accepted; Readings pile up in the band (41 frames); The platform knows nothing yet; Alert CARDIAC_ARREST (no beats 10 s with contact, immobile); No gap and no repeat (143 frames in order) |
| Damaged readings from a band | recorded | The bad frame is dropped alone, the good ones are kept | passed | Readings arrive; Noise refused, frame kept; A stolen or wrong key is refused |
| The server is killed and started again | injected | Requests are still there, and the band delivers what it kept | passed | Readings arrive; The band keeps its readings (14 frames); Backlog delivered; The request is still there (SOS-9CBLDD); No reading lost (46 frames in order); 219 s of ordinary readings accepted; Alert CARDIAC_ARREST (no beats 10 s with contact, immobile) |
| The database cannot be written | none | A clear "try again" instead of a lost request; the retry works | passed | The caller is not told it worked (HTTP 503: Database busy or unavailable, retry shortly); The retry is accepted |
| The health models cannot be loaded | recorded | Requests, teams and readings go on; the state is "unknown", not "stable" | passed | Readings are stored; State unknown; Requests still work |
| The control room loses the internet | none | The last weather stays, with its age; everything else goes on | passed | Weather still shown; It says where the values come from and when (open-meteo-saved, 2026-12-23T09:00:00Z, stale: False); A forecast is still made; Teams are still sent (Chennai ROV Beta) |

## Weather and past floods

| Scenario | Signals | Expected | Result | What was seen |
|---|---|---|---|---|
| Today's weather and forecast | none | Live values and a 48 h forecast with a range | passed | Weather loaded; Live, not stored (28.1 °C, observed 2026-12-23T09:00:00Z); 48 hours, each with a low, middle and high value |
| The 2015 flood, at its busiest hour | recorded | Forecast from the records of that day, and rescue routes that avoid flooded roads | passed | Requests are being handled (4 open); At least one route avoids a flooded road (1 of 4 rerouted) |
| The 2021 flood, at its busiest hour | recorded | Forecast from the records of that day, and rescue routes that avoid flooded roads | passed | Requests are being handled (6 open); At least one route avoids a flooded road (6 of 6 rerouted) |
| The 2023 flood, at its busiest hour | recorded | Forecast from the records of that day, and rescue routes that avoid flooded roads | passed | Requests are being handled (7 open); At least one route avoids a flooded road (7 of 7 rerouted) |
