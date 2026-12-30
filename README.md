# Station maps

Maps of the platforms at every railway station in Great Britain, and the ways to walk between
them. There are also the landmarks that can be seen from each line. They're made from open data
every Monday.

Each station has a file named after its three-letter code, such as
`https://quite-frasmotic.github.io/reliable-trains-mapping/v1/BRI.json`:

- `middle`: the station's latitude and longitude. All other places are in millionths of a degree
  north and east of it, one after another
- `platforms`: each one's `numbers`, where to write them (`labels`), its `shape`, and the `stops`
  where ways reach it. The shape is a line instead of an outline unless `isArea`
- `nodes` and `edges`: the ways to walk. Each edge is a start, an end and a kind: 0 level, 1 steps,
  2 escalator, 3 escalator that goes either way, 4 lift
- `entrances`: nodes, with the main one first

`sights.json` has the landmarks:

- `sights`: each one's `id` on Wikidata, `name`, `note`, English Wikipedia `article` and `place`
- `links`: the line `between` two neighbouring stations, in `metres`, and the `sights` on the way.
  Each is a number in the list above, the `fraction` of the way where it's best seen, how many
  `metres` away it is, and its `side`, unless it changes

`index.json` has a version for each file, which changes when the file does.

`ticket-machines.json`, only in this repository, lists the stations where OpenStreetMap has a
machine that sells train tickets. Others may have one too. It was made on 26 December 2026.

## How landmarks are chosen

Nobody picks them. A landmark has to:

- be a kind that can be seen from a train, with pages in at least 12 languages of Wikipedia, or
  more for common kinds. The rules are in `tools/sight_landmarks.py`
- still be standing on OpenStreetMap
- look larger than the moon, with no hill, wood or building on the way, for most of a kilometre of
  line unless it's close
- be the best one within three kilometres

Mountain passes only count where the train goes through them.

It can still be wrong, such as where trees have grown since the heights were measured.

Something wrong or missing? Correct it on [OpenStreetMap](https://www.openstreetmap.org) or
[Wikidata](https://www.wikidata.org), and it will be here the week after.

## Making them yourself

Get [Great Britain's extract](https://download.geofabrik.de/europe/great-britain.html), then:

```sh
pip install imagecodecs numpy osmium scipy tifffile
python tools/station_maps.py great-britain-latest.osm.pbf stations.json maps
python tools/sights.py great-britain-latest.osm.pbf stations.json heights sights.json
```

The maps take about 10 minutes, 5 GB of memory and 4 GB of disk. The sights take about 10 minutes
too, and download 2 GB of heights the first time.

## Licences

The maps, sights and ticket machines are under the [Open Database Licence][odbl],
© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). `stations.json` comes from
NaPTAN, which contains public sector information licensed under the
[Open Government Licence v3.0][ogl], with a few places from OpenStreetMap.

Landmarks come from Wikidata, which is in the public domain. Whether they're in view is worked out
from modified Copernicus data: © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018,
provided under COPERNICUS by the European Union and ESA; all rights reserved.

[odbl]: https://opendatacommons.org/licenses/odbl/1-0/
[ogl]: https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/
