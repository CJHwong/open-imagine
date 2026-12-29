"""What a YuE2 run left unfinished, read from the engine's own flags."""

STAGES = {"abc": "score", "semantic": "singing"}


def with_cut_short(reply: dict) -> dict:
    """The run's metadata, naming each stage that reached its token limit.

    The engine keeps such a song and flags it for review. So does the studio: the work took
    minutes, and only the end is missing. A finished run carries no field."""
    metadata = reply.get("metadata", {})
    stopped = [name for stage, name in STAGES.items() if reply.get("truncated", {}).get(stage)]
    return {**metadata, "cut_short": stopped} if stopped else metadata
