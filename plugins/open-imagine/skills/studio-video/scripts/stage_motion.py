"""Recorded human motion for the stage: reads a BVH file and says how each body part turns away from a T pose.

It runs inside Blender, which brings mathutils. Any skeleton with common joint names works: CMU, Mixamo, Rokoko.
"""

import math
import pathlib
import re

from mathutils import Matrix, Vector
from stage_body import JOINTS, LEG

# The names other skeletons use for the parts of ours. The first match in file order wins.
NAMES = {
    "hips": ["hips", "hip", "pelvis", "root"],
    "spine": ["lowerback", "spine", "abdomen", "torso"],
    "chest": ["spine1", "chest", "spine2", "chest2", "chest1"],
    "neck": ["neck1", "neck"],
    "head": ["head"],
    "collar": ["shoulder", "collar", "clavicle", "collarbone"],
    "arm": ["arm", "upperarm", "uparm"],
    "fore": ["forearm", "lowerarm", "lowarm", "elbow"],
    "hand": ["hand", "wrist"],
    "thigh": ["upleg", "thigh", "upperleg", "hip"],
    "shin": ["leg", "shin", "lowleg", "lowerleg", "knee"],
    "foot": ["foot", "ankle"],
}
SIDED = ("collar", "arm", "fore", "hand", "thigh", "shin", "foot")
LIMBS = ("collar", "arm", "fore", "hand", "thigh", "shin")
UP_TO_STAGE = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))  # BVH has y up and faces +z


def split_side(name):
    """A joint name in plain letters, and the side it is on."""
    bare = re.sub(r"^.*:", "", name)
    plain = re.sub(r"[^a-z0-9]", "", bare.lower())
    for word, side in (("left", ".L"), ("right", ".R")):
        if plain.startswith(word):
            return plain[len(word) :], side
    if re.match(r"^[LlRr](?=[A-Z_])", bare):
        return plain[1:], ".L" if plain[0] == "l" else ".R"
    return plain, ""


class Recording:
    """One BVH file. `at(seconds)` gives the turns of the body parts and the place of the hips."""

    def __init__(self, path):
        head, motion = pathlib.Path(path).read_text(errors="replace").split("MOTION")
        self.joints = self._skeleton(head)
        rows = motion.strip().splitlines()
        self.step = float(rows[1].split(":")[1])
        self.rows = [[float(value) for value in row.split()] for row in rows[2:] if row.strip()]
        self.seconds = (len(self.rows) - 1) * self.step
        self.parts = self._parts()
        self.straighten = {part: self._to_t_pose(part, index) for part, index in self.parts.items()}
        self.leg = sum(self.joints[self.parts[part]]["offset"].length for part in ("shin.L", "foot.L"))
        self.kept = {}
        self.floor = self._floor()

    @staticmethod
    def _skeleton(text):
        joints, open_ones = [], []
        for words in (line.split() for line in text.splitlines()):
            if not words:
                continue
            if words[0] in ("ROOT", "JOINT", "End"):
                name = "" if words[0] == "End" else words[1]
                joints.append({"name": name, "parent": open_ones[-1] if open_ones else None, "channels": []})
            elif words[0] == "{":
                open_ones.append(len(joints) - 1)
            elif words[0] == "}":
                open_ones.pop()
            elif words[0] == "OFFSET":
                joints[-1]["offset"] = Vector([float(value) for value in words[1:4]])
            elif words[0] == "CHANNELS":
                joints[-1]["channels"] = words[2:]
        return joints

    def _parts(self):
        found = {}
        for index, joint in enumerate(self.joints):
            name, side = split_side(joint["name"])
            for part, names in NAMES.items():
                key = part + side
                if (part in SIDED) == bool(side) and name in names and key not in found:
                    found[key] = index
                    break
        missing = {"hips", "thigh.L", "shin.L", "foot.L", "arm.L", "fore.L"} - found.keys()
        if missing:
            raise ValueError(f"The recording has no joint for {', '.join(sorted(missing))}")
        return found

    def _to_t_pose(self, part, index):
        """The turn from our T pose to the pose this skeleton rests in."""
        children = [
            joint["offset"] for joint in self.joints if joint["parent"] == index and joint["offset"].length > 1e-4
        ]
        if part.split(".")[0] not in LIMBS or not children:
            return Matrix.Identity(3)
        start, end = JOINTS[part]
        return (Vector(end) - Vector(start)).rotation_difference(UP_TO_STAGE @ children[0]).to_matrix()

    def _pose(self, number):
        """World turn and place of every joint in one row of the file."""
        number = min(max(number, 0), len(self.rows) - 1)
        if number in self.kept:
            return self.kept[number]
        values, pose = iter(self.rows[number]), []
        for joint in self.joints:
            turn, place = Matrix.Identity(3), joint["offset"].copy()
            for channel in joint["channels"]:
                value, axis = next(values), channel[0]
                if channel.endswith("rotation"):
                    turn = turn @ Matrix.Rotation(math.radians(value), 3, axis)
                elif joint["parent"] is None:
                    place["XYZ".index(axis)] = value
            if joint["parent"] is not None:
                parent_turn, parent_place = pose[joint["parent"]]
                turn, place = parent_turn @ turn, parent_place + parent_turn @ place
            pose.append((turn, place))
        self.kept[number] = pose
        return pose

    def _floor(self):
        """The height of a standing foot, so the stand-in neither floats nor sinks."""
        numbers = range(0, len(self.rows), max(1, len(self.rows) // 200))
        lows = sorted(min(self._pose(n)[self.parts[foot]][1].y for foot in ("foot.L", "foot.R")) for n in numbers)
        return lows[len(lows) // 20]

    def at(self, seconds):
        """Turns away from the T pose, and the hips in leg lengths above the standing foot."""
        exact = seconds / self.step
        number = math.floor(exact)
        before, after, share = self._pose(number), self._pose(number + 1), exact - number
        turns = {}
        for part, index in self.parts.items():
            turn = before[index][0].to_quaternion().slerp(after[index][0].to_quaternion(), share).to_matrix()
            turns[part] = UP_TO_STAGE @ turn @ UP_TO_STAGE.inverted() @ self.straighten[part]
        hips = before[self.parts["hips"]][1].lerp(after[self.parts["hips"]][1], share)
        hips = UP_TO_STAGE @ Vector((hips.x, hips.y - self.floor, hips.z))
        front = turns["hips"] @ Vector((0, -1, 0))
        return turns, hips * (LEG / self.leg), math.atan2(front.x, -front.y)
