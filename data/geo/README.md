# Road map for rescue routes

`chennai_roads.npz` is made by `python -m src.routing.build` (needs internet; about 1-3 minutes). Rebuild it when roads change.

- Roads and waterways: © OpenStreetMap contributors, Overture Maps Foundation, release 2026-12-16.0, under the
  [ODbL](https://opendatacommons.org/licenses/odbl/). This file is a derived database, so the same licence applies to it.
- `flooded_streets_2015.json`: 2,272 streets volunteers marked as flooded in Chennai, snapshot of 2 December 2015, from
  [osm-in/flood-map](https://github.com/osm-in/flood-map) (MIT; street lines © OpenStreetMap contributors, ODbL). The
  project invites reuse of the data. The marks are anonymous and incomplete. Made and checked by `python -m
  src.routing.check_floods`.
- Terrain: Copernicus DEM GLO-30. © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under
  COPERNICUS by the European Union and ESA; all rights reserved.
