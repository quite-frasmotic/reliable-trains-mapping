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
# Pages about it, in different languages, for anything to be worth looking out for
FEWEST_LANGUAGES = 12
# Wikidata's properties
KIND, HEIGHT, DEMOLISHED, COLLECTION, AREA = "P31", "P2048", "P576", "P195", "P2046"
METRE = "Q11573"
SQUARE_METRES = {"Q25343": 1, "Q712226": 1_000_000, "Q35852": 10_000}
# Its middle says nothing about the view of anything larger
LARGEST_HILLS = 500_000_000
# Pages about it, for it to be looked for from as far away as its kind can be
WELL_KNOWN = 20
NEAREST_REACH = 0.4
# Pages about a ruin, or a castle that's only a dot on the map, for it to be more than a mound
KNOWN_RUIN = 20
# Ports and other settlements, which are too spread out to look at
SPREAD_OUT = ("Q44782", "Q486972", "Q245016")
# Anything knocked down since is gone. Before, it may be a ruin that's still there
LATEST_RUIN = 1900


@dataclasses.dataclass(frozen=True)
class Kind:
    """Classes of landmark, with those they include, that are looked for in the same way."""
    classes: tuple
    # Metres above the ground, unless Wikidata or OpenStreetMap says
    height: int
    # In metres, for the best known. Others have to be closer
    reach: int
    # Metres from side to side
    width: int = 40
    # How many Wikipedias or sister projects must have a page about it
    languages: int = FEWEST_LANGUAGES
    # Metres from its middle to its edge, which mustn't count as being in the way
    radius: int = 70
    # Only a castle with walls has an outline on the map
    needs_outline: bool = False
    # Classes so broadly used that only an exact match counts
    is_exact: bool = False
    # Its size as a share of its distance. The moon's is about 0.009
    smallest: float = 0.012
    # Its own slopes can be in front of its top
    is_hill: bool = False
    # The train goes through it, so it's all around
    is_pass: bool = False

    @property
    def is_water(self):
        return self.height == 0 and not self.is_hill and not self.is_pass


# The first that fits is used
KINDS = [
    Kind(("Q42661374",), 30, 10000, 110),  # hill figures
    Kind(("Q2977", "Q56242250"), 45, 10000, 90, 18),  # cathedrals
    Kind(("Q39715",), 20, 6000, 10),  # lighthouses
    Kind(("Q38720",), 15, 3000, 20),  # windmills
    Kind(("Q202570",), 50, 5000, 50),  # Ferris wheels
    Kind(("Q184356",), 40, 10000, 70),  # radio telescopes
    Kind(("Q23413",), 25, 8000, 120, radius=110, needs_outline=True),  # castles
    Kind(("Q16560", "Q1343246", "Q16884952"), 15, 3000, 70, 22, 90,
         needs_outline=True),  # houses
    Kind(("Q160742", "Q44613"), 20, 4000, 70, radius=90, needs_outline=True),  # abbeys
    Kind(("Q483110",), 35, 5000, 200, 40, 170, needs_outline=True),  # stadiums
    Kind(("Q11303",), 100, 12000),  # skyscrapers
    Kind(("Q12518",), 30, 8000, 15),  # other towers
    Kind(("Q159719",), 90, 6000, 200, radius=300, needs_outline=True),  # power stations
    Kind(("Q12280",), 20, 8000, 300, radius=100),  # bridges, viaducts
    Kind(("Q16970",), 35, 6000),  # churches
    Kind(("Q4989906", "Q179700", "Q860861"), 5, 5000, 10, 20, is_exact=True),  # monuments
    Kind(("Q18674739",), 30, 6000, 150, 20, 120, needs_outline=True, is_exact=True),  # venues
    Kind(("Q194195",), 40, 4000, 200, radius=200),  # amusement parks
    Kind(("Q575727",), 20, 1500, 100),  # museum ships
    Kind(("Q1935728",), 4, 1500, 50),  # stone circles
    Kind(("Q863454",), 6, 3000, 300, radius=100),  # piers
    Kind(("Q133056",), 0, 800, languages=4, is_pass=True),  # mountain passes
    Kind(("Q8502", "Q54050", "Q9381142"), 0, 15000, smallest=0.03, is_hill=True),  # hills
    Kind(("Q23442",), 0, 12000, smallest=0.005, is_hill=True),  # islands
    Kind(("Q23397", "Q131681", "Q39594", "Q47053"), 0, 3000, radius=200),  # lakes, bays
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
    """Everything in and around Great Britain that enough Wikipedias have a page about."""
    fewest = min(kind.languages for kind in KINDS)
    found = {}
    for south, north in zip(BANDS, BANDS[1:]):
        for row in rows(f"""SELECT ?item ?place ?languages ?kind WHERE {{
            SERVICE wikibase:box {{ ?item wdt:P625 ?place .
              bd:serviceParam wikibase:cornerWest "Point({WEST} {south})"^^geo:wktLiteral .
              bd:serviceParam wikibase:cornerEast "Point({EAST} {north})"^^geo:wktLiteral . }}
            ?item wikibase:sitelinks ?languages . FILTER(?languages >= {fewest})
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
    spread_out = with_subclasses(Kind(SPREAD_OUT, 0, 0))
    for item, (place, languages, classes) in sorted(known_places().items()):
        kind = next((kind for kind, names in members if names & classes), None)
        if kind and languages >= kind.languages and not classes & spread_out:
            yield Landmark(item, place, languages, kind)


def values(claims, name):
    return [claim["mainsnak"]["datavalue"]["value"] for claim in claims.get(name, [])
            if "datavalue" in claim["mainsnak"]]


def height(claims, drawing, usual):
    known = [float(value["amount"]) for value in values(claims, HEIGHT)
             if value["unit"].endswith(f"/{METRE}")]
    return max(known, default=0) or max(drawing.height, usual)


def is_gone(claims):
    """Whether it's in a museum, or was knocked down in modern times."""
    years = [int(value["time"][:5]) for value in values(claims, DEMOLISHED)]
    return COLLECTION in claims or max(years, default=0) >= LATEST_RUIN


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
            if is_gone(claims) or "enwiki" not in about["sitelinks"] or not label(about):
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
    if not drawing or not drawing.is_standing:
        return False
    is_whole = not drawing.is_ruin and (drawing.has_outline or not landmark.kind.needs_outline)
    return is_whole or landmark.languages >= KNOWN_RUIN
