"""The stand-in person of the stage: one smooth body on a simple rig, in the colours of the real clothes.

It runs inside Blender. A picture model turns this stand-in into the actor, so shape and colour matter and detail does not.
"""

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

# Joints of a person 1 m tall in a T pose that faces the camera (-y). Their left hand is at +x.
JOINTS = {
    "hips": ((0, 0, 0.535), (0, 0, 0.60)),
    "spine": ((0, 0, 0.60), (0, 0, 0.70)),
    "chest": ((0, 0, 0.70), (0, 0, 0.82)),
    "neck": ((0, 0, 0.82), (0, 0, 0.87)),
    "head": ((0, 0, 0.87), (0, 0, 1.0)),
    "collar.L": ((0.015, 0, 0.805), (0.10, 0, 0.812)),
    "arm.L": ((0.10, 0, 0.812), (0.268, 0, 0.812)),
    "fore.L": ((0.268, 0, 0.812), (0.415, 0, 0.812)),
    "hand.L": ((0.415, 0, 0.812), (0.505, 0, 0.812)),
    "thigh.L": ((0.052, 0, 0.525), (0.052, 0, 0.283)),
    "shin.L": ((0.052, 0, 0.283), (0.052, 0, 0.045)),
    "foot.L": ((0.052, 0, 0.045), (0.052, -0.10, 0.012)),
}
PARENT = {
    "spine": "hips",
    "chest": "spine",
    "neck": "chest",
    "head": "neck",
    "collar.L": "chest",
    "arm.L": "collar.L",
    "fore.L": "arm.L",
    "hand.L": "fore.L",
    "thigh.L": "hips",
    "shin.L": "thigh.L",
    "foot.L": "shin.L",
}
LEG = 0.480  # hip joint to ankle
ANKLE = 0.045
ORDER = ["hips", "spine", "chest", "neck", "head"] + [
    part + side for side in (".L", ".R") for part in ("collar", "arm", "fore", "hand", "thigh", "shin", "foot")
]


def mirrored(part):
    return part[:-1] + "R" if part.endswith(".L") else part


for _part in [part for part in JOINTS if part.endswith(".L")]:
    JOINTS[mirrored(_part)] = tuple((-x, y, z) for x, y, z in JOINTS[_part])
    PARENT[mirrored(_part)] = mirrored(PARENT[_part])


def linear(color):
    """A web colour as the linear light values Blender wants."""
    digits = color.lstrip("#")
    digits = "".join(digit * 2 for digit in digits) if len(digits) == 3 else digits
    shares = [int(digits[start : start + 2], 16) / 255 for start in (0, 2, 4)]
    return tuple(share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4 for share in shares)


# How long and how high one piece is for each metre of its size, and how far each second row moves.
PATTERNS = {"tiles": (1.0, 1.0, 0.0), "bricks": (1.0, 0.34, 0.5), "boards": (14.0, 1.0, 0.37)}


def pattern_of(look):
    """The one pattern in the words for a surface, with the size of its pieces in metres."""
    unknown = sorted(set(look) - set(PATTERNS))
    if unknown or len(look) > 1:
        raise SystemExit(
            f"A surface knows no {', '.join(unknown or look)}. Use rough, glow, metal, clear and one of: {', '.join(PATTERNS)}"
        )
    return next(iter(look.items()), None)


def laid(material, color, kind, size):
    """A wall or a floor in pieces with joints, each a little lighter or darker. A bare wall stays bare in a photo."""
    nodes, links, base = material.node_tree.nodes, material.node_tree.links, linear(color)
    pieces, (long, high, shift) = nodes.new("ShaderNodeTexBrick"), PATTERNS[kind]
    pieces.offset = shift
    for name, share in (("Color1", 0.8), ("Color2", 1.15), ("Mortar", 0.3)):
        pieces.inputs[name].default_value = (*(min(1, part * share) for part in base), 1)
    for name, value in (
        ("Scale", 1),
        ("Brick Width", size * long),
        ("Row Height", size * high),
        ("Mortar Size", size * 0.03),
    ):
        pieces.inputs[name].default_value = value
    links.new(nodes.new("ShaderNodeUVMap").outputs["UV"], pieces.inputs["Vector"])
    links.new(pieces.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])


def measured(thing, kind):
    """A map of the surface in metres for its pattern. Bricks and tiles lie level, boards run along the longest side."""
    mesh = thing.data
    spread = [max(side) - min(side) for side in zip(*(corner.co for corner in mesh.vertices), strict=True)]
    flat = mesh.uv_layers.new(name="metres")
    for face in mesh.polygons:
        away = max(range(3), key=lambda axis: abs(face.normal[axis]))
        along, across = (axis for axis in range(3) if axis != away)
        if kind == "boards" and spread[across] > spread[along]:
            along, across = across, along
        for loop in face.loop_indices:
            corner = mesh.vertices[mesh.loops[loop].vertex_index].co
            flat.data[loop].uv = corner[along], corner[across]


def paint(color, rough=0.8, glow=0.0, metal=0.0, clear=0.0, **pattern):
    """One material. `glow` makes a lamp or a sign, `clear` makes glass or water. tiles=0.1, bricks=0.22 or boards=0.12
    lays the surface in pieces of that size in metres."""
    chosen_pattern = pattern_of(pattern)
    material = bpy.data.materials.new(color)
    material.diffuse_color = (*linear(color), 1 - clear)
    material.roughness, material.metallic = rough, metal
    material.use_nodes = True
    if clear:
        material.surface_render_method = "BLENDED"
    inputs = material.node_tree.nodes["Principled BSDF"].inputs
    inputs["Base Color"].default_value = (*linear(color), 1)
    inputs["Roughness"].default_value = rough
    inputs["Metallic"].default_value = metal
    inputs["Alpha"].default_value = 1 - clear
    inputs["Emission Color"].default_value = (*linear(color), 1)
    inputs["Emission Strength"].default_value = glow
    if chosen_pattern:
        laid(material, color, *chosen_pattern)
    return material


def modelled(shape, name="piece"):
    """An object from a bmesh. Blender's own "add" commands take 50 ms each, and a body has 60 pieces."""
    mesh = bpy.data.meshes.new(name)
    shape.to_mesh(mesh)
    shape.free()
    made = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(made)
    return made


def chosen(thing):
    """The one thing that the next Blender command works on."""
    bpy.ops.object.select_all(action="DESELECT")
    thing.select_set(True)
    bpy.context.view_layer.objects.active = thing
    return thing


def ball(place, size, segments=24):
    shape = bmesh.new()
    bmesh.ops.create_uvsphere(shape, u_segments=segments, v_segments=segments // 2, radius=1)
    made = modelled(shape)
    made.location, made.scale = place, size if isinstance(size, tuple) else (size, size, size)
    return made


def cone(wide, narrow, depth, segments=20):
    """A cylinder or a cone around z, with its middle at the origin."""
    shape = bmesh.new()
    bmesh.ops.create_cone(shape, cap_ends=True, segments=segments, radius1=wide, radius2=narrow, depth=depth)
    return modelled(shape)


def block(place, size):
    shape = bmesh.new()
    bmesh.ops.create_cube(shape, size=1)
    made = modelled(shape)
    made.location, made.scale = place, size
    return made


def tube(start, end, wide, narrow):
    start, end = Vector(start), Vector(end)
    along = end - start
    made = cone(wide, narrow, along.length)
    made.rotation_mode, made.location = "QUATERNION", (start + end) / 2
    made.rotation_quaternion = along.to_track_quat("Z", "Y")
    return made


def limb(start, end, wide, narrow):
    return [tube(start, end, wide, narrow), ball(start, wide), ball(end, narrow)]


def rounded(piece, width):
    """Soft edges."""
    edges = piece.modifiers.new("edges", "BEVEL")
    edges.width, edges.segments = width, 3
    return piece


def baked(piece):
    """The piece with its round edges in its own mesh, so that it can become a part of another one."""
    if piece.modifiers:
        shape = bpy.data.meshes.new_from_object(piece.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        piece.modifiers.clear()
        piece.data = shape
    return piece


def joined(pieces):
    """Many pieces as one object with its size and turn written into the mesh."""
    whole, materials = bmesh.new(), []
    for piece in pieces:
        piece.data.transform(piece.matrix_basis)
        before = len(whole.faces)
        whole.from_mesh(piece.data)
        whole.faces.ensure_lookup_table()
        for face in whole.faces[before:]:
            face.material_index += len(materials)
        materials += piece.data.materials
        bpy.data.objects.remove(piece)
    made = modelled(whole)
    for material in materials:
        made.data.materials.append(material)
    return made


def melted(body, detail):
    """One closed skin over all pieces, a little smoothed."""
    chosen(body)
    skin = body.modifiers.new("skin", "REMESH")
    skin.mode, skin.voxel_size = "VOXEL", detail
    soft = body.modifiers.new("soft", "SMOOTH")
    soft.factor, soft.iterations = 0.5, 5
    for name in ("skin", "soft"):
        bpy.ops.object.modifier_apply(modifier=name)
    bpy.ops.object.shade_smooth()
    return body


def torso(build):
    """`build` is the thickness of the body with its clothes. The neck and the head stay as they are."""
    wide = 0.5 + 0.5 * build
    shirt = tube((0, 0.003, 0.515), (0, 0.003, 0.685), 1, 0.95)
    shirt.scale = (0.080 * wide, 0.062 * build, 1)
    return [
        ball((0, 0.004, 0.540), (0.078 * wide, 0.062 * build, 0.060)),
        ball((0, 0.002, 0.625), (0.072 * wide, 0.054 * build, 0.085)),
        ball((0, 0.002, 0.725), (0.084 * wide, 0.060 * build, 0.095)),
        ball((0, 0.004, 0.792), (0.098 * wide, 0.050 * build, 0.036)),
        shirt,
        *limb((0, 0.004, 0.81), (0, 0, 0.89), 0.031, 0.027),
        ball((0, -0.004, 0.938), (0.046, 0.056, 0.066)),
        ball((0, -0.062, 0.932), (0.008, 0.012, 0.012)),
    ]


def side_of_body(sign, build):
    arm, hip = 0.812, 0.525
    return [
        *limb((sign * 0.06, 0, 0.808), (sign * 0.10, 0, arm), 0.036 * build, 0.035 * build),
        *limb((sign * 0.10, 0, arm), (sign * 0.268, 0, arm), 0.032 * build, 0.025 * build),
        *limb((sign * 0.268, 0, arm), (sign * 0.405, 0, arm), 0.025 * build, 0.019 * build),
        *limb((sign * 0.395, 0, arm), (sign * 0.432, 0, arm), 0.0135, 0.0120),
        *limb((sign * 0.046, 0, hip), (sign * 0.052, 0, 0.283), 0.048 * build, 0.034 * build),
        *limb((sign * 0.052, 0, 0.283), (sign * 0.052, 0.004, 0.05), 0.032 * build, 0.023 * build),
        *limb((sign * 0.052, 0.014, 0.024), (sign * 0.054, -0.088, 0.018), 0.023, 0.019),
    ]


def hand(sign, tall):
    """A relaxed open hand with five fingers. A mitten comes back in a photo as a stump."""
    paths = [[(0.440, -0.014, 0.810), (0.456, -0.031, 0.806), (0.470, -0.039, 0.801)]]
    for across, reach, bent in (
        (-0.0165, 0.034, 0.006),
        (-0.0055, 0.039, 0.008),
        (0.0055, 0.036, 0.009),
        (0.0160, 0.028, 0.009),
    ):
        root = (0.462, across, 0.812)
        paths.append([root, (0.462 + reach * 0.55, across * 1.12, 0.8105), (0.462 + reach, across * 1.2, 0.812 - bent)])
    pieces = [ball((0.446, 0.0005, 0.812), (0.0265, 0.0215, 0.0095))]
    for root, knuckle, tip in paths:
        pieces += [*limb(root, knuckle, 0.0060, 0.0052), *limb(knuckle, tip, 0.0052, 0.0042)]
    for piece in pieces:
        piece.scale, piece.location = piece.scale * tall, piece.location * tall
    made = melted(joined(pieces), 0.0022 * tall)
    if sign < 0:
        for corner in made.data.vertices:
            corner.co.x = -corner.co.x
        made.data.flip_normals()
    return made


def clothing(point, skirt, sleeves, apron):
    """Which colour a point of the body has. The point is on a person 1 m tall."""
    side, depth, high = abs(point.x), point.y, point.z
    if high > 0.872 and side < 0.08:
        crown = high > 0.966 or (depth > 0.004 and high > 0.895) or (side > 0.036 and high > 0.93 and depth > -0.03)
        return "hair" if crown else "skin"
    if side > 0.412 or (high > 0.846 and side < 0.045) or (not sleeves and side > 0.17):
        return "skin"
    if high < 0.036 or (high < 0.05 and depth < -0.03):
        return "shoes"
    if apron and depth < -0.02 and side < 0.085 and 0.33 < high < 0.74:
        return "apron"
    return "top" if side > 0.11 or high > (0.60 if skirt else 0.525) else "bottom"


def ring(place, radius, color, tall):
    bpy.ops.mesh.primitive_torus_add(
        location=[value * tall for value in place],
        rotation=(math.radians(90), 0, 0),
        major_radius=radius * tall,
        minor_radius=0.0013 * tall,
    )
    bpy.context.object.data.materials.append(paint(color, rough=0.4))
    return bpy.context.object


def over_the_head(color, tall):
    """The band of headphones, from ear to ear."""
    around = [math.radians(degrees) for degrees in range(0, 181, 2)]
    places = [(0.057 * math.cos(angle), 0.004, 0.945 + 0.074 * math.sin(angle)) for angle in around]
    return [feature(place, (0.0055, 0.0085, 0.0055), color, tall) for place in places]


def around_the_neck(tall):
    """A hood that hangs down: one soft roll of cloth that comes out of the shirt at the throat and is thick at the back."""
    pieces = []
    for degrees in range(-90, 271, 6):
        angle = math.radians(degrees)
        back = (1 + math.sin(angle)) / 2  # 0 at the throat, 1 at the back
        thick = (0.009 + 0.025 * back) * tall
        place = (0.050 * math.cos(angle), 0.014 + 0.040 * math.sin(angle), 0.812 + 0.028 * back)
        pieces.append(ball(tuple(value * tall for value in place), thick, 16))
    return melted(joined(pieces), 0.004 * tall)


WEARABLE = ("headphones", "glasses", "cap", "hat", "hood", "scarf", "backpack")


def wearable(wears):
    """Say at once, before anything is built, when a scene asks for something this file cannot draw."""
    for what in wears:
        if what not in WEARABLE:
            raise SystemExit(f"nobody can wear {what!r}: use {', '.join(WEARABLE)}")


def around_the_throat(tall):
    """A thick scarf: two soft rolls around the neck, and two ends of different length on the chest."""
    pieces = []
    for wide, high, thick in ((0.046, 0.836, 0.0195), (0.055, 0.816, 0.0215)):
        for degrees in range(0, 360, 9):
            angle = math.radians(degrees)
            place = (wide * math.cos(angle), 0.002 + wide * 0.92 * math.sin(angle), high + 0.010 * math.sin(angle))
            pieces.append(ball(tuple(value * tall for value in place), thick * tall, 14))
    for side, steps in ((0.024, 19), (-0.022, 13)):
        for down in (0.012 * step for step in range(steps)):
            place = (side * (1 + 1.5 * down), -0.066 - 0.03 * max(0, 0.06 - down), 0.812 - down)
            pieces.append(ball(tuple(value * tall for value in place), (0.023 * tall, 0.0095 * tall, 0.012 * tall), 12))
    return melted(joined(pieces), 0.004 * tall)


SOFT = {"hood": around_the_neck, "scarf": around_the_throat}


def worn(what, color, tall):
    """What somebody wears, on which part of the body, and its pieces. A picture model keeps an outline, so draw it."""
    crown = ((0, 0.004, 0.990), (0.0570, 0.0630, 0.0340))
    lumps = {
        "headphones": ("head", [((side * 0.0540, 0.002, 0.938), (0.0130, 0.0230, 0.0270)) for side in (1, -1)]),
        "glasses": ("head", [((side * 0.0480, -0.024, 0.945), (0.0012, 0.0300, 0.0020)) for side in (1, -1)]),
        "cap": ("head", [crown, ((0, -0.072, 0.973), (0.0400, 0.0420, 0.0040))]),
        "hat": ("head", [crown, ((0, 0.004, 0.970), (0.1000, 0.1050, 0.0050))]),
        "hood": ("chest", []),
        "scarf": ("chest", []),
        "backpack": ("chest", [((0, 0.095, high), (0.0800, 0.0520, 0.0700)) for high in (0.665, 0.700, 0.735, 0.765)]),
    }
    part, places = lumps[what]
    pieces = [feature(place, size, color, tall) for place, size in places]
    if what in SOFT:
        pieces.append(SOFT[what](tall))
        pieces[0].data.materials.clear()
        pieces[0].data.materials.append(paint(color, rough=0.85))
    if what == "headphones":
        pieces += over_the_head(color, tall)
    if what == "glasses":
        pieces += [ring((side * 0.0185, -0.0585, 0.943), 0.0135, color, tall) for side in (1, -1)]
    return part, pieces


def features(tall):
    """Eyes with whites, brows and a mouth, nearly flat. Two shiny black beads came back in a photo as beads on a cheek."""
    pieces = []
    for side in (1, -1):
        for place, size, color in (
            ((side * 0.0185, -0.0500, 0.943), (0.0098, 0.0050, 0.0048), "#e9e4dc"),
            ((side * 0.0185, -0.0532, 0.943), (0.0042, 0.0028, 0.0042), "#2a1c14"),
            ((side * 0.0190, -0.0500, 0.9545), (0.0120, 0.0045, 0.0016), "#33271f"),
        ):
            pieces.append(feature(place, size, color, tall))
    pieces.append(feature((0, -0.0545, 0.9075), (0.0130, 0.0040, 0.0024), "#9c5a50", tall))
    return pieces


def feature(place, size, color, tall):
    piece = ball(tuple(value * tall for value in place), tuple(value * tall for value in size), 16)
    piece.data.materials.append(paint(color, rough=0.8))
    for face in piece.data.polygons:
        face.use_smooth = True
    return piece


class Body:
    """A person in one mesh on a rig. `pose` sets every joint for one frame."""

    def __init__(self, name, height, colors, build=1.0, skirt=0.0, sleeves=True, long_hair=0.0, wears=None):
        wearable(wears or {})
        self.name, self.height, self.last, self.world = name, height, {}, {}
        self.rig = self._rig(name)
        self.rest = {part: self.rig.data.bones[part].matrix_local.copy() for part in ORDER}
        pieces = torso(build) + side_of_body(1, build) + side_of_body(-1, build)
        if skirt:
            pieces.append(tube((0, 0, skirt), (0, 0, 0.60), 0.115 * build, 0.074 * build))
        for piece in pieces:
            piece.scale, piece.location = piece.scale * height, piece.location * height
        self.mesh = melted(joined(pieces), 0.0085 * height)
        self.mesh.name = f"{name} body"
        self._dress(colors, skirt, sleeves)
        bpy.ops.object.select_all(action="DESELECT")
        self.mesh.select_set(True)
        self.rig.select_set(True)
        bpy.context.view_layer.objects.active = self.rig
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        self._head(colors["hair"], long_hair)
        for side, sign in (("L", 1), ("R", -1)):
            fingers = hand(sign, height)
            fingers.name = f"{name} hand"
            fingers.data.materials.clear()
            fingers.data.materials.append(paint(colors["skin"], rough=0.55))
            self.wear(fingers, f"hand.{side}")
        for what, color in (wears or {}).items():
            part, pieces = worn(what, color, height)
            for piece in pieces:
                piece.name = f"{name} {what}"
                self.wear(piece, part)

    def _rig(self, name):
        bpy.ops.object.armature_add(location=(0, 0, 0))
        rig = bpy.context.object
        rig.name = name
        bpy.ops.object.mode_set(mode="EDIT")
        bones = rig.data.edit_bones
        bones.remove(bones[0])
        for part in ORDER:
            bone = bones.new(part)
            bone.head, bone.tail = (Vector(end) * self.height for end in JOINTS[part])
            bone.roll = 0
            if part in PARENT:
                bone.parent = bones[PARENT[part]]
        bpy.ops.object.mode_set(mode="OBJECT")
        for bone in rig.pose.bones:
            bone.rotation_mode = "QUATERNION"
        return rig

    def _dress(self, colors, skirt, sleeves):
        self.mesh.data.materials.clear()
        names = list(colors)
        for name in names:
            self.mesh.data.materials.append(paint(colors[name], rough=0.55 if name == "skin" else 0.85))
        for face in self.mesh.data.polygons:
            face.material_index = names.index(clothing(face.center / self.height, skirt, sleeves, "apron" in colors))

    def _head(self, color, long_hair):
        """A plain face and hair, so a model can tell which way the head turns."""
        tall, hair = self.height, paint(color, rough=0.7)
        pieces = features(tall)
        flat = len(pieces)
        cap = ball((0, 0.006 * tall, 0.953 * tall), (0.052 * tall, 0.058 * tall, 0.062 * tall), 28)
        face = block((0, -0.062 * tall, 0.925 * tall), (0.13 * tall, 0.075 * tall, 0.085 * tall))
        opening = cap.modifiers.new("face", "BOOLEAN")
        opening.object, opening.operation = face, "DIFFERENCE"
        bpy.context.view_layer.objects.active = cap
        bpy.ops.object.modifier_apply(modifier="face")
        bpy.data.objects.remove(face)
        pieces.append(cap)
        if long_hair:
            size = (0.05 * tall, 0.03 * tall, (long_hair / 2 + 0.03) * tall)
            pieces.append(ball((0, 0.034 * tall, (0.945 - long_hair / 2) * tall), size))
        for piece in pieces[flat:]:
            piece.name = f"{self.name} hair"
            piece.data.materials.clear()  # the cut for the face leaves an empty slot, and everybody would have white hair
            piece.data.materials.append(hair)
            for face in piece.data.polygons:
                face.use_smooth, face.material_index = True, 0
        for piece in pieces:
            self.wear(piece, "head")

    def wear(self, thing, part):
        """Fix a thing to a part of the body where it is now, in the T pose."""
        bpy.context.view_layer.update()
        place = thing.matrix_world.copy()
        thing.parent, thing.parent_type, thing.parent_bone = self.rig, "BONE", part
        bpy.context.view_layer.update()
        thing.matrix_world = place

    def pose(self, frame, turns, hips):
        """Set one frame. `turns` are world turns away from the T pose, `hips` is a place on the stage."""
        for part in ORDER:
            rest, parent = self.rest[part], PARENT.get(part)
            if parent:
                base = self.world[parent] @ self.rest[parent].inverted() @ rest
            else:
                base = Matrix.Translation(Vector(hips)) @ rest.to_3x3().to_4x4()
            world = (turns[part] @ rest.to_3x3()).to_4x4() if part in turns else base.to_3x3().to_4x4()
            world.translation = base.translation
            self.world[part] = world
            self._key(part, frame, (base.inverted() @ world).to_quaternion(), hips if not parent else None)

    def _key(self, part, frame, turn, hips):
        if frame is None:
            return  # nobody films this moment
        bone = self.rig.pose.bones[part]
        if part in self.last and self.last[part].dot(turn) < 0:
            turn.negate()  # the short way round between two frames
        self.last[part] = turn.copy()
        bone.rotation_quaternion = turn
        bone.keyframe_insert("rotation_quaternion", frame=frame)
        if hips is not None:
            rest = self.rest[part]
            bone.location = rest.to_3x3().inverted() @ (Vector(hips) - rest.translation)
            bone.keyframe_insert("location", frame=frame)

    def joint(self, part):
        """Where a joint is in the frame that was posed last. `grip` is the middle of a hand, `head` the middle of the face."""
        if part == "head":
            return self.world[part] @ Vector((0, 0.065 * self.height, 0))
        if part.startswith("grip"):
            hand = "hand" + part[4:]
            sign = 1 if part.endswith("L") else -1
            along = self.world[hand].to_3x3() @ self.rest[hand].to_3x3().inverted() @ Vector((sign, 0, 0))
            return self.world[hand].translation + along * 0.05 * self.height
        return self.world[part].translation.copy()
