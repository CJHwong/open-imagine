"""People and animals of the stage, and the actions a scene file can give them.

Every action takes a start and an end in seconds of the stage clock. A target is a place in metres, the name of a prop
or a person, or (name, part) such as ("AHE", "grip.R"). It runs inside Blender.
"""

import math

import bpy
from mathutils import Matrix, Vector
from stage_body import ANKLE, Body, ball, joined, melted, paint, tube
from stage_motion import Recording

FPS = 24
UP = Vector((0, 0, 1))
CAST = {}  # people, animals and objects that play a part, by name
THINGS = {}  # props and set pieces by name
MODELS = {}  # the first animal of each build


def ease(share):
    share = min(1.0, max(0.0, share))
    return share * share * (3 - 2 * share)


def shortest(turn):
    return (turn + math.pi) % (2 * math.pi) - math.pi


def level(changes, seconds):
    """The value of a slowly changing number: every change is (start, end, wanted)."""
    value = 0.0
    for start, end, wanted in changes:
        if seconds >= start:
            value += (wanted - value) * ease((seconds - start) / max(0.01, end - start))
    return value


def where(target):
    """The place of a target now."""
    if isinstance(target, str):
        return THINGS[target].place.copy() if target in THINGS else CAST[target].joint("head")
    if isinstance(target[0], str):
        return CAST[target[0]].joint(target[1])
    return Vector(target) if len(target) == 3 else Vector((*target, 0))


def yaw_toward(place, target):
    """Degrees, or a target to turn to. 0 looks at the first camera, 90 looks right."""
    if isinstance(target, (int, float)):
        return math.radians(target)
    goal = where(target)
    return math.atan2(goal.x - place.x, -(goal.y - place.y))


def square(along, side):
    """A rotation whose y goes `along` and whose x stays near `side`."""
    y = along.normalized()
    z = side.cross(y).normalized()
    return Matrix((y.cross(z), y, z)).transposed()


def swing(rest_along, rest_side, along, side):
    return square(along, side) @ square(Vector(rest_along), Vector(rest_side)).inverted()


def bend(root, goal, upper, lower, toward):
    """The middle joint and the end of a limb that reaches for `goal` and bends `toward` a side."""
    line = goal - root
    length = min(max(line.length, abs(upper - lower) + 1e-3), (upper + lower) * 0.999)
    line.normalize()
    before = (upper * upper + length * length - lower * lower) / (2 * length)
    out = toward - line * toward.dot(line)
    out = out.normalized() if out.length > 1e-5 else UP
    middle = root + line * before + out * math.sqrt(max(0.0, upper * upper - before * before))
    return middle, root + line * length


class Mover:
    """Where somebody stands and which way they face, over time."""

    def __init__(self, name, at, face):
        self.name = name
        self.origin, self.floor = Vector((at[0], at[1])), at[2] if len(at) == 3 else 0.0
        self.walks, self.turns, self.climbs = [], [], []
        self.first_yaw = yaw_toward(Vector((*self.origin, 0)), face)
        self.looks = []
        CAST[name] = self

    def place_at(self, seconds):
        place = self.origin
        for start, end, before, after in self.walks:
            if seconds >= start:
                place = before.lerp(after, self._pace(seconds - start, end - start))
        return place

    def floor_at(self, seconds):
        """The height of the ground under them."""
        floor = self.floor
        for start, end, before, after in self.climbs:
            if seconds >= start:
                floor = before + (after - before) * self._pace(seconds - start, end - start)
        return floor

    def _climb(self, start, end, to):
        """Three numbers name the floor of the goal too. A prop or a person as the goal changes no floor."""
        if len(to) == 3 and not isinstance(to[0], str) and not isinstance(to, str):
            self.climbs.append((start, end, self.floor_at(start), to[2]))

    @staticmethod
    def _pace(gone, whole):
        """Steady in the middle, with a short start and stop."""
        if whole <= 0:
            return 1.0
        share, ramp = min(1.0, max(0.0, gone / whole)), min(0.35, 0.35 / whole)
        speed = 1 / (1 - ramp)
        if share < ramp:
            return speed * share * share / (2 * ramp)
        if share > 1 - ramp:
            return 1 - speed * (1 - share) ** 2 / (2 * ramp)
        return speed * (share - ramp / 2)

    def yaw_at(self, seconds):
        yaw = self.first_yaw
        for start, end, wanted in sorted(self.turns):
            if seconds >= start:
                yaw += shortest(wanted - yaw) * ease((seconds - start) / max(0.01, end - start))
        return yaw

    def speed_at(self, seconds):
        return (self.place_at(seconds + 0.05) - self.place_at(seconds - 0.05)).length / 0.1

    def turn(self, start, end, face):
        place = self.place_at(start)
        self.turns.append((start, end, yaw_toward(Vector((*place, 0)), face)))
        return self

    def appear(self, moment, at, face):
        """Stand somewhere else at once, for another part of the scene. No camera may film this moment."""
        self.walks.append((moment, moment, self.place_at(moment).copy(), Vector((at[0], at[1]))))
        self._climb(moment, moment, at)
        self.turns.append((moment, moment, yaw_toward(Vector((at[0], at[1], 0)), face)))
        return self

    def walk(self, start, end, to, face=None):
        """Go to a place. They turn the way they go first, and to `face` on arrival. A short time makes it a run.
        A third number is the height of the floor there: stairs, a stage, a roof."""
        before, goal = self.place_at(start).copy(), where(to)
        after = Vector((goal.x, goal.y))
        self.turns.append((start - 0.15, start + 0.35, yaw_toward(Vector((*before, 0)), (*after, 0))))
        self._climb(start, end, to)
        self.walks.append((start, end, before, after))
        if face is not None:
            self.turns.append((end - 0.35, end + 0.2, yaw_toward(Vector((*after, 0)), face)))
        return self

    def slide(self, start, end, to):
        """Go to a place without a turn: step back, step aside, roll backwards."""
        self._climb(start, end, to)
        self.walks.append((start, end, self.place_at(start).copy(), where(to).xy))
        return self

    def look(self, start, at, seconds=0.35):
        """Turn the head to a target and keep it there. `None` looks ahead again."""
        self.looks.append((start, start + seconds, at))
        return self

    def busy(self, seconds):
        """Whether anything of them moves now. Who only sits and breathes needs a picture now and then, not every frame."""
        return True

    def gaze(self, seconds, eye, ahead):
        line = ahead
        for start, end, target in self.looks:
            if seconds >= start:
                goal = (where(target) - eye).normalized() if target is not None else ahead
                line = line.normalized().lerp(goal, ease((seconds - start) / max(0.01, end - start)))
        return line.normalized()


class Person(Mover):
    """One actor. The colours are the clothes; the picture model and the prompt make the person."""

    def __init__(self, name, at, face, height, colors, **shape):
        super().__init__(name, at, face)
        self.body, self.height = Body(name, height, colors, **shape), height
        self.hands = {"L": [], "R": []}
        self.low, self.back, self.knees, self.bow, self.clips, self.prints = [], [], [], [], [], None
        self.seats = []  # (from, until, where the seat is)

    # ---- what a scene file can ask for

    def reach(self, start, end, hand, to):
        """Bring the hand "L" or "R" to a target by `end`, and keep it there.

        A target {"front": .35, "up": 1.0, "side": .1} is measured from the standing person, for example to carry a tray,
        and goes down with them when they kneel or sit. ("AHE", "shin.R") is their own knee, to rest a hand on it."""
        self.hands[hand].append((start, end, to))
        return self

    def rest(self, start, end, hand):
        self.hands[hand].append((start, end, None))
        return self

    def lean(self, start, end, degrees):
        self.bow.append((start, end, math.radians(degrees)))
        return self

    def crouch(self, start, end, amount=0.45):
        return self._lower(start, end, amount, 0.10 * amount, 0, 32 * amount)

    def kneel(self, start, end):
        """Down on both knees."""
        return self._lower(start, end, 0.45, 0, 1, 8)

    def sit(self, start, end, on, face=None, at=None):
        """Sit on a prop. They step in front of it first, so walk them near it before `start`. `at` is their place on a
        bench or a sofa where more than one can sit."""
        seat = THINGS[on]
        spot = seat.place.copy() if at is None else where(at)
        yaw = self.yaw_at(start) if face is None else yaw_toward(spot, face)
        self.walks.append((start - 0.6, start, self.place_at(start - 0.6).copy(), self._before(spot.xy, yaw)))
        self.turns.append((start - 0.6, start, yaw))
        self.seats.append((start, math.inf, spot.xy.copy()))
        top = seat.height_at(spot) - self.floor_at(start)
        return self._lower(start, end, 1 - (top + 0.085 * self.height) / (0.523 * self.height), 0.21, 0, 6)

    def appear(self, moment, at, face):
        """They stand there. Who sat before leaves the seat behind."""
        self.stand(moment, moment)
        return super().appear(moment, at, face)

    def stand(self, start, end):
        if self.seats and start < self.seats[-1][1]:
            here, (sat, _, seat) = self.place_at(start).copy(), self.seats[-1]
            self.seats[-1] = (sat, start, seat)
            self.walks.append((start, start, here, here))
        return self._lower(start, end, 0, 0, 0, 0)

    def _before(self, seat, yaw):
        """Where the feet are when the hips are on a seat."""
        return seat + Vector((math.sin(yaw), -math.cos(yaw))) * 0.21 * self.height

    def _seat_at(self, seconds):
        return next((seat for start, end, seat in self.seats if start <= seconds < end), None)

    def place_at(self, seconds):
        """Who turns on a stool stays on it: the feet go round."""
        seat = self._seat_at(seconds)
        return super().place_at(seconds) if seat is None else self._before(seat, self.yaw_at(seconds))

    def recorded(self, start, recording, take_from=0.0, seconds=None, speed=1.0, still=False):
        """Play recorded human motion from where they stand: a BVH file, or a Recording that several people share.
        `still` keeps them on the spot."""
        recording = recording if isinstance(recording, Recording) else Recording(recording)
        seconds = seconds or (recording.seconds - take_from) / speed
        _, hips, front = recording.at(take_from)
        turn = Matrix.Rotation(self.yaw_at(start) - front, 3, "Z")
        clip = {"start": start, "end": start + seconds, "take": recording, "from": take_from, "speed": speed}
        clip |= {"turn": turn, "hips": hips, "place": self.place_at(start).copy(), "still": still}
        self.clips.append(clip)
        _, hips, front = recording.at(take_from + seconds * speed)
        end = clip["place"] if still else clip["place"] + (turn @ (hips - clip["hips"])).xy * self.height
        self.walks.append((clip["end"], clip["end"], end, end))
        self.turns.append((clip["end"], clip["end"], front + self.yaw_at(start) - clip["take"].at(take_from)[2]))
        return self

    # ---- one frame

    def _lower(self, start, end, low, back, knees, bow):
        for changes, wanted in ((self.low, low), (self.back, back), (self.knees, knees), (self.bow, math.radians(bow))):
            changes.append((start, end, wanted))
        return self

    def joint(self, part):
        if not self.body.world:  # somebody looks at them before their own first frame
            return Vector((*self.origin, self.floor + 0.93 * self.height))
        return self.body.joint(part)

    def act(self, seconds, frame):
        turns, hips = self._acted(seconds)
        for clip in self.clips:
            if clip["start"] <= seconds <= clip["end"]:
                turns, hips = self._played(clip, seconds, turns, hips)
        self.body.pose(frame, turns, hips)

    def _played(self, clip, seconds, turns, hips):
        moved, lifted, _ = clip["take"].at(clip["from"] + (seconds - clip["start"]) * clip["speed"])
        gone = clip["turn"] @ (lifted - clip["hips"]) * self.height
        place = clip["place"] if clip["still"] else clip["place"] + gone.xy
        goal = Vector((*place, self.floor_at(seconds) + (lifted.z + ANKLE) * self.height))
        share = 1.0 if clip["start"] <= 0 else ease((seconds - clip["start"]) / 0.3)
        share *= ease((clip["end"] - seconds) / 0.3)
        mixed = {}
        for part, turn in moved.items():
            turn = (clip["turn"] @ turn).to_quaternion()
            mixed[part] = (
                turns[part].to_quaternion().slerp(turn, share).to_matrix() if part in turns else turn.to_matrix()
            )
        return mixed, hips.lerp(goal, share)

    def _footprints(self):
        """Each foot stays where it landed until its next step."""
        tall, first = self.height, self.first_yaw
        prints = {side: [(-9, -9, self._beside(self.origin, first, side, self.floor), first)] for side in "LR"}
        for start, end, before, after in self.walks:
            low, high = self.floor_at(start), self.floor_at(end)
            if end <= start:
                for side in "LR":
                    yaw = self.yaw_at(end + 0.02)
                    prints[side].append((end, end, self._beside(after, yaw, side, high), yaw))
                continue
            steps = max(2, round((after - before).length / (0.40 * tall * (1.5 if self._runs(start, end) else 1))))
            beat = (end - start) / (steps + 0.75)
            for step in range(steps + 1):
                side, lands = "RL"[step % 2], start + beat * min(steps + 0.75, step + 0.70)
                share = 1.0 if step >= steps - 1 else (step + 0.75) / steps
                yaw, floor = self.yaw_at(lands), low + (high - low) * share
                spot = self._beside(before.lerp(after, share), yaw, side, floor)
                prints[side].append((start + beat * max(0, step - 0.25), lands, spot, yaw))
        for start, end, _ in self.turns:
            if any(walk[0] - 0.2 <= start <= walk[1] - 0.4 for walk in self.walks if walk[1] > walk[0]):
                continue
            for order, side in enumerate("LR"):
                begin, yaw = start + (end - start) * 0.45 * order, self.yaw_at(end + 0.01)
                lands = begin + max(0.25, (end - start) * 0.55)
                spot = self._beside(self.place_at(end), yaw, side, self.floor_at(end))
                prints[side].append((begin, lands, spot, yaw))
        return {side: sorted(steps, key=lambda step: step[0]) for side, steps in prints.items()}

    def _runs(self, start, end):
        return self.speed_at((start + end) / 2) > 2.2

    def _beside(self, place, yaw, side, floor):
        spot = place + Vector((math.cos(yaw), math.sin(yaw))) * 0.058 * self.height * (1 if side == "L" else -1)
        return Vector((*spot, floor))

    def _foot(self, side, seconds):
        """Where the ankle is, which way the foot points, and how high it lifts."""
        (_, _, spot, yaw), *steps = self.prints[side]
        lift = 0.0
        for start, end, goal, wanted in steps:
            if seconds < start:
                break
            share = min(1.0, (seconds - start) / max(0.01, end - start))
            change = shortest(wanted - yaw)
            stepping = share < 1 and ((goal - spot).length > 0.02 or abs(change) > 0.1)
            lift = (
                math.sin(share * math.pi) * 0.07 * self.height * (1 + self.speed_at(seconds) * 0.3) if stepping else 0.0
            )
            spot, yaw = spot.lerp(goal, ease(share)), yaw + change * ease(share)
        return spot, yaw, lift

    def _acted(self, seconds):
        """World turns of every part, and the hips, from the actions that were asked for."""
        self.prints = self.prints or self._footprints()
        tall, yaw, place = self.height, self.yaw_at(seconds), self.place_at(seconds)
        facing = Matrix.Rotation(yaw, 3, "Z")
        speed = self.speed_at(seconds) if self._seat_at(seconds) is None else 0.0
        now = {
            "facing": facing,
            "yaw": yaw,
            "walks": min(1.0, speed / 0.8),
            "runs": min(1.0, max(0.0, (speed - 1.8) / 1.4)),
        }
        now |= {"low": level(self.low, seconds), "knees": level(self.knees, seconds), "bow": level(self.bow, seconds)}
        feet = {side: self._foot(side, seconds) for side in "LR"}
        apart = (feet["L"][0] - feet["R"][0]).xy
        now["ground"] = min(self.floor_at(seconds), feet["L"][0].z, feet["R"][0].z)
        now["stride"] = apart.dot((facing @ Vector((0, -1, 0))).xy) / (0.4 * tall) if now["walks"] else 0.0
        high = 0.523 * tall - max(0.0, apart.length - 0.12 * tall) * 0.16 - 0.03 * tall * now["runs"]
        hips = Vector((*place, now["ground"] + high * (1 - now["low"])))
        hips += facing @ Vector((0, level(self.back, seconds) * tall, 0))
        turns, joints = self._trunk(now, hips, seconds)
        for side, sign in (("L", 1), ("R", -1)):
            self._leg(turns, now, joints, side, sign, feet[side])
            self._arm(turns, now, joints, side, sign, seconds)
        return turns, hips

    def _trunk(self, now, hips, seconds):
        tall, facing = self.height, now["facing"]
        ahead = 0.05 * now["walks"] + 0.18 * now["runs"]
        twist = now["stride"] * now["walks"]
        low, high = (Matrix.Rotation(now["bow"] * share + ahead * 0.7, 3, "X") for share in (0.65, 1.0))
        turns = {
            "hips": facing @ Matrix.Rotation(twist * 0.10, 3, "Z") @ Matrix.Rotation(now["bow"] * 0.25, 3, "X"),
            "spine": facing @ low,
            "chest": facing @ Matrix.Rotation(-twist * 0.12, 3, "Z") @ high,
        }
        spine = hips + turns["hips"] @ Vector((0, 0, 0.065 * tall))
        chest = spine + turns["spine"] @ Vector((0, 0, 0.10 * tall))
        eye = chest + turns["chest"] @ Vector((0, 0, 0.22 * tall))
        line = facing.inverted() @ self.gaze(seconds, eye, facing @ Vector((0, -1, -0.02)))
        side = max(-1.25, min(1.25, math.atan2(line.x, -line.y)))
        up = max(-0.9, min(0.7, math.asin(max(-1.0, min(1.0, line.z)))))
        turns["neck"] = (
            facing @ Matrix.Rotation(side * 0.45, 3, "Z") @ Matrix.Rotation(now["bow"] * 0.5 - up * 0.4, 3, "X")
        )
        turns["head"] = facing @ Matrix.Rotation(side, 3, "Z") @ Matrix.Rotation(-up, 3, "X")
        return turns, {"hips": hips, "chest": chest}

    def _leg(self, turns, now, joints, side, sign, foot):
        tall, (spot, yaw, lift) = self.height, foot
        behind = now["facing"] @ Vector((0, 0.235 * tall * now["knees"], 0))
        ankle = spot + behind + Vector((0, 0, ANKLE * tall + lift))
        middle = now["yaw"] + shortest(yaw - now["yaw"]) / 2
        forward = Matrix.Rotation(middle, 3, "Z") @ Vector((sign * 0.24 * now["low"], -1, -0.6 * now["knees"]))
        top = joints["hips"] + turns["hips"] @ Vector((sign * 0.052 * tall, 0, -0.010 * tall))
        knee, end = bend(top, ankle, 0.242 * tall, 0.238 * tall, forward)
        across = -forward.cross(UP)
        turns[f"thigh.{side}"] = swing((0, 0, -1), (1, 0, 0), knee - top, across)
        turns[f"shin.{side}"] = swing((0, 0, -1), (1, 0, 0), end - knee, across)
        toe = min(0.7, lift * 5) + 1.1 * now["knees"]
        turns[f"foot.{side}"] = Matrix.Rotation(yaw, 3, "Z") @ Matrix.Rotation(toe, 3, "X")

    def _arm(self, turns, now, joints, side, sign, seconds):
        tall, chest, facing = self.height, turns["chest"], now["facing"]
        shoulder = joints["chest"] + chest @ Vector((sign * 0.10 * tall, 0, 0.112 * tall))
        swinging = sign * now["stride"] * 0.13 * now["walks"]
        hanging = Vector((sign * 0.030, -0.03 + swinging, -0.300))
        running = Vector((sign * 0.05, -0.12 + swinging * 1.6, -0.17))
        idle = shoulder + chest @ (hanging.lerp(running, now["runs"]) * tall)
        hand, busy = idle, 0.0
        for start, end, target in self.hands[side]:
            if seconds >= start:
                share = ease((seconds - start) / max(0.01, end - start))
                goal = idle if target is None else self._goal(target, now, seconds, sign, joints["hips"].z)
                hand, busy = hand.lerp(goal, share), busy + ((target is not None) - busy) * share
        hand = hand - (hand - shoulder).normalized() * 0.05 * tall * busy  # the palm touches, not the wrist
        outward = Vector((sign * (0.15 + 0.40 * busy), 0.8, -0.75))  # an arm that hangs keeps its elbow at the body
        elbow, wrist = bend(shoulder, hand, 0.168 * tall, 0.147 * tall, facing @ outward)
        turns[f"collar.{side}"] = chest
        turns[f"arm.{side}"] = swing((sign, 0, 0), (0, -1, 0), elbow - shoulder, facing @ Vector((0, -1, 0.2)))
        turns[f"fore.{side}"] = swing((sign, 0, 0), (0, -1, 0), wrist - elbow, facing @ Vector((0, -1, 0.4)))
        turns[f"hand.{side}"] = turns[f"fore.{side}"]

    def _goal(self, target, now, seconds, sign, hips):
        if not isinstance(target, dict):
            return where(target)
        up = target.get("up", 1.0) - (0.523 * self.height - (hips - now["ground"]))
        own = Vector((sign * target.get("side", 0.0), -target.get("front", 0.3), up))
        return Vector((*self.place_at(seconds), now["ground"])) + now["facing"] @ own


LEG, TAIL = 0.42, 0.17  # of an animal: half of a leg to its height, and one of four pieces of the tail to its length


class Animal(Mover):
    """A cat, a dog or anything else on four legs, made of parts that follow a few joints."""

    def __init__(self, name, at, face, height, length, colors, tail=True, ears=0.05):
        super().__init__(name, at, face)
        self.high, self.long, self.down, self.eats, self.places = height, length, [], [], {}
        self.paws = {"L": [], "R": []}
        self.lift = 0.0  # metres above the floor, for a cat on a stool or a counter
        coat, pale, build = paint(colors["coat"]), paint(colors["belly"]), (height, length, tail, ears)
        self.tones = coat.name, pale.name
        self.parts = self._like(MODELS[build], coat, pale) if build in MODELS else self._model(coat, pale, tail, ears)
        MODELS.setdefault(build, self)
        for part, thing in self.parts.items():
            thing.name, thing.rotation_mode = f"{name} {part}", "QUATERNION"

    def _like(self, first, coat, pale):
        """The body of an animal that is there already, in other colours. A row of twenty cats then takes no time."""
        colors = dict(zip(first.tones, (coat, pale), strict=True))

        def copied(thing, parent=None):
            made = thing.copy()
            made.parent = parent
            bpy.context.scene.collection.objects.link(made)
            for slot in made.material_slots:
                wanted = colors.get(slot.material.name, slot.material)
                slot.link = "OBJECT"
                slot.material = wanted
            for child in thing.children:
                copied(child, made)
            return made

        return {part: copied(thing) for part, thing in first.parts.items()}

    def _model(self, coat, pale, tail, ears):
        height, length, thick = self.high, self.long, self.long * 0.17
        parts = {
            "body": self._piece([*self._sausage(length * 0.62, thick, thick * 0.9)], coat, length * 0.03),
            "neck": self._piece([*self._sausage(length * 0.20, thick * 0.80, thick * 0.66)], coat, length * 0.03),
            "head": self._skull(thick, ears, coat, pale),
        }
        for side in "LR":
            parts[f"haunch {side}"] = self._piece(
                [ball((0, 0, 0), (thick * 0.52, thick * 1.12, thick * 0.92))], coat, 0
            )
        for corner in ("front.L", "front.R", "hind.L", "hind.R"):
            parts[f"upper {corner}"] = self._piece([*self._sausage(height * LEG, thick * 0.42, thick * 0.32)], coat, 0)
            lower = self._piece([*self._sausage(height * LEG, thick * 0.32, thick * 0.26)], coat, 0)
            parts[f"lower {corner}"] = self._with_paw(lower, height * LEG, thick, pale)
        for number in range(4 if tail else 0):
            parts[f"tail {number}"] = self._piece([*self._sausage(length * TAIL, thick * 0.2, thick * 0.18)], coat, 0)
        return parts

    def _with_paw(self, leg, end, thick, pale):
        self._piece([ball((0, end, 0), thick * 0.34, 14)], pale, 0).parent = leg
        return leg

    @staticmethod
    def _sausage(length, wide, narrow):
        """A soft tube from the origin along y, so a part can point at its next joint."""
        end = (0, length, 0)
        return tube((0, 0, 0), end, wide, narrow), ball((0, 0, 0), wide, 16), ball(end, narrow, 16)

    @staticmethod
    def _piece(pieces, color, detail):
        made = joined(pieces)
        made.data.materials.clear()
        made.data.materials.append(color)
        for face in made.data.polygons:
            face.use_smooth = True
        return melted(made, detail) if detail else made

    def _skull(self, thick, ears, coat, pale):
        """The head looks along y."""
        size = thick * 0.95
        head = self._piece([ball((0, 0, 0), (size, size * 1.05, size * 0.9))], coat, 0)
        extras = [(ball((0, size * 0.86, -size * 0.28), (size * 0.40, size * 0.36, size * 0.28)), pale)]
        extras += [
            (ball((side * size * 0.42, size * 0.86, size * 0.18), size * 0.15, 12), paint("#16130c"))
            for side in (1, -1)
        ]
        for side in (1, -1):
            extras.append(
                (
                    tube(
                        (side * size * 0.55, 0, size * 0.6),
                        (side * size * 0.7, 0, size * 0.6 + ears),
                        size * 0.36,
                        0.002,
                    ),
                    coat,
                )
            )
        for extra, color in extras:
            extra.data.materials.append(color)
            extra.parent = head
        return head

    def sit(self, start, end):
        self.down.append((start, end, 1))
        return self

    def stand(self, start, end):
        self.down.append((start, end, 0))
        return self

    def paw(self, start, end, side="R", up=True):
        """Lift a front paw beside the ear by `end` and keep it there, like a lucky cat. `up=False` puts it down."""
        self.paws[side].append((start, end, float(up)))
        return self

    def eat(self, start, end, at):
        """Lower the head to a bowl."""
        self.eats.append((start, end, at))
        return self

    def busy(self, seconds):
        acts = [*self.walks, *self.turns, *self.down, *self.looks, *self.eats, *self.paws["L"], *self.paws["R"]]
        return any(start - 0.3 <= seconds <= end + 0.8 for start, end, *_ in acts)

    def joint(self, part):
        return self.places.get(part, Vector((*self.origin, self.floor + self.high))).copy()

    def act(self, seconds, frame):
        facing = Matrix.Rotation(self.yaw_at(seconds), 3, "Z")
        base = Vector((*self.place_at(seconds), self.floor_at(seconds) + self.lift))
        sits = level(self.down, seconds)
        half, high = self.long * 0.31, self.high
        chest = base + facing @ Vector((0, -half * (1 - 0.62 * sits), high * (0.86 + 0.12 * sits)))
        hips = base + facing @ Vector((0, half * (1 - 0.50 * sits), high * (0.86 - 0.52 * sits)))
        self._limbs(seconds, frame, facing, base, chest, hips, sits)
        self._face(seconds, frame, facing, chest, sits)
        self._put("body", frame, hips, chest - hips, facing)
        self._haunches(frame, facing, base, hips, sits)
        self._tail(seconds, frame, facing, base, hips, sits)

    def _haunches(self, frame, facing, base, hips, sits):
        """The thighs. They carry a cat that sits: without them its back slopes like a slide."""
        thick = self.long * 0.17
        for sign, side in ((1, "L"), (-1, "R")):
            stands = hips + facing @ Vector((sign * thick * 0.55, 0, -self.high * 0.10))
            seated = Vector(
                (*(hips + facing @ Vector((sign * thick * 0.92, -thick * 0.45, 0))).xy, base.z + thick * 0.95)
            )
            line = Vector((0, 0.35, -1)).lerp(Vector((0, -1, 0.30)), sits)
            self._put(f"haunch {side}", frame, stands.lerp(seated, sits), facing @ line, facing)

    def _tail(self, seconds, frame, facing, base, hips, sits):
        """It stands up behind an animal that walks, and lies around the feet of one that sits."""
        thick, rising = self.long * 0.17, Vector((0, 0.75, 0.70))
        ground = Vector((*(hips + facing @ Vector((thick * 0.3, thick * 0.9, 0))).xy, base.z + thick * 0.25))
        root = hips.lerp(ground, sits)
        for number in range(sum(part.startswith("tail") for part in self.parts)):
            turn = math.radians(50 + 42 * number)
            line = rising.normalized().lerp(Vector((math.sin(turn), math.cos(turn), 0)), sits)
            self._put(f"tail {number}", frame, root, facing @ line, facing)
            root = root + (facing @ line).normalized() * self.long * TAIL
            rising = rising + Vector((0, -0.15, 0.35 + 0.12 * math.sin(seconds * 2 + number)))

    def _limbs(self, seconds, frame, facing, base, chest, hips, sits):
        gone = sum(
            (min(end, max(start, seconds)) - start) * (after - before).length / max(0.01, end - start)
            for start, end, before, after in self.walks
        )
        going = min(1.0, self.speed_at(seconds) / 0.3)
        for corner, root, phase in (
            ("front.L", chest, 0),
            ("front.R", chest, 0.5),
            ("hind.L", hips, 0.5),
            ("hind.R", hips, 0),
        ):
            sign, front = 1 if corner.endswith("L") else -1, corner.startswith("front")
            cycle = (gone / (self.long * 0.9) + phase) % 1
            step = (0.5 - cycle / 0.6 if cycle < 0.6 else (cycle - 0.6) / 0.4 - 0.5) * self.long * 0.3 * going
            lift = math.sin((cycle - 0.6) / 0.4 * math.pi) * self.high * 0.18 * going if cycle > 0.6 else 0
            along = (root - base).dot(facing @ Vector((0, 1, 0))) - step - self.long * (0.05 if front else 0.27) * sits
            wide = self.long * (0.085 - 0.03 * sits if front else 0.085 + 0.07 * sits)
            paw = base + facing @ Vector((sign * wide, along, 0.015 + lift))
            top = root + facing @ Vector((sign * wide, 0, -self.high * 0.08))
            raised = level(self.paws[corner[-1]], seconds) if front else 0.0
            paw = paw.lerp(
                root + facing @ Vector((sign * self.long * 0.21, -self.long * 0.24, self.high * 0.46)), raised
            )
            elbow = Vector((sign * raised, 1 - 2 * raised, -raised)) if front else Vector((0, -1, sits))
            knee, end = bend(top, paw, self.high * LEG, self.high * LEG, facing @ elbow)
            self._put(f"upper {corner}", frame, top, knee - top, facing)
            self._put(f"lower {corner}", frame, knee, end - knee, facing)

    def _face(self, seconds, frame, facing, chest, sits):
        raised = chest + facing @ Vector((0, -self.long * (0.17 - 0.06 * sits), self.high * (0.30 + 0.10 * sits)))
        line = self.gaze(seconds, raised, facing @ Vector((0, -1, -0.05)))
        line.z = max(-0.8, min(0.45, line.z))  # a cat lifts its eyes, not its whole skull
        head = raised
        for start, end, bowl in self.eats:
            if start <= seconds:
                share = ease((seconds - start) / 0.5) * (1 - ease((seconds - end) / 0.5))
                food = where(bowl) + Vector((0, 0, 0.05 + 0.010 * math.sin(seconds * 9)))
                back = Vector((*(chest - food).xy.normalized(), 0.75)).normalized()
                head, line = head.lerp(food + back * self.long * 0.26, share), line.lerp(-back, share)
        self.places |= {"head": head, "chest": chest, "back": chest}
        self._put("neck", frame, chest, head - chest, facing)
        self._put("head", frame, head, line, facing, side=line.cross(Vector((0, 0, 1))))

    def _put(self, part, frame, root, line, facing, side=None):
        """A part from its joint along a line, with its top up. A head that looks to the side of the body needs its own `side`."""
        if frame is None:
            return
        thing = self.parts[part]
        thing.location = root
        thing.rotation_quaternion = square(line, side or facing @ Vector((-1, 0, 0))).to_quaternion()
        thing.keyframe_insert("location", frame=frame)
        thing.keyframe_insert("rotation_quaternion", frame=frame)


class Model(Mover):
    """An object that plays a part: a robot, a toy, a car, a product. One solid piece that glides, turns, rises and tilts."""

    def __init__(self, name, at, face, pieces):
        super().__init__(name, at, face)
        self.rises, self.tilts, self.carried = [], [], []
        body = joined([THINGS.pop(piece.name).mesh for piece in pieces])
        corners = [Vector(corner) for corner in body.bound_box]
        self.high = max(corner.z for corner in corners)
        self.long = max(max(corner[axis] for corner in corners) * 2 for axis in (0, 1))
        self.front = Vector((0, min(corner.y for corner in corners) * 0.8, self.high * 0.8))
        head = bpy.data.objects.new(f"{name} head", None)
        bpy.context.scene.collection.objects.link(head)
        head.parent, head.location, head.rotation_euler = body, self.front, (0, 0, math.pi)
        body.name, body.rotation_mode = f"{name} body", "QUATERNION"
        edges = body.modifiers.new("edges", "BEVEL")
        edges.width, edges.segments = 0.05 * min(self.high, self.long), 3
        self.parts, self.now = {"body": body, "head": head}, self.stands(0)

    def rise(self, start, end, height):
        """Lift off the floor to this height in metres: a jump, a step, a flight."""
        self.rises.append((start, end, height))
        return self

    def tilt(self, start, end, degrees):
        """Lift the front by degrees, or lower it below zero. Up and down again is a nod."""
        self.tilts.append((start, end, degrees))
        return self

    def held(self, start, end, by, hand="R", offset=(0, 0, 0)):
        """Go with a hand from start to end."""
        self.carried.append((start, end, by, hand, Vector(offset)))
        return self

    def busy(self, seconds):
        acts = [*self.walks, *self.turns, *self.rises, *self.tilts, *self.carried]
        return any(start - 0.3 <= seconds <= end + 0.5 for start, end, *_ in acts)

    def stands(self, seconds):
        """Its place and its turn now."""
        base = Vector((*self.place_at(seconds), self.floor_at(seconds) + level(self.rises, seconds)))
        for start, end, person, hand, offset in self.carried:
            if start <= seconds <= end:
                base = CAST[person].joint(f"grip.{hand}") + offset
        lean = Matrix.Rotation(math.radians(-level(self.tilts, seconds)), 3, "X")
        return base, Matrix.Rotation(self.yaw_at(seconds), 3, "Z") @ lean

    def joint(self, part):
        base, facing = self.now
        return base + facing @ (self.front if part == "head" else Vector((0, 0, self.high / 2)))

    def act(self, seconds, frame):
        self.now = self.stands(seconds)
        if frame is None:
            return
        body = self.parts["body"]
        body.location, body.rotation_quaternion = self.now[0], self.now[1].to_quaternion()
        body.keyframe_insert("location", frame=frame)
        body.keyframe_insert("rotation_quaternion", frame=frame)


class Thing:
    """A prop or a piece of the set. Its place is the middle of its base."""

    def __init__(self, name, mesh, place, yaw=0.0, says=""):
        self.name, self.mesh, self.says = name, mesh, says
        self.place, self.yaw = Vector(place) if len(place) == 3 else Vector((*place, 0)), math.radians(yaw)
        self.moves, self.holds, self.shown, self.grows, self.stood = [], [], [], [], None
        mesh.name = name
        mesh.display.show_shadows = min(mesh.dimensions) > 0.02  # a thin sheet throws false light in the guide
        THINGS[name] = self
        self._set()

    def height_at(self, spot):
        """How high it is over a place: at the middle of a chair that is the seat, and not the top of the backrest."""
        inside = Matrix.Rotation(-self.yaw, 3, "Z") @ Vector((*(spot.xy - self.place.xy), 0))
        now = bpy.context.evaluated_depsgraph_get()
        found, place, *_ = self.mesh.ray_cast(Vector((*inside.xy, 50)), -UP, depsgraph=now)
        return self.place.z + (place.z if found else max(corner[2] for corner in self.mesh.bound_box))

    def move(self, start, end, to=None, by=None, turn=0.0):
        """Slide or swing: `to` a target or `by` metres, and turn by degrees."""
        self.moves.append({"start": start, "end": end, "to": to, "by": by, "turn": math.radians(turn)})
        return self

    def held(self, start, end, by, hand="R", offset=(0, 0, 0)):
        """Go with a hand from start to end, and stay where the hand left it."""
        self.holds.append((start, end, by, hand, Vector(offset)))
        return self

    def show(self, start, end=9999.0):
        """On the stage only in this time."""
        self.shown.append((start, end))
        return self

    def grow(self, start, end, before, after=(1, 1, 1)):
        """Change its length, depth and height, as shares of its size: `before` until `start`, `after` from `end`. A
        cleaned lane grows from (1, 0.02, 1), a heap of sand from (0.1, 0.1, 0.02)."""
        self.grows.append((start, end, Vector(before), Vector(after)))
        return self

    def _size(self, seconds):
        size = self.grows[0][2]
        for start, end, before, after in self.grows:
            if seconds >= start:
                size = before.lerp(after, ease((seconds - start) / max(0.01, end - start)))
        return size

    def settle(self, seconds):
        """Its own moves. They run before the people act, so a hand can reach for it."""
        for move in self.moves:
            if seconds < move["start"] or move.get("over"):
                continue
            origin, yaw = move.setdefault("origin", (self.place.copy(), self.yaw))
            goal = where(move["to"]) if move["to"] is not None else origin + Vector(move["by"] or (0, 0, 0))
            share = ease((seconds - move["start"]) / max(0.01, move["end"] - move["start"]))
            self.place, self.yaw, move["over"] = origin.lerp(goal, share), yaw + move["turn"] * share, share >= 1

    def follow(self, seconds, frame):
        for start, end, person, hand, offset in self.holds:
            if start <= seconds <= end:
                self.place = CAST[person].joint(f"grip.{hand}") + offset
        self._set()
        changing = ["location", "rotation_euler"] if self.moves or self.holds else []
        if self.grows:
            self.mesh.scale = self._size(seconds)
            changing.append("scale")
        if self.shown:  # the picture leaves out one of these, and what a camera sees leaves out the other
            self.mesh.hide_render = not any(start <= seconds <= end for start, end in self.shown)
            self.mesh.hide_viewport = self.mesh.hide_render
            changing += ["hide_render", "hide_viewport"]
        for path in changing if frame is not None else []:
            self.mesh.keyframe_insert(path, frame=frame)

    def _set(self):
        """Blender works out everything again that is written, and a shop has hundreds of things that never move."""
        now = (*self.place, self.yaw)
        if now != self.stood:
            self.mesh.location, self.mesh.rotation_euler, self.stood = self.place, (0, 0, self.yaw), now


def moment(frame, kept, sampled):
    """Everybody and every prop at one frame of the clock. Only a kept frame is written into Blender."""
    now = frame / FPS
    for thing in THINGS.values():
        thing.settle(now)
    for actor in CAST.values():
        written = kept and (sampled or actor.busy(now))
        if written or actor.busy(now) or frame % 6 == 0:
            actor.act(now, frame if written else None)
    for thing in THINGS.values():
        thing.follow(now, frame if kept else None)


def act_all(ranges, tracked=()):
    """Play the whole stage once, frame by frame, so everybody can react to where the others are.

    Only the frames in `ranges` are written into Blender, which is the slow part. The answer holds where each joint in
    `tracked`, a (name, part), was in every frame, for the cameras that follow it."""
    tracks = {joint: [] for joint in tracked}
    for _ in range(2):  # nobody knows yet where a hand or the others are, and the first frame becomes a photo
        moment(0, kept=False, sampled=True)
    for frame in range(max(last for _, last in ranges) + 1):
        kept = any(first <= frame <= last for first, last in ranges)
        moment(frame, kept, sampled=frame % 6 == 0 or any(frame in both for both in ranges))
        for name, part in tracked:
            tracks[name, part].append(CAST[name].joint(part))
    bpy.context.view_layer.update()
    return tracks
