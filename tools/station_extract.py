"""What OpenStreetMap has around every station, from an extract of the whole country, for
station_maps.py. Needs the `osmium` package.
"""

import collections
import math

import osmium

from station_geometry import METRES_PER_DEGREE, projector

RADIUS = 450
CELL = 0.01
PLATFORMS = [("railway", "platform"), ("public_transport", "platform")]
SHAPES = [*PLATFORMS, ("building", "train_station")]
WAYS = [
    *SHAPES, ("railway", "platform_edge"),
    *(("railway", kind) for kind in ("rail", "subway", "light_rail", "tram")),
    *(("highway", kind) for kind in (
        "footway", "steps", "corridor", "elevator", "path", "pedestrian", "cycleway",
        "living_street", "service")),
    *(("indoor", kind) for kind in ("corridor", "area", "room", "level")),
]
POINTS = [
    ("highway", "elevator"), ("public_transport", "stop_position"),
    *(("railway", kind) for kind in (
        "subway_entrance", "train_station_entrance", "stop", "station", "halt")),
]


class Neighbourhoods:
    """Finds the stations within reach of a point."""

    def __init__(self, places):
        self.projects = {code: projector(place) for code, place in places.items()}
        self.cells = collections.defaultdict(set)
        for code, (latitude, longitude) in places.items():
            height = RADIUS / METRES_PER_DEGREE
            width = height / math.cos(math.radians(latitude))
            for north in (-height, 0, height):
                for east in (-width, 0, width):
                    self.cells[self.cell(latitude + north, longitude + east)].add(code)

    @staticmethod
    def cell(latitude, longitude):
        return math.floor(latitude / CELL), math.floor(longitude / CELL)

    def near(self, latitude, longitude):
        codes = self.cells.get(self.cell(latitude, longitude), ())
        return {code for code in codes
                if math.hypot(*self.projects[code]((latitude, longitude))) < RADIUS}


def elements_by_station(extract, places, locations):
    """In the form that Overpass answers in. Points are kept in the `locations` file meanwhile."""
    around = Neighbourhoods(places)
    found = collections.defaultdict(list)
    for way in ways(extract, locations):
        line = [place(node.location) for node in way.nodes if node.location.valid()]
        add({"type": "way", "id": way.id, "tags": dict(way.tags), "geometry": line}, line,
            around, found)
    for relation in shape_relations(extract):
        line = [point for member in relation["members"] for point in member["geometry"]]
        add(relation, line, around, found)
    for node in points(extract):
        spot = place(node.location)
        add({"type": "node", "id": node.id, "tags": dict(node.tags)} | spot, [spot], around, found)
    return found


def add(element, line, around, found):
    for code in set().union(*(around.near(point["lat"], point["lon"]) for point in line)):
        found[code].append(element)


def place(location):
    return {"lat": location.lat, "lon": location.lon}


def ways(extract, locations):
    return osmium.FileProcessor(extract, osmium.osm.NODE | osmium.osm.WAY).with_locations(
        f"sparse_file_array,{locations}").with_filter(
            osmium.filter.EntityFilter(osmium.osm.WAY)).with_filter(osmium.filter.TagFilter(*WAYS))


def shape_relations(extract):
    relations = []
    for relation in osmium.FileProcessor(extract, osmium.osm.RELATION).with_filter(
            osmium.filter.TagFilter(*SHAPES)):
        members = [{"ref": member.ref, "role": member.role} for member in relation.members
                   if member.type == "w"]
        relations.append({"type": "relation", "id": relation.id, "tags": dict(relation.tags),
                          "members": members})
    members = [member for relation in relations for member in relation["members"]]
    lines = outlines(extract, {member["ref"] for member in members})
    for member in members:
        member["geometry"] = lines.get(member["ref"], [])
    return relations


def outlines(extract, numbers):
    """The points of ways that may have no tags of their own."""
    nodes = {way.id: [node.ref for node in way.nodes]
             for way in only(extract, osmium.osm.WAY, numbers)}
    wanted = {node for line in nodes.values() for node in line}
    places = {node.id: place(node.location) for node in only(extract, osmium.osm.NODE, wanted)}
    return {way: [places[node] for node in line if node in places] for way, line in nodes.items()}


def only(extract, kind, numbers):
    return osmium.FileProcessor(extract, kind).with_filter(osmium.filter.IdFilter(numbers))


def points(extract):
    for wanted in (osmium.filter.TagFilter(*POINTS), osmium.filter.KeyFilter("entrance")):
        yield from osmium.FileProcessor(extract, osmium.osm.NODE).with_filter(wanted)
