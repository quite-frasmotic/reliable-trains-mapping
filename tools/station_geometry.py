"""Flat geometry in metres."""

import math

METRES_PER_DEGREE = 111_195
NEAR_EDGE = 0.7


def projector(origin):
    """Turns (latitude, longitude) into metres north and east of the origin."""
    latitude, longitude = origin
    narrowing = math.cos(math.radians(latitude))

    def project(place):
        north = (place[0] - latitude) * METRES_PER_DEGREE
        east = (place[1] - longitude) * METRES_PER_DEGREE * narrowing
        return north, east
    return project


def metres(start, end):
    """Between two nearby (latitude, longitude) places."""
    north = (end[0] - start[0]) * METRES_PER_DEGREE
    east = (end[1] - start[1]) * METRES_PER_DEGREE * math.cos(math.radians(start[0]))
    return math.hypot(north, east)


def sides(line):
    return list(zip(line, line[1:]))


def nearest_on_side(point, side):
    (ax, ay), (bx, by) = side
    length = (bx - ax) ** 2 + (by - ay) ** 2
    if length == 0:
        return side[0]
    along = ((point[0] - ax) * (bx - ax) + (point[1] - ay) * (by - ay)) / length
    along = max(0, min(1, along))
    return ax + along * (bx - ax), ay + along * (by - ay)


def nearest_on_line(point, line):
    return min((nearest_on_side(point, side) for side in sides(line)),
               key=lambda found: math.dist(found, point))


def distance_to_line(point, line):
    return math.dist(point, nearest_on_line(point, line))


def closest_points(side, line):
    """The two points where a straight line and another line come nearest."""
    pairs = [(nearest_on_side(corner, side), corner) for corner in line]
    pairs += [(end, nearest_on_line(end, line)) for end in side]
    return min(pairs, key=lambda pair: math.dist(*pair))


def is_inside(point, ring):
    x, y = point
    inside = False
    for (ax, ay), (bx, by) in sides(ring):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
    return inside


def is_on_area(point, ring):
    return is_inside(point, ring) or distance_to_line(point, ring) < NEAR_EDGE


def turn(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def crosses(first, second):
    (a, b), (c, d) = first, second
    return turn(a, b, c) * turn(a, b, d) < 0 and turn(c, d, a) * turn(c, d, b) < 0


def can_walk_straight(start, end, ring):
    """Whether a straight line between two points on an area stays on it."""
    if any(crosses((start, end), side)
           and distance_to_line(start, side) > NEAR_EDGE and distance_to_line(end, side) > NEAR_EDGE
           for side in sides(ring)):
        return False
    return all(is_on_area(between(start, end, part), ring) for part in (0.25, 0.5, 0.75))


def between(start, end, part):
    return start[0] + (end[0] - start[0]) * part, start[1] + (end[1] - start[1]) * part


def simplified(line, tolerance):
    """The indices of the points to keep (Douglas-Peucker)."""
    if len(line) < 3:
        return list(range(len(line)))
    if line[0] == line[-1]:
        far = max(range(len(line)), key=lambda index: math.dist(line[0], line[index]))
        return simplified_between(line, 0, far, tolerance) + simplified_between(
            line, far, len(line) - 1, tolerance)[1:]
    return simplified_between(line, 0, len(line) - 1, tolerance)


def simplified_between(line, first, last, tolerance):
    if last - first < 2:
        return [first, last] if last > first else [first]
    straight = line[first], line[last]
    offsets = {index: math.dist(line[index], nearest_on_side(line[index], straight))
               for index in range(first + 1, last)}
    worst = max(offsets, key=offsets.get)
    if offsets[worst] <= tolerance:
        return [first, last]
    return (simplified_between(line, first, worst, tolerance)
            + simplified_between(line, worst, last, tolerance)[1:])


def long_axis(line):
    """The direction that a shape is longest in, as a unit vector."""
    pairs = [(a, b) for a in line for b in line]
    a, b = max(pairs, key=lambda pair: math.dist(*pair))
    length = math.dist(a, b) or 1
    return (b[0] - a[0]) / length, (b[1] - a[1]) / length


def middle_chord(ring):
    """Both edges of a platform, straight across from each other, halfway along it."""
    axis = long_axis(ring)
    along = [x * axis[0] + y * axis[1] for x, y in ring]
    middle = (min(along) + max(along)) / 2
    cuts = []
    for (a, b), (start, end) in zip(sides(ring), sides(along)):
        if (start > middle) != (end > middle):
            cuts.append(between(a, b, (middle - start) / (end - start)))
    cuts.sort(key=lambda cut: cut[1] * axis[0] - cut[0] * axis[1])
    gaps = [(math.dist(a, b), a, b) for a, b in zip(cuts[::2], cuts[1::2])]
    _, left, right = max(gaps)
    return left, right
