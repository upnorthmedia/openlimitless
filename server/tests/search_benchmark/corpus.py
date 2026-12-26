"""A fixed library of English speech. This module never reads a search or a label."""

from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from random import Random
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
RECORDINGS = 3 * 1095
LINE_MS = 5000


def length(number: int) -> int:
    # Trade ten 20-minute sessions for ten two-minute ones and one extra three hours.
    for long in (0, 900, 2700):
        if number == long:
            return 2400
        if long < number <= long + 10:
            return 24
    return 240


def started(number: int) -> datetime:
    day, session = divmod(number, 3)
    return datetime(2021, 1, 1, 7, tzinfo=ZoneInfo("America/Chicago")) + timedelta(
        days=day, hours=5 * session
    )


def fingerprint(number: int, lines: list[str]) -> bytes:
    return f"{number}:{started(number).isoformat()}\n".encode() + ("\n".join(lines) + "\n").encode()


def excerpts() -> dict[int, dict[int, str]]:
    edits = defaultdict(dict)
    for row in (ROOT / "speech.txt").read_text().splitlines():
        if row and not row.startswith("#"):
            slot, offset, said = row.split(" ", 2)
            number = int(slot)
            for i, line in enumerate(said.split("|"), int(offset)):
                if not 0 <= number < RECORDINGS or not 0 <= i < length(number) or i in edits[number]:
                    raise ValueError(row)
                edits[number][i] = line
    return edits


# Each department keeps its own supplies. The conversations recur with different
# details, not with random identifiers that would make them easy to tell apart.
DEPARTMENTS = [
    ("print room", "blotting paper,brayers,linoleum blocks,inking rollers,folios,proofs,type trays,woodcuts"),
    ("weaving shed", "bobbins,shuttles,flax bundles,reed mats,heddles,spindles,wool samples,winding reels"),
    ("infirmary", "bandages,thermometers,splints,compresses,cotton swabs,crutches,gauze rolls,ice packs"),
    ("map room", "atlases,compasses,dividers,sextants,contour maps,globes,protractors,star charts"),
    ("costume loft", "petticoats,epaulets,sashes,shawls,aprons,buckles,waistcoats,satin ribbons"),
    ("music room", "tuning forks,cymbals,metronomes,drumsticks,oboes,scores,music stands,trombones"),
    ("potting shed", "seed trays,trowels,bamboo stakes,germination kits,bulbs,watering cans,rakes,pots"),
    ("workroom", "chisels,levels,planes,rasps,calipers,files,mallets,vises,gouges,clamps,drill bits"),
    ("kitchen", "colanders,ladles,kettles,rolling pins,sieves,trivets,skillets,tea towels,whisks"),
    ("boat shed", "life jackets,paddles,rowlocks,buoys,mooring lines,dry bags,bailers,anchors"),
    ("laboratory", "beakers,pipettes,microscopes,glass slides,flasks,specimen jars,magnets,balances"),
    ("projection booth", "reels,lenses,filters,light meters,tripods,extension cords,splicers,projectors"),
    ("gymnasium", "beanbags,cones,batons,stopwatches,jump ropes,hoops,foam balls,relay flags"),
    ("excavation tent", "brushes,measuring tapes,crates,field guides,notebooks,oilcloths,sample bags"),
    ("reception hall", "programs,table runners,collapsible stools,name tags,paper cups,placards,clipboards"),
    ("repair bench", "gaskets,washers,cotter pins,sprockets,bearings,sockets,wrenches,springs"),
]
PLACES = [
    "at the side door",
    "in the corner by the radiator",
    "under the folding table",
    "out in the corridor",
    "on the trolley",
    "behind the red screen",
    "next to the glass case",
    "by the freight lift",
    "beside the paper recycling bin",
    "near the loading dock",
    "right inside the entrance",
    "by the lockers",
]
TIMES = [
    "after lunch",
    "during the break",
    "at the end of the day",
    "first thing in the morning",
    "after work",
    "before the tour",
    "once the rain stops",
    "when the bus leaves",
    "before we close",
    "around noon",
]
REQUESTS = [
    "Could you return the {} to the {}?",
    "Do we have any spare {} in the {}?",
    "Has anyone seen the {} from the {}?",
    "I need to borrow the {} from the {}.",
    "Did you leave the {} in the {} again?",
    "Are they still using those {} in the {}?",
]
EXCHANGES = [
    ("I left them {} for the next group.", "Will you have time to check {}?"),
    ("Someone put them {} in a hurry.", "Could you bring them over {}?"),
    ("They used to keep them {}.", "Let's have another look {}."),
    ("Try looking {} where we found them last time.", "Can you show me the place {}?"),
    ("I saw a box of them {} earlier.", "Could we get a count {}?"),
]
ANSWERS = [
    "Sure, just let me finish this paperwork first.",
    "We might have to wait until the visitors leave.",
    "Of course, if you're still going to be around.",
    "I can do that if someone covers for me.",
    "It depends on how long this meeting goes on.",
    "That's fine, I'll be here until six anyway.",
    "I can probably get to it a little sooner.",
    "No, I'm due back in town by then.",
]


OUTINGS = [
    ("hiking", "the limestone gorge", "a detour around a rockslide"),
    ("shopping", "the covered market", "a stall selling candied ginger"),
    ("cycling", "the old towpath", "a puncture on the gravel section"),
    ("skating", "the indoor rink", "a beginners class for adults"),
    ("canoeing", "the reservoir", "a pair of otters on the bank"),
    ("swimming", "the tidal pool", "a warning about jellyfish"),
    ("climbing", "the sandstone cliffs", "a nest of peregrine falcons"),
    ("dancing", "the community hall", "a quartet playing acoustic instruments"),
    ("camping", "the pine forest", "a temporary ban on open fires"),
    ("running", "the lakeside path", "a charity race in progress"),
    ("walking", "the botanical gardens", "a display of carnivorous plants"),
    ("fishing", "the estuary", "a flock of migrating geese"),
]
MEALS = [
    "dumplings",
    "chowder",
    "croissants",
    "roasted squash",
    "sourdough toast",
    "buckwheat pancakes",
    "mushroom risotto",
    "lemon sorbet",
    "pickled herring",
    "spiced lentils",
    "gingerbread",
    "chestnut soup",
]


def library() -> Iterator[tuple[int, list[str]]]:
    edits = excerpts()
    rng = Random(43107)
    for number in range(RECORDINGS):
        lines = []
        for _ in range(length(number) // 4):
            if rng.randrange(3) == 0:
                activity, place, detail = rng.choice(OUTINGS)
                lines.extend(
                    (
                        f"Did you end up going {activity} {rng.choice(TIMES)}?",
                        f"We went to {place} and found {detail}.",
                        "Did you stay for something to eat afterward?",
                        f"We shared some {rng.choice(MEALS)} on the way home.",
                    )
                )
                continue
            room, objects = rng.choice(DEPARTMENTS)
            request = rng.choice(REQUESTS).format(rng.choice(objects.split(",")), room)
            reply, follow = rng.choice(EXCHANGES)
            lines.extend(
                (
                    request,
                    reply.format(rng.choice(PLACES)),
                    follow.format(rng.choice(TIMES)),
                    rng.choice(ANSWERS),
                )
            )
        for idx, text in edits[number].items():
            lines[idx] = text
        yield number, lines
