"""Saves a map of every station, from OpenStreetMap (© OpenStreetMap contributors, ODbL).

Usage: station_maps.py EXTRACT.osm.pbf STATIONS.json OUTPUT_FOLDER
The extract is Great Britain's, from download.geofabrik.de. It takes about 10 minutes, 5 GB of
memory and 4 GB of disk.
"""

import json
import math
import multiprocessing
import pathlib
import sys
import tempfile

from station_extract import elements_by_station
from station_geometry import projector
from station_site import RAIL_STOP, Site, labels
from station_ways import spot, station_map, thinned

PLATFORMS_FAR_FROM_THEIR_STATION = {"9100LIVSTLL": "LST"}
# In degrees, further than any platform is from its station
NEIGHBOUR = 0.03
# Fewer would mean that the extract is damaged, or that how platforms are drawn has changed
FEWEST_WITH_PLATFORMS = 2500


def saved_form(site, shapes, graph, ways_in):
    order = sorted(graph.neighbours, key=lambda node: (spot(node), len(node), node[2:]))
    index = {node: position for position, node in enumerate(order)}
    edges = sorted((index[start], index[end], kind) for (start, end), kind in graph.edges.items())
    return {
        "platforms": [{
            "numbers": shape.numbers,
            "labels": site.saved(labels(shape, site)),
            "shape": site.saved(thinned(shape.line, 0.4)),
            "isArea": shape.is_area,
            "stops": [index[stop] for stop in shape.stops if stop in index],
        } for shape in shapes],
        "nodes": site.saved(order),
        "edges": [number for edge in edges for number in edge],
        "entrances": [index[node] for node in ways_in if node in index],
    }


class Owners:
    """Finds the station a platform belongs to, which is nearly always the nearest."""

    def __init__(self, places, place):
        self.projects = {code: projector(other) for code, other in places.items()
                         if math.dist(place, other) < NEIGHBOUR}

    def owner(self, about, point):
        for prefix, code in PLATFORMS_FAR_FROM_THEIR_STATION.items():
            if about.get(RAIL_STOP, "").startswith(prefix):
                return code
        return min(self.projects, key=lambda code: math.hypot(*self.projects[code](point)))


def map_of(code, places, elements):
    site = Site(elements, places[code])
    owners = Owners(places, places[code])
    shapes, graph, ways_in = station_map(
        site, lambda about, point: owners.owner(about, site.place(point)) == code)
    if len(shapes) == 1 and not shapes[0].numbers:
        shapes[0].numbers = ["1"]
    return {"middle": places[code], **saved_form(site, shapes, graph, ways_in)}


def save_all(found, places, output):
    with multiprocessing.Pool() as pool:
        jobs = [(code, places, found.get(code, [])) for code in sorted(places)]
        maps = dict(zip(sorted(places), pool.starmap(map_of, jobs, chunksize=8)))
    unknown = [code for code, saved in maps.items() if not saved["platforms"]]
    print(len(maps), "maps. No platforms known at", *unknown)
    if len(maps) - len(unknown) < FEWEST_WITH_PLATFORMS:
        sys.exit("Nothing was saved, as too many have no platforms")
    for code, saved in maps.items():
        text = json.dumps(saved, separators=(",", ":"))
        (output / f"{code}.json").write_text(text, encoding="utf-8")


def main(extract, places_file, output):
    places = json.loads(pathlib.Path(places_file).read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as folder:
        found = elements_by_station(extract, places, pathlib.Path(folder) / "locations")
    save_all(found, places, pathlib.Path(output))


if __name__ == "__main__":
    main(*sys.argv[1:])
