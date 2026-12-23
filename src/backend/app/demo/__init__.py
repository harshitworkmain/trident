"""Demo laboratory: recorded wearers, injected signals and staged situations, fed through the public API.

`inject.py` changes chosen signals of a recording, `lab.py` is the wearer and caller side (an HTTP client, like a
real band or phone), `scenarios.py` holds the situations with what the platform is expected to do. The console page
(services/demo.py) and the script (tools/demo.py) both use them. Nothing in here ever sets a health state, a
priority or a team: those come back from the platform.
"""
