"""The prompt rule of an H3 video edit, which every H3 gateway applies alike."""

# MiniMax's prompt guide opens the summary of a video edit with this sentence, and only an edit's:
# a run that makes a new clip from references is not labelled an edit. A structured prompt puts
# the summary after other sections, and its sentence can run on ("... of <Video 1> in which ..."),
# so the opening counts wherever it stands, with or without its full stop.
EDIT_SUMMARY = "The target video is an edited version of <Video 1>."
EDIT_OPENING = EDIT_SUMMARY.removesuffix(".")


def edit_prompt(prompt: str) -> str:
    """The prompt of an edit, holding the guide's sentence once: added in front when absent."""
    return prompt if EDIT_OPENING in prompt else f"{EDIT_SUMMARY} {prompt}"
