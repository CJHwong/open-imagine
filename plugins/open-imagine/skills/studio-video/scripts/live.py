#!/usr/bin/env python3
"""Work on one film together with the producer, who has the same folder open in the editor.

catch-up   what the producer did since you last looked, and the notes that wait for an answer
doing      one plain sentence the editor shows while you work; `done` says what came of it
again      write a job file that repeats an earlier take, ready for you to change its words
make       one job in the format of production_runner.py, on a Studio server that already runs
follow     a job you already submitted: show its progress, then save its result as a take
use        put a take in the film, unless the shot is the producer's
answer     close a note of the producer, and name the take that answers it

activity/agent.jsonl holds what agents did and activity/editor.jsonl what the producer did.
Only this script writes the first, and only the editor writes the second.
"""

import argparse
import errno
import http.client
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path

import review

AGENT, EDITOR = "activity/agent.jsonl", "activity/editor.jsonl"
LIST = "07-edit/cut.json"  # the agent's list, from which film.py makes the cut
CUT = "07-edit/edit.json"
OURS = "work/edit/edit.json"  # the cut as a script wrote it last. A difference means that the producer changed it
MEDIA_FIELD = {"video": "video", "image": "image", "voice": "audio", "music": "audio"}
# These say something to the agent, or only that something was made. The rest makes a shot the producer's.
NOT_A_TOUCH = ("note", "withdraw", "made", "export")
POLL_SECONDS = 2
PATIENCE = 60  # seconds in which a server that does not answer is asked again
LONGEST = 240  # characters of one change in catch-up; the record holds the rest


class Away(Exception):
    """The server does not answer. Nothing was sent, and a job it took before stays there."""


class Refused(RuntimeError):
    """The server read a job and did not take it, so nothing runs."""


# ---- The two records ------------------------------------------------------------------------------------


def lines(project, name):
    """Every whole line of one record. The last one can be half written; the next read has it."""
    path = project.parent / name
    found = []
    for text in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            found.append(json.loads(text))
        except json.JSONDecodeError:
            continue
    return found


def record(project, act, **facts):
    """Add one line to the agent's record in a single write, so two agents never mix their lines."""
    path = project.parent / AGENT
    path.parent.mkdir(exist_ok=True)
    line = {"at": review.now(), "act": act, **{key: value for key, value in facts.items() if value is not None}}
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(handle, (json.dumps(line, ensure_ascii=False) + "\n").encode())
    finally:
        os.close(handle)


def unread(project):
    seen = [line["through"] for line in lines(project, AGENT) if line["act"] == "caught_up"]
    return lines(project, EDITOR)[seen[-1] if seen else 0 :]


def open_notes(project):
    told = lines(project, EDITOR)
    closed = {line.get("note") for line in told if line["act"] == "withdraw"}
    closed |= {line.get("note") for line in lines(project, AGENT) if line["act"] == "answer"}
    return [line for line in told if line["act"] == "note" and line["id"] not in closed]


def producers_shots(project):
    """What the producer changed by hand. An agent adds takes there and leaves the rest alone."""
    return {line["on"] for line in lines(project, EDITOR) if line.get("on") and line["act"] not in NOT_A_TOUCH}


def newest(changes):
    """The last word on each thing, so a day of small changes reads in one look. `times` says how often it changed."""
    kept = {}
    for line in changes:
        key = (line.get("on"), line["act"])
        times = kept.pop(key, {}).get("times", 0) + 1  # popped, so the order follows the latest change
        text = line.get("text", "")
        kept[key] = {**line, "text": text if len(text) <= LONGEST else f"{text[:LONGEST].rstrip()}...", "times": times}
    return list(kept.values())


def catch_up(project, peek=False):
    fresh = unread(project)
    report = {
        "notes": open_notes(project),
        "changes": newest(line for line in fresh if line["act"] not in ("note", "withdraw")),
        "producers_shots": sorted(producers_shots(project)),
    }
    if fresh and not peek:
        record(project, "caught_up", through=len(lines(project, EDITOR)))
    return report


def require_caught_up(project, owner):
    """A job never starts over the head of a producer who has just changed that shot or left a note."""
    news = [line for line in unread(project) if line.get("on", owner if line["act"] == "note" else None) == owner]
    if owner and news:
        raise RuntimeError(f"The producer worked on {owner} since you last looked. Run `live.py catch-up` first.")


def note_for(project, note_id, owner):
    """The open note that asks for work on this shot or asset."""
    note = next((line for line in open_notes(project) if line["id"] == note_id), None)
    if note is None:
        raise ValueError(f"No open note {note_id}")
    if note.get("on") != owner:
        raise ValueError(f"Note {note_id} is about {note.get('on') or 'the whole film'}, not {owner}")
    return note


def require_one_take(project, note_id, owner):
    """The producer's words on one shot ask for one take of it. A second one needs a second word."""
    note, data = note_for(project, note_id, owner), json.loads(project.read_text())
    begun = [
        version
        for node in data["shots"] + data["assets"]
        for version in node["versions"]
        if version.get("provenance", {}).get("answers") == note_id and version.get("render_status") != "failed"
    ]
    if begun or any(line["act"] == "made" and line.get("answers") == note_id for line in lines(project, AGENT)):
        raise RuntimeError(f"Note {note_id} already has its take. Answer it, and let the producer look.")
    return note


# ---- A take, from the first moment ------------------------------------------------------------------------


def take_of(project, out, owner=None):
    """Which take of which shot or asset a file belongs to, read from <stage>/<ID>/vNNN/<file>."""
    parts = Path(out).parts
    if len(parts) != 4 or not re.fullmatch(r"v\d{3,}", parts[2]):
        return None
    data = json.loads(project.read_text())
    for collection in ("shots", "assets"):
        if any(node["id"] == (owner or parts[1]) for node in data[collection]):
            return collection, owner or parts[1], parts[2]
    return None


def mark(project, take, facts, provenance=None):
    """Write facts on a take, and open it first when it is new. The rest of the project stays as it is."""
    collection, owner, version_id = take

    def change(data):
        node = next(one for one in data[collection] if one["id"] == owner)
        version = next((one for one in node["versions"] if one["id"] == version_id), None)
        if version is None:
            version = {"id": version_id, "review_status": "unreviewed", "inputs": [], "notes": ""}
            node["versions"].append(version)
        version.update(facts)
        if provenance:
            version["provenance"] = {**version.get("provenance", {}), **provenance}
        if version.get("render_status") == "complete" and node.get("selected") is None:
            node["selected"] = version_id
        return data

    review.update(project, change, review.validate)


def sources(project, job):
    """Which selected people, places and sounds a job was made from, and with what settings."""
    if not job:
        return {}, {}
    uses = {"image": "image_reference", "reference": "image_reference", "audio": "audio"}
    owned = {
        version[field]: {"asset_id": asset["id"], "version": version["id"], "use": use}
        for asset in json.loads(project.read_text())["assets"]
        for version in asset["versions"]
        for field, use in uses.items()
        if version.get(field)
    }
    given = [*job.get("references", []), *([job["audio"]] if job.get("audio") else [])]
    inputs = [owned[one["path"]] for one in given if one.get("path") in owned]
    settings = {key: job["request"][key] for key in ("backend", "seed") if key in job["request"]}
    return {"inputs": inputs}, settings


def spoken(job):
    """The words of a voice take without its cues. A later clone of this take needs them exactly."""
    request = (job or {}).get("request", {})
    if request.get("kind") != "voice":
        return {}
    return {"transcript": re.sub(r"\[[^\]]*\]\s*", "", request["text"]).strip()}


class Making:
    """One job as the editor sees it: a take that is being made, its steps, and how it ended."""

    def __init__(self, project, out, kind, owner=None, answers=None, notes=None, prompt=None, job=None):
        self.project, self.out, self.kind, self.answers = project, Path(out), kind, answers
        self.take = take_of(project, out, owner)
        self.folder = project.parent / f"{out}.run"
        self.words = {key: value for key, value in (("notes", notes), ("prompt", prompt)) if value}
        self.job = job

    def begin(self):
        if self.take:
            request = str(self.out) + ".run/request.json"
            made_from, settings = sources(self.project, self.job)
            settings |= {"answers": self.answers} if self.answers else {}
            mark(
                self.project,
                self.take,
                {"render_status": "rendering", **self.words, **spoken(self.job), **made_from},
                {"request": request, "made_in": "agent", **settings},
            )
        self.report({"status": "sending"})

    def report(self, status):
        """The state now, for the editor. It reads the folder only, so any server will do."""
        progress = status.get("progress") or {}
        self.folder.mkdir(parents=True, exist_ok=True)
        review.write_atomic(
            self.folder / "progress.json",
            {
                "at": review.now(),
                "state": status["status"],
                "operation_id": status.get("id"),
                "queue_position": status.get("queue_position"),
                "step": progress.get("step"),
                "total": progress.get("total"),
            },
        )

    def end(self, status, operation_id=None):
        """`status` is complete or failed. A take that failed stays, with its reason."""
        if self.take:
            facts = {"render_status": "complete", MEDIA_FIELD[self.kind]: str(self.out)}
            if status["status"] != "succeeded":
                facts = {"render_status": "failed", "error": status.get("error") or status["status"]}
            mark(self.project, self.take, facts, {"operation_id": operation_id} if operation_id else None)
        self.report(status)
        owner, version = self.take[1:] if self.take else (None, None)
        act = "made" if status["status"] == "succeeded" else "failed"
        record(self.project, act, on=owner, take=version, answers=self.answers, text=status.get("error"))


QUEUE_FULL = 10  # seconds
NO_WAY = (errno.ECONNREFUSED, errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EHOSTDOWN)


def never_arrived(error):
    """Whether a question surely did not reach the server, so it is safe to send a job again."""
    reason = getattr(error, "reason", error)
    return isinstance(reason, socket.gaierror) or getattr(reason, "errno", None) in NO_WAY


# ---- A server that already runs ------------------------------------------------------------------------------


class Server:
    """The Studio the producer uses too. Its queue keeps the order, so this owns no GPU and no deadline."""

    deadline = float("inf")

    def __init__(self, base):
        self.base = base.rstrip("/")

    def call(self, method, path, body=None):
        """One question to the server. It asks again only when that cannot make a job twice."""
        import production_runner

        begun = time.monotonic()
        while True:
            try:
                return production_runner.call_studio(self.base, method, path, body)
            except (OSError, http.client.HTTPException) as error:
                again = self.wait_after(error, f"{method} {path}")
                if again != QUEUE_FULL and time.monotonic() - begun > PATIENCE:
                    raise Away(f"The server at {self.base} does not answer ({error}).") from error
            time.sleep(again)

    @staticmethod
    def wait_after(error, asked):
        """The seconds until the same question may be asked again, or the reason why it may not."""
        code = getattr(error, "code", None)
        if code == 429:
            return QUEUE_FULL  # a full queue has not taken the job
        if code and code < 500:
            raise Refused(f"{asked}: {code} {error.read().decode()[:500]}") from error
        if asked.startswith("GET") or never_arrived(error):
            return POLL_SECONDS
        raise RuntimeError(f"{asked}: the answer got lost ({error}). The job may still run there.") from error

    def assert_owned(self):
        """Nothing to own: the server and its queue belong to the producer."""


def server_of(project, given):
    base = given or json.loads(project.read_text())["settings"].get("api_base")
    if not base:
        raise ValueError("Name the server with --server, or set settings.api_base")
    return Server(base)


def follow(project, server, operation_id, out, owner=None, answers=None, notes=None):
    """Watch a job somebody already submitted, and save its result as a take."""
    import production_runner

    target = production_runner.local(project.parent, out)
    if target.exists():
        raise FileExistsError(f"{out} exists. A new result needs a new take folder.")
    status = json.loads(server.call("GET", f"/api/v1/operations/{operation_id}"))
    making = Making(project, out, status["kind"], owner, answers, notes, status.get("prompt"))
    making.begin()
    production_runner.collect(server, operation_id, target, making)


def as_file(item):
    """One reference of a saved request as a job names it: a path and its fields, without the media."""
    media = [value for value in item.values() if isinstance(value, dict) and "sha256" in value]
    path = item.get("path") or next((value.get("path") for value in media), None)
    if not path:
        raise ValueError(f"The saved request does not say which file {item.get('name', 'a reference')} was")
    fields = {key: value for key, value in item.items() if key != "name" and not isinstance(value, dict)}
    return {**fields, "path": path}


def again(project, shot, version_id):
    """The job of an earlier take, the producer's or yours, aimed at the next take folder."""
    root = project.parent
    node = next(one for one in json.loads(project.read_text())["shots"] if one["id"] == shot)
    version = next(one for one in node["versions"] if one["id"] == version_id)
    saved = json.loads((root / version["provenance"]["request"]).read_text())
    old = saved.get("job") or {
        "request": {key: value for key, value in saved.items() if key not in ("references", "audio")},
        "references": saved.get("references", []),
        **({"audio": saved["audio"]} if saved.get("audio") else {}),
    }
    home = Path(version["video"]).parent.parent
    folders = [path.name for path in (root / home).iterdir()]
    taken = [int(name[1:]) for name in [*folders, *(one["id"] for one in node["versions"])] if name[1:].isdigit()]
    fresh = f"v{max(taken) + 1:03}"
    job = {
        "name": f"{shot} {fresh}, again from {version_id}",
        "shot": shot,
        "out": f"{home}/{fresh}/clip.mp4",
        "notes": f"Say here what changes from {version_id}.",
        "request": old["request"],
        "references": [as_file(one) for one in old.get("references", [])],
    }
    if old.get("audio"):
        job["audio"] = as_file(old["audio"])
    return job


def make(project, server, job):
    import production_runner

    # The producer's server has no deadline, so the runner's allowance says nothing here.
    job = {"allowance_seconds": 0, **job}
    production_runner.run_job(server, project, job)


# ---- The film -----------------------------------------------------------------------------------------------


def seconds_of(path):
    text = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], text=True
    )
    return float(text)


def needs(segment):
    return segment["duration"] * segment.get("speed", 1)


def place(segment, clip, long):
    """The same place in the film with another take. The start moves back only when the take ends too early."""
    needed = needs(segment)
    if long + 0.05 < needed:
        raise ValueError(f"The take lasts {long:.2f} s and its place in the film needs {needed:.2f} s")
    segment["clip"] = clip
    segment["clip_in"] = round(max(0, min(segment.get("clip_in", 0), long - needed)), 4)


def use(project, shot, version_id, answers=None):
    """Select a take and put it in the cut."""
    require_caught_up(project, shot)
    if answers:
        note_for(project, answers, shot)
    elif shot in producers_shots(project):
        raise RuntimeError(f"{shot} is the producer's now. The take waits in the editor; the producer picks it.")
    data = json.loads(project.read_text())
    node = next(one for one in data["shots"] if one["id"] == shot)
    clip = next(one for one in node["versions"] if one["id"] == version_id)["video"]
    long = seconds_of(project.parent / clip)

    def selected(manifest):
        next(one for one in manifest["shots"] if one["id"] == shot)["selected"] = version_id
        return manifest

    if (project.parent / CUT).is_file():
        in_cut(project.parent, shot, version_id, clip, long)
    review.update(project, selected, review.validate)
    record(project, "use", on=shot, take=version_id, answers=answers)


def in_cut(root, shot, version_id, clip, long):
    """Put a take in the cut. The agent's copy and its list follow, so a cut that was the agent's stays the agent's, and
    the next one from the list does not take the older take back."""

    def placed(cut):
        for segment in (one for one in cut["shots"] if one["id"] == shot):
            place(segment, clip, long)
        return cut

    def copied(cut):
        for segment in (one for one in cut["shots"] if one["id"] == shot and needs(one) <= long + 0.05):
            place(segment, clip, long)
        return cut

    now = review.update(root / CUT, placed)
    starts = [one["clip_in"] for one in now["shots"] if one["id"] == shot]

    def listed(wanted):
        for item, start in zip([one for one in wanted["shots"] if one.get("shot") == shot], starts, strict=False):
            item |= {"take": version_id, "from": start}
        return wanted

    for name, change in ((OURS, copied), (LIST, listed)):
        if (root / name).is_file():
            review.update(root / name, change)


def answer(project, note_id, text, take=None):
    note = next((line for line in open_notes(project) if line["id"] == note_id), None)
    if note is None:
        raise ValueError(f"No open note {note_id}")
    record(project, "answer", note=note_id, on=note.get("on"), take=take, text=text)


def parse():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    look = sub.add_parser("catch-up")
    look.add_argument("--peek", action="store_true", help="Read without marking it as read")
    for name in ("doing", "done"):
        say = sub.add_parser(name)
        say.add_argument("text")
        say.add_argument("--on", help="The shot or asset this is about")
    copy = sub.add_parser("again")
    copy.add_argument("shot")
    copy.add_argument("take")
    copy.add_argument("--out", type=Path, required=True, help="The job file to write, in work/")
    one = sub.add_parser("make")
    one.add_argument("job", type=Path, help="A JSON file with one job")
    running = sub.add_parser("follow")
    running.add_argument("operation")
    running.add_argument("--out", required=True, help="06-shots/SH02/v003/clip.mp4")
    running.add_argument("--on", help="The shot or asset, when the folder has another name")
    running.add_argument("--notes", help="What this take changes from the one before it")
    chosen = sub.add_parser("use")
    chosen.add_argument("shot")
    chosen.add_argument("take")
    closed = sub.add_parser("answer")
    closed.add_argument("note")
    closed.add_argument("text")
    closed.add_argument("--take")
    for command in (one, running):
        command.add_argument("--server", help="Defaults to settings.api_base")
    for command in (one, running, chosen):
        command.add_argument("--answers", help="The note of the producer that asks for this")
    return parser.parse_args()


def main():
    args = parse()
    project = args.project.resolve()
    if args.command == "catch-up":
        print(json.dumps(catch_up(project, args.peek), ensure_ascii=False, indent=2))
    elif args.command in ("doing", "done"):
        record(project, args.command, text=args.text, on=args.on)
    elif args.command == "again":
        if args.out.exists():
            raise FileExistsError(f"{args.out} exists")
        job = again(project, args.shot, args.take)
        args.out.write_text(json.dumps(job, ensure_ascii=False, indent=2) + "\n")
        print(f"Change the prompt and the notes in {args.out}, then make it as {job['out']}")
    elif args.command == "make":
        job = json.loads(args.job.read_text())
        make(project, server_of(project, args.server), {**job, **({"answers": args.answers} if args.answers else {})})
    elif args.command == "follow":
        server = server_of(project, args.server)
        follow(project, server, args.operation, args.out, args.on, args.answers, args.notes)
    elif args.command == "use":
        use(project, args.shot, args.take, args.answers)
    else:
        answer(project, args.note, args.text, args.take)


if __name__ == "__main__":
    main()
