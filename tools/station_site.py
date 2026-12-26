"""What OpenStreetMap has at one station, and its platforms, for station_maps.py."""

import math
import re

from station_geometry import (
    METRES_PER_DEGREE, between, distance_to_line, is_inside, is_on_area, long_axis, middle_chord,
    nearest_on_line, projector)

# Moorgate's platform 6, closed in 2009
OUT_OF_USE = {1356776922}
RAIL_STOP = "gtfs:stop_id:GB-Aubin"
CLOSED_TO_PUBLIC = {"no", "private"}
OPEN_TO_WALKERS = {"yes", "designated", "permissive", "customers"}
OTHER_VEHICLES = ("subway", "light_rail", "tram", "monorail", "bus", "ferry")
NUMBER = re.compile(r"\d{1,2}[a-z]?|[a-f]", re.IGNORECASE)
RANGE = re.compile(r"(\d+)\s*[-–]\s*(\d+)")
FLOOR = re.compile(r"-?\d+(?:\.\d+)?")
FLOOR_SPAN = re.compile(r"(-?\d+)-(-?\d+)")
UNITS_PER_DEGREE = 1_000_000
NEAR_PLATFORM = 8
FAR_APART = 200
BESIDE_PLATFORM_LINE = 2.5


def tags(element):
    return element.get("tags", {})


def floors(about):
    """The floors something is on, or those it's drawn on when it doesn't say."""
    text = about.get("level", "")
    span = FLOOR_SPAN.fullmatch(text)
    if span:
        return frozenset(range(int(span[1]), int(span[2]) + 1))
    if FLOOR.search(text):
        return frozenset(float(floor) for floor in FLOOR.findall(text))
    if about.get("highway") in {"steps", "elevator"}:
        return frozenset()
    if FLOOR.fullmatch(about.get("layer", "")):
        return frozenset([float(about["layer"])])
    return frozenset([float("bridge" in about) - float("tunnel" in about)])


def numbers_in(text):
    span = RANGE.fullmatch(text.strip())
    if span and 0 < int(span[2]) - int(span[1]) < 4:
        return [str(number) for number in range(int(span[1]), int(span[2]) + 1)]
    parts = [part.strip() for part in re.split(r"[;,/&+]|\band\b", text)]
    return [part.upper() for part in parts if NUMBER.fullmatch(part)]


def is_open(about):
    if about.get("foot") in OPEN_TO_WALKERS:
        return True
    return about.get("access") not in CLOSED_TO_PUBLIC and about.get("foot") != "no"


class Site:
    """What OpenStreetMap has near one station, in metres from its middle."""

    def __init__(self, elements, place):
        self.middle = place
        self.project = projector(place)
        self.elements = [element for element in elements if element["id"] not in OUT_OF_USE]
        self.ways = [(tags(way), self.line(way["geometry"])) for way in self.elements
                     if way["type"] == "way" and len(way.get("geometry", [])) > 1]
        self.points = [(tags(node), self.point(node)) for node in self.elements
                       if node["type"] == "node"]
        self.tracks = [(about, line) for about, line in self.ways
                       if about.get("railway") in {"rail", "subway", "light_rail", "tram"}]
        self.walls = [set(ring) for ring in self.buildings()]

    def point(self, node):
        return self.project((node["lat"], node["lon"]))

    def line(self, geometry):
        return [self.point(node) for node in geometry if node]

    def place(self, point):
        north, east = point
        latitude = self.middle[0] + north / METRES_PER_DEGREE
        narrowing = math.cos(math.radians(self.middle[0]))
        return latitude, self.middle[1] + east / METRES_PER_DEGREE / narrowing

    def saved(self, points):
        """Millionths of a degree north and east of the middle, one after another."""
        flat = []
        for point in points:
            for degrees, start in zip(self.place(point[:2]), self.middle):
                flat.append(round((degrees - start) * UNITS_PER_DEGREE))
        return flat

    def shapes(self, is_wanted):
        """The outlines or lines of ways and relations."""
        for about, line in self.ways:
            if is_wanted(about):
                yield about, line
        for relation in self.elements:
            if relation["type"] == "relation" and is_wanted(tags(relation)):
                parts = [self.line(member["geometry"]) for member in relation["members"]
                         if member.get("role") in ("outer", "") and "geometry" in member]
                for ring in joined(parts):
                    yield tags(relation), ring

    def buildings(self):
        return [line for _, line in self.shapes(
            lambda about: about.get("building") == "train_station") if line[0] == line[-1]]


def joined(parts):
    """Rings made from lines that meet end to end."""
    parts = [part for part in parts if len(part) > 1]
    while parts:
        ring = parts.pop()
        while ring[0] != ring[-1]:
            following = next((part for part in parts if ring[-1] in (part[0], part[-1])), None)
            if following is None:
                break
            parts.remove(following)
            ring += following[1:] if following[0] == ring[-1] else following[-2::-1]
        yield ring


class PlatformShape:
    def __init__(self, about, line):
        self.line = line
        self.floors = floors(about)
        self.says_floor = "level" in about
        self.is_area = line[0] == line[-1] and about.get("area") != "no"
        self.left, self.right = middle_chord(line) if self.is_area else line_middle(line)
        self.middle = between(self.left, self.right, 0.5)
        self.numbers = numbers_in(about.get("ref", about.get("local_ref", "")))
        if not self.numbers:
            name = re.sub(r"^.*platforms?\b", "", about.get("name", ""), flags=re.IGNORECASE)
            self.numbers = numbers_in(name)

    def distance(self, point):
        if self.is_area and is_inside(point, self.line):
            return 0
        return distance_to_line(point, self.line)

    def has(self, point):
        if self.is_area:
            return is_on_area(point, self.line)
        return distance_to_line(point, self.line) < BESIDE_PLATFORM_LINE

    def track_distance(self, track):
        return min(distance_to_line(edge, track) for edge in (self.left, self.right))


def line_middle(line):
    axis = long_axis(line)
    along = [x * axis[0] + y * axis[1] for x, y in line]
    halfway = (min(along) + max(along)) / 2
    middle = nearest_on_line((axis[0] * halfway + line[0][0] - axis[0] * along[0],
                              axis[1] * halfway + line[0][1] - axis[1] * along[0]), line)
    return middle, middle


def is_platform(about):
    if about.get("highway") == "bus_stop" or about.get("access") in CLOSED_TO_PUBLIC:
        return False
    if {"disused:railway", "abandoned:railway"} & about.keys():
        return False
    if about.get("railway") != "platform" and about.get("train") != "yes":
        return False
    return "platform" in (about.get("railway"), about.get("public_transport"))


def is_for_trains(shape, about, tracks):
    is_shared = any(about.get(kind) == "yes" for kind in OTHER_VEHICLES)
    if about.get("train") == "yes" and not is_shared or RAIL_STOP in about:
        return True
    if about.get("train") != "yes" and (is_shared or about.get("platform") == "subway"):
        return False
    level = [track for track in tracks if floors(track[0]) & shape.floors] or tracks
    trains, others = (min((shape.track_distance(line) for about, line in level
                           if (about["railway"] == "rail") == wanted), default=math.inf)
                      for wanted in (True, False))
    return trains < others - 1


def platforms(site, belongs_here):
    here = [(shape, about) for about, line in site.shapes(is_platform)
            if belongs_here(about, (shape := PlatformShape(about, line)).middle)]
    found = [shape for shape, about in here if is_for_trains(shape, about, site.tracks)]
    found = found or [shape for shape, _ in here if is_shared(shape, site)]
    add_missing_numbers(found, site)
    found.sort(key=lambda shape: math.hypot(*shape.middle))
    return [shape for index, shape in enumerate(found) if not is_repeat(shape, found[:index])]


def is_shared(shape, site):
    """Whether it may be for trains too, such as at Richmond, where it's drawn as the Tube's."""
    return math.hypot(*shape.middle) < FAR_APART and any(
        shape.track_distance(line) < NEAR_PLATFORM for about, line in site.tracks
        if about["railway"] in {"rail", "subway"})


def is_repeat(shape, nearer):
    """Whether it's from another station, such as a Tube one, with the same numbers."""
    return any(set(shape.numbers) & set(other.numbers)
               and math.dist(shape.middle, other.middle) > FAR_APART for other in nearer)


def platform_edges(site):
    return [(numbers_in(about.get("ref", "")), line) for about, line in site.ways
            if about.get("railway") == "platform_edge"]


def numbered_stops(site):
    return [(numbers_in(about.get("ref", about.get("local_ref", ""))), point)
            for about, point in site.points
            if about.get("public_transport") == "stop_position" and about.get("train") == "yes"]


def add_missing_numbers(shapes, site):
    unnumbered = [shape for shape in shapes if not shape.numbers]
    clues = [(numbers, line[len(line) // 2]) for numbers, line in platform_edges(site)]
    for numbers, point in clues + numbered_stops(site):
        taken = {number for shape in shapes for number in shape.numbers}
        nearest = min(unnumbered, key=lambda shape: shape.distance(point), default=None)
        if nearest and nearest.distance(point) < NEAR_PLATFORM:
            nearest.numbers += [number for number in numbers if number not in taken]


def labels(shape, site):
    """Where to write each number: beside its own track when that's known."""
    if len(shape.numbers) == 1:
        return [shape.middle]
    found = [side_of(shape, number, site) for number in shape.numbers]
    if len(found) == 2 and None in found and any(found):
        known = next(side for side in found if side)
        other = shape.right if known == shape.left else shape.left
        found = [side or other for side in found]
    if None in found or len(set(found)) < len(found):
        return spread(shape)
    return [between(shape.middle, side, 0.6) for side in found]


def side_of(shape, number, site):
    beside = [track for about, track in site.tracks
              if number in numbers_in(about.get("railway:track_ref", ""))]
    beside += [line for numbers, line in platform_edges(site) if number in numbers]
    near = [line for line in beside if shape.track_distance(line) < NEAR_PLATFORM]
    if near:
        return min((shape.left, shape.right),
                   key=lambda side: min(distance_to_line(side, line) for line in near))
    stops = [point for numbers, point in numbered_stops(site)
             if number in numbers and shape.distance(point) < NEAR_PLATFORM]
    if not stops:
        return None
    axis = long_axis(shape.line)
    offset = min(across(axis, shape.middle, stop) for stop in stops)
    return shape.left if (offset > 0) == (across(axis, shape.middle, shape.left) > 0) \
        else shape.right


def across(axis, start, end):
    return (end[1] - start[1]) * axis[0] - (end[0] - start[0]) * axis[1]


def spread(shape):
    axis = long_axis(shape.line)
    gap = 14
    first = -gap * (len(shape.numbers) - 1) / 2
    return [(shape.middle[0] + axis[0] * (first + gap * index),
             shape.middle[1] + axis[1] * (first + gap * index))
            for index in range(len(shape.numbers))]
