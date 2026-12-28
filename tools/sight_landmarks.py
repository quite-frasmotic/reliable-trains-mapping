"""Well-known landmarks from Wikidata (CC0), for sights.py. Nothing here names a landmark: the
rules only say which kinds can be seen from a train, and how well known they must be.
"""

import dataclasses
import http.client
import json
import re
import time
import urllib.parse
import urllib.request

QUERIES = "https://query.wikidata.org/sparql"
ITEMS = "https://www.wikidata.org/w/api.php"
AGENT = {"User-Agent": "station-maps/1.0"}
WEST, EAST = -6.4, 1.8
# Bands of latitude, as the server gives up on longer answers
BANDS = (49.8, 51.3, 52, 53, 54.2, 56, 58.8)
ITEMS_PER_REQUEST = 50
TRIES = 4
FEWEST_LANGUAGES = 2
# Wikidata's properties
KIND, HEIGHT, DEMOLISHED, COLLECTION, AREA = "P31", "P2048", "P576", "P195", "P2046"
METRE = "Q11573"
SQUARE_METRES = {"Q25343": 1, "Q712226": 1_000_000, "Q35852": 10_000}
# Its middle says nothing about the view of anything larger
LARGEST_HILLS = 500_000_000
# Pages about it, for it to be looked for from as far away as its kind can be
WELL_KNOWN = 20
NEAREST_REACH = 0.4
# Pages about a ruin that's only a dot on the map, for it to be more than a mound
KNOWN_RUIN = 12


@dataclasses.dataclass(frozen=True)
class Kind:
    """Classes of landmark, with those they include, that are looked for in the same way."""
    classes: tuple
    # How many Wikipedias or sister projects must have a page about it
    languages: int
    # Metres above the ground, unless Wikidata or OpenStreetMap says
    height: int
    # In metres, for the best known. Others have to be closer
    reach: int
    # Metres from its middle to its edge, which mustn't count as being in the way
    radius: int = 70
    # Only a castle with walls has an outline on the map
    needs_outline: bool = False
    # Classes so broadly used that only an exact match counts
    is_exact: bool = False
    # Its height as a share of its distance. The moon's is about 0.009
    smallest: float = 0.0035
    # Its own slopes can be in front of its top
    is_hill: bool = False

    @property
    def is_water(self):
        return self.height == 0 and not self.is_hill


# The first that fits is used
KINDS = [
    Kind(("Q42661374",), 2, 30, 10000),  # hill figures
    Kind(("Q2977", "Q56242250"), 5, 45, 10000),  # cathedrals
    Kind(("Q39715",), 4, 20, 6000),  # lighthouses
    Kind(("Q38720",), 4, 15, 3000),  # windmills
    Kind(("Q202570",), 5, 50, 5000),  # Ferris wheels
    Kind(("Q184356",), 4, 40, 10000),  # radio telescopes
    Kind(("Q23413",), 6, 20, 8000, 110, needs_outline=True),  # castles
    Kind(("Q16560", "Q1343246", "Q16884952"), 9, 15, 3000, 90, needs_outline=True),  # houses
    Kind(("Q160742", "Q44613"), 6, 20, 4000, 90, needs_outline=True),  # abbeys, monasteries
    Kind(("Q483110",), 20, 35, 5000, 170, needs_outline=True),  # stadiums
    Kind(("Q11303",), 9, 100, 12000),  # skyscrapers
    Kind(("Q12518",), 5, 30, 8000),  # other towers
    Kind(("Q159719",), 6, 90, 20000, 300, needs_outline=True),  # power stations
    Kind(("Q12280",), 5, 20, 8000, 100),  # bridges, viaducts
    Kind(("Q16970",), 5, 35, 6000),  # churches
    Kind(("Q4989906", "Q179700", "Q860861"), 4, 15, 5000, is_exact=True),  # monuments
    Kind(("Q18674739",), 15, 30, 6000, 120, needs_outline=True, is_exact=True),  # venues
    Kind(("Q194195",), 9, 40, 4000, 200),  # amusement parks
    Kind(("Q575727",), 6, 20, 1500),  # museum ships
    Kind(("Q1935728",), 9, 4, 1500),  # stone circles
    Kind(("Q11822917",), 2, 10, 3000, 300, needs_outline=True),  # racecourses
    Kind(("Q863454",), 5, 6, 3000, 100),  # piers
    Kind(("Q8502", "Q54050", "Q9381142"), 6, 0, 25000, smallest=0.02, is_hill=True),  # hills
    Kind(("Q23442",), 9, 0, 12000, smallest=0.003, is_hill=True),  # islands
    Kind(("Q23397", "Q131681", "Q39594", "Q47053"), 5, 0, 3000, 200),  # lakes, bays, estuaries
]


@dataclasses.dataclass
class Landmark:
    id: str
    place: tuple
    languages: int
    kind: Kind
    name: str = ""
    note: str = ""
    article: str = ""
    height: float = 0
    # Places along the edge of water
    shore: list = dataclasses.field(default_factory=list)

    @property
    def reach(self):
        """How far away it's worth looking for, in metres."""
        return self.kind.reach * min(1, max(NEAREST_REACH, self.languages / WELL_KNOWN))


def ask(address, question):
    body = urllib.parse.urlencode({**question, "format": "json"}).encode()
    for attempt in range(TRIES):
        try:
            request = urllib.request.Request(address, body, AGENT)
            with urllib.request.urlopen(request, timeout=90) as response:
                return json.load(response)
        except (OSError, ValueError, http.client.HTTPException):
            if attempt == TRIES - 1:
                raise
            time.sleep(20 * (attempt + 1))


def rows(query):
    for row in ask(QUERIES, {"query": query})["results"]["bindings"]:
        yield {name: cell["value"].rsplit("/", 1)[-1] for name, cell in row.items()}


def with_subclasses(kind):
    if kind.is_exact:
        return set(kind.classes)
    wanted = " ".join(f"wd:{name}" for name in kind.classes)
    query = f"SELECT DISTINCT ?c WHERE {{ VALUES ?k {{ {wanted} }} ?c wdt:P279* ?k }}"
    return {row["c"] for row in rows(query)}


def known_places():
    """Everything in and around Great Britain that more than one Wikipedia has a page about."""
    found = {}
    for south, north in zip(BANDS, BANDS[1:]):
        for row in rows(f"""SELECT ?item ?place ?languages ?kind WHERE {{
            SERVICE wikibase:box {{ ?item wdt:P625 ?place .
              bd:serviceParam wikibase:cornerWest "Point({WEST} {south})"^^geo:wktLiteral .
              bd:serviceParam wikibase:cornerEast "Point({EAST} {north})"^^geo:wktLiteral . }}
            ?item wikibase:sitelinks ?languages . FILTER(?languages >= {FEWEST_LANGUAGES})
            ?item wdt:{KIND} ?kind . }}"""):
            if not row["place"].startswith("Point("):
                continue  # On another planet
            longitude, latitude = row["place"][len("Point("):-1].split()
            item = found.setdefault(row["item"], (
                (float(latitude), float(longitude)), int(row["languages"]), set()))
            item[2].add(row["kind"])
    return found


def landmarks():
    members = [(kind, with_subclasses(kind)) for kind in KINDS]
    for item, (place, languages, classes) in sorted(known_places().items()):
        kind = next((kind for kind, names in members if names & classes), None)
        if kind and languages >= kind.languages:
            yield Landmark(item, place, languages, kind)


def values(claims, name):
    return [claim["mainsnak"]["datavalue"]["value"] for claim in claims.get(name, [])
            if "datavalue" in claim["mainsnak"]]


def height(claims, drawing, usual):
    known = [float(value["amount"]) for value in values(claims, HEIGHT)
             if value["unit"].endswith(f"/{METRE}")]
    return max(known, default=0) or max(drawing.height, usual)


def is_too_large(claims):
    sizes = [float(value["amount"]) * SQUARE_METRES.get(value["unit"].rsplit("/", 1)[-1], 0)
             for value in values(claims, AREA)]
    return max(sizes, default=0) > LARGEST_HILLS


def tidied(note):
    note = re.sub(r",?( in)?( the)? (United Kingdom|UK)$", "", note.strip())
    return note[:1].upper() + note[1:]


def label(about):
    """Names that are the same in every language are only saved once."""
    labels = about["labels"]
    return (labels.get("en") or labels.get("mul") or {}).get("value")


def described(found, drawings):
    """Adds names and heights, leaving out what's gone, indoors, or has no English article."""
    found = [landmark for landmark in found if is_drawn(landmark, drawings)]
    for start in range(0, len(found), ITEMS_PER_REQUEST):
        batch = {landmark.id: landmark for landmark in found[start:start + ITEMS_PER_REQUEST]}
        answer = ask(ITEMS, {
            "action": "wbgetentities", "ids": "|".join(batch), "languages": "en|mul",
            "props": "labels|descriptions|claims|sitelinks", "sitefilter": "enwiki"})
        for item, about in answer["entities"].items():
            claims, landmark = about.get("claims", {}), batch[item]
            is_gone = COLLECTION in claims or DEMOLISHED in claims and not landmark.kind.height
            if is_gone or "enwiki" not in about["sitelinks"] or not label(about):
                continue
            if landmark.kind.is_hill and is_too_large(claims):
                continue
            landmark.name = label(about)
            landmark.note = tidied(about["descriptions"].get("en", {}).get("value", ""))
            landmark.article = about["sitelinks"]["enwiki"]["title"]
            if landmark.kind.height:
                landmark.height = height(claims, drawings[item], landmark.kind.height)
            yield landmark


def is_drawn(landmark, drawings):
    if not landmark.kind.height:
        return True
    drawing = drawings.get(landmark.id)
    is_certain = not landmark.kind.needs_outline or landmark.languages >= KNOWN_RUIN
    return bool(drawing and drawing.is_standing and (drawing.has_outline or is_certain))
