# Product demo

A short film that mixes the real page of a product with pictures, clips, a voice and music. Use it for a launch film, a feature tour or a README animation. For a story with actors, use the production process in the main guide.

## Before the first shot

1. **Ask where the film goes.** Private, one country, or a public page. A public page has no border.
2. **Read the license of every model you plan to use.** Look for three things: commercial use, countries, and rules for the results. MiniMax H3 and H3 Flash forbid the display of their results in the EU, the UK, South Korea and the USA. So a public film cannot use them for clips, sound or cover pictures. Tell the producer before the first render, not after the cut.
3. **Write a brief on one screen.** Length, shape, language, one main character, and what must be real. One character that returns in every scene ties the page and the made shots together.

## Work in this order

1. **Music.** Make three takes in three styles and let the producer pick by ear. Give whole tracks, not excerpts. Listen to the last seconds: a take can stop in the middle of a phrase. If it does, end the film on an earlier bar and fade under the logo. Use one track from start to end. A second song in a short film feels like an interruption.
2. **Beats.** Measure the beats and bars of the chosen take with `scripts/beat_cut.py beats`. Put each cut on one of them. The music model does not always follow the plan in the prompt, so cut to the take that exists.
3. **The first picture.** Make the main character in its first scene. Make each later scene as an edit with that picture as a reference, and name what must stay. A reference fixes the pose too. For a new pose, add a second reference that shows it.
4. **The hardest shot.** Make it twice and inspect the frames. Reject a take when the character changes material or shape.
5. **The real page.** See below.
6. **A test of 8 to 12 seconds.** Cut it with music and show it before you make the rest.
7. **The other shots.** Show the still of each scene before you make its clip.
8. **Voice.** Make several takes of one short line. Check the words with a speech-to-text tool. Lower the music while the line plays.
9. **The ending.** Show the name and the logo for about four seconds. Set the words in the product's own typeface. A model can misspell them.

## Record the real page

Use `scripts/record_page.py`. It takes a list of steps, saves the frames and the time of each step, and replaces the test results with the finished pictures.

- Record a test server that fakes the engines (`uv run studio --stub`). It uses no GPU and touches nobody's work. Put the finished results in the place of its fake ones.
- Record a second time in a phone-size window if the film shows a phone.
- Check every picture that is visible on the page, such as examples and gallery cards. The license rules cover them too.
- Say "Waiting time shortened" on screen when you cut a wait. Tell the producer when the typed words are shorter than the real prompt.

## Film a real game or 3D app

A screen recording of a game drops frames, and no two recordings are equal. Film it frame by frame instead: stop its own loop, give it the time, and save each picture.
It needs no video model, so no model license limits these pictures. The game's own models, fonts, pictures and sounds still have theirs.

1. **Work on a local copy, with a fresh browser profile.** Never touch the saved game of the producer. Keep the film code out of the game.
2. **Stop the game's own loop** and its timers (in three.js `renderer.setAnimationLoop(null)`). Give the page one function, `drawAt(second)`, that sets
   everything for that moment and draws it. Set `window.ready` when all is loaded.
3. **Write camera, light and actors as functions of the second.** Give random numbers a fixed seed. The same second then always gives the same picture, so
   a wrong part can be filmed again alone, and parts can run at one time. A simulation that builds on its last step has to run up to the first frame.
4. **Look at every 15th frame first**, at normal size. Then film all of them.

This script films from one second to another. It draws 12 moments for each frame and averages them, which gives motion blur like a camera with a half-open shutter:

```python
# uv run --no-project --with playwright python film_app.py ADDRESS FOLDER FROM TO
import base64
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

FPS, MOMENTS = 30, 12
MIXER = """() => {
  const game = document.querySelector('canvas'), sheet = document.createElement('canvas');
  sheet.width = game.width; sheet.height = game.height;
  const pen = sheet.getContext('2d');
  window.picture = (second, moments, fps) => {
    for (let n = 0; n < moments; n++) {
      drawAt(second + n / moments * .5 / fps);
      pen.globalAlpha = 1 / (n + 1);
      pen.drawImage(game, 0, 0);
    }
    return sheet.toDataURL('image/png').split(',')[1];
  };
}"""

address, out, first, last = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as playwright:
    page = playwright.chromium.launch().new_page(viewport={"width": 1920, "height": 1080})
    page.goto(address)
    page.wait_for_function("window.ready")
    page.evaluate(MIXER)
    for frame in range(round(first * FPS), round(last * FPS)):
        data = page.evaluate("([s, m, f]) => picture(s, m, f)", [frame / FPS, MOMENTS, FPS])
        (out / f"{frame:05d}.png").write_bytes(base64.b64decode(data))
```

`toDataURL` has to follow the drawing in the same call, or a WebGL picture comes back empty. Without fast movement set `MOMENTS` to 1: it is much faster. For smoother
edges, set `device_scale_factor=2` on the page and make the film smaller at the end.

```bash
ffmpeg -framerate 30 -i frames/%05d.png -vf "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709" -c:v libx264 -crf 16 film.mp4
```

Keep the colour part: without it a player can show other colours than the game. With JPEG frames, put `in_color_matrix=bt601:` in front of `out_color_matrix`.

**A light that changes, or a shadow that needs work:** film the same seconds once with the light, once without it and once as a black and white mask. Join them with the
`maskedmerge` filter of ffmpeg. The shadow can then get darker without another run.

## Cut

Use `scripts/beat_cut.py`. List the shots in one `edit.json`; the tool moves each cut to the nearest beat, moves the camera over stills, lowers the music under a voice and fades the end. To move a cut, change one number and render again. Run `plan` first and read how far each cut moved.

- Join the page to the made shots: let a card grow until it is the picture, or start a clip on the same still.
- Show pictures full screen, one on each beat, at the largest size the model offers. Small crops in a grid look cheap.
- Ask for no signs in a background. Invented letters show on a full screen.
- Keep the peak below -1 dB.

## Check and deliver

- Look at one frame per second of the whole film. Then look at each join.
- Say what you measured and what you could not judge. If you cannot hear the mix, ask the producer to listen for the voice level.
- Keep the full file and a smaller copy. Publishing is a separate decision of the producer.
