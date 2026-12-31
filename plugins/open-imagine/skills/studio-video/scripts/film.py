#!/usr/bin/env python3
"""Make a film from one plan: a 3D stage, a photo for every camera, several takes of every shot, and contact sheets.

    film.py start FOLDER "Title" [--server URL]     a new project with an example plan and an example scene
    film.py cast  PROJECT [NAME ...]                 a portrait of everybody in the plan who has none
    film.py stage PROJECT [SHOT ...] [--quick]       play the scene files in Blender: guide clips, stills, a map, pages
    film.py photo PROJECT [SHOT ...] [--again]       turn each camera's 3D still into a photo with the real cast
    film.py photo PROJECT SHOT --mend "The sign is lit."   one small change; --own PICTURE takes a picture you repaired
    film.py sound PROJECT [SOUND ...] [--again]      the voices, the music and the ambience of the plan
    film.py shoot PROJECT [SHOT ...] [--takes 1]     film each camera with H3: its photo, its guide, the cast
    film.py shoot PROJECT SHOT --own CLIP            take a clip you finished yourself, such as one with a page on its monitor
    film.py sheet PROJECT [SHOT ...] [--close]       one contact sheet per shot, every take under its guide
    film.py cut   PROJECT [--size 1920x1080]         play 07-edit/cut.json into 07-edit/edit.json and a film in 08-exports
    film.py words PROJECT [SHOT ...]                 print the prompts and send nothing

PROJECT is project.json. The plan is 00-brief/plan.json, the scene files are work/stage/<scene>.py. The first `cut` writes
07-edit/cut.json from the plan: which take, from which second, how long. Change that list and cut again.
Every step skips what exists, so a command that stopped can run again. --again makes a new version beside the old one.
"""

import argparse
import fcntl
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path

import cut as cutter
import live
import music_map
import production_runner as runner
import review
import same_frame
import signals

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE.parent / "assets" / "example-film"
PLAN, STAGE, STEPS = "00-brief/plan.json", "work/stage", "work/photo"
LIST, EDIT, OURS = live.LIST, live.CUT, live.OURS
PLANNED = "work/edit/shots.json"  # what this script wrote last about each shot, to see what the producer changed since
SHOTS_ON_A_PAGE = 12
PICTURES, VIDEOS = "qwen_image_2_1_turbo", "minimax_h3_flash"
VOICES, MUSIC = "drama_3", "ace_music_v1_flash"
SOUNDS = {
    "say": "dialogue",
    "music": "music",
    "ambience": "ambience",
    "signal": "effect",
}  # what a sound of the plan is, by the word that describes it
BED = (512, 288)  # the picture of an ambience clip is thrown away, so it is small
SIZES = {"16:9": (1280, 704), "9:16": (704, 1280), "1:1": (512, 512)}
PAINTED = {
    "16:9": (1280, 720),
    "9:16": (720, 1280),
    "1:1": (1024, 1024),
}  # the video model crops its opening picture to fit
DRAFTS = {"16:9": (1024, 576), "9:16": (576, 1024), "1:1": (512, 512)}
WHEN = ("first", "middle", "last")
LEVELS = ["the top of the head", "the neck", "the chest", "the hips", "the knees", "the feet"]
WORN = [("hair", 0, 0), ("wears", 0, 1), ("top", 1, 3), ("apron", 1, 4), ("bottom", 3, 5), ("shoes", 5, 5)]
CUT_BELOW = {
    "the top of the head": "the chin",
    "the neck": "the chest",
    "the chest": "the waist",
    "the hips": "the thighs",
    "the knees": "the shins",
}
CUT_ABOVE = {
    "the neck": "the mouth",
    "the chest": "the shoulders",
    "the hips": "the waist",
    "the knees": "the thighs",
    "the feet": "the shins",
}
SHOT_SIZES = {
    "the chin": "An extreme close shot",
    "the chest": "A close shot",
    "the waist": "A medium close shot",
    "the thighs": "A medium shot",
}
SHOT_SIZES |= {"the shins": "A medium full shot"}
FEWEST, STEP, MOST = 73, 17, 345  # the frame counts H3 makes
FPS = 24
SPARE = 0.5  # seconds an insert is filmed longer than its place in the film, so there is a best part to choose
OVERLAP = 2  # seconds of crossfade between two copies of an ambience
UNEVEN = 9  # dB between the loud and the quiet part of a bed that somebody will notice
ON_THE_BEAT = 0.06  # seconds. A cut that lies nearer to a beat looks exactly on it
BLENDERS = 2  # at once; one uses about 1 GB and the machine has other work
MOMENTS = 6  # of each guide on the pages of the stage
GUIDES_ON_A_PAGE = 10
# Where the name of a thing ends: "blue hills along the coast" are hills.
PLACED = r" (?:with|that|of|in|on|across|along|at|over|above|under|behind|beside|around|to|from|by|between|and) "
# Words that name more than one thing, or no thing at all.
TOO_COMMON = {"front", "fronts", "wall", "floor", "street", "door", "night", "day", "light", "lights"}
TURNS = Path(tempfile.gettempdir())  # every run on this computer finds the same place
QUIET = 60  # seconds without a word from a job before its run counts as stopped
# What a viewer sees of a head that is bent.
BENT = {
    "bent down": "The chin is down near the chest and the face points at the ground: we look at the hair on top of the head, and the lowered eyelids hide the eyes.",
    "raised": "The chin is up and the face points above the camera: we look at the throat and the jaw from below, and the eyes look up.",
}
SMALL_HEAD = 0.12  # of the height of the frame. Below it nobody sees which way a face points
OWN_PHOTO = 1536  # pixels of the longer side of a picture that the producer gave
OF_ONE_AGE = ("marks", "likeness")  # the plan's words that describe the skin and the hair somebody has now
SKIN_OF_AN_AGE = (  # until this age
    (14, "A small child's round soft face, smooth skin, a small nose, no beard, a thin neck and narrow shoulders"),
    (40, "Smooth firm skin without a wrinkle, a full soft face, a smooth neck and dark eyebrows"),
    (60, "Firm skin with the first fine lines around the eyes and the mouth"),
    (200, "Deep wrinkles, loose skin at the cheeks and the neck, age spots, thin hair and tired eyelids"),
)
PROFILES = {"in profile, faces frame right": "side-right", "in profile, faces frame left": "side-left"}
# What the letters of a line tell about its language. Kana comes before the Chinese characters that Japanese uses too.
LETTERS = (("Japanese", "[\u3040-\u30ff]"), ("Korean", "[\uac00-\ud7af]"), ("Chinese", "[\u4e00-\u9fff]"))


# ---- the plan


def facts_of(cast, name):
    """What the plan says about somebody. Who is in the film twice brings along what the second entry leaves out, but
    nobody takes the wrinkles along to another age."""
    own, first = cast[name], cast.get(cast[name].get("same_as"), {})
    another_age = own.get("is", first.get("is")) != first.get("is")
    kept = {key: value for key, value in first.items() if not (another_age and key in OF_ONE_AGE)}
    return kept | own


class Film:
    def __init__(self, project):
        self.project = project.resolve()
        self.root = self.project.parent
        self.plan = json.loads((self.root / PLAN).read_text())
        self.cast = {name: facts_of(self.plan["cast"], name) for name in self.plan["cast"]}
        for name, own in ((name, one["own_photo"]) for name, one in self.cast.items() if one.get("own_photo")):
            if not (self.root / own).is_file():
                raise SystemExit(f"{name} has the own_photo {own}, and the production folder has no such file")

    @property
    def data(self):
        return json.loads(self.project.read_text())

    def shots(self, wanted=()):
        unknown = set(wanted) - self.plan["shots"].keys()
        if unknown:
            raise SystemExit(f"The plan has no shot {', '.join(sorted(unknown))}")
        return list(wanted) or list(self.plan["shots"])

    def shot(self, shot):
        return self.plan["shots"][shot]

    def scene(self, shot):
        return self.plan["scenes"][self.shot(shot)["scene"]]

    def place_name(self, shot):
        """One scene has many places: one camera looks in from the street, one looks out."""
        return self.shot(shot).get("place") or self.scene(shot)["place"]

    def place(self, shot):
        """What this camera looks at and its light."""
        plan, name = self.shot(shot), self.place_name(shot)
        place = {"light": self.scene(shot).get("light", "")} | self.plan.get("places", {}).get(name, {"is": name})
        return place | {key: plan[key] for key in ("light",) if key in plan}

    def seen_things(self, shot):
        """The things of the set in the first picture of a shot."""
        return {thing["name"] for thing in self.sees(shot)["first"]["things"]}

    def starts_from_another(self, shot):
        """Whether this photo is made from another shot's photo, so that one has to come first."""
        return any(one in self.plan["shots"] for one in self.shot(shot).get("photo_from", []))

    def beyond(self, shot):
        """The things of the set that this camera does not see, as far as the other cameras are staged."""
        scene = self.shot(shot)["scene"]
        others = [one for one in self.ready("sees.json") if self.shot(one)["scene"] == scene]
        return set().union(*map(self.seen_things, others)) - self.seen_things(shot)

    def staged(self, shot):
        """Whether the 3D stage films this shot. An insert, such as a close-up of a pot, needs no stage."""
        return self.shot(shot).get("stage", True)

    def ready(self, file):
        """The shots of the plan for which the stage has made this file."""
        return [one for one in self.plan["shots"] if self.staged(one) and (self.folder(one) / file).is_file()]

    def still(self, shot):
        """The 3D frame that a photo starts from, or None: an insert has none."""
        path = self.folder(shot) / "first.png"
        return path if self.staged(shot) and path.exists() else None

    def guided(self, shot):
        """Whether the video model gets the 3D clip too. A close face plays better without it: "guide": false."""
        return self.staged(shot) and self.shot(shot).get("guide", True)

    def folder(self, shot):
        return self.root / STAGE / shot

    def sees(self, shot):
        path = self.folder(shot) / "sees.json"
        if not path.is_file():
            raise SystemExit(f"{shot} is not staged yet. Run `film.py stage` first.")
        facts, (wide, high) = json.loads(path.read_text()), self.size()
        across, up = facts.get("size", (wide, high))
        if across * high != up * wide:
            raise SystemExit(
                f"{shot} is staged in another shape than the {self.format} of the plan. Run `film.py stage` again."
            )
        return facts

    def frames(self, shot):
        """How long the model films. The stage says it, and an insert gets its place in the film and a little more."""
        if self.staged(shot):
            return self.sees(shot)["frames"]
        seconds = self.shot(shot).get("clip_seconds", planned_seconds(self, shot) + SPARE)
        steps = max(0, math.ceil((seconds * FPS - FEWEST) / STEP))
        return min(MOST, FEWEST + STEP * steps)

    @property
    def format(self):
        return self.plan.get("format", "16:9")

    def size(self, draft=False):
        return (DRAFTS if draft else SIZES)[self.format]

    def chosen(self, name, field):
        asset = next((one for one in self.data["assets"] if one["id"] == name), None)
        return review.selected(asset).get(field) if asset else None

    def portrait(self, name, faces=""):
        """The selected picture of a person, an animal or a thing. A head in profile gets the picture from its own side."""
        front, side = self.chosen(name, "image"), PROFILES.get(faces)
        path = f"{Path(front).parent}/{side}.png" if front and side else None
        return path if path and (self.root / path).exists() else front

    def sound(self, name):
        """The selected recording of a sound of the plan. A path stays a path."""
        return self.chosen(name, "audio") or name

    def versions(self, owner):
        nodes = self.data["shots"] + self.data["assets"]
        return next((node["versions"] for node in nodes if node["id"] == owner), [])

    def photo(self, shot):
        """The picture this shot starts on: the newest one, or the one the producer chose in the editor."""
        node = next((one for one in self.data["shots"] if one["id"] == shot), {})
        return node.get("start_picture")

    def clips(self, shot):
        return [
            one["video"] for one in self.versions(shot) if one.get("video") and one.get("render_status") == "complete"
        ]

    def next_version(self, owner, *homes):
        """The first version name that no folder and no record uses, not even a run that was interrupted."""
        names = [one["id"] for one in self.versions(owner)]
        names += [path.name for home in homes if (self.root / home).is_dir() for path in (self.root / home).iterdir()]
        numbers = [int(found[1]) for name in names if (found := re.match(r"v(\d+)", name))]
        return f"v{max(numbers, default=0) + 1:03}"

    def version_of_photo(self, shot):
        """A photo and the takes of a shot count together, so take v004 never starts on photo v005 by mistake."""
        return self.next_version(shot, f"05-board/{shot}", f"06-shots/{shot}", f"{STEPS}/{shot}")

    def fits(self, picture):
        """Whether a picture has the shape of the film. The photo of a shot that is still to come has it."""
        from PIL import Image

        if not picture:
            return True
        with Image.open(self.root / picture) as whole:
            return abs(whole.width / whole.height - self.size()[0] / self.size()[1]) < 0.1


def planned_seconds(film, shot):
    return film.shot(shot).get("seconds", 2.5)


def register(film):
    """Give every shot of the plan its place in project.json, in the order of the film. What the producer changed there
    stays, and this script says so."""
    before = json.loads((film.root / PLANNED).read_text()) if (film.root / PLANNED).is_file() else {}
    facts = {shot: planned_facts(film, shot) for shot in film.plan["shots"]}

    def change(data):
        known, start, ordered = {one["id"]: one for one in data["shots"]}, 0.0, []
        for shot, plan in facts.items():
            node = known.pop(shot, None) or {"id": shot, "selected": None, "versions": []}
            node |= {
                key: value for key, value in plan.items() if key not in producers_words(node, before.get(shot, {}))
            }
            node["start"] = round(start, 3)
            start += node["duration"]
            ordered.append(node)
        for node in known.values():
            if node.get("added_by") != "editor":
                node["start"] = round(start, 3)
                start += node["duration"]
        data["shots"] = [*ordered, *known.values()]
        data["settings"]["aspect_ratio"] = film.format
        return data

    data = review.update(film.project, change, review.validate)
    write(film.root / PLANNED, facts)
    for node in data["shots"]:
        for key, value in facts.get(node["id"], {}).items():
            if plain_numbers(node[key]) != plain_numbers(value):
                print(
                    f"{node['id']}: the producer changed the {key} to {told_words(node[key])}. It stays. Put it into the plan too."
                )


def planned_facts(film, shot):
    """What the plan says about a shot, in the fields of the editor."""
    facts = {"duration": planned_seconds(film, shot), "purpose": film.shot(shot).get("why", "")}
    return facts | {"dialogue": spoken_line(film, shot)}


def producers_words(node, before):
    """The fields that somebody changed since this script wrote them, or that it never wrote."""
    return {
        key
        for key in ("duration", "purpose", "dialogue")
        if node.get(key) and plain_numbers(node[key]) != before.get(key)
    }


def told_words(value):
    return ", ".join(line["line"] for line in value) if isinstance(value, list) else value


def spoken_line(film, shot):
    """The line of a shot as the editor keeps it. Once a take speaks it, the recording is quiet and nobody hears it twice."""
    line = film.shot(shot).get("say")
    if not line:
        return []
    facts = {
        "speaker": film.cast[line["who"]].get("name", line["who"]),
        "line": line["line"],
        "at": line.get("at", 0),
        "in_clip": bool(film.clips(shot)) and line["who"] in in_shot(film, shot),
        "direction": line.get("how", ""),
    }
    voice = film.sound(line.get("voice", ""))
    return [facts | ({"audio": voice} if (film.root / voice).is_file() else {})]


def start(args):
    """A new project folder that already runs from the first step to the last."""
    root = args.folder.expanduser().resolve()
    if root.exists():
        raise SystemExit(f"{root} exists")
    (root / LIST).parent.mkdir(parents=True)
    for name, home in (("plan.json", PLAN), ("umbrella.py", f"{STAGE}/umbrella.py")):
        (root / home).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(EXAMPLE / name, root / home)
    settings = {"api_base": args.server or "http://127.0.0.1:8765"}
    facts = {
        "schema_version": 1,
        "id": root.name,
        "revision": 1,
        "title": args.title,
        "brief": "",
        "settings": settings,
    }
    review.write_atomic(
        root / "project.json", facts | {"status": "new", "blockers": [], "assets": [], "shots": [], "history": []}
    )
    print(root / "project.json")


# ---- jobs


@contextmanager
def turn(server, work=True):
    """The server for one batch of pictures or sounds, or for one take, also between two films on this computer.
    A picture between two takes costs nothing extra, but after a voice or a song the next take needs 80 s more. Who waits
    keeps the door shut behind them, so a long run of takes lets a whole batch in after the take it films, and a run that
    stops frees both."""
    if not work:
        yield
        return
    place = TURNS / re.sub(r"\W+", "-", f"studio-turn-{server.base}")
    with open(f"{place}.door", "w") as door, open(f"{place}.room", "w") as room:
        fcntl.flock(door, fcntl.LOCK_EX)
        try:
            fcntl.flock(room, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another run uses this server. This one is next.", flush=True)
            fcntl.flock(room, fcntl.LOCK_EX)
        fcntl.flock(door, fcntl.LOCK_UN)
        yield


def send(film, server, out, request, references=(), shot=None, asset=None, audio=None, notes=None):
    """One job through the runner, which keeps the record, the limit on takes and the producer's gate."""
    job = {"name": out, "out": out, "request": request, "references": list(references), "allowance_seconds": 0}
    job |= {
        key: value for key, value in (("shot", shot), ("asset", asset), ("audio", audio), ("notes", notes)) if value
    }
    runner.run_job(server, film.project, job)
    return out


def picture_request(prompt, seed, size=None):
    request = {"kind": "image", "backend": PICTURES, "count": 1, "seed": seed, "prompt": prompt}
    return request | (
        {"mode": "generate", "size": f"{size[0]}x{size[1]}"} if size else {"mode": "edit", "resolution": "match"}
    )


# ---- the cast


def bare(words):
    """A thing without its article: "an orange cat" becomes "orange cat"."""
    return re.sub("^(an?|the) ", "", words)


def shows_face(facts):
    return facts["head_in_frame"] and not facts["hidden_by"] and "behind" not in facts["faces"]


def portraits_for(film):
    """Who needs a portrait: everybody whose face a camera shows. Before the stage exists, everybody. Who changed
    clothes comes after the others, because that portrait is made from the first one."""
    staged, shown = film.ready("sees.json"), set()
    for shot in film.plan["shots"].values():
        shown.update(shot.get("photo_from", []), [] if shot.get("stage", True) else shot.get("who", []))
    for people in (film.sees(shot)[when]["people"] for shot in staged for when in WHEN):
        shown.update(name for name, facts in people.items() if shows_face(facts) or "looks" in film.cast.get(name, {}))
    shown |= {film.cast[name].get("same_as") for name in shown & film.cast.keys()}
    wanted = [name for name in film.cast if name in shown or not staged]
    return sorted(wanted, key=lambda name: "same_as" in film.cast[name])


def built_side(film, name):
    """The 3D model of a robot, a car or a product, alone and from its side. The stage draws it."""
    drawn = f"{STAGE}/side-{name}.png"
    return drawn if (film.root / drawn).exists() else None


def portrait_words(film, name):
    person = film.cast[name]
    if person.get("portrait_prompt"):
        return person["portrait_prompt"]
    looks = ", ".join(
        person[key] for key in ("is", "hair", "wears", "top", "apron", "bottom", "looks") if person.get(key)
    )
    if "looks" in person:
        return (
            f"Photograph of {looks}. {person.get('marks', '')} Alone, seen from the front at its own height, the whole of it in the frame with space "
            "around it. Plain light grey background, soft even daylight, sharp natural detail, true colours. "
            f"{film.plan.get('medium', 'A real photograph')}."
        )
    return (
        f"Photograph of {looks}. {person.get('marks', '')} One figure, seen from the front, the whole head and the chest in the frame, the eyes "
        f"toward the camera, a calm neutral face. Plain light grey background, soft even daylight, sharp natural detail in the eyes, the skin and the "
        f"hair, true colours. {film.plan.get('medium', 'A real photograph')}."
    )


def from_the_side(film, server, name, seed):
    """The same person in profile, once for each direction. A front portrait turns a head in profile to the camera. The
    front of a robot does not show its side, so that one comes from its 3D model."""
    from PIL import Image, ImageOps

    home, built = Path(film.portrait(name)).parent, built_side(film, name)
    right, left = (f"{home}/{PROFILES[f'in profile, faces frame {side}']}.png" for side in ("right", "left"))
    who = bare(film.cast[name]["is"])
    same = f"The same {who} as in Image 1, now photographed exactly from the side"
    words = (
        f"{same}: its front points to the right edge of the picture. The same shape, size, colours and marks, the same plain background and soft "
        "daylight, the whole of it in the frame."
        if "looks" in film.cast[name]
        else f"{same}, in full profile: the nose points to the right edge of the picture and only one eye is visible. The same face, hair, age and "
        "clothes, the same plain background and soft daylight, the whole head and the chest in the frame."
    )
    if built:
        words = (
            f"Image 1 is a {who}. Image 2 is its 3D model, seen from the side. Make Image 2 a real photograph of it. Keep the camera, the shape, and "
            "the place, the size and the colour of every part of Image 2. Take the materials, the wear and the fine details from Image 1, never its "
            "point of view. Nothing is added. The plain light grey background and the soft daylight of Image 1."
        )
    # A job in the folder of the portrait would depend on itself, so it works beside it.
    made = unused(film, f"{STEPS}/{name}/{Path(home).name}-side.png")
    given = [film.portrait(name), *([built] if built else [])]
    send(film, server, made, picture_request(words, seed), [{"path": path} for path in given])
    shutil.copy(film.root / made, film.root / right)
    ImageOps.mirror(Image.open(film.root / right)).save(film.root / left)


def unused(film, out):
    """This name, or the next one that no earlier attempt used: a job never writes over the record of another one."""
    path, number = Path(out), 1
    while (film.root / out).exists() or (film.root / f"{out}.run").exists():
        number += 1
        out = str(path.with_stem(f"{path.stem}-{number}"))
    return out


def cast(film, args):
    """The pictures that keep somebody the same in every shot: from the front and from both sides."""
    server, side = live.server_of(film.project, args.server), next(iter(PROFILES))
    wanted = args.shots or portraits_for(film)
    unseen = [name for name in film.cast if name not in wanted]
    if unseen and not args.shots:
        print(f"No camera shows the face of {', '.join(unseen)}, so there is no portrait. Name them to make one.")

    def can_turn(name):
        """Before the stage exists nobody knows whether a cat or a robot is meant, and only the robot has a 3D side."""
        return "looks" not in film.cast[name] or bool(film.ready("sees.json"))

    def missing():
        unsided = {name for name in wanted if can_turn(name) and film.portrait(name) == film.portrait(name, side)}
        return [name for name in wanted if args.again or not film.portrait(name) or name in unsided]

    if args.pick:
        name = the_one(args, "--pick", "face")
        use(film, name, existing(name, args.pick, [one["id"] for one in film.versions(name)]))
    if args.takes > 1:
        with turn(server):
            for name in wanted:
                several_faces(film, server, name, args)
        return
    with turn(server, missing()):
        for name in missing():  # asked again, because another run may have made them while this one waited
            if args.again or not film.portrait(name):
                portrait_of(film, server, name, args.seed or dice())
            if can_turn(name):
                from_the_side(film, server, name, args.seed or dice())
    made = [(name, film.root / film.portrait(name)) for name in film.cast if film.portrait(name)]
    print(board(made, film.root / "review/cast.jpg"))


def the_one(args, option, what="shot"):
    """The only name in the command. This option changes one thing and must not guess which."""
    if len(args.shots) != 1:
        raise SystemExit(f"{option} changes one {what}. Name it.")
    return args.shots[0]


def existing(name, version, known):
    if version not in known:
        raise SystemExit(f"{name} has no {version}. It has {', '.join(known) or 'no picture yet'}")
    return version


def several_faces(film, server, name, args):
    """One part, several faces, side by side. Only the face that is picked gets its side views."""
    for number in range(args.takes):
        portrait_of(film, server, name, (args.seed or dice()) + number)
    made = [(one["id"], film.root / one["image"]) for one in film.versions(name) if one.get("image")]
    print(board(made, film.root / f"review/cast-{name}.jpg"))
    print(f"Choose the face of {name} there: film.py cast project.json {name} --pick {made[0][0]}")


def portrait_of(film, server, name, seed):
    person = film.cast[name]
    add_asset(film, name, "character", label=person.get("name", name.title()), description=person["is"])
    version, before = film.next_version(name, f"02-cast/{name}"), film.portrait(person.get("same_as"))
    out = f"02-cast/{name}/{version}/portrait.png"
    if film.plan["cast"][name].get("own_photo"):
        own_picture(film, person["own_photo"], out)
    elif before:
        words = f"{same_words(film, name)} {portrait_words(film, name)}"
        send(film, server, out, picture_request(words, seed), [{"path": before}], asset=name)
    else:
        send(film, server, out, picture_request(portrait_words(film, name), seed, (1024, 1024)), asset=name)
    use(film, name, version)


def own_picture(film, own, out):
    """A picture from outside as a portrait or as the photo of a shot: upright, and no larger than a model needs. No model
    draws it again, so a label keeps its letters."""
    from PIL import Image, ImageOps

    picture = ImageOps.exif_transpose(Image.open(film.root / own)).convert("RGB")
    picture.thumbnail((OWN_PHOTO, OWN_PHOTO))
    (film.root / out).parent.mkdir(parents=True)
    picture.save(film.root / out)
    facts = {"image": out, "render_status": "complete", "notes": f"From {own}"}
    live.mark(film.project, live.take_of(film.project, out), facts)


def same_words(film, name):
    """The first words of a portrait of somebody who is in the film twice: in other clothes, or at another age."""
    person, first = film.cast[name], film.cast[film.cast[name]["same_as"]]
    if person["is"] != first["is"]:
        return aged_words(bare(first["is"]), person["is"])
    return (
        f"The same {bare(person['is'])} as in Image 1, in other clothes. Keep the face, the age, the hair and the marks "
        "exactly as they are, and change only what they wear."
    )


def aged_words(first, now):
    """Somebody made younger or older. Without the words for the skin a woman of 72 stayed 72, only with darker hair."""
    before, after = years(first), years(now)
    keep = "Keep the same eyes, nose, mouth, ears and moles."
    if not (before and after):
        return f"Show the {first} in Image 1 at another age: now {now}. {keep}"
    skin = next(words for until, words in SKIN_OF_AN_AGE if after < until)
    return f"Make the {first} in Image 1 {'younger' if after < before else 'older'}: now {now}. {skin}. {keep}"


def years(words):
    """The age that these words give, such as 68 for "a man of 68". None when they give none."""
    found = re.search(r"\b\d{1,3}\b", words)
    return int(found[0]) if found else None


def add_asset(film, name, kind, **facts):
    def change(data):
        if not any(one["id"] == name for one in data["assets"]):
            data["assets"].append({"id": name, "kind": kind, **facts, "versions": [], "selected": None})
        return data

    review.update(film.project, change, review.validate)


def use(film, name, version):
    """The film uses the newest version from now on. The older ones stay beside it."""

    def change(data):
        next(one for one in data["assets"] if one["id"] == name)["selected"] = version
        return data

    review.update(film.project, change, review.validate)


def dice():
    return random.randrange(1, 10**6)


# ---- the 3D stage


def play_scene(film, scene, shots, quick):
    """Blender plays one scene file. Several run side by side, each with its own shots. The new frames arrive together when
    the scene is over, so a photo that is made at the same time never mixes the old frame with the new facts."""
    home = film.root / STAGE
    with tempfile.TemporaryDirectory(dir=home, prefix=".new-") as folder:
        command = ["blender", "-b", "--factory-startup", "--python", str(HERE / "stage.py"), "--"]
        command += [str(home / f"{scene}.py"), folder, *shots, f"--{film.format}"]
        command += ["--quick"] if quick else []
        done = subprocess.run(command, capture_output=True, text=True, cwd=tempfile.gettempdir(), check=False)
        told = [line for line in done.stdout.splitlines() if line.startswith("stage:")]
        if len(told) < len(shots):
            raise SystemExit(f"{scene}.py stopped:\n" + "\n".join((done.stdout + done.stderr).splitlines()[-25:]))
        for made in [path for path in Path(folder).rglob("*") if path.is_file()]:
            goal = home / made.relative_to(folder)
            goal.parent.mkdir(exist_ok=True)
            made.replace(goal)
    return told


def stage(film, args):
    if not shutil.which("blender"):
        raise SystemExit("The 3D stage needs Blender. Ask the producer, then install it: brew install --cask blender")
    groups, wanted = {}, [shot for shot in film.shots(args.shots) if film.staged(shot)]
    for shot in wanted:
        groups.setdefault(film.shot(shot)["scene"], []).append(shot)
    work = [(scene, ["--map"]) for scene in groups]
    for scene, shots in groups.items():
        share = max(1, -(-len(shots) // BLENDERS))
        work += [(scene, shots[first : first + share]) for first in range(0, len(shots), share)]
    with ThreadPoolExecutor(BLENDERS) as pool:
        for told in pool.map(lambda part: play_scene(film, *part, args.quick), work):
            print("\n".join(told), flush=True)
    drawn = [(shot, film.folder(shot) / "first.png") for shot in film.ready("first.png")]
    print(board(drawn, film.root / STAGE / "board.jpg"))
    for page in [] if args.quick else guide_pages(film, film.ready("guide.mp4")):
        print(page)
    for shot in wanted:
        if film.photo(shot) and (page := beside(film, shot, film.photo(shot))):
            print(page)
    for shot in wanted:
        for doubt in doubts(film, shot):
            print(f"{shot}: {doubt}")


def doubts(film, shot):
    """What the stage can tell about a shot before a photo is made of it."""
    staged, planned = film.frames(shot) / FPS, planned_seconds(film, shot)
    said = []
    if staged < planned:
        said.append(
            f"it lasts {staged:.1f} s on the stage and {planned} s in the plan. Make it longer in the scene file."
        )
    moments = [film.sees(shot)[when]["people"] for when in WHEN]
    for name in dict.fromkeys(name for people in moments for name in people):
        if any(people.get(name, {}).get("looks") == "into the camera" for people in moments):
            said.append(
                f"{name} looks into the camera. If the story does not want that, give {name} something to look at."
            )
    return said


def guide_pages(film, shots):
    """Every guide as a row of moments. A first picture cannot show a wave that stands still or somebody who never comes."""
    cells = []
    for shot in shots:
        pictures, seconds = strip(film.folder(shot) / "guide.mp4", MOMENTS, 300)
        cells += [(f"{shot}  {seconds * n / (MOMENTS - 1):.1f} s", one) for n, one in enumerate(pictures)]
    share = MOMENTS * GUIDES_ON_A_PAGE
    return [
        board(cells[first : first + share], film.root / STAGE / f"guides-{first // share + 1}.jpg", MOMENTS, 300)
        for first in range(0, len(cells), share)
    ]


# ---- words from what a camera sees


def side(share):
    return "at the left" if share < 0.36 else "at the right" if share > 0.64 else "in the middle"


def looks_from(person, faces):
    """An animal or a built thing in words: its front, its `back`, or both when it turns."""
    behind = ["behind" in one for one in faces]
    if not person.get("back") or not any(behind):
        return person["looks"]
    return person["back"] if all(behind) else f"{person['looks']}, from behind: {person['back']}"


def worn(person, seen):
    """The clothes this frame shows and no others: a named shoe makes the picture zoom out until the shoe is in it."""
    if "looks" in person:
        return looks_from(person, [seen.get("faces", "")])  # an animal, a robot: nobody with a top and a bottom
    top, bottom = LEVELS.index(seen["from"]), LEVELS.index(seen["to"])
    return ", ".join(person[name] for name, first, last in WORN if person.get(name) and top <= last and bottom >= first)


def turned(seen):
    """Which way somebody faces, how the head is bent and where they look. A head that looks elsewhere is named apart from
    the body, and without the last two a portrait lifts the face and turns the eyes to the camera."""
    same = seen.get("body", seen["faces"]) == seen["faces"]
    faces = seen["faces"] if same else f"the body {seen['body']}, the head {seen['faces']}"
    bent, eyes = seen.get("nod"), seen.get("looks")
    return ", ".join(part for part in (faces, bent and f"the head {bent}", eyes and f"looking {eyes}") if part)


def holding(seen):
    """A box that no word names is gone in the photo, also when the 3D frame shows it."""
    return f", and holds {' and '.join(f'the {bare(thing)}' for thing in seen['holds'])}" if seen.get("holds") else ""


def described(film, text, dressed):
    """Names in the words of a photo become who they are. Where no stage shows the clothes, the ones above the waist
    come too, and no more: a named shoe makes the picture back away."""
    upper = {"from": LEVELS[0], "to": "the chest"}
    people = {
        name: ", ".join(part for part in (person["is"], dressed and worn(person, upper)) if part)
        for name, person in film.cast.items()
    }
    return named(text, people)


def cover_words(film, name, people):
    """What stands in front of somebody: an actor, an extra the plan does not know, a prop, or a prop without words."""
    if not name:
        return ""
    if name in film.cast:
        return f"The {bare(film.cast[name]['is'])}"
    return "Somebody" if name in people else "Something" if name == "something" else f"The {bare(name)}"


def framing(person, seen, cover):
    """Where a frame or a counter cuts somebody. Without this an image model backs away until the feet show."""
    if seen["from"] not in LEVELS:
        return ""
    them, words = person.get("them", "them"), ""
    if not seen["head_in_frame"]:
        words += f" The upper edge of the frame cuts {them} at {CUT_ABOVE[seen['from']]}, so the face is outside the picture."
    if seen.get("covered_below_by"):
        return f"{words} {cover} stands in front and hides all of {them} below {CUT_BELOW[seen['to']]}."
    if seen["to"] != "the feet":
        words += f" The lower edge of the frame cuts {them} at {CUT_BELOW[seen['to']]}; nothing below that is in the picture."
    return words


def people_words(film, seen):
    """One sentence for each figure in the frame, from left to right."""
    lines = []
    for name, facts in sorted(seen["people"].items(), key=lambda item: item[1]["x"]):
        person = film.cast.get(name)
        if person:
            clothes = worn(person, facts)
            looks = f"{person['is']}{', ' + clothes if clothes else ''}"
            if facts.get("edge"):
                edge = "left" if facts["x"] < 0.5 else "right"
                lines.append(
                    f"At the {edge} edge the frame cuts off the stand-in of {looks}: only a piece of {person.get('them', 'them')} shows."
                )
                continue
            cover = cover_words(film, facts.get("covered_below_by"), seen["people"])
            lines.append(
                f"The stand-in {side(facts['x'])} is {looks}, {turned(facts)}{holding(facts)}.{framing(person, facts, cover)}"
            )
    return " ".join(lines)


def shot_size(film, seen):
    """The size of a shot in the words of a film crew, from the largest person in it."""
    people = [
        facts
        for name, facts in seen["people"].items()
        if facts["to"] in LEVELS and "looks" not in film.cast.get(name, {})
    ]
    if not people:
        return "A shot"
    nearest = max(people, key=lambda facts: facts["tall"])
    whole = nearest["to"] == "the feet"
    if nearest["tall"] < 0.5 and (whole or nearest.get("covered_below_by")):
        return "A wide shot"
    return "A full shot" if whole else SHOT_SIZES[CUT_BELOW[nearest["to"]]]


def camera_words(film, shot):
    """The camera as the plan says it, or as the stage measured it, so the words never contradict the guide."""
    said = film.shot(shot).get("camera")
    if said or not film.staged(shot):
        return said or "A close shot. The camera holds still."
    seen = film.sees(shot)
    return f"{shot_size(film, seen['first'])} {seen['camera']}"


def things_words(seen, most=8):
    """The largest things in the frame and their side. Things of one name count together, and letters always count,
    because the picture model writes only the letters it is told."""
    groups = {}
    for thing in seen["things"]:
        weight, before = thing["share"] + 1e-4, groups.get(thing["name"], (0, 0))
        groups[thing["name"]] = (before[0] + weight, before[1] + weight * thing["x"])
    ranked = sorted(groups.items(), key=lambda one: ('"' not in one[0], -one[1][0]))
    return ", ".join(
        f"{name} {side(places / share) if share < 0.3 else ''}".strip() for name, (share, places) in ranked[:most]
    )


def becomes_real(film, seen):
    """What each figure turns into. Words about hands would add a person to a picture that shows none."""
    lines = people_words(film, seen)
    if not lines:
        return ""
    if all("looks" in film.cast.get(name, {}) for name in seen["people"]):
        return f"Every stand-in becomes real, in exactly the same place, size and direction. {lines}"
    return (
        "Every stand-in becomes real, in exactly the same pose, place and size: the same arms, legs and turn of the head, with natural relaxed "
        f"hands and five separate fingers. {lines}"
    )


def sentences(*parts):
    """Parts of the plan as sentences. A producer may end them with a full stop or not."""
    return " ".join(f"{part.strip().rstrip('.')}." for part in parts if part.strip())


PHOTOGRAPH = (
    "Turn this 3D layout into a realistic photograph, a still from a film. Keep the camera, the framing, the perspective and every object "
    "exactly where they are and at the same size."
)
WITH_PORTRAITS = (
    "Image {0} is the 3D layout of a film shot. Make this shot as a realistic photograph, a still from a film. Keep the camera, the framing, the "
    "perspective and every object of Image {0} exactly where they are and at the same size."
)


def begins(film, portraits):
    """What each given picture is. The 3D frame comes last, because an edit takes its shape from the last picture."""
    who = [f"Image {number} is a portrait of {film.cast[name]['is']}." for number, name in enumerate(portraits, 1)]
    return " ".join([*who, WITH_PORTRAITS.format(len(who) + 1)]) if who else PHOTOGRAPH


def taken_from(film, name, number, who):
    """What one portrait gives. It also brings a pose, a light and a plain background, and those stay behind."""
    person = film.cast[name]
    usual = "the shape, the colours and the marks" if "looks" in person else "the face, the hair and the age"
    return (
        f"{who} is exactly the one of Image {number}: take {person.get('likeness', usual)} from there, never the pose, the expression, the light or "
        f"the background of Image {number}."
    )


def from_portraits(film, seen, portraits):
    """Whose likeness goes on which stand-in. Everybody in a portrait looks at the viewer, and in a film almost nobody does."""
    people = seen["people"]
    lines = [
        taken_from(film, name, number, f"The stand-in {side(people[name]['x'])}")
        for number, name in enumerate(portraits, 1)
    ]
    if lines and not any(facts.get("looks") == "into the camera" for facts in people.values()):
        lines.append("Nobody looks into the camera.")
    return " ".join(lines)


def photo_words(film, shot, portraits=()):
    """The words that turn one 3D still into a photo."""
    plan, place, seen = film.shot(shot), film.place(shot), film.sees(shot)["first"]
    parts = [
        begins(film, portraits),
        becomes_real(film, seen),
        from_portraits(film, seen, portraits),
        described(film, plan.get("photo", ""), dressed=False),
        sentences(f"The place is {place['is']}", f"In this frame: {things_words(seen)}" if seen["things"] else ""),
        sentences(place["light"], film.plan["look"], "A photograph, not a 3D render"),
    ]
    return " ".join(part for part in parts if part)


def head_words(film, name, facts):
    """A head that is bent. A portrait holds it straight, and the first picture copies that whatever its words say."""
    return (
        f"Image 1 is a still from a film. Change only one head. {side(facts['x']).capitalize()}, the {bare(film.cast[name]['is'])} now holds the head "
        f"{facts['nod']}, {facts['faces']}. {BENT[facts['nod']]} It is still exactly the same person with the same hair, the same clothes and the same "
        "body in the same place. Everything else of Image 1 stays exactly as it is: the framing, the camera, the room, everybody else, the light, the "
        "colours, the contrast, the soft focus and the grain."
    )


def past(film, shot):
    """What the years did to the place. A shot can say it for its own frame, or say with "" that nothing shows there."""
    return film.shot(shot).get("wear", film.place(shot).get("wear"))


def wear_words(film, place, wear):
    """The place with its past. The picture model leaves a 3D set as clean as it was built, also when its words name stains."""
    return (
        "This still from a film was shot in a set that looks too new and too clean. Age the place, so that it becomes a real one that people have "
        f"used for years: {sentences(wear)} Keep the camera, the framing, every person, every animal, every object, every letter and the "
        f"light exactly where and how they are. {sentences(place['light'], film.plan['look'], 'A real photograph')}"
    )


def kinds(names):
    """The one noun of each thing."""
    return {re.split(PLACED, name)[0].split()[-1].lower() for name in names}


def too_wide(film, shot):
    """What the photo's words name and the camera does not see. The image model backs away until all of it fits."""
    if not film.staged(shot):
        return []
    place = film.place(shot)
    said = set(re.findall(r"[a-z]+", " ".join((film.shot(shot).get("photo", ""), place["is"], place["light"])).lower()))
    nouns = kinds(film.beyond(shot)) - kinds(film.seen_things(shot)) - TOO_COMMON
    return sorted(noun for noun in nouns if {noun, f"{noun}s", noun.removesuffix("s")} & said)


def warn(film, shot):
    line, nouns = film.shot(shot).get("say", {}), too_wide(film, shot)
    if line and line["who"] not in in_shot(film, shot) and not line.get("voice"):
        print(
            f"{shot}: {line['who']} speaks from outside the picture, so the line needs a recording: give it a `voice`."
        )
    if nouns:
        print(
            f"{shot}: the words name {', '.join(nouns)}, which this camera does not see. The picture will back away.",
            flush=True,
        )


def warn_of_new(film, shots):
    """A place without a word about its past stays as clean as the 3D set. An empty `wear` says that it is new."""
    for name in dict.fromkeys(
        film.place_name(shot) for shot in shots if film.staged(shot) and past(film, shot) is None
    ):
        if "wear" not in film.plan.get("places", {}).get(name, {}):
            print(
                f'{name}: no "wear" in the plan, so this place will look as new as the 3D set. Is it new? Then write "wear": "".',
                flush=True,
            )


# ---- the photo of each camera


def canvas(film):
    """An empty picture in the shape of the film."""
    from PIL import Image

    width, height = film.size()
    out = f"{STEPS}/canvas-{width}x{height}.png"
    if not (film.root / out).is_file():
        (film.root / out).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (width, height), "#808080").save(film.root / out)
    return out


def insert_step(film, shot):
    """An insert has no 3D frame. It starts from the pictures its plan names, then from the portraits of who is in it."""
    plan = film.shot(shot)
    listed, words = plan.get("photo_from", []), [described(film, plan["photo"], dressed=True)]
    given = [film.photo(one) if one in film.plan["shots"] else film.portrait(one) or one for one in listed]
    for name in (one for one in plan.get("who", []) if one not in listed and film.portrait(one)):
        given.append(film.portrait(name))
        words.append(taken_from(film, name, len(given), f"The {bare(film.cast[name]['is'])}"))
    if given and not film.fits(given[-1]):
        given.append(canvas(film))
        words.append(f"Image {len(given)} is an empty canvas: it gives only the shape of the picture.")
    return "photo", " ".join([*words, sentences(film.plan["look"])]), given


def photo_steps(film, shot):
    """One picture from everything at once: the portraits, then the 3D frame. After it a bent head gets bent, and a place
    with a past gets old. The last step also left a face of half the frame as it was."""
    if not film.staged(shot):
        return [insert_step(film, shot)]
    people, place = film.sees(shot)["first"]["people"], film.place(shot)
    faces = {name: facts for name, facts in people.items() if name in film.cast and shows_face(facts)}
    portraits = {name: film.portrait(name, facts["faces"]) for name, facts in faces.items() if film.portrait(name)}
    given = [*portraits.values(), f"{STAGE}/{shot}/first.png"]
    steps = [("photo", photo_words(film, shot, list(portraits)), given)]
    large = {name: facts for name, facts in faces.items() if facts["head"] >= SMALL_HEAD}
    steps += [
        (f"{name}-head", head_words(film, name, facts), [None])
        for name, facts in large.items()
        if facts.get("nod") and name in portraits
    ]
    if wear := past(film, shot):
        steps.append(("wear", wear_words(film, place, wear), [None]))
    return steps


MEND = (
    "Image 1 is a still from a film. Change only this: {} Everything else of Image 1 stays exactly as it is: the framing, the camera, the place, every "
    "other person, animal and object, every letter, the rest of the light, the colours, the contrast, the soft focus and the grain."
)


REPAIRS = {
    "wear": 'Its words name things outside this frame. Give the shot its own "wear" with only what its camera sees, or "wear": "".',
    "change": "Say it with things that are in the picture, or try another --seed.",
}


def stays(film, shot, step, before, after):
    """Whether an edit kept the camera. One that stepped back shows more of the place and no longer fits the 3D guide."""
    how = same_frame.moved(film.root / before, film.root / after)
    if how:
        name = "change" if step == "change" else f"{step} step"
        advice = REPAIRS.get(step, "Try --again.")
        print(f"{shot}: the {name} moved the camera ({how}), so the photo before it stays. {advice}", flush=True)
    return not how


def changed(film, server, args):
    """One small change on a good photo, or a picture that was repaired by hand. A new photo would roll the dice for
    everything that is right already."""
    shot = the_one(args, "--mend" if args.mend else "--own")
    now = film.photo(shot)
    out = f"05-board/{shot}/{film.version_of_photo(shot)}/frame.png"
    if args.own and not (film.root / args.own).is_file():
        raise SystemExit(f"The production folder has no {args.own}")
    if args.own:
        own_picture(film, args.own, out)
        return shot, out
    if not now:
        raise SystemExit(f"{shot} has no photo yet, so there is nothing to change")
    request = picture_request(MEND.format(sentences(args.mend)), args.seed or dice())
    with turn(server):
        send(film, server, out, request, [{"path": now}], shot=shot)
    return shot, out if stays(film, shot, "change", now, out) else now


def photo_of(film, server, shot, seed):
    """Each step works on the picture of the step before it. Only the last one belongs to the shot."""
    version, steps, picture = film.version_of_photo(shot), photo_steps(film, shot), None
    for number, (step, prompt, references) in enumerate(steps, 1):
        last = number == len(steps)
        out = f"05-board/{shot}/{version}/frame.png" if last else f"{STEPS}/{shot}/{version}-{step}.png"
        given = [{"path": path or picture} for path in references]
        request = picture_request(prompt, seed + number, None if given else PAINTED[film.format])
        send(film, server, out, request, given, shot=shot if last else None)
        if references != [None] or stays(film, shot, step, picture, out):
            picture = out
        elif last:
            out = f"05-board/{shot}/{film.version_of_photo(shot)}/frame.png"
            own_picture(film, picture, out)
            picture = out
    return picture


def open_on(film, shot, out):
    """The shot starts on this picture from now on. The editor shows it until the shot is filmed."""

    def change(data):
        next(one for one in data["shots"] if one["id"] == shot)["start_picture"] = out
        return data

    review.update(film.project, change, review.validate)


def beside(film, shot, out):
    """The 3D frame and its outlines on the photo, and below them the photo. What moved or grew shows at once."""
    from PIL import Image, ImageDraw

    if not (frame := film.still(shot)):
        return None
    still, photo = (Image.open(path).convert("RGB") for path in (frame, film.root / out))
    drawn = same_frame.drawn_on(still, photo, 640)
    large = photo.resize((1286, round(1286 * photo.height / photo.width)))
    page = Image.new("RGB", (1286, drawn.height + 22 + large.height + 22), "white")
    pen = ImageDraw.Draw(page)
    for name, picture, x, y in (
        (f"{shot} 3D", still.resize(drawn.size), 0, 0),
        ("its outlines on the photo", drawn, 646, 0),
        (out, large, 0, drawn.height + 22),
    ):
        page.paste(picture, (x, y))
        pen.text((x + 4, y + picture.height + 4), name, fill="black")
    made = film.root / STEPS / f"{shot}-beside.jpg"
    made.parent.mkdir(parents=True, exist_ok=True)
    page.save(made, quality=88)
    return str(made)


def fits(film, shot, out):
    """Say it when a photo shows more of the place than its 3D frame. The take follows the frame, so the two pull apart."""
    still = film.still(shot) if film.shot(shot).get("guide", True) else None
    if still and (less := same_frame.stepped_back(still, film.root / out)):
        print(
            f"{shot}: the photo shows everything {less:.0%} smaller than its 3D frame, and more of the place. Look for words "
            'in "photo", "place" and "light" that name something outside this frame, take them out, then --again.',
            flush=True,
        )


def photo(film, args):
    register(film)
    server = live.server_of(film.project, args.server)
    wanted = sorted(film.shots(args.shots), key=film.starts_from_another)

    def missing():
        return [shot for shot in wanted if args.again or not film.photo(shot)]

    def opens(shot, out):
        open_on(film, shot, out)
        print("photo", out, *([page] if (page := beside(film, shot, out)) else []), flush=True)
        fits(film, shot, out)

    if args.mend or args.own:
        opens(*changed(film, server, args))
        wanted = []
    if args.pick:
        shot = the_one(args, "--pick")
        known = sorted(path.parent.name for path in (film.root / "05-board" / shot).glob("v*/frame.png"))
        opens(shot, f"05-board/{shot}/{existing(shot, args.pick, known)}/frame.png")
        wanted = []
    warn_of_new(film, missing())
    with turn(server, missing()):
        for shot in missing():
            warn(film, shot)
            opens(shot, photo_of(film, server, shot, args.seed or dice()))
    made = [(shot, film.root / film.photo(shot)) for shot in film.shots() if film.photo(shot)]
    print(board(made, film.root / "05-board/board.jpg"))


# ---- sounds


def voice_request(film, spec):
    """A line in the voice its words describe, or in the voice of another recording of the plan."""
    request = {"kind": "voice", "backend": VOICES, "mode": "generate", "text": f"[{spec['how']}] {spec['say']}"}
    if "like" not in spec:
        return request, []
    sample, voice = film.plan["sounds"][spec["like"]], film.sound(spec["like"])
    if voice == spec["like"]:
        raise RuntimeError(f"it copies the voice {voice}, and that one is not recorded yet")
    return request | {"mode": "clone", "ref_text": sample["say"]}, [{"path": voice}]


def music_request(spec):
    request = {
        "kind": "music",
        "backend": MUSIC,
        "style": spec["music"],
        "duration": spec["seconds"],
        "lyrics": spec.get("lyrics", ""),
    }
    request |= {name: spec[name] for name in ("bpm", "keyscale", "timesignature") if name in spec}
    return request if request["lyrics"] else request | {"instrumental": True}


def ambience_request(spec):
    """The video model also makes sound. One small clip of an empty place gives an even bed for a whole scene."""
    words = f"[Shot 1] An empty place, nobody is there: {spec['ambience']}. The camera holds still.\noverall_soundscape: {spec['ambience']}, "
    words += "steady and even from the first second to the last. No music, no voices."
    size = {"width": BED[0], "height": BED[1], "num_frames": MOST, "frame_rate": FPS}
    return {"kind": "video", "backend": VIDEOS, "mode": "generate", "prompt": words, **size}


def bed(clip, seconds, out):
    """The sound of a clip as one bed of this length: the same recording after itself, each time over a crossfade."""
    copies = max(1, math.ceil((seconds - OVERLAP) / (MOST / FPS - OVERLAP)))
    joins, last = [], "0:a"
    for number in range(1, copies):
        joins.append(f"[{last}][{number}:a]acrossfade=d={OVERLAP}:c1=qsin:c2=qsin[a{number}]")
        last = f"a{number}"
    joins.append(f"[{last}]aresample=48000,atrim=0:{seconds}[bed]")
    out.parent.mkdir(parents=True, exist_ok=True)
    command = ["ffmpeg", "-v", "error", *(["-i", str(clip)] * copies), "-filter_complex", ";".join(joins)]
    subprocess.run([*command, "-map", "[bed]", str(out)], check=True)


def waves_of(recording):
    """When a bed swells, in words. Nothing for an even one. A cut into the trough of a sea is a cut into silence."""
    samples, step = music_map.heard(recording), 0.5
    long = int(len(samples) / music_map.HEARD / step)
    loud = [music_map.level(samples, number * step, (number + 1) * step) for number in range(long)]
    ranked = sorted(loud) or [0]
    few = len(ranked) // 10  # one clink in a full shop is no wave
    low, high = ranked[few], ranked[-1 - few]
    deep, half = high - low, (high + low) / 2
    if deep < UNEVEN:
        return ""
    crests = [number * step for number in range(1, long) if loud[number] > half >= loud[number - 1]]
    return f"it comes in waves with {deep:.0f} dB between them, loud at {', '.join(f'{one:.1f}' for one in crests)} s"


def bed_of(film, server, name, version, request):
    """Keep the sound of the clip and leave its picture in the work folder."""
    clip = send(film, server, f"work/sound/{name}/{version}/clip.mp4", request, asset=name)
    out = f"04-sound/{name}/{version}/take.wav"
    bed(film.root / clip, film.plan["sounds"][name].get("seconds", 14), film.root / out)
    live.mark(
        film.project,
        ("assets", name, version),
        {"render_status": "complete", "audio": out},
        {"request": f"{clip}.run/request.json"},
    )
    return out


def sound_of(film, server, name, seed):
    spec = film.plan["sounds"][name]
    kind = next(SOUNDS[word] for word in SOUNDS if word in spec)
    add_asset(film, name, kind)
    version = film.next_version(name, f"04-sound/{name}", f"work/sound/{name}")
    if kind == "ambience":
        out = bed_of(film, server, name, version, ambience_request(spec) | {"seed": seed})
    else:
        request, references = voice_request(film, spec) if kind == "dialogue" else (music_request(spec), [])
        out = send(
            film, server, f"04-sound/{name}/{version}/take.wav", request | {"seed": seed}, references, asset=name
        )
    use(film, name, version)
    return out


def signal_of(film, name):
    """The small voice of somebody without words. This computer makes it, so it waits for no server."""
    add_asset(film, name, SOUNDS["signal"])
    version = film.next_version(name, f"04-sound/{name}")
    out = f"04-sound/{name}/{version}/take.wav"
    signals.play(film.plan["sounds"][name]["signal"], film.root / out)
    live.mark(film.project, ("assets", name, version), {"render_status": "complete", "audio": out})
    use(film, name, version)
    return out


def made_sound(film, server, name, seed):
    """One sound. The rough film needs the others also when this one fails."""
    try:
        print("sound", sound_of(film, server, name, seed), flush=True)
    except RuntimeError as error:
        print(f"{name} failed: {error}", flush=True)
        return False
    return True


def map_of(film, name):
    """Measure and draw a score, because the one who cuts to it cannot hear it. A bed says where it swells."""
    spec, recording = film.plan["sounds"][name], film.sound(name)
    if recording == name or not (film.root / recording).is_file():
        return
    waves = waves_of(film.root / recording) if "ambience" in spec else ""
    if waves:
        print(f"{name}: {waves}. Choose `from` in cut.json so that a loud part falls on the picture that needs it.")
    if not spec.get("bpm"):
        return
    page = film.root / f"review/sounds/{name}.jpg"
    meter = int(spec.get("timesignature", 4))
    facts = music_map.read(film.root / recording, page, float(spec["bpm"]), meter, spec.get("first", 1))
    print(f"{name}: {facts['bpm']} beats per minute, bar 1 at {facts['bars'][0]} s. Look at {page}")


def sound(film, args):
    """Voices, music and beds of ambience. The voice another line copies has to stand before it in the plan."""
    server, listed = live.server_of(film.project, args.server), film.plan.get("sounds", {})
    unknown = [name for name in args.shots if name not in listed]
    if unknown:
        raise SystemExit(f"The plan has no sound {', '.join(unknown)}. It has: {', '.join(listed)}")

    def missing(here=False):
        wanted = [name for name in args.shots or listed if ("signal" in listed[name]) is here]
        return [name for name in wanted if args.again or film.sound(name) == name]

    for name in missing(here=True):
        print("sound", signal_of(film, name), flush=True)
    with turn(server, missing()):
        failed = [name for name in missing() if not made_sound(film, server, name, args.seed or dice())]
    for name in args.shots or listed:
        map_of(film, name)
    if failed:
        raise SystemExit(f"Not made: {', '.join(failed)}. Read the reasons above.")


# ---- the takes


def in_shot(film, shot):
    """Everybody this camera sees at its first, middle or last moment, in cast order."""
    if not film.staged(shot):
        return [name for name in film.cast if name in film.shot(shot).get("who", [])]
    moments = film.sees(shot)
    seen = {name for when in WHEN for name in moments[when]["people"]}
    return [name for name in film.cast if name in seen]


def faces_in(film, shot, name):
    """Which side of somebody the camera sees at the first, the middle and the last moment."""
    moments = [film.sees(shot)[when]["people"] for when in WHEN] if film.staged(shot) else []
    return [people[name]["faces"] for people in moments if name in people]


def cast_words(film, shot, who, labels):
    """Who is who, and what each portrait fixes."""
    define, keep = [], []
    for name, subject in who.items():
        person = film.cast[name]
        worn_now = [person.get(key) for key in ("is", "hair", "wears", "top", "apron", "bottom", "shoes")]
        built = looks_from(person, faces_in(film, shot, name)) if "looks" in person else ""
        looks = ", ".join(part for part in (*worn_now, built) if part)
        define.append(f"{subject} is {looks}{f', from {labels[name]}' if name in labels else ''}.")
        if name in labels:
            keep.append(f"{labels[name]} (identity of {subject}): fully_preserved.")
    return define, keep


def shot_words(film, shot, pictures):
    """The H3 prompt in the order of its reference guide: who is who, what each reference fixes, then the shot."""
    plan, scene, place, follow = film.shot(shot), film.scene(shot), film.place(shot), ""
    who = {name: f"<Subject {number}>" for number, name in enumerate(in_shot(film, shot), 1)}
    everybody = {name: person["is"] for name, person in film.cast.items()} | who
    define, keep = cast_words(film, shot, who, {name: f"<Picture {number}>" for number, name in enumerate(pictures, 1)})
    if film.guided(shot):
        define.append(
            "<Video 1> is a silent 3D rehearsal of this exact shot. Its plain figures stand in for the subjects."
        )
        keep.append(
            "<Video 1> (places, movement, timing, camera): fully_preserved. Its plain figures and flat colours are replaced by the real subjects "
            "and the real place."
        )
        follow = " Everybody moves like the figures in <Video 1> at the same moment, with the weight and the small movements of real life."
    picture = (
        f"{sentences(film.plan['look'], place['light'], 'The place is ' + place['is'])}\n"
        f"[Shot 1] {named(camera_words(film, shot), everybody)} {named(plan['action'], everybody)}{follow}{spoken_words(plan, who)}"
    )
    sound = [f"overall_soundscape: {plan.get('sound') or scene['sound']}", "non_diegetic_music: N/A"]
    if not define:
        return "\n\n".join([picture, *sound])
    told = {
        "subject_definitions": "\n".join(define),
        "summary": f"[reference generation] {named(plan.get('why') or plan['action'], everybody)}",
        "retention_analysis": "\n".join(keep) or "The first frame: fully_preserved.",
        "detailed_description": picture,
    }
    return "\n\n".join([*(f"{name}:\n{text}" for name, text in told.items()), *sound])


def named(text, who):
    """Names in the plan become the subjects of the prompt: {AHE} is <Subject 1>. Whom the camera does not see is said in
    plain words."""
    for name, label in who.items():
        first = label[:1].upper() + label[1:]
        text = re.sub(r"(^|[.!?] )\{" + re.escape(name) + r"\}", lambda start, word=first: start[1] + word, text)
        text = text.replace("{" + name + "}", label)
    if strangers := re.findall(r"\{[^{}]*\}", text):
        raise SystemExit(f"The plan names {', '.join(strangers)}, and nobody in its cast is called so")
    return text


def language_of(line):
    """The language H3 reads in front of a line. The plan names it when the letters do not tell: "language": "French"."""
    by_letters = next((name for name, letters in LETTERS if re.search(letters, line["line"])), "English")
    return line.get("language", by_letters)


def spoken_words(plan, who):
    """Who says the line in the picture. Somebody outside it is a recording that the cut plays."""
    line = plan.get("say")
    if not line:
        return " Nobody speaks." if who else ""
    if line["who"] not in who:
        return " Nobody in the picture speaks."
    how = line.get("how", "quietly")
    return f" {who[line['who']]} (S1) says {how}: <d>[{language_of(line)}] {line['line']}</d> The lips close after the line."


def spoken_track(film, shot):
    """The recording that moves the mouth. It follows the track from the first sample, so silence stands before the line."""
    line = film.shot(shot).get("say") or {}
    if not line.get("voice") or line["who"] not in in_shot(film, shot):
        return None
    track = {"path": film.sound(line["voice"]), "role": line.get("role", "drive")}
    if not line.get("at") or track["role"] != "drive":
        return track
    out = f"work/voice/{shot}.wav"
    (film.root / out).parent.mkdir(parents=True, exist_ok=True)
    source, wait = str(film.root / track["path"]), f"adelay={round(1000 * line['at'])}:all=1"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", source, "-af", wait, str(film.root / out)], check=True)
    return track | {"path": out}


def likeness(film, shot, name):
    """The picture of somebody for a take. An object that only shows its side comes with its side picture: from the front
    one, a robot turned round in the middle of a take. A person keeps the front, where the face is."""
    sides = set(faces_in(film, shot, name))
    return film.portrait(name, sides.pop() if len(sides) == 1 and "looks" in film.cast[name] else "")


def with_portrait(film, shot):
    """Whose portrait goes along with a take. A thing that only shows its back goes without: the photo and the guide know
    its back, and the picture of its front turned a robot round in 4 frames."""
    if not film.shot(shot).get("portraits", True):
        return []
    turned_away = {
        name
        for name in film.cast
        if "looks" in film.cast[name] and all("behind" in one for one in faces_in(film, shot, name) or [""])
    }
    return [name for name in in_shot(film, shot) if film.portrait(name) and name not in turned_away]


def take_of(film, server, shot, args):
    width, height = film.size(args.draft)
    pictures = with_portrait(film, shot)
    references = (
        [{"kind": "keyframe", "path": film.photo(shot), "frame_index": 0, "strength": 1.0}] if film.photo(shot) else []
    )
    references += [{"kind": "picture", "path": likeness(film, shot, name)} for name in pictures]
    if film.guided(shot):
        if not (film.folder(shot) / "guide.mp4").is_file():
            raise SystemExit(f"{shot} has no guide clip yet. Run `film.py stage` without --quick.")
        references.append({"kind": "video", "path": f"{STAGE}/{shot}/guide.mp4"})
    request = {
        "kind": "video",
        "backend": VIDEOS,
        "mode": "generate",
        "seed": args.seed or dice(),
        "width": width,
        "height": height,
    }
    request |= {"frame_rate": FPS, "num_frames": film.frames(shot), "prompt": shot_words(film, shot, pictures)}
    out = f"06-shots/{shot}/{film.next_version(shot, f'06-shots/{shot}', f'05-board/{shot}')}/clip.mp4"
    return send(film, server, out, request, references, shot=shot, audio=spoken_track(film, shot))


def alive(record):
    """Whether another run of this script still watches this job. It writes its progress every few seconds."""
    progress = record / "progress.json"
    return progress.is_file() and time.time() - progress.stat().st_mtime < QUIET


def pick_up(film, server, shots):
    """A run that was cut off leaves takes on the server. Fetch them before anything new is made. A take that the producer
    makes in the editor is the editor's."""
    waiting = [
        (shot, one["id"])
        for shot in shots
        for one in film.versions(shot)
        if one.get("render_status") == "rendering" and one.get("provenance", {}).get("made_in") == "agent"
    ]
    for shot, version in waiting:
        out = f"06-shots/{shot}/{version}/clip.mp4"
        record = film.root / f"{out}.run"
        if alive(record):
            continue
        making, accepted = live.Making(film.project, out, "video", shot), record / "accepted.json"
        try:
            if not accepted.is_file():
                raise RuntimeError("The run stopped before the server took this job")
            runner.collect(server, json.loads(accepted.read_text())["id"], film.root / out, making)
            print("take", out, "(from the run before)", flush=True)
        except (RuntimeError, OSError) as error:
            print(f"{out} is lost: {error}", flush=True)
            making.end({"status": "failed", "error": str(error)})


def tried(film, server, shot, args):
    """One take. A take that fails keeps its reason in the record and does not stop the others."""
    try:
        with turn(server):
            if not args.again and len(film.clips(shot)) >= args.takes:
                return True  # another run made it while this one waited
            print(f"filming {shot}", flush=True)
            print("take", take_of(film, server, shot, args), flush=True)
    except (RuntimeError, OSError) as error:
        print(f"{shot} failed: {error}", flush=True)
        return False
    sheet_of(film, shot)
    return True


def filmed_from(film, shot):
    """The photo that the newest take of a shot opened on."""
    record = film.root / f"{film.clips(shot)[-1]}.run/request.json"
    if not record.is_file():
        return film.photo(shot)
    given = json.loads(record.read_text())["job"].get("references", [])
    return next((one["path"] for one in given if one.get("kind") == "keyframe"), film.photo(shot))


def as_it_is_now(film):
    """The plan again before each take, because its words get better while the first shots are filmed."""
    try:
        return Film(film.project)
    except ValueError as error:
        print(f"{PLAN} cannot be read right now ({error}), so I go on with the words from before.", flush=True)
        return film


def own_take(film, shot, own):
    """A clip that was finished outside this script becomes a take of its own. The take it came from stays."""
    if not (film.root / own).is_file():
        raise SystemExit(f"The production folder has no {own}")
    out = f"06-shots/{shot}/{film.next_version(shot, f'06-shots/{shot}', f'05-board/{shot}')}/clip.mp4"
    (film.root / out).parent.mkdir(parents=True)
    shutil.copy(film.root / own, film.root / out)
    facts = {"video": out, "render_status": "complete", "notes": f"From {own}"}
    live.mark(film.project, live.take_of(film.project, out), facts)
    return out


def shoot(film, args):
    """One take of every shot first, then the second of each, so there is a whole film to look at early."""
    register(film)
    if args.own:
        print("take", own_take(film, the_one(args, "--own"), args.own), flush=True)
        return
    server, wanted = live.server_of(film.project, args.server), film.shots(args.shots)
    pick_up(film, server, wanted)
    missing = {shot: args.takes if args.again else max(0, args.takes - len(film.clips(shot))) for shot in wanted}
    for shot in wanted:
        if not missing[shot] and film.photo(shot) != filmed_from(film, shot):
            print(f"{shot} has a take of an older photo. --again films the new one.", flush=True)
    went_well = True
    for shot in (shot for turn in range(max(missing.values(), default=0)) for shot in wanted if turn < missing[shot]):
        film = as_it_is_now(film)
        before, went_well = went_well, tried(film, server, shot, args)
        if not before and not went_well:
            raise SystemExit("Two takes failed one after the other, so I stop here. Read the reason above.")
    sheet(film, args)


# ---- contact sheets


def board(pictures, out, columns=4, width=480):
    """Pictures with their names under them, four in a row."""
    from PIL import Image, ImageDraw

    cells = []
    for name, picture in pictures:
        whole = picture if isinstance(picture, Image.Image) else Image.open(picture)
        cells.append((name, whole.convert("RGB").resize((width, round(whole.height * width / whole.width)))))
    if not cells:
        return "no pictures"
    high = max(small.height for _, small in cells) + 22
    whole = Image.new("RGB", (columns * (width + 6), -(-len(cells) // columns) * high), "white")
    pen = ImageDraw.Draw(whole)
    for number, (name, small) in enumerate(cells):
        x, y = (number % columns) * (width + 6), (number // columns) * high
        whole.paste(small, (x, y))
        pen.text((x + 4, y + small.height + 4), name, fill="black")
    out.parent.mkdir(parents=True, exist_ok=True)
    whole.save(out, quality=88)
    return str(out)


def strip(path, columns, width):
    """Moments of one clip, evenly spread, the first and the last frame included, and how long it lasts."""
    from PIL import Image

    with tempfile.TemporaryDirectory() as folder:
        shrink = ["-vf", f"scale={width}:-2", "-q:v", "3", f"{folder}/%05d.jpg"]
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), *shrink], check=True)
        frames = sorted(Path(folder).glob("*.jpg"))
        picks = [frames[round(number * (len(frames) - 1) / (columns - 1))] for number in range(columns)]
        return [Image.open(pick).convert("RGB") for pick in picks], len(frames) / FPS


def sheet_of(film, shot, columns=8, width=300):
    """Every take of a shot under its guide: the same moments in the same columns, each with its second."""
    from PIL import Image, ImageDraw

    clips = film.clips(shot)
    if not clips:
        return None
    sources = [("3D", film.folder(shot) / "guide.mp4")] if film.staged(shot) else []
    sources += [(Path(clip).parent.name, film.root / clip) for clip in clips]
    rows = [(name, *strip(path, columns, width)) for name, path in sources]
    high = max(pictures[0].height for _, pictures, _ in rows) + 18
    whole = Image.new("RGB", (columns * width, len(rows) * high), "white")
    pen = ImageDraw.Draw(whole)
    for number, (name, pictures, seconds) in enumerate(rows):
        for column, picture in enumerate(pictures):
            pen.text(
                (column * width + 4, number * high + 3),
                f"{shot} {name}  {seconds * column / (columns - 1):.1f} s",
                fill="black",
            )
            whole.paste(picture, (column * width, number * high + 18))
    out = film.root / "review/sheets" / f"{shot}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    whole.save(out, quality=86)
    return str(out)


def close_look(film, shot, moments=12):
    """The newest take alone, large enough to judge a face, a hand and what they hold."""
    clip = film.clips(shot)[-1:]
    if not clip:
        return None
    pictures, seconds = strip(film.root / clip[0], moments, 480)
    names = [f"{shot} {Path(clip[0]).parent.name}  {seconds * n / (moments - 1):.2f} s" for n in range(moments)]
    return board(list(zip(names, pictures, strict=True)), film.root / "review/sheets" / f"{shot}-close.jpg")


def sheet(film, args):
    for shot in film.shots(args.shots):
        made = close_look(film, shot) if args.close else sheet_of(film, shot)
        if made:
            print(made, flush=True)


# ---- the cut


def first_list(film):
    """Every shot once, in the order and the length of the plan. A start for the real work: choosing the best seconds."""
    shots = [{"shot": shot, "from": 0, "seconds": planned_seconds(film, shot)} for shot in film.plan["shots"]]
    return {"clip_gain": "auto", "shots": shots, "sounds": []}


def moment(places, text, last=False):
    """Film seconds from "S04", "S04+1.5" or "S16-0.3". A shot means its start, or its end with `last`."""
    if isinstance(text, (int, float)):
        return text
    name, shift = re.fullmatch(r"(.+?)([+-][0-9.]+)?", text).groups()
    if name not in places:
        raise SystemExit(f"cut.json names {name}, and that shot is not in the cut")
    return round(places[name][1 if last else 0] + float(shift or 0), 3)


def titled(words, start, seconds):
    """A title over its shot or over black, for the whole length or for a part of it."""
    words = {"text": words} if isinstance(words, str) else words
    begin = start + words.get("at", 0)
    end = min(start + seconds, begin + words.get("seconds", seconds))
    return {key: value for key, value in words.items() if key not in ("at", "seconds")} | {
        "start": round(begin, 3),
        "end": round(end, 3),
    }


def take_gain(film, item, clip, seconds, plain):
    """How loud the own sound of a take plays. "auto" measures it: a sound the plan asks for comes up to its place. The rest
    stays as low as a bed of ambience and is never lifted, because a take can hiss, or say a word that nobody wrote."""
    own = item.get("gain", 1)
    if plain.get("clip_gain") != "auto":
        return item.get("gain", plain.get("clip_gain", 1))
    if not clip or not own:
        return own
    part = item.get("from", 0), round(seconds * item.get("speed", 1), 4)
    if any(line["in_clip"] for line in spoken_line(film, item["shot"])):
        return round(cutter.usual_gain(film.root / clip, "dialogue", *part) * own, 3)
    if film.shot(item["shot"]).get("sound"):
        return round(cutter.usual_gain(film.root / clip, "effect", *part) * own, 3)
    return round(min(1, cutter.usual_gain(film.root / clip, "ambience", *part)) * own, 3)


def placed_gain(film, sound, path):
    """The level of a sound that is placed with "gain": "auto"."""
    if sound.get("gain") != "auto":
        return {}
    spec = film.plan.get("sounds", {}).get(sound.get("sound"), {})
    kind = next((kind for word, kind in SOUNDS.items() if word in spec), "effect")
    return {"gain": cutter.usual_gain(film.root / path, kind, sound.get("from", 0))}


def segment(film, item, start, seconds, plain):
    """One shot of the cut as the editor stores it."""
    clips = {Path(clip).parent.name: clip for clip in film.clips(item["shot"])}
    take = item.get("take") or next(reversed(clips), None)
    if item.get("take") and take not in clips:
        raise SystemExit(f"{item['shot']} has no finished take {take}")
    kept = {key: item[key] for key in ("join", "fade_out", "framing", "look", "speed") if key in item}
    facts = {
        "id": item["shot"],
        "start": start,
        "duration": seconds,
        "clip_in": item.get("from", 0),
        "gain": take_gain(film, item, clips.get(take), seconds, plain),
    }
    if plain.get("look"):
        kept["look"] = {**plain["look"], **kept.get("look", {})}
    return facts | kept | ({"clip": clips[take]} if take else {})


def lasts(film, item, tempo):
    """The seconds of one part of the list. Music keeps its tempo, so whole beats put every cut on the beat."""
    if "beats" in item:
        if not tempo:
            raise SystemExit(
                f"cut.json counts {item.get('shot', 'a black part')} in beats, and no part before it names a bpm"
            )
        return item["beats"] * 60 / tempo
    return item.get("black") or item.get("seconds") or planned_seconds(film, item["shot"])


def beats_beside(film, recording):
    """The beats of a score that `film.py sound` measured, or None."""
    path = (film.root / recording).with_name("beats.json")
    return json.loads(path.read_text()) if path.is_file() else None


def tempo_of(film, wanted):
    """The real tempo of the first score in the list. The music model plays a little faster or slower than it was asked to."""
    recordings = [one.get("path") or film.sound(one["sound"]) for one in wanted.get("sounds", [])]
    return next((facts["bpm"] for one in recordings if (facts := beats_beside(film, one))), None)


def off_the_beat(film, edit):
    """For each measured score: how many cuts fall on a beat, and which ones do not."""
    for sound in edit["sounds"]:
        facts, begin = beats_beside(film, sound["path"]), sound["at"]
        if not facts:
            continue
        end = min(begin + sound.get("duration", math.inf), begin + facts["beats"][-1] - sound.get("from", 0))
        cuts = {shot["start"]: shot["id"] for shot in edit["shots"] if begin <= shot["start"] <= end + ON_THE_BEAT}
        late = {}
        for start in cuts:
            second = start - begin + sound.get("from", 0)
            late[start] = second - min(facts["beats"], key=lambda beat, second=second: abs(beat - second))
        off = [
            f"{cuts[start]} at {start:.1f} s ({abs(gap):.2f} s {'late' if gap > 0 else 'early'})"
            for start, gap in late.items()
            if abs(gap) > ON_THE_BEAT
        ]
        name = Path(sound["path"]).parts[-3]
        yield f"{name}: {len(cuts) - len(off)} of {len(cuts)} cuts fall on a beat." + (
            f" Off: {', '.join(off)}." if off else ""
        )


def edit_of(film, wanted):
    """The list with its places in seconds. Every cut lies on a frame, and no rounding adds up."""
    at, tempo, places = 0.0, tempo_of(film, wanted), {}
    edit = {"shots": [], "titles": [], "subtitles": [], "sounds": []}
    for item in wanted["shots"]:
        tempo = item.get("bpm", tempo)
        begin, at = round(at * FPS), at + lasts(film, item, tempo)
        start, seconds = round(begin / FPS, 4), round((round(at * FPS) - begin) / FPS, 4)
        if "shot" in item:
            goes_on = edit["shots"] and edit["shots"][-1]["id"] == item["shot"]
            edit["shots"].append(segment(film, item, start, seconds, wanted))
            first = places.setdefault(item["shot"], (start, start + seconds))
            if goes_on and math.isclose(first[1], start, abs_tol=0.5 / FPS):
                places[item["shot"]] = (first[0], start + seconds)
        if item.get("title"):
            edit["titles"].append(titled(item["title"], start, seconds))
        if item.get("subtitle"):
            edit["subtitles"].append(titled(item["subtitle"], start, seconds))
    for sound in (one for one in wanted.get("sounds", []) if recorded(film, one)):
        begin = max(0, moment(places, sound.get("at", 0)))
        until = {"duration": round(moment(places, sound["until"], last=True) - begin, 3)} if "until" in sound else {}
        plain = {key: value for key, value in sound.items() if key not in ("until", "sound")}
        plain |= {"speech": True} if "say" in film.plan.get("sounds", {}).get(sound.get("sound"), {}) else {}
        path = sound.get("path") or film.sound(sound["sound"])
        edit["sounds"].append({"path": path} | plain | placed_gain(film, sound, path) | {"at": begin} | until)
    return edit


def recorded(film, sound):
    """Whether a sound of the cut can play. A rough film goes on without the ones that are still to come."""
    name = sound.get("sound")
    if "path" in sound or film.sound(name) != name:
        return True
    print(
        f"The film is silent where cut.json plays {name}: it has no recording yet. Run `film.py sound project.json {name}`.",
        flush=True,
    )
    return False


def too_short(film, edit):
    """The shots whose take ends before their place in the film does. The last picture would stand still there."""
    found = []
    for shot in (one for one in edit["shots"] if one.get("clip")):
        needed = shot.get("clip_in", 0) + shot["duration"] * shot.get("speed", 1)
        long = live.seconds_of(film.root / shot["clip"])
        if needed > long + 1.5 / FPS:
            found.append(f"{shot['id']} needs its take until {needed:.2f} s, and the take ends at {long:.2f} s.")
    return found


def plain_numbers(value):
    """The same content however it was written: the editor saves 2.0 as 2 and adds nothing else that counts."""
    if isinstance(value, dict):
        return {
            key: plain_numbers(one) for key, one in value.items() if key != "last_write" and not key.startswith("_")
        }
    if isinstance(value, list):
        return [plain_numbers(one) for one in value]
    return round(float(value), 3) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def producers_cut(film):
    """Whether somebody changed the cut since this script wrote it. Then it is theirs, and this script only plays it."""
    edit, ours = film.root / EDIT, film.root / OURS
    if not edit.is_file():
        return False
    return not ours.is_file() or plain_numbers(json.loads(edit.read_text())) != plain_numbers(
        json.loads(ours.read_text())
    )


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    review.write_atomic(path, content)


def moments_of(shot):
    """Three seconds of the film where a shot shows most: just after its cut, its middle, just before the next cut."""
    start, seconds = shot["start"], shot["duration"]
    edge = min(0.1, seconds / 4)
    return [round(start + edge, 3), round(start + seconds / 2, 3), round(start + seconds - edge, 3)]


def still_of(movie, second, out):
    """One frame of the finished film."""
    grab = ["-ss", str(second), "-i", str(movie), "-frames:v", "1", "-q:v", "3", str(out)]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *grab], check=True)


def film_sheets(movie, edit, home):
    """The finished film on a few pages: every shot in three frames, in the order a viewer sees them."""
    pages = [edit["shots"][at : at + SHOTS_ON_A_PAGE] for at in range(0, len(edit["shots"]), SHOTS_ON_A_PAGE)]
    made = []
    for number, page in enumerate(pages, 1):
        moments = [(one["id"], second) for one in page for second in moments_of(one)]
        with tempfile.TemporaryDirectory() as folder:
            stills = [(f"{name}  {second:.1f} s", Path(folder) / f"{second}.jpg") for name, second in moments]
            for (_, second), (_, out) in zip(moments, stills, strict=True):
                still_of(movie, second, out)
            made.append(board(stills, home / f"{movie.stem}-{number}.jpg", columns=6, width=320))
    return made


def choose(film, edit):
    """Mark the takes that the cut uses, so the editor and the board show the same ones."""
    used = {one["id"]: Path(one["clip"]).parent.name for one in edit["shots"] if one.get("clip")}

    def change(data):
        for shot in data["shots"]:
            shot["selected"] = used.get(shot["id"], shot.get("selected"))
        return data

    review.update(film.project, change, review.validate)


def cut(film, args):
    """From the list to a film. A cut the producer changed in the editor is played as it is."""
    register(film)
    if not (film.root / LIST).is_file():
        write(film.root / LIST, first_list(film))
    if producers_cut(film):
        print(f"The producer changed {EDIT}. I play their cut and leave it alone.")
    else:
        edit = edit_of(film, json.loads((film.root / LIST).read_text()))
        for path in (film.root / EDIT, film.root / OURS):
            write(path, edit)
        choose(film, edit)
    edit = json.loads((film.root / EDIT).read_text())
    with tempfile.TemporaryDirectory(dir=film.root / "work") as folder:
        rough = Path(folder) / "film.mp4"
        facts = cutter.render(film.project, rough, args.size, args.grain, args.loudness)
        out = publish(film, rough)
    print(json.dumps(facts | {"film": str(out)}))
    for page in film_sheets(out, edit, film.root / "review/film"):
        print("look at", page)
    for shot in too_short(film, edit):
        print("stands still:", shot)
    print(*off_the_beat(film, edit), sep="\n")
    runner.register_export(film.project, str(out.relative_to(film.root)), f"Cut {out.stem[-3:].lstrip('0')}", "video")


def publish(film, rough):
    """The finished film under the next free number. Two cuts at once become two films."""
    home, name = film.root / "08-exports", re.sub(r"[^\w]+", "-", film.data["title"].lower()).strip("-")
    home.mkdir(parents=True, exist_ok=True)
    while True:
        numbers = [int(found[1]) for one in home.glob("*.mp4") if (found := re.search(r"-v(\d{3})\.mp4$", one.name))]
        out = home / f"{name}-v{max(numbers, default=0) + 1:03}.mp4"
        with suppress(FileExistsError):
            os.link(rough, out)
            return out


def words(film, args):
    """The check before any GPU time: read the words as the model will read them."""
    warn_of_new(film, film.shots(args.shots))
    for shot in film.shots(args.shots):
        print(f"SHOT {shot}")
        warn(film, shot)
        for step, prompt, _ in photo_steps(film, shot):
            print(f"PICTURE, {step}\n{prompt}\n")
        print("VIDEO\n" + shot_words(film, shot, with_portrait(film, shot)) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="step", required=True)
    new = sub.add_parser("start")
    new.add_argument("folder", type=Path)
    new.add_argument("title")
    steps = {
        "cast": cast,
        "stage": stage,
        "photo": photo,
        "sound": sound,
        "shoot": shoot,
        "sheet": sheet,
        "cut": cut,
        "words": words,
    }
    for name in steps:
        step = sub.add_parser(name)
        step.add_argument("project", type=Path)
        step.add_argument("shots", nargs="*", help="Shots, or names for `cast`. Everything when left out")
        step.add_argument("--quick", action="store_true", help="stage: the first stills only")
        step.add_argument("--again", action="store_true", help="Make a new version of what exists")
        step.add_argument("--close", action="store_true", help="sheet: the newest take alone, in large pictures")
        step.add_argument("--mend", help="photo: one small change on the present photo of one shot, in a sentence")
        step.add_argument(
            "--own",
            help="photo, shoot: this picture or clip of the production folder becomes the photo or a take of one shot",
        )
        step.add_argument("--pick", help="cast, photo: this version is the one from now on, such as v003")
        step.add_argument(
            "--takes", type=int, default=1, help="shoot: so many takes. cast: so many faces to choose from"
        )
        step.add_argument("--draft", action="store_true", help="shoot: smaller and about twice as fast")
        step.add_argument("--seed", type=int)
        step.add_argument("--size", type=cutter.sides, help="cut: the size of the film, such as 1920x1080")
        step.add_argument("--grain", type=int, default=5, help="cut: 0 to 20")
        step.add_argument("--loudness", type=float, default=-14, help="cut: LUFS")
    for step in sub.choices.values():
        step.add_argument("--server", default=os.environ.get("STUDIO_URL"), help="Defaults to settings.api_base")
    args = parser.parse_args()
    if args.step == "start":
        start(args)
        return
    try:
        steps[args.step](Film(args.project), args)
    except live.Away as error:
        raise SystemExit(
            f"{error} What it already took stays there: run the same command again when it is back."
        ) from error


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    main()
