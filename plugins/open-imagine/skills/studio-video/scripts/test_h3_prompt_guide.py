#!/usr/bin/env python3
"""Contracts for the H3 prompt guide.

The guide is a reference, not code, so these tests keep its promises honest. They read the two
capability records and the shared label builder with `ast`, so they need no engine, model or
third-party package.

The pre-commit hook `studio-video-tests` runs this file through `unittest discover`, and CI runs
that hook with `prek run --all-files`.
"""

import ast
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[5]
SKILL = ROOT / "plugins" / "open-imagine" / "skills" / "studio-video"
GUIDE = SKILL / "references" / "h3-prompt-guide.md"
REFERENCE = ROOT / "studio" / "l1_entities" / "reference.py"
EDIT_PROMPT = ROOT / "studio" / "l3_interface_adapters" / "gateways" / "video" / "shared" / "h3_edit_prompt.py"
MLX = ROOT / "studio" / "l3_interface_adapters" / "gateways" / "video" / "mlx" / "minimax_h3"
CUDA = ROOT / "studio" / "l3_interface_adapters" / "gateways" / "video" / "cuda" / "minimax_h3"
MLX_CAPS = MLX / "capabilities.py"
CUDA_CAPS = CUDA / "capabilities.py"
MLX_REFS = MLX / "references.py"
MLX_GATEWAY = MLX / "minimax_h3_backend_gateway.py"
CUDA_GATEWAY = CUDA / "minimax_h3_cuda_backend_gateway.py"
MLX_WORKER = MLX / "worker.py"
MLX_README = MLX / "README.md"


def documented(name):
    """The comma-separated values on the guide's `name: ...` contract line."""
    match = re.search(rf"^{re.escape(name)}: (.+)$", GUIDE.read_text(encoding="utf-8"), re.MULTILINE)
    if match is None:
        raise AssertionError(f"the guide has no {name!r} line")
    return tuple(value.strip() for value in match.group(1).split(","))


def value(node, known):
    """A constant expression: literals, names, tuples, unary minus and simple arithmetic."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return known[node.id]
    if isinstance(node, ast.Tuple):
        return tuple(value(item, known) for item in node.elts)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -value(node.operand, known)
    if isinstance(node, ast.BinOp):
        left, right = value(node.left, known), value(node.right, known)
        operations = {
            ast.Add: lambda: left + right,
            ast.Sub: lambda: left - right,
            ast.Mult: lambda: left * right,
            ast.Div: lambda: left / right,
            ast.FloorDiv: lambda: left // right,
        }
        operation = next((run for kind, run in operations.items() if isinstance(node.op, kind)), None)
        if operation is not None:
            return operation()
    raise ValueError("not a constant expression")


def assign(target, result, known):
    """Put one assignment's value into `known`, including a tuple target."""
    if isinstance(target, ast.Name):
        known[target.id] = result
    elif isinstance(target, ast.Tuple) and isinstance(result, tuple) and len(target.elts) == len(result):
        for item, item_value in zip(target.elts, result, strict=True):
            if isinstance(item, ast.Name):
                known[item.id] = item_value


def constants(path, base=None):
    """The module-level constants of one source file, over a base of imported names."""
    known = dict(base or {})
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if not isinstance(node, ast.Assign):
            continue
        try:
            result = value(node.value, known)
        except (KeyError, ValueError, TypeError):
            continue
        for target in node.targets:
            assign(target, result, known)
    return known


def call_name(node):
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def calls(path, name):
    """Every call to `name` in one source file."""
    return [
        node
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and call_name(node) == name
    ]


def argument_name(node, known):
    """A string literal or a module-level constant name, as a string."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return known.get(node.id)
    return None


def keywords(call, known):
    """The call's keyword values that are constant expressions."""
    found = {}
    for keyword in call.keywords:
        if keyword.arg is None:
            continue
        try:
            found[keyword.arg] = value(keyword.value, known)
        except (KeyError, ValueError, TypeError):
            continue
    return found


def mode_call(path, mode_id):
    for call in calls(path, "VideoMode"):
        if call.args and isinstance(call.args[0], ast.Constant) and call.args[0].value == mode_id:
            return call
    raise AssertionError(f"{path} declares no {mode_id!r} mode")


def mode_keywords(path, mode_id, known):
    return keywords(mode_call(path, mode_id), known)


def capabilities_keywords(path, known):
    for call in calls(path, "VideoCapabilities"):
        return keywords(call, known)
    raise AssertionError(f"{path} declares no VideoCapabilities record")


def kind_assignments(path):
    """The module-level names that hold a ReferenceKind or a replace() of one."""
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Call)
            and call_name(node.value) in ("ReferenceKind", "replace")
        ):
            found[node.targets[0].id] = node.value
    return found


def resolve_kind(node, assignments):
    """The ReferenceKind call behind a direct call, a name, or a replace() of one."""
    if isinstance(node, ast.Name):
        target = assignments.get(node.id)
        return resolve_kind(target, assignments) if target is not None else None
    if isinstance(node, ast.Call):
        name = call_name(node)
        if name == "ReferenceKind":
            return node
        if name == "replace" and node.args:
            return resolve_kind(node.args[0], assignments)
    return None


def mode_kind_keywords(path, mode_id, kind, known):
    """The keywords of the ReferenceKind of `kind` in one mode's references tuple."""
    references = next(
        (keyword.value for keyword in mode_call(path, mode_id).keywords if keyword.arg == "references"),
        None,
    )
    if not isinstance(references, ast.Tuple):
        raise AssertionError(f"mode {mode_id!r} declares no literal references tuple")
    assignments = kind_assignments(path)
    for element in references.elts:
        call = resolve_kind(element, assignments)
        if call is not None and call.args and argument_name(call.args[0], known) == kind:
            return keywords(call, known)
    raise AssertionError(f"mode {mode_id!r} declares no {kind!r} reference")


def video_kind_maxima(path, known):
    """The max_seconds of each ReferenceKind(VIDEO, ...) call, or None when it declares none."""
    found = []
    for call in calls(path, "ReferenceKind"):
        if call.args and argument_name(call.args[0], known) == "video":
            found.append(keywords(call, known).get("max_seconds"))
    return found


def capability_names():
    """The mode IDs, reference kinds and audio roles the two capability records declare."""
    kinds, roles, modes = set(), set(), set()
    known = constants(REFERENCE)
    for path in (MLX_CAPS, CUDA_CAPS):
        modes.update(
            item for call in calls(path, "VideoMode") if call.args and (item := argument_name(call.args[0], known))
        )
        for call in calls(path, "ReferenceKind"):
            if call.args and (kind := argument_name(call.args[0], known)):
                kinds.add(kind)
            for keyword in call.keywords:
                if keyword.arg == "role" and (role := argument_name(keyword.value, known)):
                    roles.add(role)
    return modes, kinds, roles


class H3PromptGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sources = (REFERENCE, EDIT_PROMPT, MLX_CAPS, CUDA_CAPS, MLX_REFS, MLX_GATEWAY, CUDA_GATEWAY)
        if not all(path.is_file() for path in sources):
            raise unittest.SkipTest("the H3 capability sources are not in this checkout")
        cls.guide = GUIDE.read_text(encoding="utf-8")
        cls.skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        cls.modes, cls.kinds, cls.roles = capability_names()
        reference = constants(REFERENCE)
        cls.mlx_refs = constants(MLX_REFS)
        cls.mlx = constants(MLX_CAPS, {**reference, **cls.mlx_refs})
        cls.cuda = constants(CUDA_CAPS, reference)
        cls.mlx_capabilities = capabilities_keywords(MLX_CAPS, cls.mlx)
        cls.cuda_capabilities = capabilities_keywords(CUDA_CAPS, cls.cuda)

    def assert_documented(self, name, expected):
        self.assertEqual(documented(name), (str(expected),))

    def test_the_guide_exists(self):
        self.assertTrue(GUIDE.is_file())

    def test_skill_md_links_the_guide(self):
        self.assertIn("(references/h3-prompt-guide.md)", self.skill)

    def test_local_modes_match_both_capability_records(self):
        self.assertEqual(documented("local_modes"), tuple(sorted(self.modes)))

    def test_local_reference_kinds_match_both_capability_records(self):
        self.assertEqual(documented("local_reference_kinds"), tuple(sorted(self.kinds)))

    def test_local_audio_roles_match_both_capability_records(self):
        self.assertEqual(documented("local_audio_roles"), tuple(sorted(self.roles)))

    def test_local_labels_match_the_shared_label_builder(self):
        labels = constants(REFERENCE)
        families = {f"<{labels[name].capitalize()} N>" for name in ("AUDIO", "PICTURE", "VIDEO")}
        self.assertEqual(documented("local_labels"), tuple(sorted(families)))

    def test_edit_summary_is_the_runtime_constant(self):
        self.assertIn(constants(EDIT_PROMPT)["EDIT_SUMMARY"], self.guide)

    def test_counts_match_the_capability_records(self):
        self.assert_documented("local_max_keyframes", self.mlx["MAX_KEYFRAMES"])
        self.assertEqual(self.mlx["MAX_KEYFRAMES"], self.cuda["MAX_STILLS"])
        self.assert_documented("local_max_pictures", self.mlx["MAX_PICTURES"])
        self.assertEqual(self.mlx["MAX_PICTURES"], self.cuda["MAX_PICTURES"])
        self.assert_documented("local_max_clips", self.mlx["MAX_CLIPS"])
        self.assertEqual(self.mlx["MAX_CLIPS"], self.cuda["MAX_CLIPS"])
        self.assert_documented("local_max_sounds", self.mlx["MAX_SOUNDS"])
        self.assertEqual(self.mlx["MAX_SOUNDS"], self.cuda["MAX_SOUNDS"])
        self.assert_documented("local_max_references", self.mlx["MAX_REFERENCES"])
        self.assertEqual(self.mlx["MAX_REFERENCES"], self.cuda["UPSTREAM_REFERENCES"])

    def test_edges_and_minimum_match_the_capability_records(self):
        self.assert_documented("local_picture_edge", self.mlx["PICTURE_SIZE"])
        self.assertEqual(self.mlx["PICTURE_SIZE"], self.cuda["PICTURE_EDGE"])
        self.assert_documented("local_clip_edge", self.mlx_refs["REFERENCE_EDGE"])
        self.assertEqual(self.mlx_refs["REFERENCE_EDGE"], self.cuda["REFERENCE_EDGE"])
        self.assert_documented("local_min_clip_frames", self.mlx_refs["MIN_CLIP_FRAMES"])
        self.assertEqual(self.mlx_refs["MIN_CLIP_FRAMES"], self.cuda["MIN_CLIP_FRAMES"])

    def test_generate_frame_limits_match_the_capability_records(self):
        mlx = self.mlx_capabilities
        cuda = self.cuda_capabilities
        self.assert_documented("local_generate_frames_mlx", f"{mlx['min_frames']}-{mlx['max_frames']}")
        self.assert_documented("local_generate_frames_cuda", f"{cuda['min_frames']}-{cuda['max_frames']}")

    def test_extend_frame_limits_match_the_capability_records(self):
        mlx = self.mlx_capabilities
        cuda = self.cuda_capabilities
        self.assertIsNone(mode_keywords(MLX_CAPS, "extend", self.mlx).get("max_frames"))
        self.assert_documented("local_extend_new_frames_mlx", f"{mlx['min_frames']}-{mlx['max_frames']}")
        self.assert_documented("local_extend_new_frames_cuda", f"{cuda['min_frames']}-{self.cuda['MAX_EXTEND_FRAMES']}")
        extend_source = round(self.mlx["EXTEND_SOURCE_SECONDS"] * 24)
        self.assertEqual(extend_source, round(self.cuda["EXTEND_SOURCE_SECONDS"] * 24))
        self.assert_documented("local_extend_source_frames", extend_source)

    def test_source_mode_limits_match_the_capability_records(self):
        self.assert_documented("local_v2a_source_frames_mlx", round(self.mlx["SCORE_SOURCE_SECONDS"] * 24))
        self.assert_documented("local_v2a_source_frames_cuda", round(self.cuda["SCORE_SOURCE_SECONDS"] * 24))

    def test_reference_clip_maximum_matches_the_capability_records(self):
        mlx_maxima = video_kind_maxima(MLX_CAPS, self.mlx)
        self.assertTrue(mlx_maxima)
        self.assertTrue(all(item is None for item in mlx_maxima))
        self.assert_documented("local_reference_clip_max_frames_mlx", "none")
        cuda_maxima = video_kind_maxima(CUDA_CAPS, self.cuda)
        self.assertTrue(cuda_maxima)
        self.assertTrue(all(item is not None for item in cuda_maxima))
        self.assertEqual({round(item * 24) for item in cuda_maxima}, {self.cuda["MAX_FRAMES"]})
        self.assert_documented("local_reference_clip_max_frames_cuda", self.cuda["MAX_FRAMES"])

    def test_edit_source_limits_match_the_capability_records(self):
        for platform, path, known in (
            ("mlx", MLX_CAPS, self.mlx),
            ("cuda", CUDA_CAPS, self.cuda),
        ):
            with self.subTest(platform=platform):
                source = mode_kind_keywords(path, "edit", "source", known)
                low = round(source["min_seconds"] * 24)
                high = round(source["max_seconds"] * 24)
                self.assert_documented(f"local_edit_source_frames_{platform}", f"{low}-{high}")

    def test_keyframe_numbering_matches_the_capability_records(self):
        mlx = mode_keywords(MLX_CAPS, "generate", self.mlx)
        self.assertTrue(mlx["numbered_keyframes"])
        self.assertIsNot(mlx.get("numbered_keyframes_beside_pictures"), False)
        self.assert_documented("local_keyframes_numbered_beside_pictures_mlx", "true")
        cuda = mode_keywords(CUDA_CAPS, "generate", self.cuda)
        self.assertTrue(cuda["numbered_keyframes"])
        self.assertIs(cuda["numbered_keyframes_beside_pictures"], False)
        self.assert_documented("local_keyframes_numbered_beside_pictures_cuda", "false")

    def test_documented_durations_use_the_runtime_format(self):
        durations = dict(item.split("=", 1) for item in documented("local_frame_durations"))
        for frames, seconds in durations.items():
            with self.subTest(frames=frames):
                self.assertEqual(seconds, f"{int(frames) / 24:.2f}")

    def test_the_four_to_one_check_is_mlx_only(self):
        self.assertIn("4:1", MLX_GATEWAY.read_text(encoding="utf-8"))
        self.assertNotIn("4:1", CUDA_GATEWAY.read_text(encoding="utf-8"))
        self.assertIn("MLX gateway checks 4:1", self.guide)
        self.assertIn("CUDA gateway does not", self.guide)

    def test_remake_turns_keyframe_alignment_off(self):
        worker = MLX_WORKER.read_text(encoding="utf-8")
        self.assertIn('"--keyframe-alignment"', worker)
        self.assertIn('"off"', worker)
        self.assertIn("Remake passes `--keyframe-alignment off`", " ".join(self.guide.split()))

    def test_remake_pictures_false_is_documented(self):
        self.assertIn("pictures = false", MLX_README.read_text(encoding="utf-8"))
        self.assertIn("pictures = false", self.guide)

    def test_relative_links_resolve(self):
        for target in re.findall(r"\]\(([^)]+)\)", self.guide):
            if target.startswith(("http://", "https://", "#")):
                continue
            path = (GUIDE.parent / target.split("#", 1)[0]).resolve()
            with self.subTest(target=target):
                self.assertTrue(path.is_file(), target)


if __name__ == "__main__":
    unittest.main()
