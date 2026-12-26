"""The ways to walk around a station, for station_maps.py."""

import heapq
import itertools
import math
from collections import Counter, defaultdict

from station_geometry import (
    can_walk_straight, closest_points, crosses, distance_to_line, is_inside, is_on_area, long_axis,
    nearest_on_side, sides, simplified)
from station_site import floors, is_open, platforms

WALK, STEPS, ESCALATOR, ESCALATOR_BOTH_WAYS, LIFT = range(5)
EITHER_WAY = {WALK, STEPS}
MOVES_BETWEEN_FLOORS = {STEPS, ESCALATOR, ESCALATOR_BOTH_WAYS}
WALKED = {"footway", "corridor", "path", "pedestrian", "cycleway", "living_street", "service",
          "steps", "elevator"}
MAIN_DOOR, STATION_DOOR, SUBWAY_DOOR, OTHER_DOOR = range(4)
NOT_WAYS_IN = {"no", "exit", "service", "emergency"}
CLEAR_OF_PLATFORMS = 70
WIDEST_GAP = 20
WIDEST_GAP_IN_HALL = 30
LONG_WAY_ROUND = 60
SAME_LIFT = 5
DETOUR_ALLOWED = 1.15
SMALLEST_BEND = 0.8


class Graph:
    """Where people can walk. Lifts have a landing for each floor, and a node that joins them."""

    def __init__(self, lifts=()):
        self.edges = {}
        self.neighbours = defaultdict(set)
        self.floors = defaultdict(list)
        self.lifts = dict(lifts)

    def add(self, start, end, kind=WALK):
        if start != end and self.kind(start, end) is None:
            self.edges[start, end] = kind
            self.neighbours[start].add(end)
            self.neighbours[end].add(start)

    def kind(self, start, end):
        return self.edges.get((start, end), self.edges.get((end, start)))

    def add_way(self, about, line):
        on = floors(about)
        nodes = [self.landing(point, on) if point in self.lifts else point for point in line]
        for start, end in sides(nodes):
            self.add_part(about, start, end)
        for node in nodes:
            self.floors[node].append(on)

    def add_part(self, about, start, end):
        moving = about.get("conveying", "no")
        if about.get("highway") != "steps":
            self.add(start, end, LIFT if about.get("highway") == "elevator" else WALK)
        elif moving == "no":
            self.add(start, end, STEPS)
        elif moving == "backward":
            self.add(end, start, ESCALATOR)
        else:
            self.add(start, end, ESCALATOR if moving == "forward" else ESCALATOR_BOTH_WAYS)

    def landing(self, point, on):
        landing = (*point, tuple(sorted(on)))
        self.add(point, landing, LIFT)
        return landing

    def is_on(self, node, wanted):
        if not any(self.floors[node]):
            return len(self.floors[node]) == 1
        return bool(self.floors_of(node) & wanted)

    def floors_of(self, node):
        """The floors a node is probably on, going by the ways that meet there."""
        known = [on for on in self.floors[node] if on]
        if not known:
            return frozenset()
        shared = frozenset.intersection(*known) or frozenset.union(*known)
        if len(shared) > 1:
            shared = shared - self.floors_across(node) or shared
        return shared

    def floors_across(self, node):
        """The floors that the far ends of the stairs at a node are certainly on."""
        across = [frozenset.intersection(*known) for other in self.neighbours[node]
                  if (known := [on for on in self.floors[other] if on])]
        return frozenset().union(*(on for on in across if len(on) == 1))

    def stairs_at(self, node):
        return any(self.kind(node, other) in MOVES_BETWEEN_FLOORS
                   for other in self.neighbours[node])

    def split(self, edge, point):
        kind = self.edges.pop(edge)
        for node, other in (edge, edge[::-1]):
            self.neighbours[node].discard(other)
            self.floors[point] = self.floors[point] or self.floors[node]
        for start, end in ((edge[0], point), (point, edge[1])):
            self.add(start, end, kind)

    def reachable(self, starts):
        seen, waiting = set(starts), list(starts)
        while waiting:
            new = self.neighbours[waiting.pop()] - seen
            seen |= new
            waiting += new
        return seen

    def keep(self, nodes):
        kept = [(ends, kind) for ends, kind in self.edges.items() if set(ends) <= nodes]
        self.edges = {}
        self.neighbours = defaultdict(set)
        for (start, end), kind in kept:
            self.add(start, end, kind)


def spot(node):
    return node[:2]


def is_area(about, line):
    if line[0] != line[-1]:
        return False
    return about.get("area") == "yes" or about.get("indoor") in {"area", "corridor"}


def is_walkable(about):
    is_way = about.get("highway") in WALKED or about.get("indoor") in {"corridor", "area"}
    return is_way and is_open(about) and about.get("railway") != "platform"


def walking_graph(site, shapes):
    walkable = [(about, line) for about, line in site.ways if is_walkable(about)]
    graph = Graph((point, floors(about)) for about, point in site.points
                  if about.get("highway") == "elevator")
    for about, line in walkable:
        if not is_area(about, line):
            graph.add_way(about, line)
    clip(graph, site, shapes)
    link_split_lifts(graph)
    for shape in shapes:
        learn_floor(shape, graph)
    areas = [(line, floors(about)) for about, line in walkable
             if is_area(about, line) and is_near(line[0], outlines(site, shapes))]
    join_all(graph, areas, shapes)
    close_gaps(graph, site, shapes)
    shorten_detours(graph, site, shapes)
    return graph


def close_gaps(graph, site, shapes):
    """Links ways that stop just short of each other, but never across a track."""
    while True:
        main = main_part(graph, shapes)
        apart = [shape for shape in told_apart(shapes) if main.isdisjoint(shape.stops)]
        gaps = [gap for shape in apart for gap in (
            *gaps_to_platform(graph, site, main, shape), *gaps_in_halls(graph, site, main, shape))]
        if not gaps:
            return
        link(graph, min(gaps, key=lambda gap: gap[0]))


def link(graph, gap):
    _, edge, outside, inside, shape = gap
    graph.split(edge, spot(outside))
    graph.add(spot(outside), inside)
    if shape:
        join_platform(graph, shape, [*shape.stops, inside])


def main_part(graph, shapes):
    """The part of the graph with the most platforms."""
    shapes = told_apart(shapes)
    parts = [graph.reachable(shape.stops) for shape in shapes]
    return max(parts, default=set(), key=lambda part: (
        sum(not part.isdisjoint(shape.stops) for shape in shapes), len(part)))


def told_apart(shapes):
    """The platforms with numbers, or all of them when none has any."""
    return [shape for shape in shapes if shape.numbers] or shapes


def shorten_detours(graph, site, shapes):
    """Links ways that stop just short of each other in a hall, when the way round is long."""
    halls = site.buildings()
    for shape in shapes:
        for gap in sorted(gaps_to_platform(graph, site, set(graph.neighbours), shape),
                          key=lambda gap: gap[0]):
            distance, edge, outside, inside, _ = gap
            if edge in graph.edges and any(is_inside(outside, hall) and is_inside(inside, hall)
                                           for hall in halls) \
                    and is_detour(graph, edge, shape.stops, distance):
                link(graph, gap)
                break


def is_detour(graph, edge, stops, gap):
    nearby = shortest_tree(graph, edge[0], max(LONG_WAY_ROUND, gap * 5))
    return nearby.keys().isdisjoint(stops)


def gaps_to_platform(graph, site, main, shape):
    for edge in edges_on(graph, main, shape.floors):
        outside, inside = closest_points([spot(node) for node in edge], shape.line)
        if math.dist(outside, inside) < WIDEST_GAP \
                and is_clear(outside, inside, shape.floors, site):
            yield math.dist(outside, inside), edge, outside, inside, shape


def gaps_in_halls(graph, site, main, shape):
    """From the ways that end inside the station, on the way from a platform."""
    ends = [node for node in graph.reachable(shape.stops) if len(graph.neighbours[node]) == 1
            and any(is_inside(spot(node), hall) for hall in site.buildings())]
    for end in ends:
        for floor in graph.floors_of(end):
            for edge in edges_on(graph, main, {floor}):
                outside = nearest_on_side(spot(end), [spot(node) for node in edge])
                if math.dist(outside, spot(end)) < WIDEST_GAP_IN_HALL \
                        and is_clear(outside, spot(end), {floor}, site):
                    yield math.dist(outside, spot(end)), edge, outside, end, None


def edges_on(graph, nodes, on):
    return [edge for edge, kind in graph.edges.items() if kind == WALK and nodes.issuperset(edge)
            and any(graph.is_on(node, on) for node in edge)]


def is_clear(start, end, on, site):
    return not any(crosses((start, end), side) for about, track in site.tracks
                   if floors(about) & on for side in sides(track))


def link_split_lifts(graph):
    """Some lifts are drawn once for each floor, almost in the same spot."""
    for first, second in itertools.combinations(graph.lifts, 2):
        if math.dist(first, second) < SAME_LIFT and {first, second} <= graph.neighbours.keys() \
                and graph.lifts[first] != graph.lifts[second]:
            graph.add(first, second, LIFT)


def learn_floor(shape, graph):
    """When a platform doesn't say its floor, the stairs that end on it do."""
    if shape.says_floor:
        return
    ends = [node for node in graph.neighbours
            if len(graph.neighbours[node]) == 1 and shape.has(spot(node))]
    landings = Counter(floor for node in ends if graph.stairs_at(node)
                       for floor in graph.floors_of(node))
    if landings:
        shape.floors = frozenset([landings.most_common(1)[0][0]])


def join_all(graph, areas, shapes):
    rings = [*areas, *((shape.line, shape.floors) for shape in shapes if shape.is_area)]
    corners = Counter(point for ring, _ in rings for point in set(ring))
    walk_nodes = list(graph.neighbours)
    walk_nodes += [point for point, uses in corners.items()
                   if uses > 1 and point not in graph.neighbours]
    for ring, on in areas:
        join_area(graph, ring, nodes_on(graph, walk_nodes, ring, on))
    for shape in shapes:
        join_platform(graph, shape, stops_on(graph, walk_nodes, shape))


def outlines(site, shapes):
    halls = [ring for ring in site.buildings()
             if any(is_inside(shape.middle, ring) for shape in shapes)]
    return [thinned(line, 3) for line in [*halls, *(shape.line for shape in shapes)]]


def is_near(point, lines):
    return any(distance_to_line(point, line) < CLEAR_OF_PLATFORMS
               or line[0] == line[-1] and is_inside(point, line) for line in lines)


def clip(graph, site, shapes):
    lines = outlines(site, shapes)
    graph.keep({node for node in graph.neighbours if is_near(spot(node), lines)})


def nodes_on(graph, nodes, ring, on):
    corners = set(ring)
    found = [node for node in nodes if spot(node) not in graph.lifts and (
        node in corners or is_on_area(node, ring) and graph.is_on(node, on))]
    return found + [graph.landing(lift, on) for lift, stops in graph.lifts.items()
                    if lift in graph.neighbours and is_on_area(lift, ring)
                    and (lift in corners or not stops or stops & on)]


def join_area(graph, ring, nodes):
    """Links the ways onto an area by nearly the shortest lines that stay on it."""
    outline = thinned(ring, SMALLEST_BEND)
    area = Graph()
    pairs = itertools.combinations({*nodes, *outline}, 2)
    for start, end in sorted(pairs, key=lambda pair: math.dist(spot(pair[0]), spot(pair[1]))):
        limit = math.dist(spot(start), spot(end)) * DETOUR_ALLOWED
        if end not in shortest_tree(area, start, limit) \
                and can_walk_straight(spot(start), spot(end), outline):
            area.add(start, end)
    for start, end in edges_between(area, nodes):
        graph.add(start, end)


def edges_between(area, nodes):
    """Only the edges that are on the best way between two of the nodes."""
    used = set()
    for start in nodes:
        before = shortest_tree(area, start)
        for node in nodes:
            while before.get(node) is not None:
                used.add((before[node], node))
                node = before[node]
    return used


def shortest_tree(graph, start, limit=math.inf):
    """The node before each one, on the shortest way there from the start."""
    before, waiting = {}, [(0, start, None)]
    order = itertools.count()
    waiting = [(0, next(order), start, None)]
    while waiting:
        distance, _, node, previous = heapq.heappop(waiting)
        if node in before:
            continue
        before[node] = previous
        for other in graph.neighbours[node] - before.keys():
            further = distance + math.dist(spot(node), spot(other))
            if further <= limit:
                heapq.heappush(waiting, (further, next(order), other, node))
    return before


def stops_on(graph, walk_nodes, shape):
    """Where people can step onto a platform."""
    if shape.is_area:
        return nodes_on(graph, walk_nodes, shape.line, shape.floors)
    corners = set(shape.line)
    stops = [node for node in walk_nodes if spot(node) not in graph.lifts and (
        node in corners or shape.has(node) and graph.is_on(node, shape.floors))]
    return stops + [graph.landing(lift, shape.floors) for lift in graph.lifts
                    if lift in graph.neighbours and shape.has(lift)]


def join_platform(graph, shape, stops):
    shape.stops = stops
    if shape.is_area:
        join_area(graph, shape.line, stops)
        return
    axis = long_axis(shape.line)
    along = sorted({*stops, *shape.line},
                   key=lambda node: node[0] * axis[0] + node[1] * axis[1])
    for start, end in sides(along):
        graph.add(start, end)


def thinned(line, tolerance):
    return [line[index] for index in simplified(line, tolerance)]


def entrances(site, graph):
    """The main ones first, then the nearest to the middle of the station."""
    doors = [(rank, point) for about, point in site.points
             if (rank := entrance_rank(about, point, site)) is not None]
    ranks = {point: rank for rank, point in doors}
    known = [node for node in graph.neighbours if node in ranks]
    best = min((ranks[node] for node in known), default=None)
    chosen = [node for node in known if ranks[node] <= max(best, STATION_DOOR)]
    return sorted(chosen, key=lambda node: (ranks[node], math.hypot(*node)))


def entrance_rank(about, point, site):
    """How surely a door is a way into the station, or None when it isn't one."""
    kind = about.get("entrance", "no")
    is_station = about.get("railway") == "train_station_entrance"
    if not is_open(about) or kind in NOT_WAYS_IN and not is_station \
            and about.get("railway") != "subway_entrance":
        return None
    if is_station or any(point in wall for wall in site.walls):
        return MAIN_DOOR if kind == "main" else STATION_DOOR
    if about.get("railway") == "subway_entrance":
        return SUBWAY_DOOR
    return OTHER_DOOR


def straightened(graph, kept):
    """The same graph without the nodes that only bend a way slightly."""
    result = Graph()
    for chain, kind in chains(graph, kept):
        for start, end in sides([chain[index] for index in simplified(
                [spot(node) for node in chain], SMALLEST_BEND)]):
            result.add(start, end, kind)
    return result


def chains(graph, kept):
    """Runs of edges of one kind, between nodes where something else happens."""
    left = dict(graph.edges)
    fixed = {node for node in graph.neighbours if node in kept or not is_bend(graph, node)}
    for ends in [*(ends for ends in graph.edges if fixed & set(ends)), *graph.edges]:
        if ends not in left:
            continue
        kind = left.pop(ends)
        chain = list(ends)
        if chain[0] not in fixed and kind in EITHER_WAY:
            chain.reverse()
        while chain[-1] not in fixed and chain[-1] != chain[0]:
            following, = graph.neighbours[chain[-1]] - {chain[-2]}
            left.pop((chain[-1], following), left.pop((following, chain[-1]), None))
            chain.append(following)
        yield chain, kind


def is_bend(graph, node):
    kinds = {graph.kind(node, other) for other in graph.neighbours[node]}
    return len(graph.neighbours[node]) == 2 and len(kinds) == 1 and kinds <= EITHER_WAY


def station_map(site, belongs_here):
    shapes = platforms(site, belongs_here)
    graph = walking_graph(site, shapes)
    graph.keep(graph.reachable({stop for shape in shapes for stop in shape.stops}))
    main = main_part(graph, shapes)
    ways_in = [node for node in entrances(site, graph) if node in main]
    graph = straightened(graph, {*ways_in, *(stop for shape in shapes for stop in shape.stops)})
    return shapes, graph, ways_in
