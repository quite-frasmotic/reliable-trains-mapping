"""What can be seen from the train, going by the Copernicus surface model, for sights.py. It has
the height of the ground, trees and buildings every 30 metres. Needs `numpy`, `scipy` and
`tifffile`.

Contains modified Copernicus data: © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH
2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved.
"""

import dataclasses
import io
import math
import urllib.error
import urllib.request

import numpy as np
import tifffile
from scipy.spatial import cKDTree

from station_geometry import METRES_PER_DEGREE

SOURCE = "https://copernicus-dem-30m.s3.amazonaws.com/{0}/{0}.tif"
TILE = "Copernicus_DSM_COG_10_N{:02d}_00_{}{:03d}_00_DEM"
SOUTH, NORTH, WEST, EAST = 49, 59, -7, 2
ROWS, COLUMNS = 3600, 2400
EARTH_DIAMETER = 12_742_000
# How far light bends over the horizon makes the Earth seem this much flatter
FLATTENING = 0.87

EYE_HEIGHT = 3.5
STEP = 30
# Metres next to the train that are left out, as its own bank would hide everything
NEAR_TRAIN = 60
# Metres from the line within which something is under the train
BESIDE_TRAIN = 25
# A building's lowest height as a share of its distance, however wide it is
LOWEST = 0.0065
# How much of a landmark has to show, from the top down
SHOWN = 0.4
# How far a hill's slopes reach from its middle, for each metre of its height
SLOPE = 1.5
SHORTEST_SLOPE, LONGEST_SLOPE = 300, 2000
# Closer ones don't count as larger, and water counts the same from everywhere
LARGEST = 0.15
WATER_LOOK = 0.012
# Shares of its distance for what can still be seen over the sides of a cutting
OVER_CUTTING = 0.15
# Degrees from straight ahead or behind that a window can't show
BLIND = 25


def downloaded(address):
    """The heights in a tile, or nothing where there's only sea."""
    try:
        with urllib.request.urlopen(address, timeout=300) as response:
            return tifffile.imread(io.BytesIO(response.read()))
    except urllib.error.HTTPError as problem:
        if problem.code == 404:
            return None
        raise


class Surface:
    """Heights in tenths of a metre, for the whole country at once. They're only downloaded once."""

    def __init__(self, folder):
        path = folder / "surface.dat"
        shape = ((NORTH - SOUTH) * ROWS, (EAST - WEST) * COLUMNS)
        if path.exists():
            self.heights = np.memmap(path, np.int16, "r", shape=shape)
            return
        folder.mkdir(parents=True, exist_ok=True)
        unfinished = path.with_suffix(".part")
        self.heights = np.memmap(unfinished, np.int16, "w+", shape=shape)
        for latitude in range(SOUTH, NORTH):
            for longitude in range(WEST, EAST):
                self.add(latitude, longitude)
        self.heights.flush()
        unfinished.rename(path)

    def add(self, latitude, longitude):
        name = TILE.format(latitude, "W" if longitude < 0 else "E", abs(longitude))
        tile = downloaded(SOURCE.format(name))
        if tile is None:
            return
        columns = (np.arange(COLUMNS) * tile.shape[1] / COLUMNS).astype(int)
        top, left = (NORTH - 1 - latitude) * ROWS, (longitude - WEST) * COLUMNS
        self.heights[top:top + ROWS, left:left + COLUMNS] = np.round(tile[:, columns] * 10)

    def cells(self, latitudes, longitudes):
        rows = np.clip(((NORTH - latitudes) * ROWS).astype(int), 1, self.heights.shape[0] - 2)
        columns = np.clip(((longitudes - WEST) * COLUMNS).astype(int), 1,
                          self.heights.shape[1] - 2)
        return rows, columns

    def at(self, latitudes, longitudes):
        return self.heights[self.cells(latitudes, longitudes)] / 10

    def around(self, latitudes, longitudes, reach=1):
        """The heights of every cell in a square around each place."""
        rows, columns = self.cells(latitudes, longitudes)
        moves = range(-reach, reach + 1)
        return np.stack([self.heights[np.clip(rows + north, 0, self.heights.shape[0] - 1),
                                      np.clip(columns + east, 0, self.heights.shape[1] - 1)]
                         for north in moves for east in moves]) / 10


@dataclasses.dataclass
class Points:
    """Places along the lines, with what the train is doing there."""
    latitudes: np.ndarray
    longitudes: np.ndarray
    # Degrees clockwise from north
    headings: np.ndarray
    sunken: np.ndarray
    eyes: np.ndarray


def flat(places, points):
    """Metres east and north from each point to its place."""
    north = (places[:, 0] - points.latitudes) * METRES_PER_DEGREE
    east = (places[:, 1] - points.longitudes) * METRES_PER_DEGREE
    return east * np.cos(np.radians(points.latitudes)), north


def crossed(landmark, points):
    """Where the train is on a landmark, such as a bridge, and so can't see it."""
    if landmark.kind.is_water or landmark.kind.is_pass:
        return np.zeros(len(points.latitudes), bool)
    east, north = flat(np.tile(landmark.place, (len(points.latitudes), 1)), points)
    headings = np.radians(points.headings)
    aside = np.abs(east * np.cos(headings) - north * np.sin(headings))
    return (np.hypot(east, north) < NEAR_TRAIN + STEP) & (aside < BESIDE_TRAIN)


def nearest_parts(landmark, points):
    """Where to look from each point: the nearest shore of water, or else the landmark itself."""
    if not landmark.shore:
        return np.tile(landmark.place, (len(points.latitudes), 1))
    shore = np.array(landmark.shore)
    narrowing = [1, math.cos(math.radians(landmark.place[0]))]
    _, nearest = cKDTree(shore * narrowing).query(
        np.column_stack([points.latitudes, points.longitudes]) * narrowing)
    return shore[nearest]


def eye_heights(surface, latitudes, longitudes):
    """Trees and roofs next to the line would lift the train, so it's near the lowest cell."""
    return np.percentile(surface.around(latitudes, longitudes), 20, axis=0) + EYE_HEIGHT


def view(landmark, points, surface):
    """How large a landmark looks from each point, or 0 where it can't be seen, and whether it's
    on the left."""
    places = nearest_parts(landmark, points)
    east, north = flat(places, points)
    distances = np.maximum(np.hypot(east, north), 1)
    if landmark.kind.is_pass:
        return LARGEST * (distances <= landmark.reach), east < 0, distances
    turns = (np.degrees(np.arctan2(east, north)) - points.headings + 180) % 360 - 180
    top, shown = extent(landmark, surface)
    drop = distances ** 2 / EARTH_DIAMETER * FLATTENING
    if landmark.kind.is_water:
        sizes = np.full(len(distances), WATER_LOOK)
    elif landmark.kind.is_hill:
        sizes = (top - drop - points.eyes) / distances
    else:
        sizes = math.sqrt(landmark.height * landmark.kind.width) / distances
        sizes[landmark.height / distances < LOWEST] = 0
    rises = (top - shown - drop - points.eyes) / distances
    seen = sizes >= (0 if landmark.kind.is_water else landmark.kind.smallest)
    seen &= (np.abs(turns) > BLIND) & (np.abs(turns) < 180 - BLIND)
    seen &= (distances <= landmark.reach) & (distances > BESIDE_TRAIN)
    seen &= ~points.sunken | (rises > OVER_CUTTING)
    for index in np.flatnonzero(seen):
        sight_line = SightLine(points, index, places[index], distances[index], surface)
        seen[index] = sight_line.is_clear(rises[index], landmark.kind)
    return np.minimum(sizes, LARGEST) * seen, turns < 0, distances


def extent(landmark, surface):
    """The height of a landmark's top above the sea, and how far down from it has to show."""
    nearby = surface.around(*(np.array([part]) for part in landmark.place), reach=2)[:, 0]
    if landmark.kind.is_hill:
        return nearby.max(), 0
    if landmark.kind.is_water:
        return nearby.min() + 1, 0
    return np.percentile(nearby, 40) + landmark.height, landmark.height * SHOWN


class SightLine:
    """From one point on the line to a place."""

    def __init__(self, points, index, place, distance, surface):
        self.start = points.latitudes[index], points.longitudes[index]
        self.eye, self.place = points.eyes[index], place
        self.distance, self.surface = distance, surface

    def is_clear(self, rise, kind):
        """Whether nothing on the way is higher than the line. For a hill, that's to the highest
        part of its near side, which is what shows from below."""
        if not kind.is_hill:
            return bool(np.all(self.steepness(NEAR_TRAIN, self.distance - kind.radius) <= rise))
        slope = np.clip(rise * self.distance * SLOPE, SHORTEST_SLOPE, LONGEST_SLOPE)
        edge = max(self.distance - slope, NEAR_TRAIN)
        shown = self.steepness(edge, self.distance).max(initial=rise)
        return bool(np.all(self.steepness(NEAR_TRAIN, edge) <= shown))

    def steepness(self, start, end):
        """How far up someone on the train looks to see the surface between two distances."""
        along = np.arange(start, end, STEP)
        share = along / self.distance
        latitudes = self.start[0] + (self.place[0] - self.start[0]) * share
        longitudes = self.start[1] + (self.place[1] - self.start[1]) * share
        drop = along ** 2 / EARTH_DIAMETER * FLATTENING
        return (self.surface.at(latitudes, longitudes) - drop - self.eye) / along
