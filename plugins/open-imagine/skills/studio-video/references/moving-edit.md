# Edit a known overlap

Use Python 3.11 or later with Pillow, FFmpeg and FFprobe. For one continuous performance rendered twice over a shared interval, keep the source frame rate and one verified recording from the same world timeline. Use the overlap you actually rendered. Adjacent independent shots and similar-looking pictures alone do not establish a shared interval.

```sh
python3 <skill-dir>/scripts/join.py A.mp4 B.mp4 --overlap 24 --audio dialogue.wav --out review.mp4
```

The script uses FFmpeg and FFprobe to compare corresponding frames and the motion before, through and after each possible cut. It writes an MP4 and a neighboring JSON report with zero-based frame numbers. Use `--cut N` for the first output frame taken from B, and a fresh output name, to compare a deliberate alternative. Use `--silent` for a deliberately silent edit. Supply an exact-length continuous track when sound matters. Never play the overlap twice.

A low score estimates visual similarity. Check motion at normal speed and frame by frame. Look for mouth or eye changes, repeated steps, duplicated props and rigid edges changing shape. Listen to the whole sentence over the join. If none work, report the conflict and change the anchors, staging or guide within the agreed budget.

Use [the shared reviewer](review-interface.md) for the assembled edit and its variants. Versions intended for comparison share the same start time. Switching versions keeps the playhead within their common duration. For a different time origin, align the files first. Use frame stepping and half speed to investigate a cut, then switch back to normal speed to judge it.
