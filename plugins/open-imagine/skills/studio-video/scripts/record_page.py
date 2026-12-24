#!/usr/bin/env python3
"""Record a real page while a script of steps drives it, and save when each step happened.

usage: uv run --with playwright python record_page.py http://127.0.0.1:8851/ steps.json out-folder

Point it at a test server (`uv run studio --stub --port 8851`), never at a studio people use:
the steps press real buttons. It writes 00000.jpg and so on, times.json and end.png.
beat_cut.py reads that folder as a "page" shot.

steps.json:
  {"size": [1280, 720], "hide": ["#toast"], "results": ["bird.png"],
   "steps": [{"click": "#text"}, {"type": "A red paper bird"}, {"mark": "typed"},
             {"click": "#make"}, {"wait_for": ".tile[data-id]"}, {"pause": 1.5}]}

"results" are finished pictures. They replace the pictures of the test server, in order, and
the last one repeats. Tell the producer when the typed words are shorter than the real prompt.
"""

import argparse
import base64
import json
import struct
import time
from pathlib import Path

ACTIONS = ("click", "type", "press", "wait_for", "wait_gone", "pause", "mark")
POINTER = """() => {
  const pointer = document.createElement('div');
  pointer.innerHTML = '<svg width="24" height="28" viewBox="0 0 22 26"><path d="M2 1v20l5-5 4 8 4-2-4-8h7z" fill="#111" stroke="#fff" stroke-width="1.6"/></svg>';
  pointer.popover = 'manual';
  pointer.style.cssText = 'position:fixed;inset:auto;left:0;top:0;margin:0;border:0;padding:0;background:none;overflow:visible;pointer-events:none';
  document.body.append(pointer);
  pointer.showPopover();
  addEventListener('mousemove', event => {
    pointer.style.transform = `translate(${event.clientX}px, ${event.clientY}px)`;
  }, true);
}"""


def check(plan):
    """Return the steps as (action, value) pairs, or say which step is wrong before a browser opens."""
    pairs = []
    for number, step in enumerate(plan["steps"], 1):
        if len(step) != 1 or next(iter(step)) not in ACTIONS:
            raise ValueError(f"step {number} needs exactly one of {', '.join(ACTIONS)}: {step}")
        pairs.append(next(iter(step.items())))
    marks = [value for action, value in pairs if action == "mark"]
    if len(marks) != len(set(marks)):
        raise ValueError("two steps use the same mark")
    return pairs


def glide(start, end, count=18):
    """Pointer positions that start and stop softly."""
    points = []
    for index in range(1, count + 1):
        share = index / count
        share = share * share * (3 - 2 * share)
        points.append(tuple(a + (b - a) * share for a, b in zip(start, end, strict=True)))
    return points


def replaced(answer, picture):
    """Put a finished PNG in the place of the test server's picture, with its real size."""
    if picture[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("a result must be a PNG file")
    width, height = struct.unpack(">II", picture[16:24])
    encoded = base64.b64encode(picture).decode()
    for image in answer.get("images", []):
        for key, value in image.items():
            if isinstance(value, str) and len(value) > 2000:
                image[key] = (value.split(",")[0] + "," if value.startswith("data:") else "") + encoded
        image.update({key: size for key, size in (("width", width), ("height", height)) if key in image})
    return answer


def perform(page, pairs, marks):
    """Run the steps. Each one leaves a time, and a click leaves the box of what it pressed."""
    pointer = [0, 0]
    boxes = {}
    for action, value in pairs:
        if action == "click":
            target = page.locator(value).first
            target.wait_for(state="visible")
            box = target.bounding_box()
            boxes[value] = [box["x"], box["y"], box["width"], box["height"]]
            middle = [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2]
            for x, y in glide(pointer, middle):
                page.mouse.move(x, y)
                page.wait_for_timeout(12)
            pointer = middle
            page.mouse.click(*middle)
        elif action == "type":
            page.keyboard.type(value, delay=38)
        elif action == "press":
            page.keyboard.press(value)
        elif action == "pause":
            page.wait_for_timeout(value * 1000)
        elif action == "mark":
            marks[value] = time.time()
        else:
            page.wait_for_selector(value, state="visible" if action == "wait_for" else "detached")
    return boxes


def record(url, plan, folder, out):
    from playwright.sync_api import sync_playwright  # ty: ignore[unresolved-import]

    pairs = check(plan)
    width, height = plan.get("size", [1280, 720])
    pictures = [(folder / name).read_bytes() for name in plan.get("results", [])]
    out.mkdir(parents=True)
    times, marks, served = [], {}, {}

    def swap(route):
        order = served.setdefault(route.request.url, min(len(served), len(pictures) - 1))
        route.fulfill(json=replaced(route.fetch().json(), pictures[order]))

    with sync_playwright() as playwright:
        # A scale set on the page still records at normal size, so the browser itself starts at double scale.
        browser = playwright.chromium.launch(
            channel="chrome", args=["--force-device-scale-factor=2", "--hide-scrollbars"]
        )
        context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2)
        if pictures:
            context.route("**/result", swap)
        page = context.new_page()
        page.set_default_timeout(60000)
        page.on("pageerror", lambda error: print("page error:", error))
        page.goto(url)
        page.wait_for_timeout(2000)
        if plan.get("hide"):
            page.add_style_tag(content=f"{','.join(plan['hide'])}{{display:none!important}}")
        page.evaluate(POINTER)
        session = context.new_cdp_session(page)

        def keep(event):
            (out / f"{len(times):05}.jpg").write_bytes(base64.b64decode(event["data"]))
            times.append(event["metadata"]["timestamp"])
            session.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

        session.on("Page.screencastFrame", keep)
        size = {"maxWidth": width * 2, "maxHeight": height * 2}
        session.send("Page.startScreencast", {"format": "jpeg", "quality": 95, **size})
        page.wait_for_timeout(400)
        boxes = perform(page, pairs, marks)
        page.wait_for_timeout(400)
        # A frame that arrives while the browser closes cannot be answered, so stop the frames first.
        session.remove_listener("Page.screencastFrame", keep)
        session.send("Page.stopScreencast")
        page.screenshot(path=str(out / "end.png"))
        browser.close()
    if not times:
        raise RuntimeError("the browser sent no frames")
    start = times[0]
    result = {
        "size": [width, height],
        "times": [round(moment - start, 3) for moment in times],
        "marks": {name: round(moment - start, 3) for name, moment in marks.items()},
        "boxes": boxes,
    }
    (out / "times.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url")
    parser.add_argument("steps", type=Path)
    parser.add_argument("out", type=Path, help="a new folder")
    options = parser.parse_args()
    plan = json.loads(options.steps.read_text(encoding="utf-8"))
    result = record(options.url, plan, options.steps.resolve().parent, options.out)
    print(json.dumps({"frames": len(result["times"]), "seconds": result["times"][-1], "marks": result["marks"]}))


if __name__ == "__main__":
    main()
