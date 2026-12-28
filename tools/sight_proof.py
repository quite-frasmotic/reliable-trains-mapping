"""What OpenStreetMap contributors have drawn for each landmark, for sights.py, which shows that
it's still standing. Needs the `osmium` package.
"""

import collections

import osmium

STANDING = {"building", "man_made", "tourism", "leisure", "natural", "bridge", "bridge:structure",
            "power", "water", "waterway", "place", "amenity", "attraction", "railway", "highway"}
# Often only a bump in a field, unless people visit it
BURIED = {"archaeological_site", "ruins"}


def is_standing(tags):
    is_buried = tags.get("historic") in BURIED and not {"building", "man_made"} & tags.keys()
    if is_buried:
        return tags.get("tourism") == "attraction"
    return "historic" in tags or bool(STANDING & tags.keys())


def number(text):
    try:
        return float(text.removesuffix("m").strip())
    except ValueError:
        return 0


class Drawing:
    def __init__(self):
        self.is_standing = self.has_outline = self.is_ruin = False
        self.height = 0
        self.ways = set()

    def add(self, thing):
        tags = dict(thing.tags)
        if is_standing(tags):
            self.is_standing = True
            self.has_outline |= not thing.is_node()
        self.is_ruin |= tags.get("ruins", "no") != "no" or tags.get("historic") in BURIED
        self.height = max(self.height, number(tags.get("height", "")))
        if thing.is_way():
            self.ways.add(thing.id)
        elif thing.is_relation():
            self.ways.update(member.ref for member in thing.members
                             if member.type == "w" and member.role != "inner")


def drawings(extract, wanted):
    """By Wikidata ID. Anything that isn't drawn is left out."""
    found = collections.defaultdict(Drawing)
    tagged = osmium.FileProcessor(extract).with_filter(osmium.filter.KeyFilter("wikidata"))
    for thing in tagged:
        if thing.tags["wikidata"] in wanted:
            found[thing.tags["wikidata"]].add(thing)
    return found


def places_of(extract, wanted):
    nodes = osmium.FileProcessor(extract, osmium.osm.NODE).with_filter(
        osmium.filter.IdFilter(wanted))
    return {node.id: (node.lat, node.lon) for node in nodes}


def outlines(extract, drawn):
    """The places along the edge of each drawing, by Wikidata ID."""
    wanted = {way for drawing in drawn.values() for way in drawing.ways}
    ways = osmium.FileProcessor(extract, osmium.osm.WAY).with_filter(
        osmium.filter.IdFilter(wanted))
    nodes = {way.id: [node.ref for node in way.nodes] for way in ways}
    places = places_of(extract, {node for line in nodes.values() for node in line})
    return {item: [places[node] for way in drawing.ways for node in nodes.get(way, ())
                   if node in places] for item, drawing in drawn.items()}
