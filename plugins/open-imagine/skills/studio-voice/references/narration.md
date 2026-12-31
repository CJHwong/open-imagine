# Narration for a finished film

Read this when a voice speaks over a film that already has its picture: a new narrator, or the same film in
another language. It comes from one documentary of eight minutes with 109 Mandarin lines. The producer approved
it after four voice tests. Take the numbers as a start, not as a law.

## Find the voice first

1. Record the same 10 to 25 lines with each idea: the opening, one hard moment and the ending. Put them under the real
   picture, because a voice alone does not show whether it fits.
2. Ask one thing at a time: accent, then emotion, then depth, then pace. The producer changed the wish after each test,
   and each test cost a few minutes. The full recording came once.
3. Do not call a voice right. You do not hear it. Report the measured pitch, the tongue and the words, and let the producer choose.

## A copy takes more than the voice

A clone takes the accent, the mood and the **pace** of its sample. Correct the sample, not each line.

| Wanted | Do this with the sample |
|---|---|
| The voice of an English narrator in Mandarin | Two steps. Clone it into one Mandarin sample with the [spelled sounds](taiwanese-accent.md), then clone the lines from that sample. The direct clone measured curled (14%), the sample flat (61%) |
| A story, not a report | A sample that [acts three moods](acted-lines.md#3-make-a-sample-that-acts) |
| A hurried voice | A hurried text and cue, then speed the finished sample up. `atempo=1.2` was enough, and the lines came out quick without a filter on each of them |

- `ref_text` stays the same after a change of speed.
- Listen for a doubled word at the end of a sentence in a spelled sample. Move the spelled word into the middle, or cut that sentence off.
- Copy the voice of a real person only when the producer says that the person agrees.

## Write the list of lines

One entry per sentence: the start in the film, the latest end, the direction, the words.

- **Start** comes from a transcription of the old narration with word times. Check the places where the transcriber ran several
  sentences together: transcribe that part again alone.
- **Latest end** is the start of the next line.
- **Words** come from the captions when the film shows captions in that language. Tell the producer each place where the spoken words differ.
- **Direction** is something to do, as in [acted lines](acted-lines.md#4-record-one-sentence-per-request).

Send one line per request. On a DGX Spark a line took about 5 seconds. Record all lines before you ask for music, because
each change between a voice model and a music model cost about 100 to 150 seconds.

## Check every line

Transcribe each take and compare the sounds: pinyin without tones, digits written as words, and zh, sh, ch read as z, s, c. A Taiwanese
take of 帳單 comes back as 藏單, and it is right. In the film 20 of 109 lines were flagged and 3 were really unclear.

- Record an unclear line with two more seeds. If all of them fail in the same place, change the words: 大約五分之一 failed five times,
  有五分之一左右 worked at once.
- Look at length and median pitch too. One line of disbelief jumped from 110 to 206 Hz and no longer sounded like the narrator.
- Transcribe the finished mix once more. A transcriber invents a sentence over music or silence, so check a strange line in the single take.

## Fit the lines

[`narrate.py`](../../studio-video/scripts/narrate.py) does this for the whole list and prints every line that starts late or ends late:

```bash
narrate() { uv run -q --no-project --python 3.12 --with numpy python "<studio-video>/scripts/narrate.py" "$@"; }
narrate bed film.wav no_vocals.wav heard.json bed.wav --music-until 18.6   # the film without its old voice
narrate mix lines.json mix.wav --bed bed.wav --score score.json --pause 0.2
```

1. Cut the silence at both ends. Shorten long pauses inside: to 0.4 seconds for a calm voice, to 0.2 for a hurried one.
2. Speed a line up by 15% at most, and only when it does not fit.
3. If it still does not fit, let the next line start a little later. Print each delay. In the film one line of 109 ended 0.4 seconds late.
4. Keep part of the difference in level between the lines. Do not bring every line to the same loudness.

## Take the old voice out

FFmpeg cannot separate a voice from one mixed track. A separation tool can: Demucs (`--two-stems vocals`) took three minutes on the CPU for eight minutes.

- **A faint voice stays behind.** Transcribe the background track: here the transcriber still read whole sentences.
- Where the old narrator speaks, `narrate.py bed` lowers that track by 14 dB and lays room sound from a pause of the same film over it. The
  original sounds between the lines stay.
- **Old music stays in too.** Ask whether it goes, and measure where it ends. Here it ran ten seconds past the title card, under the new music.
  `--music-until` takes it out up to that second.
