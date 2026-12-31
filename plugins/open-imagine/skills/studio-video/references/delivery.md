# Delivery

Give the producer files they can play, and say what you checked.

- **Names.** Use a descriptive name: subject, action and version. Keep the request and provenance beside each final, so the work can be repeated or revised.
- **Files.** Do not re-encode the engine's MP4 without a reason. When you make a lighter copy, keep the original.
- **Two sizes.** Give the full file for an upload, because a platform compresses it again. Give a small copy for mail and chat. A mail grows its attachment by a third, so for a limit of 25 MB aim at 17 MB. See below.
- **Tall and wide.** Film or render the tall version again with a wider view when you can. A crop cuts off what stands at the side. Check the new top and bottom: they show things the wide one did not.
- **Audio.** Report integrated loudness and true peak. The true peak limit is -1 dBTP, as `edit_check.py` enforces. State the measured numbers rather than "loud enough".
- **A silent film.** `film.py cut` always writes a sound track. Take it out with `ffmpeg -i film.mp4 -an -c copy film-silent.mp4`, and check it with `edit_check.py --silent`. `--hold SHOT` accepts a picture that is meant to stand still.
- **Text.** Captions and subtitles are a separate layer. The video model may draw words into the picture. Check the frames before you promise a clean plate.
- **Review page.** Open it and look before you hand it over. Remove local paths and failure text. Publishing is a separate action.
- **Report.** Say what you watched, what you measured in the clip, and what remains unassessed. A passing script, a clean frame sheet or a finished operation is not a quality result.

A storyboard, an animatic and a finished film are different deliverables. Name the one you made.

## A copy with a fixed size

Bitrate of the picture in kbit/s = megabytes x 8000 / seconds, minus the sound. For 17 MB, 25.3 seconds and sound at 256: 17 x 8000 / 25.3 - 256 = 5,100. Two passes hit that size:

```bash
ffmpeg -y -i film.mp4 -c:v libx264 -preset medium -b:v 5100k -pass 1 -an -f null /dev/null
ffmpeg -i film.mp4 -c:v libx264 -preset medium -b:v 5100k -pass 2 -c:a copy -movflags +faststart film-small.mp4
```

Without a fixed size one pass is enough: `-c:v libx264 -crf 23 -preset medium -tune film -c:a copy`. It took an eight-minute film from 292 to 116 MB at the same
1920x1080, with an SSIM of 0.99 on five parts, and still frames showed no difference.

The two passes above took a film of 1920x1080 from 30.9 to 16.8 MB, with an SSIM of 0.98 against the large one. Look at a dark scene of the copy: dark areas show blocks first. If they do, make the picture smaller, not the bitrate.
