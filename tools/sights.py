"""Saves the landmarks that can be seen from every railway line in Great Britain.

Usage: sights.py EXTRACT.osm.pbf STATIONS.json CACHE_FOLDER OUTPUT.json
The heights are kept in the cache folder for next time. Lines come from OpenStreetMap
(© OpenStreetMap contributors, ODbL), landmarks from Wikidata (CC0) and heights from Copernicus.
Needs the packages in the README.
"""

import dataclasses
import json
import math
import multiprocessing
import pathlib
import sys

import numpy as np
from scipy.spatial import cKDTree

from rail_network import Network
from sight_landmarks import described, landmarks
from sight_proof import drawings, outlines
from sight_view import Points, Surface, crossed, eye_heights, view
from station_geometry import METRES_PER_DEGREE, metres

SPACING = 100
# In points along the line: how long something has to stay in view, by how many metres away it is
LONGEST_GAP = 2
FEWEST_POINTS = ((150, 1), (400, 3), (1500, 4), (math.inf, 8))
# Of two landmarks seen within this many metres of each other, only the better one is kept
CROWDED = 3000
# Of two that are this close together, such as a castle and its chapel, one is enough
NEIGHBOURS = 600
# Metres from the middle of a lake or bay to its farthest shore
LARGEST_LAKE = 20_000
# In metres, so that the nearest of the points where something looks as large is chosen
FARTHEST = 1e9
# Fewer would mean that a source has changed
FEWEST_SIGHTS = 100
MIDDLE = math.cos(math.radians(54))


@dataclasses.dataclass
class Sighting:
    link: int
    along: float
    side: str | None
    distance: float
    look: float
    landmark: object

    @property
    def score(self):
        return math.log(self.landmark.languages) + 0.5 * math.log(self.look)


def spaced(track):
    """Points at even distances along a track, with headings. Leaves out tunnels."""
    line = np.array(track.points)
    lengths = [metres(start, end) for start, end in zip(track.points, track.points[1:])]
    along = np.concatenate([[0], np.cumsum(lengths)])
    if along[-1] < SPACING:
        return np.empty((0, 5))
    wanted = np.arange(SPACING / 2, along[-1], SPACING)
    index = np.clip(np.searchsorted(along, wanted) - 1, 0, len(lengths) - 1)

    def place(distances):
        return [np.interp(distances, along, line[:, axis]) for axis in (0, 1)]
    before, after = place(np.maximum(wanted - 150, 0)), place(wanted + 150)
    north = after[0] - before[0]
    east = (after[1] - before[1]) * np.cos(np.radians(before[0]))
    hidden, sunken = (np.array(flags)[index] & np.array(flags)[index + 1]
                      for flags in (track.hidden, track.sunken))
    table = np.column_stack([*place(wanted), np.degrees(np.arctan2(east, north)), sunken,
                             wanted / along[-1]])
    return table[~hidden]


def fewest_points(distance):
    return next(fewest for reach, fewest in FEWEST_POINTS if distance < reach)


def on_plane(places):
    """Roughly in metres, for finding what's near."""
    return np.asarray(places)[:, :2] * METRES_PER_DEGREE * [1, MIDDLE]


class Lookout:
    """Every point of every line, for finding where each landmark can be seen."""

    def __init__(self, tracks, surface):
        tables = [spaced(track) for track in tracks]
        self.links = np.concatenate([np.full(len(table), number)
                                     for number, table in enumerate(tables)])
        table = np.concatenate(tables)
        self.shares, self.surface = table[:, 4], surface
        self.points = Points(table[:, 0], table[:, 1], table[:, 2], table[:, 3] > 0,
                             eye_heights(surface, table[:, 0], table[:, 1]))
        self.tree = cKDTree(on_plane(table))

    def may_show(self, landmark):
        """Whether it's near a line. The middle of a lake can be much farther than its shore."""
        reach = landmark.reach + (LARGEST_LAKE if landmark.kind.is_water else 0)
        return self.tree.query(on_plane([landmark.place])[0])[0] < reach

    def nearby(self, landmark):
        """The numbers of the points that it might be seen from."""
        places = landmark.shore or [landmark.place]
        found = self.tree.query_ball_point(on_plane(places), landmark.reach * 1.1)
        return np.array(sorted(set().union(*found)), int)

    def sightings(self, landmark):
        near = self.nearby(landmark)
        if not len(near):
            return []
        points = Points(*(getattr(self.points, field.name)[near]
                          for field in dataclasses.fields(Points)))
        looks, lefts, distances = view(landmark, points, self.surface)
        looks[np.isin(self.links[near], self.links[near[crossed(landmark, points)]])] = 0
        return [self.sighting(landmark, near[run], looks[run], lefts[run], distances[run])
                for run in self.runs(near, looks, distances)]

    def runs(self, near, looks, distances):
        """The longest stretch of each line where something stays in view."""
        seen = np.flatnonzero(looks)
        if not len(seen):
            return []
        breaks = np.flatnonzero((np.diff(near[seen]) > LONGEST_GAP)
                                | (np.diff(self.links[near[seen]]) != 0)) + 1
        best = {}
        for run in np.split(seen, breaks):
            link = self.links[near[run[0]]]
            if len(run) > len(best.get(link, ())):
                best[link] = run
        return [run for run in best.values() if len(run) >= fewest_points(distances[run].min())]

    def sighting(self, landmark, points, looks, lefts, distances):
        best = np.argmax(looks - distances / FARTHEST)
        side = "left" if lefts[best] else "right"
        is_one_sided = len(set(lefts.tolist())) == 1 and not landmark.kind.is_pass
        return Sighting(int(self.links[points[best]]), float(self.shares[points[best]]),
                        side if is_one_sided else None,
                        float(distances[best]), float(looks[best]), landmark)


def is_crowded(sighting, other, length):
    return (abs(sighting.along - other.along) * length < CROWDED
            or metres(sighting.landmark.place, other.landmark.place) < NEIGHBOURS)


def uncrowded(sightings, length):
    """The best ones along a line, spread out."""
    kept = []
    for sighting in sorted(sightings, key=lambda sighting: -sighting.score):
        if not any(is_crowded(sighting, other, length) for other in kept):
            kept.append(sighting)
    return sorted(kept, key=lambda sighting: sighting.along)


def best_by_link(sightings, tracks):
    by_link = {}
    for sighting in sightings:
        by_link.setdefault(sighting.link, []).append(sighting)
    return {link: uncrowded(found, tracks[link].length) for link, found in by_link.items()}


def saved_landmark(landmark):
    return {"id": landmark.id, "name": landmark.name, "note": landmark.note,
            "article": landmark.article, "place": landmark.place}


def saved_sighting(sighting, numbers):
    side = {"side": sighting.side} if sighting.side else {}
    return {"sight": numbers[sighting.landmark.id], "fraction": round(sighting.along, 3),
            "metres": round(sighting.distance / 10) * 10, **side}


def saved_form(pairs, tracks, sightings):
    kept = best_by_link(sightings, tracks)
    used = {sighting.landmark.id: sighting.landmark for found in kept.values()
            for sighting in found}
    numbers = {item: number for number, item in enumerate(sorted(used))}
    return {
        "sights": [saved_landmark(used[item]) for item in sorted(used)],
        "links": [{
            "between": pair, "metres": round(track.length),
            "sights": [saved_sighting(sighting, numbers) for sighting in kept.get(link, [])],
        } for link, (pair, track) in enumerate(zip(pairs, tracks))],
    }


def add_shores(listed, drawn, extract):
    water = {landmark.id: drawn[landmark.id] for landmark in listed
             if landmark.kind.is_water and landmark.id in drawn}
    shores = outlines(extract, water)
    for landmark in listed:
        landmark.shore = shores.get(landmark.id, [])


LOOKOUT = None


def sightings_of(landmark):
    return LOOKOUT.sightings(landmark)


def main(extract, stations_file, cache, output):
    global LOOKOUT
    stations = json.loads(pathlib.Path(stations_file).read_text(encoding="utf-8"))
    found = Network(extract, stations).tracks()
    pairs, tracks = sorted(found), [found[pair] for pair in sorted(found)]
    LOOKOUT = Lookout(tracks, Surface(pathlib.Path(cache)))
    listed = [landmark for landmark in landmarks() if LOOKOUT.may_show(landmark)]
    drawn = drawings(extract, {landmark.id for landmark in listed})
    listed = list(described(listed, drawn))
    add_shores(listed, drawn, extract)
    with multiprocessing.get_context("fork").Pool() as pool:
        sightings = sum(pool.map(sightings_of, listed, chunksize=8), [])
    saved = saved_form(pairs, tracks, sightings)
    print(len(pairs), "links.", len(listed), "landmarks nearby.", len(saved["sights"]), "seen")
    if len(saved["sights"]) < FEWEST_SIGHTS:
        sys.exit("Nothing was saved, as too few can be seen")
    text = json.dumps(saved, ensure_ascii=False, separators=(",", ":"))
    pathlib.Path(output).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
