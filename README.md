# Station maps

Maps of the platforms at every railway station in Great Britain, and the ways to walk between
them. They're made from [OpenStreetMap](https://www.openstreetmap.org) every Monday.

Each station has a file named after its three-letter code, such as
`https://quite-frasmotic.github.io/station-maps/v1/BRI.json`:

- `middle`: the station's latitude and longitude. All other places are in millionths of a degree
  north and east of it, one after another
- `platforms`: each one's `numbers`, where to write them (`labels`), its `shape`, and the `stops`
  where ways reach it. The shape is a line instead of an outline unless `isArea`
- `nodes` and `edges`: the ways to walk. Each edge is a start, an end and a kind: 0 level, 1 steps,
  2 escalator, 3 escalator that goes either way, 4 lift
- `entrances`: nodes, with the main one first

Something wrong or missing? Correct it on OpenStreetMap, and it will be here the week after.

To make the maps yourself, get
[Great Britain's extract](https://download.geofabrik.de/europe/great-britain.html), then:

```sh
pip install osmium
python tools/station_maps.py great-britain-latest.osm.pbf stations.json maps
```

This takes about 10 minutes, 5 GB of memory and 4 GB of disk.

The maps are under the [Open Database Licence](https://opendatacommons.org/licenses/odbl/1-0/),
© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). `stations.json` comes from
NaPTAN, which contains public sector information licensed under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/),
with a few places from OpenStreetMap.
