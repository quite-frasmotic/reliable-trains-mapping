"""The railway lines between neighbouring stations, from OpenStreetMap, for sights.py. Needs the
`osmium` package.
"""

import collections
import heapq
import math

import osmium

from sight_proof import places_of
from station_geometry import metres

SIDINGS = {"yard", "siding", "spur"}
HIDDEN = {"tunnel": {"yes", "building_passage", "covered"}, "covered": {"yes"}}
SUNKEN = {"cutting": {"yes", "both"}}
# Track this close to a station, in metres, is taken to go through it
STATION_RADIUS = 180
CELL = 0.005
LONGEST_LINK = 150_000


class Track:
    """Part of a line between two stations: its points, and whether each is hidden or sunken."""

    def __init__(self, length, points, hidden, sunken):
        self.length, self.points = length, points
        self.hidden, self.sunken = hidden, sunken


def has(tags, wanted):
    return any(tags.get(key) in values for key, values in wanted.items())


def rail_ways(extract):
    rails = osmium.FileProcessor(extract, osmium.osm.WAY).with_filter(
        osmium.filter.TagFilter(("railway", "rail")))
    for way in rails:
        if way.tags.get("service") not in SIDINGS:
            yield [node.ref for node in way.nodes], has(way.tags, HIDDEN), has(way.tags, SUNKEN)


class Network:
    def __init__(self, extract, stations):
        self.stations = stations
        self.links = collections.defaultdict(dict)
        self.hidden, self.sunken = set(), set()
        ways = list(rail_ways(extract))
        self.points = places_of(extract, {node for nodes, _, _ in ways for node in nodes})
        for way in ways:
            self.add(*way)
        self.owners = self.nodes_at_stations()

    def add(self, nodes, is_hidden, is_sunken):
        nodes = [node for node in nodes if node in self.points]
        for start, end in zip(nodes, nodes[1:]):
            length = metres(self.points[start], self.points[end])
            self.links[start][end] = self.links[end][start] = length
        if is_hidden:
            self.hidden.update(nodes)
        if is_sunken:
            self.sunken.update(nodes)

    def nodes_at_stations(self):
        """The nearest station to each point of track that's at one, and how far away it is."""
        cells = collections.defaultdict(list)
        for code, place in self.stations.items():
            row, column = self.cell(place)
            for north in (-1, 0, 1):
                for east in (-1, 0, 1):
                    cells[row + north, column + east].append(code)
        owners = {}
        for node, point in self.points.items():
            near = [(metres(self.stations[code], point), code) for code in cells[self.cell(point)]]
            if near and min(near)[0] < STATION_RADIUS:
                owners[node] = min(near)
        return owners

    @staticmethod
    def cell(place):
        return math.floor(place[0] / CELL), math.floor(place[1] / CELL)

    def tracks(self):
        """The shortest way between each pair of stations with none between them."""
        own = collections.defaultdict(dict)
        for node, (distance, code) in self.owners.items():
            own[code][node] = distance
        found = {}
        for code in sorted(own):
            for other, (length, nodes) in self.neighbours(code, own[code]).items():
                pair = tuple(sorted((code, other)))
                if pair not in found or length < found[pair].length:
                    found[pair] = self.track(length, nodes if pair[0] == code else nodes[::-1])
        return found

    def neighbours(self, code, starts):
        queue = [(distance, node, None) for node, distance in starts.items()]
        heapq.heapify(queue)
        previous, found = {}, {}
        while queue:
            cost, node, origin = heapq.heappop(queue)
            if node in previous or cost > LONGEST_LINK:
                continue
            previous[node] = origin
            distance, owner = self.owners.get(node, (0, code))
            if owner != code:
                if owner not in found or cost + distance < found[owner][0]:
                    found[owner] = cost + distance, node
                continue
            for neighbour, length in self.links[node].items():
                if neighbour not in previous:
                    heapq.heappush(queue, (cost + length, neighbour, node))
        return {other: (length, self.trace(previous, node))
                for other, (length, node) in found.items()}

    @staticmethod
    def trace(previous, node):
        way = []
        while node is not None:
            way.append(node)
            node = previous[node]
        return way[::-1]

    def track(self, length, nodes):
        return Track(length, [self.points[node] for node in nodes],
                     [node in self.hidden for node in nodes],
                     [node in self.sunken for node in nodes])
