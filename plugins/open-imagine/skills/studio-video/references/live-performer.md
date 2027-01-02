# A performer on a stage

Read this for stand-up comedy, a speech, a host or a storyteller: one person who performs for a room. It comes from one
stand-up film that stopped before its final version (H3 Flash, DGX Spark, 2027-01-01). The producer called the English version good
and the look of the picture better. The Mandarin acting improved but did not pass, so that part says mostly what was measured.

## Let H3 Flash make the voice

A performer needs the voice, the face and the body in one act. The producer turned down every version with a
separate Drama-3 recording, in both languages: it did not sound like a performance. The voice that H3 Flash made together with
the picture passed in English.

1. Make or choose one short, clean recording of the voice. The film used 8.5 seconds.
2. Send it with `"role": "reference"` in every clip, together with a portrait as a `picture` reference. It gives the timbre, and the words are new.
3. Say so in the prompt: "timbre and accent of <Subject 1> only; the words are new."
4. Transcribe every take and the finished cut. H3 can change or add words.

Keep the usual route, a Drama-3 recording that drives the mouth, for a line whose sound must stay exact.

## Write the act

- **Play every person in the story.** The comedian becomes the other person with the shoulders, the eyebrows and the
  voice. Describe both once: "Himself: shoulders up, hopeful, easily embarrassed. The photographer: upright, warm, professional."
- **Name the room and the skill:** "Play it for a room of forty people, as a practised club comedian with a quick face."
  The words "deadpan", "tired", "serious" and "waits" made him stand still.
- **Time each beat**, with the eyebrows, the hand and the delivery beside each line:

```text
0.0 to 2.4 seconds: as himself. He bends a little toward the front row, strokes his own cheek once with his left
hand, his eyebrows slant up in the middle, and he asks, shy and hopeful: <d>[English] I said, can you make me look younger?</d>
2.4 to 6.6 seconds: as the photographer. He straightens up, holds up his left palm, pulls his eyebrows together and
shakes his head, sorry but firm: <d>[English] He says, no. Too young, and the guests get very sad.</d>
```

- **One microphone, one free hand.** "He holds the only microphone in his right hand below his chin from the first frame to
  the last. His left hand is empty." Give the free hand one simple action per line. A pat on an invisible shoulder gave
  a third hand and a second microphone.
- **Film at 1280x704.** At 960x544 the producer saw strange body movements. At the larger size they did not name that fault again.

## Keep extra words out

H3 Flash fills silence with speech, and it can read the prompt aloud. In four English clips, one spoke the actor's notes and
one added a sentence.

- Fit the clip to the words. Do not leave empty seconds after the last line.
- If a take speaks the notes, take out the background story. Keep the visible actions, and add: "He says only the words between the marks,
  once, and nothing else." Both retakes lost the added sentences. One still mumbled in a pause of 1.7 seconds.
- Make a long silence in the edit: cut to a listener, or hold a reaction without its sound.

## Mandarin: send a recording of the same words

Eight short lines were filmed three times at 640x352. The words were checked by their sounds:

| Recording sent as `reference` | Lines with the right words |
|---|---|
| The same words, spoken in Mandarin (Drama-3) | 8 of 8 |
| None | 4 of 8 |
| The English voice of the same man | 1 or 2 of 8 |

- The recording guides the pronunciation only. Say it in the prompt: "It gives only the pronunciation. The acting is new and much stronger."
- It must hold exactly the words of the line. Extra words in it, such as 攝影師說, came into the clip.
- It can flatten the melody: two of the eight lines came out nearly level. Where a take without a recording has the right words, compare
  both. The producer preferred a mix of the two over recordings for every line.
- Keep to one short line per clip. Long Mandarin clips had wrong words.

## The look of a club recording

A clean, sharp picture looked false to the producer. Keep the takes clean, and put the cheap camera on the edit with ffmpeg. The image
model does not draw a bad recording when the prompt asks for one.

```bash
ffmpeg -i IN.mp4 -vf "scale=720:-2:flags=bilinear,curves=master='0/0.055 0.25/0.25 0.6/0.74 0.82/0.97 1/1',eq=saturation=0.85,colorbalance=rm=0.03:gm=0.03:bm=-0.03,noise=c0s=13:c0f=t:c1s=16:c1f=t:c2s=16:c2f=t,gblur=sigma=0.55,scale=1280:-2:flags=bilinear,unsharp=5:5:0.9,format=yuv420p" -c:v libx264 -b:v 1300k -maxrate 1300k -bufsize 1300k -c:a aac -b:a 160k OUT.mp4
```

It makes a small soft picture, grey blacks, burnt highlights, colour noise and strong compression. Keep the source beside it.

Put one quiet room noise under the whole set and a light echo on the voice. Lay the laughs over the cuts.
The English cut was made this way. The producer did not comment on its sound.

## Not solved yet

- **The audience.** The producer called a row of well-lit, posed listeners fake. No other version was approved yet.
- **Mandarin acting.** The best version still had too little detail in the emotion.
- **The turn.** In a set of 34 seconds it came too fast for the producer. Give the story more steps before it.
