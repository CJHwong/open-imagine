"""What a camera on the 3D stage sees. One small scene, played once in Blender. Skipped where Blender is missing."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
SCENE = """
import json
from stage import *

box("LAWN", (0, 0, -0.1), (30, 30, 0.1), "#445544", says="green lawn")
box("COUNTER", (0, 0.6), (2.4, 0.5, 0.95), "#666a70", says="steel counter")
box("COUNTER TOP", (0, 0.6, 0.95), (2.5, 0.6, 0.04), "#999fa5")
glass("PANE", (0, -1.0), (3.0, 0.05, 2.4), says="shop window")
box("WALL", (6, -1.0), (2.0, 0.2, 2.6), "#884433", says="brick wall")
sphere("BALL", (-7, 6, 2.0), 0.3, "#ffcc66", says="paper lamp")

COOK = person("COOK", at=(0, 1.4), face=(0, -5), hair="#112233")
COOK.look(0, (5, 1.4, 1.6))
EVERYTHING = ("headphones", "glasses", "cap", "hat", "hood", "scarf", "backpack")
GUEST = person("GUEST", at=(6, 1.4), face=(6, -5), build=1.3, wears={what: "#223344" for what in EVERYTHING})
TOM = cat("TOM", at=(-3, 0), face=(-3, -5)).sit(-1, -0.5)
TWIN = cat("TOM 2", at=(-3, 0.9), face=(-3, -5)).sit(-1, -0.5)
GREY = cat("GREY", at=(-3, -40), coat="#555555", belly="#666666").sit(-1, -0.5)
GREY.act(0, 1)
bpy.context.view_layer.update()
turned = {part: thing.matrix_world.to_quaternion() @ Vector((0, 1, 0)) for part, thing in GREY.parts.items()}
low = {part: min((thing.matrix_world @ Vector(corner)).z for corner in thing.bound_box) for part, thing in GREY.parts.items()}
print("CAT", json.dumps([max(turned[f"upper front.{side}"].z for side in "LR") < -0.95, all(-0.02 < low[f"haunch {side}"] < 0.03 for side in "LR"),
    low["tail 3"] < 0.04, turned["body"].z > 0.7, GREY.parts["lower hind.R"].children[0].material_slots[0].material.name != TOM.parts["lower hind.R"].children[0].active_material.name]))
GREY.look(5, (3, -40, 0.3)).act(6, 6)
bpy.context.view_layer.update()
print("EARS", round((GREY.parts["head"].matrix_world.to_quaternion() @ Vector((0, 0, 1))).z, 1))
WALKER = person("WALKER", at=(-16, 9), face=(0, 9))
WALKER.walk(0, 3, (-13, 9))
ROBO = hero("ROBO", at=(-9, -2), face=(-9, -9), pieces=[
    cylinder("shell", (0, 0), 0.17, 0.09, "#f2f0ea"), sphere("light", (0, -0.13, 0.085), 0.012, "#58c7ff", glow=3)])
ROBO.walk(1, 2, (-8.4, -2)).rise(1, 2, 0.5).tilt(1, 2, 30)
early, later = ROBO.stands(0), ROBO.stands(2.5)
print("HERO", json.dumps([round(later[0].x - early[0].x, 2), round(later[0].z, 2), ROBO.busy(1.5), ROBO.busy(9), "shell" in THINGS]))

camera("WINDOW", at=(0, -4, 1.5), aim=(0, 1.4, 1.2), lens=35, start=0.5, seconds=2)
camera("NEAR", at=(0, -1.6, 1.6), aim=(0, 1.4, 1.5), lens=60, start=0.5, seconds=3.4, without=("COUNTER*",))
camera("BRICKS", at=(6, -5, 1.5), aim=(6, 1.4, 1.2), lens=35, start=0.5, seconds=2)
camera("ABOVE", at=(0, 1.3, 7), aim=(0, 1.4, 0), lens=35, start=0.5, seconds=2)
camera("ROBOT", at=(-9, -3.2, 0.3), aim=(-9, -2, 0.1), lens=35, start=0, seconds=2)
box("BACKDROP", (30, 8), (12, 0.2, 6), "#ccaa22", says="yellow wall")
for name, x in (("CRATE L", 27.98), ("CRATE R", 32.02)):
    box(name, (x, 4), (4, 1, 5), "#775533", says="crate")
box("CUP", (30.5, 2.5, 1.5), (0.09, 0.09, 0.12), "#ffffff", says="small cup")
camera("GAP", at=(30, 0, 1.6), aim=(30, 8, 1.6), lens=35, start=0, seconds=2)
camera("ALONE", at=(-3, -2.4, 0.4), aim=(-3, 0, 0.3), lens=35, start=0.5, seconds=2, without=("TOM",), to=(-3, -1.6, 0.4))

glass("SIDE PANE", (260, 0, 0.5), (0.06, 3.0, 2.0), says="side window")
box("YARD", (264, 0), (0.2, 6, 4), "#884433", says="brick yard")
camera("SIDEWAYS", at=(257, 0, 1.4), aim=(264, 0, 1.4), lens=35, start=0, seconds=2)
box("CURTAIN", (0, -0.5), (3, 0.05, 2.5), "#aa2222", says="red curtain").show(90, 99)
box("SCREEN", (6, 0.3), (2, 0.05, 2.6), "#dddddd", says="paper screen").show(0, 99)
camera("OPEN", at=(6, -5, 1.5), aim=(6, 1.4, 1.2), lens=35, start=0.5, seconds=2, without=("WALL*", "SCREEN"))
camera("LATER", at=(6, -5, 1.5), aim=(6, 1.4, 1.2), lens=35, start=0.5, seconds=2, without=("WALL*",))
box("PLATFORM", (90, 0), (3, 3, 2.0), says="wooden platform")
person("UP", at=(90, 0, 2.0), face=(90, -5))
box("PARCEL", (91, 0), (0.2, 0.2, 0.2), says="brown parcel").held(0, 1, "UP", "R")
camera("HIGH", at=(90, -4, 3.2), aim=(90, 0, 3.0), lens=30, start=0, seconds=2)
person("CHILD", at=(115, 0), face=(115, -5), height=1.3)
hero("CART", at=(115, -0.7), face=(115, -5), pieces=[box("tub", (0, 0), (1.2, 0.4, 0.6))])
camera("CARTED", at=(115, -4, 1.0), aim=(115, 0, 0.7), lens=35, start=0, seconds=2)
box("POST", (120, -0.7), (1.2, 0.2, 0.7))
person("LONER", at=(120, 0), face=(120, -5))
camera("POSTED", at=(120, -4, 1.0), aim=(120, 0, 0.9), lens=35, start=0, seconds=2)
camera("EDGE", at=(120.66, -1.2, 1.5), aim=(120.66, 0, 1.5), lens=35, start=0, seconds=2)
try:
    with taken_away(("NOTHING*",)):
        pass
except SystemExit as said:
    print("MISSING", said)
CLIMBER = person("CLIMBER", at=(95, 0), face=(95, 5)).walk(0, 2, (95, 2, 1.0))
CLIMBER.act(0, None)
start = CLIMBER.joint("head").z
CLIMBER.act(3, None)
print("CLIMBS", json.dumps([round(place, 1) for place in (CLIMBER.joint("head").z - start, CLIMBER.joint("foot.L").z, CLIMBER.joint("foot.R").z)]))
stool("THRONE", (100, 0.4, 1.0))
KING = person("KING", at=(100, -0.2, 1.0), face=(100, -5)).sit(1, 2, "THRONE", face=(100, -5))
KING.act(3, None)
print("SITS", round(KING.joint("hips").z, 1))
KING.appear(4, (102, 0, 0), 0)
KING.act(5, None)
print("APPEARS", json.dumps([round(place, 1) for place in KING.joint("hips")]))
chair("ARMCHAIR", (240, 0))
SITTER = person("SITTER", at=(240, -0.6), face=(240, -5), height=1.6).sit(0, 1, "ARMCHAIR")
sofa("COUCH", (244, 0), face=90)
LOUNGER = person("LOUNGER", at=(244.8, 0.6), face=90, height=1.6).sit(0, 1, "COUCH", at=(244, 0.6))
for one in (SITTER, LOUNGER):
    one.act(2, None)
print("SEATS", json.dumps([round(SITTER.joint("hips").z, 1), *[round(place, 1) for place in LOUNGER.joint("hips")]]))
print("COUCH", json.dumps([round(value, 1) for value in THINGS["COUCH"].mesh.dimensions]))
BACK = hero("BACK", at=(105, 0), face=(105, -5), pieces=[box("lump", (0, 0), (0.3, 0.3, 0.1))]).slide(0, 1, (105, 2))
print("SLIDES", json.dumps([round(BACK.place_at(2).y, 1), round(math.degrees(BACK.yaw_at(2)))]))
LANE = box("LANE", (110, 0), (1, 3, 0.01)).grow(1, 2, (1, 0.02, 1))
LANE.follow(0, None)
start = LANE.mesh.scale.y
LANE.follow(2, None)
print("GROWS", json.dumps([round(start, 2), round(LANE.mesh.scale.y, 2)]))
print("SHADOWS", json.dumps([LANE.mesh.display.show_shadows, THINGS["PLATFORM"].mesh.display.show_shadows]))
sky("#2b3a6b", 0.5, horizon="#ff9a5c")
ramp = next(node for node in bpy.context.scene.world.node_tree.nodes if node.bl_idname == "ShaderNodeValToRGB")
print("SKY", json.dumps([round(part, 2) for part in ramp.color_ramp.elements[0].color[:3]]))

READER = person("READER", at=(40, 0), face=(40, -5)).look(-1, ("READER", "grip.R"))
READER.reach(-1, -0.5, "R", {"front": 0.3, "up": 1.0, "side": 0.05})
act_all([(0, 0)])
bpy.context.scene.frame_set(0)
rig = READER.body.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
turn = rig.matrix_world @ rig.pose.bones["head"].matrix @ READER.body.rest["head"].inverted()
print("READS", round((turn.to_3x3() @ Vector((0, -1, 0))).z, 2))
camera("READING", at=(40.6, -2.5, 1.6), aim=(40, 0, 1.5), lens=50, start=0, seconds=2)

caps = [thing for thing in bpy.data.objects if thing.name.startswith("COOK hair")]
used = {cap.material_slots[face.material_index].material.name.split(".")[0] for cap in caps for face in cap.data.polygons}
print("HAIR", json.dumps(sorted(used)))
on = {what: {thing.parent_bone for thing in bpy.data.objects if thing.name.startswith(f"GUEST {what}")} for what in (*EVERYTHING, "hand")}
print("WORN", json.dumps({what: sorted(bones) for what, bones in on.items()}))
def patterns_of(thing):
    material = thing.mesh.data.materials[0]
    return [node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeTexBrick"]


def lies(thing):
    mesh = thing.mesh.data  # how far the map of its largest face goes along and up, in metres
    face = max(mesh.polygons, key=lambda one: one.area)
    flat = [mesh.uv_layers[0].data[loop].uv for loop in face.loop_indices]
    return [round(max(place[axis] for place in flat) - min(place[axis] for place in flat), 2) for axis in (0, 1)]


tiled = box("TILED", (60, 0), (4, 0.1, 2.5), "#5f8c78", tiles=0.1)
bricked = box("BRICKED", (60, 2), (1, 0.1, 2.5), "#884433", bricks=0.22)
door = box("BOARDED", (60, 4), (0.9, 0.05, 2.1), "#775533", boards=0.12)
plain = box("PLAIN", (60, 6), (1, 1, 1))
for number in range(8):
    box(f"DIE {number}", (109 + number * 0.263, 0, 0.3 + number * 0.071), (0.1, 0.1, 0.1), "#cc3333", says=f"die {number}")
camera("SMALL", at=(110, -5, 0.6), aim=(110, 0, 0.6), lens=35, start=0, seconds=3)
pane = THINGS["PANE"].mesh.data.materials[0].node_tree.nodes["Principled BSDF"].inputs
print("CLEAR", json.dumps([round(pane["Alpha"].default_value, 2), pane["Specular IOR Level"].default_value]))
print("LAID", json.dumps([len(patterns_of(one)) for one in (tiled, bricked, door, plain)]))
print("MAPS", json.dumps([lies(tiled), lies(bricked), lies(door)]))
pieces = [table("DESK", (70, 0)), stool("STOOL", (71, 0)), chair("CHAIR", (72, 0), face=90)]
pieces.append(clutter("JARS", (70, 0, 0.74), (0.7, 0.3), "bottles jars bowls cups boxes books plants", count=9, says="jars"))
print("TALL", json.dumps([round(max(corner.co.z for corner in one.mesh.data.vertices), 2) for one in pieces]))
print("SMALL", json.dumps([round(value, 2) for value in pieces[3].mesh.dimensions[:2]]))
shop = sign("SIGN", (75, 0, 2.6), (2.4, 0.12, 0.5), "阿河麵店 noodles since 1981")
ink = [shop.mesh.data.vertices[one].co for face in shop.mesh.data.polygons if face.material_index == 1 for one in face.vertices]
print("SIGN", json.dumps([shop.says, len(ink) > 200, max(abs(one.x) for one in ink) < 1.2, min(one.y for one in ink) < -0.06, 0 < min(one.z for one in ink) < max(one.z for one in ink) < 0.5]))
brolly = prop("BROLLY", (85, 0, 1), [cylinder("stick", (0, 0, -0.4), 0.01, 0.8), box("knob", (0, 0, -0.42), (0.04, 0.04, 0.05), round_edges=0.01)], lies=True, says="red umbrella")
print("JOINED", json.dumps([[round(value, 2) for value in brolly.mesh.dimensions], [one in THINGS for one in ("stick", "knob", "BROLLY")], max(corner.co.y for corner in brolly.mesh.data.vertices) > 0.39, len(brolly.mesh.data.vertices) > 100]))
def shines(thing):
    lit = [slot.material.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value for slot in thing.mesh.material_slots]
    return round(max(lit), 2)


box("PLASTER", (150, 0.35), (6, 0.1, 2.7), "#8a8478", says="plaster wall")
hung = [window("VIEW", (150, 0.26, 0.95), (1.3, 1.2)), curtain("DRAPE", (148.9, 0.2, 0.5), (0.5, 1.8)), picture("PHOTO", (151.4, 0.27, 1.3), (0.4, 0.3))]
camera("LIVED", at=(150, -3, 1.5), aim=(150, 0, 1.4), lens=30, start=0, seconds=2)
print("HUNG", json.dumps([[round(value, 2) for value in one.mesh.dimensions] for one in hung]))
print("NOON", json.dumps([shines(hung[0]), shines(window("NOON", (155, 0, 1), outside="day")), shines(hung[2])]))
city = lights("CITY", (160, 6), (9, 3), count=40)
discs = [face for face in city.mesh.data.polygons if len(face.vertices) > 12 and face.normal.y < -0.9]
print("CITY", json.dumps([len(discs), max(abs(disc.center.x) for disc in discs) < 4.5, 0 < min(disc.center.z for disc in discs) < max(disc.center.z for disc in discs) < 3, len({round(slot.material.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value, 2) for slot in city.mesh.material_slots}) > 5]))
greens = [slot.material.name for slot in city.mesh.material_slots if slot.material.diffuse_color[1] > max(slot.material.diffuse_color[0], slot.material.diffuse_color[2])]
print("GREENS", json.dumps(greens))
homes = [window("HOMES", (157, 0, 1), (1.4, 0.7), seed=number) for number in range(8)]
print("LOWEST", round(min(corner.co.z for one in homes for corner in one.mesh.data.vertices), 3))
panel, bulb = lamp("area", (150, 0, 2.5), size=2), lamp("point", (150, 0, 2.4))
print("SHINE", json.dumps([round(panel.data.specular_factor, 2), round(bulb.data.specular_factor, 2)]))
sys.modules["__main__"].draw_lit((64, 36))
print("WET", bpy.context.scene.eevee.use_raytracing)
def shown(thing, seconds, draw):  # how light the middle of a screen is at this second, in one of the two ways the stage draws
    scene, eye = bpy.context.scene, bpy.data.objects.new("eye", bpy.data.cameras.new("eye"))
    scene.collection.objects.link(eye)
    eye.location, eye.rotation_euler = thing.place + Vector((0, -0.6, 0.3)), (math.radians(90), 0, 0)
    scene.camera, scene.view_settings.exposure = eye, 0
    scene.frame_set(round(seconds * FPS))
    draw((32, 18))
    scene.render.filepath = str(HERE / "eye.png")
    bpy.ops.render.render(write_still=True)
    return round(sys.modules["__main__"].brightness(scene.render.filepath), 1)


DANCER = person("DANCER", at=(200, 0), face=(200, -5)).recorded(0, "steps.bvh")  # beside this file: two leg lengths ahead in one second
DANCER.act(2, None)
print("DANCES", json.dumps([round(DANCER.place_at(2).x - 200, 2), round(DANCER.place_at(2).y / DANCER.height, 1)]))
HERE = pathlib.Path(__file__).resolve().parent
side_view(ROBO, HERE / "side.png")
bulb = switch(lamp("point", (175, 0, 1), power=40), (0, 0), (2, 60), (4, 0))
burns = []
for second in (0, 1.9, 2, 3.9, 4, 9):
    bpy.context.scene.frame_set(round(second * 24))
    burns.append(round(bulb.data.energy))
print("BURNS", json.dumps(burns))
tv = screen("TV", (170, 0, 0.6), (1.6, 0.9), "clip.mp4", start=1, offset=0.5)  # the clip: one second black, one second white
poster = screen("POSTER", (180, 0, 0.6), (1.6, 0.9), HERE / "white.png", glow=0)
lamp("area", (180, -2, 1), aim=(180, 0, 1), power=300, size=2)
framed = picture("WEDDING", (185, 0, 0.6), (1.6, 0.9), photo=HERE / "white.png")
lamp("area", (185, -2, 1), aim=(185, 0, 1), power=300, size=2)
drawing = sys.modules["__main__"]
moments = (1.46, 1.5, 3.46, 3.5)  # the last black and the first white frame of the clip, and both again after its end
print("PLAYS", json.dumps([[shown(tv, second, draw) > 0.5 for second in moments] for draw in (drawing.draw_lit, drawing.draw_plain)]))
print("POSTER", json.dumps([shown(one, 0, draw) > 0.3 for one in (poster, framed) for draw in (drawing.draw_lit, drawing.draw_plain)]))
dune = ground("DUNE", (300, 0, 1), (4, 4), lambda x, y: 0.5 * (x - 299))
tufts = grass("TUFTS", (300, 0, 1), (3, 3), tufts=9, on=dune)
roots = [corner.co for corner in tufts.mesh.data.vertices][::5]
print("GROWS ON", json.dumps([round(dune.high(301, 0), 2), len(roots) == 9 * 26, max(abs(root.z + 0.03 - 0.5 * (root.x + 1)) for root in roots) < 0.1]))
poured = [corner.co for corner in heap("SPILL", (310, 0), 0.5, 0.2).mesh.data.vertices]
halfway = {round(corner.z, 3) for corner in poured if 0.24 < corner.xy.length < 0.26}  # one height all around is a smooth cone
print("POURED", json.dumps([0.15 < max(corner.z for corner in poured) < 0.3, max(corner.xy.length for corner in poured) > 0.6, len(halfway) > 12, min(corner.z for corner in poured) >= 0]))
peaks = [corner.co for corner in hills("PEAKS", (300, 50), (100, 20)).mesh.data.vertices]
print("PEAKS", json.dumps([round(max(peak.z for peak in peaks if abs(peak.x) == 50), 2), max(peak.z for peak in peaks) > 8]))
sea("OCEAN", shore=400, high=1.0)
waves, tide = [THINGS[f"OCEAN wave {number}"] for number in range(4)], []
for second in range(0, 61):
    for wave in waves:
        wave.settle(second)
        wave.follow(second, None)
    tide.append([(round(wave.mesh.location.y - 400, 2), wave.mesh.scale.z) for wave in waves])
first = [now[0] for now in tide]
print("TIDE", json.dumps([round(first[0][0] - first[2][0], 2), min(out for now in tide for out, _ in now) >= 1.2, max(share for now in tide for out, share in now if out < 2 or out > 27.7) < 0.15, any(late[0] > soon[0] + 20 for soon, late in zip(first, first[1:])), all(max(share for _, share in now) == 1 for now in tide)]))
print("SHORE", json.dumps([THINGS["OCEAN sand"].says, "OCEAN sand" in THINGS, bool(sea("QUAY", shore=500, wet=None)) and "QUAY sand" in THINGS]))
curve = arc("BUMPER", (190, 0), 0.17, 0.05, sweep=120, thick=0.01)
around = [corner.co for corner in curve.mesh.data.vertices]
print("CURVE", json.dumps([round(max(corner.xy.length for corner in around), 2), round(min(corner.xy.length for corner in around), 2), round(max(corner.x for corner in around), 2), max(corner.y for corner in around) < -0.07]))
try:
    screen("GONE", (171, 0), (1, 1), HERE / "nothing.mp4")
except SystemExit as said:
    print("NO CLIP", said)
for wrong in (lambda: paint("#ffffff", marble=0.2), lambda: clutter("ODD", (80, 0), (1, 1), "swords"), lambda: window("ODD", (81, 0), outside="space")):
    try:
        wrong()
    except SystemExit as said:
        print("UNKNOWN", said)
try:
    person("NOBODY", at=(20, 20), wears={"crown": "#ffcc00"})
except SystemExit as said:
    print("REFUSED", said)
    CAST.pop("NOBODY")
"""


def steps():
    """A recording of somebody who slides two leg lengths ahead in one second. BVH has y up and faces +z."""
    lines = ["HIERARCHY", "ROOT Hips", "{", "OFFSET 0 0 0", "CHANNELS 3 Xposition Yposition Zposition"]
    for side, across in (("Left", 1), ("Right", -1)):
        legs = [("UpLeg", (across, 0, 0)), ("Leg", (0, -5, 0)), ("Foot", (0, -5, 0))]
        arms = [("Arm", (2 * across, 6, 0)), ("ForeArm", (3 * across, 0, 0)), ("Hand", (3 * across, 0, 0))]
        for limb in (legs, arms):
            for name, offset in limb:
                lines += [f"JOINT {side}{name}", "{", f"OFFSET {offset[0]} {offset[1]} {offset[2]}", "CHANNELS 0"]
            lines += ["End Site", "{", "OFFSET 0 0 1", "}", *["}"] * len(limb)]
    lines += ["}", "MOTION", "Frames: 25", "Frame Time: 0.0416667"]
    return "\n".join([*lines, *(f"0 10 {20 * number / 24}" for number in range(25))])


def give(root, clip="clip.mp4", recording="steps.bvh"):
    """What a scene file can name beside itself: a clip (one second black, one second white) and recorded steps."""
    halves = [["-f", "lavfi", "-i", f"color={color}:size=64x36:rate=24:duration=1"] for color in ("black", "white")]
    joined = ["-filter_complex", "[0][1]concat", "-pix_fmt", "yuv420p", str(root / clip)]
    for path in (root / clip, root / recording):
        path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", *halves[0], *halves[1], *joined], check=True)
    (root / recording).write_text(steps())
    one = ["-f", "lavfi", "-i", "color=white:size=64x36", "-frames:v", "1", str(root / "white.png")]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *one], check=True)


def play(scene, root, *words):
    """Run one scene in Blender and write what its cameras see, without pictures."""
    (root / "scene.py").write_text(scene)
    stage = ["--python", str(HERE / "stage.py"), "--", str(root / "scene.py"), str(root), "--facts", *words]
    return subprocess.run(["blender", "-b", "--factory-startup", *stage], capture_output=True, text=True, check=False)


@unittest.skipUnless(shutil.which("blender"), "needs Blender")
class StageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        root = Path(cls.scratch.name)
        give(root)
        cls.said = play(SCENE, root)
        shots = (
            "WINDOW",
            "NEAR",
            "BRICKS",
            "ABOVE",
            "ALONE",
            "ROBOT",
            "GAP",
            "OPEN",
            "LATER",
            "HIGH",
            "CARTED",
            "POSTED",
            "EDGE",
            "SMALL",
            "LIVED",
            "READING",
            "SIDEWAYS",
        )
        cls.sees = {
            shot: json.loads((root / shot / "sees.json").read_text())
            for shot in shots
            if (root / shot / "sees.json").is_file()
        }

    def setUp(self):
        self.assertEqual(len(self.sees), 17, self.said.stdout[-2000:] + self.said.stderr[-2000:])

    def line(self, word):
        """What the scene printed after this word."""
        return next(line for line in self.said.stdout.splitlines() if line.startswith(word)).removeprefix(word).strip()

    def names(self, shot):
        return {thing["name"] for thing in self.sees[shot]["first"]["things"]}

    def test_a_shot_has_a_length_the_video_model_makes(self):
        self.assertEqual((self.sees["WINDOW"]["frames"], self.sees["NEAR"]["frames"]), (73, 90))

    def test_the_view_goes_through_glass_and_stops_at_a_wall(self):
        self.assertIsNone(self.sees["WINDOW"]["first"]["people"]["COOK"]["hidden_by"])
        self.assertIn("shop window", self.names("WINDOW"))
        guest = self.sees["BRICKS"]["first"]["people"].get("GUEST")
        self.assertTrue(guest is None or guest["hidden_by"] == "brick wall", guest)

    def test_a_pane_in_a_side_wall_is_glass_and_not_a_plate(self):
        """Three metres deep and six centimetres wide: its frame covered the whole pane."""
        self.assertIn("brick yard", self.names("SIDEWAYS"))

    def test_a_thing_as_small_as_a_bowl_is_found_wherever_it_stands(self):
        self.assertLessEqual({f"die {number}" for number in range(8)}, self.names("SMALL"))

    def test_a_counter_covers_the_legs(self):
        cook = self.sees["WINDOW"]["first"]["people"]["COOK"]
        self.assertEqual((cook["from"], cook["covered_below_by"]), ("the top of the head", "steel counter"))
        self.assertNotEqual(cook["to"], "the feet")

    def test_the_head_and_the_body_can_face_two_ways(self):
        cook = self.sees["WINDOW"]["first"]["people"]["COOK"]
        self.assertEqual(cook["body"], "faces the camera")
        self.assertIn("frame right", cook["faces"])

    def test_a_bent_head_and_the_way_somebody_looks_are_named_as_the_viewer_sees_them(self):
        reader = self.sees["READING"]["first"]["people"]["READER"]
        self.assertEqual((reader["nod"], reader["looks"]), ("bent down", "down and to frame left"))
        cook = self.sees["NEAR"]["first"]["people"]["COOK"]
        self.assertEqual((cook["nod"], cook["looks"]), (None, "to frame right"))
        guest = self.sees["BRICKS"]["first"]["people"]["GUEST"]
        self.assertEqual((guest["nod"], guest["looks"]), (None, "into the camera"))
        self.assertIsNone(self.sees["HIGH"]["first"]["people"]["UP"]["nod"])

    def test_an_object_that_plays_a_part_is_drawn_alone_from_the_side_with_its_front_to_the_right(self):
        side = Image.open(Path(self.scratch.name) / "side.png").convert("RGB")
        wide, high = side.size
        dots = {(x, y): side.getpixel((x, y)) for x in range(0, wide, 4) for y in range(0, high, 4)}
        blue = [x for (x, _), (red, _, much) in dots.items() if much > red + 60]
        self.assertEqual((wide, high), (1024, 1024))
        self.assertTrue(blue and min(blue) > wide / 2, blue[:5])
        corners = [side.getpixel((x, y)) for x in (4, wide - 5) for y in (4, high - 5)]
        self.assertTrue(all(min(corner) > 170 for corner in corners), corners)

    def test_an_object_that_plays_a_part_has_no_eyes_and_from_above_nobody_looks_anywhere(self):
        self.assertIsNone(self.sees["ROBOT"]["first"]["people"]["ROBO"]["looks"])
        self.assertIsNone(self.sees["ABOVE"]["first"]["people"]["COOK"]["looks"])

    def test_from_straight_above_nobody_faces_a_side(self):
        cook = self.sees["ABOVE"]["first"]["people"]["COOK"]
        self.assertEqual((cook["faces"], cook["body"]), ("seen from straight above", "seen from straight above"))
        self.assertIn("from straight above", self.sees["ABOVE"]["camera"])

    def test_a_nearer_camera_sees_a_larger_head_and_no_prop_that_was_taken_away(self):
        far, near = (self.sees[shot]["first"]["people"]["COOK"] for shot in ("WINDOW", "NEAR"))
        self.assertGreater(near["head"], 2 * far["head"])
        self.assertNotIn("steel counter", self.names("NEAR"))
        self.assertIsNone(near["covered_below_by"])

    def test_a_prop_that_is_not_on_the_stage_now_is_neither_seen_nor_in_the_way(self):
        self.assertNotIn("red curtain", self.names("WINDOW"))
        self.assertIsNone(self.sees["WINDOW"]["first"]["people"]["COOK"]["hidden_by"])

    def test_a_prop_with_its_own_times_can_be_taken_away_and_a_star_takes_a_group(self):
        self.assertFalse({"paper screen", "brick wall"} & self.names("OPEN"))
        self.assertIsNone(self.sees["OPEN"]["first"]["people"]["GUEST"]["hidden_by"])
        self.assertIn("paper screen", self.names("LATER"), "it is back for the next camera")
        self.assertIn("NOTHING*", self.line("MISSING"), "a name that means nothing is a mistake")

    def test_somebody_can_stand_climb_and_sit_on_another_floor(self):
        up = self.sees["HIGH"]["first"]["people"]["UP"]
        self.assertEqual((up["from"], up["hidden_by"]), ("the top of the head", None))
        self.assertEqual(json.loads(self.line("CLIMBS")), [1.0, 1.1, 1.1])
        self.assertEqual(json.loads(self.line("SITS")), 1.6)

    def test_who_sits_on_a_chair_or_at_one_end_of_a_sofa_sits_on_the_seat_and_not_on_the_backrest(self):
        self.assertEqual(json.loads(self.line("SEATS")), [0.6, 244.0, 0.6, 0.6])
        long, deep, high = json.loads(self.line("COUCH"))
        self.assertTrue(1.8 < long < 2.3 and 0.7 < deep < 1.0 and 0.7 < high < 0.95, (long, deep, high))

    def test_what_somebody_holds_is_told_as_long_as_they_hold_it(self):
        """The box was gone in two photos of a man who carries one, because no word named it."""
        held = [self.sees["HIGH"][when]["people"]["UP"]["holds"] for when in ("first", "last")]
        self.assertEqual(held, [["brown parcel"], []])

    def test_who_sat_stands_after_appearing_somewhere_else(self):
        self.assertEqual(json.loads(self.line("APPEARS")), [102.0, 0.0, 0.9])

    def test_a_screen_plays_a_clip_on_the_clock_of_the_scene_and_begins_again(self):
        self.assertEqual(json.loads(self.line("PLAYS")), [[False, True, False, True]] * 2)

    def test_a_printed_picture_shows_in_the_photo_and_in_the_guide(self):
        self.assertEqual(json.loads(self.line("POSTER")), [True] * 4)

    def test_a_recording_is_named_by_its_path_beside_the_scene_file(self):
        self.assertEqual(json.loads(self.line("DANCES")), [0.0, -1.0], "two legs are nearly one body long")

    def test_a_screen_without_a_clip_is_refused_by_name(self):
        self.assertRegex(self.line("NO CLIP"), r"^GONE has nothing to show: there is no .*nothing\.mp4$")

    def test_a_curved_plate_goes_round_its_middle_and_faces_the_front(self):
        self.assertEqual(json.loads(self.line("CURVE")), [0.17, 0.16, 0.15, True])

    def test_grass_stands_on_a_dune_and_the_dune_knows_how_high_it_is(self):
        self.assertEqual(json.loads(self.line("GROWS ON")), [2.0, True, True])

    def test_a_heap_has_dents_and_single_grains_beside_it(self):
        self.assertEqual(json.loads(self.line("POURED")), [True] * 4)

    def test_far_hills_fall_to_the_ground_at_both_ends(self):
        self.assertEqual(json.loads(self.line("PEAKS")), [0.0, True])

    def test_waves_come_nearer_end_before_the_beach_and_rise_again_far_out(self):
        self.assertEqual(json.loads(self.line("TIDE")), [0.9, True, True, True, True])

    def test_the_sea_brings_wet_sand_and_a_quay_has_none(self):
        self.assertEqual(json.loads(self.line("SHORE")), ["wet sand that mirrors the sky", True, False])

    def test_somebody_can_step_back_without_a_turn(self):
        self.assertEqual(json.loads(self.line("SLIDES")), [2.0, 0])

    def test_a_prop_can_grow(self):
        self.assertEqual(json.loads(self.line("GROWS")), [0.02, 1.0])

    def test_a_thin_sheet_throws_no_shadow_in_the_guide(self):
        self.assertEqual(json.loads(self.line("SHADOWS")), [False, True], "its shadow looks like a beam of light there")

    def test_the_sky_can_change_its_colour_toward_the_ground(self):
        self.assertEqual(json.loads(self.line("SKY")), [1.0, 0.32, 0.11])

    def test_what_covers_somebody_has_the_name_of_an_actor_or_no_name(self):
        self.assertEqual(self.sees["CARTED"]["first"]["people"]["CHILD"]["covered_below_by"], "CART")
        self.assertEqual(self.sees["POSTED"]["first"]["people"]["LONER"]["covered_below_by"], "something")

    def test_somebody_of_whom_only_a_piece_shows_at_the_edge_is_seen(self):
        loner = self.sees["EDGE"]["first"]["people"]["LONER"]
        self.assertTrue(loner["edge"])
        self.assertEqual((loner["from"], loner["head_in_frame"]), ("the top of the head", False))
        self.assertLess(loner["x"], 0.2)
        self.assertNotIn("edge", self.sees["POSTED"]["first"]["people"]["LONER"])

    def test_only_what_is_in_the_frame_is_named(self):
        self.assertNotIn("paper lamp", self.names("WINDOW") | self.names("NEAR"))
        self.assertNotIn("WALKER", self.sees["WINDOW"]["first"]["people"])

    def test_a_wall_in_a_gap_is_not_named_and_a_small_cup_is(self):
        self.assertEqual(self.names("GAP"), {"crate", "small cup"})

    def test_a_cat_sits_upright_on_its_haunches_with_straight_front_legs(self):
        """The picture model copies the outline: a cat that slopes like a slide became a toy in every wide shot."""
        self.assertEqual(json.loads(self.line("CAT")), [True, True, True, True, True])

    def test_a_cat_that_looks_to_its_side_keeps_its_ears_on_top(self):
        self.assertGreater(float(self.line("EARS")), 0.8)

    def test_an_animal_can_stay_out_of_one_shot(self):
        self.assertEqual(set(self.sees["ALONE"]["first"]["people"]), {"TOM 2"})
        self.assertIsNone(self.sees["ALONE"]["first"]["people"]["TOM 2"]["hidden_by"], "TOM is not a part of TOM 2")
        self.assertIn("moves closer", self.sees["ALONE"]["camera"])

    def test_an_object_can_play_a_part(self):
        self.assertEqual(json.loads(self.line("HERO")), [0.6, 0.5, True, False, False])
        robot = self.sees["ROBOT"]["first"]["people"]["ROBO"]
        self.assertEqual((robot["faces"], robot["body"]), ("faces the camera", "faces the camera"))
        self.assertIsNone(robot["hidden_by"], "its own shell does not hide it")
        self.assertTrue(0.2 < robot["head"] < 0.6, "the whole of it counts, not a head")
        self.assertNotIn("ROBO", self.sees["ROBOT"]["last"]["people"], "it flew out of the frame")

    def test_the_first_frame_already_knows_where_the_hands_are(self):
        self.assertLess(json.loads(self.line("READS")), -0.3, "it becomes the photo, so nobody may look past the phone")

    def test_hair_has_the_colour_the_scene_asked_for(self):
        self.assertEqual(json.loads(self.line("HAIR")), ["#112233"])

    def test_what_somebody_wears_moves_with_the_head_or_the_chest(self):
        worn = json.loads(self.line("WORN"))
        self.assertEqual([worn[what] for what in ("headphones", "glasses", "cap", "hat")], [["head"]] * 4)
        self.assertEqual([worn[what] for what in ("hood", "scarf", "backpack")], [["chest"]] * 3)
        self.assertEqual(worn["hand"], ["hand.L", "hand.R"])

    def test_a_thing_nobody_can_wear_is_refused_by_name(self):
        self.assertIn("nobody can wear 'crown': use headphones, glasses", self.line("REFUSED"))

    def test_a_lamp_has_a_switch(self):
        self.assertEqual(json.loads(self.line("BURNS")), [0, 0, 60, 60, 0, 0], "at once, and not little by little")

    def test_a_wall_can_have_tiles_bricks_or_boards_in_their_real_size(self):
        self.assertEqual(json.loads(self.line("LAID")), [1, 1, 1, 0])
        self.assertEqual(json.loads(self.line("MAPS")), [[4.0, 2.5], [1.0, 2.5], [2.1, 0.9]])

    def test_furniture_has_the_height_of_real_furniture(self):
        desk, stool, chair, jars = json.loads(self.line("TALL"))
        self.assertEqual((desk, stool), (0.74, 0.45))
        self.assertTrue(0.8 < chair < 0.95 and 0.1 < jars < 0.45, (chair, jars))

    def test_a_pane_shows_no_lamp_as_a_white_ball(self):
        self.assertEqual(json.loads(self.line("CLEAR")), [0.06, 0.0])

    def test_a_prop_is_one_thing_made_of_several_shapes_and_keeps_its_round_edges(self):
        size, names, away, round_edges = json.loads(self.line("JOINED"))
        self.assertEqual((size, names, away, round_edges), ([0.04, 0.82, 0.04], [False, False, True], True, True))

    def test_a_sign_has_real_letters_on_its_front_and_they_fit(self):
        says, *facts = json.loads(self.line("SIGN"))
        self.assertIn('"阿河麵店 noodles since 1981"', says)
        self.assertEqual(facts, [True] * 4)

    def test_a_window_a_curtain_and_a_picture_hang_flat_on_a_wall(self):
        view, drape, photo = json.loads(self.line("HUNG"))
        self.assertTrue(1.3 <= view[0] <= 1.42 and view[1] < 0.1 and 1.2 <= view[2] <= 1.32, view)
        self.assertTrue(0.45 < drape[0] <= 0.55 and 0.03 < drape[1] < 0.12 and drape[2] == 1.8, "a cloth has folds")
        self.assertTrue(photo[0] == 0.4 and photo[1] < 0.05 and photo[2] == 0.3, photo)
        seen = " ".join(self.names("LIVED"))
        for word in ("window with", "curtain", "picture", "plaster wall"):
            self.assertIn(word, seen)

    def test_a_window_by_day_is_brighter_than_by_night_and_a_picture_gives_no_light(self):
        night, noon, photo = json.loads(self.line("NOON"))
        self.assertTrue(photo == 0 < night and noon < 1.2, (night, noon, photo))

    def test_a_city_out_of_focus_is_made_of_soft_circles_and_none_is_green(self):
        self.assertEqual(json.loads(self.line("CITY")), [40, True, True, True])
        self.assertEqual(json.loads(self.line("GREENS")), [], "a green circle reads as a traffic light")

    def test_no_lit_window_hangs_below_the_frame(self):
        self.assertGreaterEqual(float(self.line("LOWEST")), -0.03)

    def test_a_wet_floor_mirrors_what_glows_in_the_set_and_not_the_film_lamps(self):
        self.assertEqual(json.loads(self.line("SHINE")), [0.05, 1.0])
        self.assertEqual(self.line("WET"), "True")

    def test_small_things_stay_on_their_shelf(self):
        long, deep = json.loads(self.line("SMALL"))
        self.assertTrue(0.4 < long <= 0.72 and deep <= 0.32, (long, deep))

    def test_a_pattern_or_a_thing_that_does_not_exist_is_refused_with_the_names_that_do(self):
        refused = [line for line in self.said.stdout.splitlines() if line.startswith("UNKNOWN")]
        self.assertTrue(any("marble" in line and "tiles" in line for line in refused), refused)
        self.assertTrue(any("swords" in line and "bottles" in line for line in refused), refused)
        self.assertTrue(any("space" in line and "night" in line for line in refused), refused)


NAMED_IN_THE_TEXT = """
from stage import *

BO = person("BO", at=(0.4, 0.2))
box("bench", (0, 4), (1.2, 0.4, 0.45))
cylinder("UMBRELLA", (-0.2, 2.4, 0.95), 0.03, 0.7, lies=True)
box("DOOR", (2, 2), (0.9, 0.05, 2.1))
"""
AFTER_THE_TEXT = """
import json
print("SKIRTING", json.dumps(sorted(name for name in THINGS if name.endswith("skirting"))))
"""


@unittest.skipUnless(shutil.which("blender"), "needs Blender")
@unittest.skipUnless(shutil.which("blender"), "needs Blender")
class TallTest(unittest.TestCase):
    def test_a_lens_shows_as_much_from_edge_to_edge_in_a_tall_film_as_in_a_wide_one(self):
        """A lens of 36 mm shows as many metres along the long side as it stands away. In tall films it once showed two
        thirds of that: heads were cut off, although the tool itself said that they were in the frame."""
        scene = """
from stage import *
person("LIN", at=(0, 0), face=(0, -5), height=1.7)
camera("FULL", at=(0, -2, 0.95), aim=(0, 0, 0.95), lens=36, seconds=2)
"""
        with tempfile.TemporaryDirectory() as folder:
            said = play(scene, Path(folder), "--9:16")
            made = Path(folder) / "FULL/sees.json"
            self.assertTrue(made.is_file(), said.stderr[-1500:])
            seen = json.loads(made.read_text())["first"]["people"]["LIN"]
        self.assertEqual((seen["head_in_frame"], seen["from"], seen["to"]), (True, "the top of the head", "the feet"))
        self.assertGreater(seen["tall"], 0.75)
        self.assertLess(seen["tall"], 0.85)


class TextTest(unittest.TestCase):
    def test_every_line_of_code_in_the_stage_reference_runs(self):
        text = (HERE.parent / "references/stage.md").read_text()
        blocks = re.findall(r"```python\n(.*?)```", text, re.S)
        self.assertEqual(len(blocks), 6)
        with tempfile.TemporaryDirectory() as folder:
            give(Path(folder), *re.search(r'"([^"]+\.mp4)"[\s\S]*"([^"]+\.bvh)"', "\n".join(blocks)).groups())
            for named in re.findall(r'"([^"]+\.png)"', "\n".join(blocks)):
                shutil.copy(Path(folder) / "white.png", Path(folder) / named)
            said = play(NAMED_IN_THE_TEXT + "\n".join(blocks) + AFTER_THE_TEXT, Path(folder))
            made = sorted(path.parent.name for path in Path(folder).glob("*/sees.json"))
        self.assertEqual(made, ["A1", "A2", "BOTH", "HE", "SHE"], said.stdout[-1500:] + said.stderr[-1500:])
        self.assertIn('SKIRTING ["back skirting", "left skirting", "right skirting"]', said.stdout)


if __name__ == "__main__":
    unittest.main()
