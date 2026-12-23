# Any wearable, any operating system

TRIDENT works with its own ESP32 band and with watches, bands, straps and oximeters of other makes. A
wearer opens one web page, `/connect`; nothing is installed. Anything else that can send an HTTPS request
can post the same readings (section 4). The band's firmware, endpoint and behaviour are unchanged.

Checked with simulated devices and a simulated Bluetooth sensor in Chrome. **No real watch, strap or Google
account has been connected yet.** Vendor details were read in December 2026 and can change (section 7).

## 1. Connect a device

1. An admin opens **Admin → Register device**, picks **Any other wearable** and gets a private link.
2. The wearer opens the link and presses **Connect by Bluetooth** and **Share my position**.
3. The page has an **SOS** button. It works without any wearable, and an SOS pressed offline is sent as
   soon as there is a connection.

The page must stay open and on the screen, because phones pause pages in the background. The link holds
the device key: whoever has it can send readings and an SOS as that person. **Rotate key** cancels it.

## 2. Which devices work

| Device | Route | What arrives | What it needs |
|---|---|---|---|
| WHOOP | Bluetooth, live | Heart rate | HR Broadcast turned on in the WHOOP app |
| Fitbit Charge 6, Fitbit Air, Fitbit Edge, Pixel Watch 2+ | Bluetooth, live | Heart rate | Heart-rate sharing turned on; one connection at a time |
| Other Fitbits (Versa, Sense, Inspire, Charge 5) | Google Health API, delayed | Heart rate | The setup in section 5, and a sign-in by the wearer |
| Samsung Galaxy Watch | Bluetooth, through a watch app | Heart rate | A third-party Wear OS app, e.g. Heart for Bluetooth. Samsung has no web API and no broadcast of its own |
| Garmin, Polar, Coros, Amazfit, Huawei | Bluetooth, live | Heart rate, on some models beat intervals | The model's "broadcast heart rate" setting |
| Chest straps | Bluetooth, live | Heart rate, beat intervals, on some models skin contact | – |
| Oximeters with the standard Bluetooth service | Bluetooth, live | SpO₂, pulse | Many low-cost models use a private protocol and do not appear |
| Apple Watch | Bluetooth, through an app | Heart rate | A third-party app that broadcasts heart rate, and another device running the page |
| TRIDENT band | Its own endpoint | Everything | As before |

| Browser | Bluetooth | Position and SOS |
|---|---|---|
| Chrome, Edge, Opera, Samsung Internet on Android; Chrome, Edge on Windows, macOS, ChromeOS | yes | yes |
| Chrome on Linux | only with a browser flag | yes |
| Safari and Chrome on iPhone and iPad | no; the free Bluefy browser can | yes |
| Firefox, Safari on a Mac | no | yes |

Browsers allow Bluetooth and position only on `https://` (or `localhost`), so a server used by other
people needs TLS ([DEPLOYMENT.md](DEPLOYMENT.md)).

## 3. What the platform can conclude

The models were trained on wrist movement, beat intervals, skin conductance and skin temperature. A check
runs only while the device sends its inputs; the console lists which are on.

| State | Runs on another wearable when it sends |
|---|---|
| CONCUSSIVE_STASIS (fall, then still) | wrist acceleration |
| CARDIAC_ARREST | wrist acceleration, plus reported skin contact or a verified, irregular heart rate |
| ASPIRATION_HYPOXIA | live SpO₂ |
| CRUSH_ENTRAPMENT | wrist acceleration and a verified heart rate, after 2 minutes |
| HYPOTHERMIA_RISK | live skin temperature, plus water contact or a verified heart rate |
| HEMORRHAGIC_SHOCK, ELEVATED_STRESS | never: they need the band's calibrated skin-conductance sensor |

An irregular heartbeat is also shown as a **notice**, not an alarm, once it has been clear for a minute. This is the only
result a chest strap can give. With wrist movement or an untrusted heart rate the rhythm is shown as unclear.

"Verified" means the HR-trust model passed it. That needs heart rate, beat intervals and wrist
acceleration together.

- **NOT_ASSESSED**: readings arrive but no check can run. This is the state for heart rate alone, so for
  WHOOP, Fitbit and Galaxy Watch through the page. A high or low rate raises no alarm.
- **LIMITED**: at least one check runs and none has fired.
- Neither is STABLE. Both have no risk score and do not open a LOST_CONTACT alert.

A web page cannot read wrist movement from these products. Fall and cardiac checks therefore need the
band, or software on the watch that posts section 4. The models have not been validated on other makes.

## 4. Send readings from your own software

`POST /api/v1/telemetry/open` with the header `X-Device-Key`:

```json
{
  "format": "trident.open/1",
  "session_id": "a1b2",
  "device": {"vendor": "Acme", "model": "Watch 2", "os": "Wear OS", "app": "my-app 1.0", "interval_s": 1},
  "samples": [
    {"type": "heart_rate", "t": 1797960000000, "value": 72, "contact": true},
    {"type": "rr_interval", "t": 1797960000000, "values": [832, 840]},
    {"type": "location", "t": 1797960000000, "lat": 13.01, "lng": 80.24, "accuracy_m": 9}
  ],
  "sos": {"press_id": 1797960000, "active": true}
}
```

| `type` | Fields | Units (first is the default) |
|---|---|---|
| `heart_rate` | `value`, optional `contact` (only if the sensor detects skin) | `bpm` |
| `rr_interval` | `value` or `values`; only measured beats, never 60000 / heart rate | ms |
| `spo2` | `value` | `%` |
| `skin_temperature` | `value` | `degC`, `degF` |
| `acceleration` | `placement: "wrist"`, `hz` (30–200), `values` `[[x, y, z], …]` including gravity; `t` is the first sample | `g`, `m/s2` |
| `water_contact` | `value` true/false | – |
| `pressure` | `value` | `hPa`, `Pa` |
| `eda` | `value` (shown, not assessed) | `uS` |
| `location` | `lat`, `lng`, optional `accuracy_m` | degrees, m |
| `battery` | `value` | percent |

- `t` is epoch milliseconds or ISO 8601 with a time zone. Readings older than 24 h or more than 60 s in the
  future are refused; those older than 10 min are stored but not assessed.
- The server groups readings into 1.5 s steps, `floor(t / 1500)`. A step is stored once per `session_id`, so
  resending is safe, but **send a step only when it is complete**: later readings for it are dropped.
- Limits: 5000 samples and 200 steps per request, 2 MB.
- `interval_s` is how often the device reports. It counts as offline after three intervals, at least 30 s.
- `sos` needs no samples. Use a new `press_id` per press and repeat it until the reply has `sos.received`.
  Cancel with `{"press_id": …, "cancelled": true}`.
- The reply counts `ignored` samples by reason and gives `state`, `checks` and `server_time_ms`.

```bash
curl -X POST https://your.domain/api/v1/telemetry/open -H "X-Device-Key: $KEY" -H "Content-Type: application/json" \
  -d "{\"format\":\"trident.open/1\",\"samples\":[{\"type\":\"heart_rate\",\"t\":$(date +%s)000,\"value\":72}]}"
```

## 5. Google Health setup (free, only for Fitbits that cannot share live)

Google closed the older Fitbit Web API in November 2026; the Google Health API replaces it. Someone on the
team must register the project, because Google ties it to an account:

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the
   **Google Health API**.
2. Set up the OAuth consent screen as **External** and add each wearer's Google account as a test user.
3. Create an OAuth client of type **Web application** with the redirect URI `<TRIDENT_PUBLIC_URL>/connect`.
4. Set `TRIDENT_GOOGLE_CLIENT_ID`, `TRIDENT_GOOGLE_CLIENT_SECRET` and `TRIDENT_PUBLIC_URL`, and restart.

The connect page then shows **Fitbit without live sharing**. The server asks Google for new heart-rate
points every 2 minutes, but they only exist after the Fitbit has synced with its phone; Google states no
delay. While the project is in Google's testing mode a sign-in lasts 7 days, after which the page asks the
wearer to sign in again. An unverified app is limited to 100 users. The server stores the refresh token
encrypted with a key derived from the client secret; changing the secret means signing in again.

## 6. Try it without a device

```bash
python -m src.backend.app.tools.simulate_open --api http://localhost:8000
```

Five simulated wearables (a WHOOP, a chest strap, an oximeter, a watch app and a late Fitbit) play **recordings of
real people** from public datasets, one person after another. They were not made with these products, and the falls
are acted. The watch opens an alert after a recorded fall, and the oximeter when a patient with low oxygen comes up.
`--invented` sends made-up readings instead.

Tests: `tests/ml/test_open_format.py`, `tests/backend/test_open_wearables.py`.

## 7. Sources (read December 2026)

- Web Bluetooth: [implementation status](https://raw.githubusercontent.com/whatwg/bluetooth/main/implementation-status.md), [caniuse](https://caniuse.com/web-bluetooth)
- WHOOP: [developer support](https://developer.whoop.com/docs/developing/support) (its web API has no live heart rate, so it is not used)
- Fitbit and Pixel Watch sharing: [Google Health help](https://support.google.com/googlehealth/answer/14236705)
- Google Health API: [setup](https://developers.google.com/health/setup), [about](https://developers.google.com/health/about)
- Samsung: [Health Data SDK FAQ](https://developer.samsung.com/health/data/faq.html); [Heart for Bluetooth](https://www.appbrain.com/app/heart-for-bluetooth/lukas.the.coder.heartforbluetooth)
- Huawei: [HR data broadcasts](https://consumer.huawei.com/ca/support/content/en-us15827504/); other makes: [Pulsoid's monitor list](https://www.blog.pulsoid.net/monitors)
