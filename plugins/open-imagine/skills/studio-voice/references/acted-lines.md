# Acted lines

Read this for a line that must carry a feeling: a game, a horror tape, a trailer, a drama. A plain
announcement needs none of it.

The recipe comes from seven lines of one old woman on a tape recorder, made for a finished game with
Drama-3. The producer turned down the first version ("both audio don't work") and approved the last.
The model was the same each time. What changed is below.

| Turned down | Approved |
|---|---|
| One mild direction for the whole line | One take per sentence, each with its own direction |
| A sample that speaks calmly | A sample that already acts three moods |
| Temperature 0.7 | Temperature 0.85, `top_p` 0.8, `top_k` 40 |
| The model chooses the pauses | The edit sets each pause |
| Every sentence at the same loudness | A shout stays loud, a whisper stays quiet |
| Neat, complete sentences | Words that a person says aloud |

## 1. Write words that somebody says

Read each line aloud before you generate. Split a complete sentence into what a person says in that
moment: a question, a half thought, an answer to nobody. Show the producer every changed line.

- Written: 「半夜迷路的話，就跟著餅乾屑走。」
- Spoken: 「找不到路喔？地上有餅乾屑，你跟著走就對了。」

## 2. Offer two or three ways to play it

Do not send one voice with other adjectives. Send different answers to "why does this person speak
like that". For one old woman these were:

- She must not be heard: a dry whisper against the microphone.
- She is too sweet: a lullaby that is wrong.
- She has just stopped crying, and she hides it.

Make the same two lines with each idea. The producer hears them and picks.

## 3. Make a sample that acts

The clone copies the delivery of its sample. A calm sample gives calm lines. Use `generate`, and put
three short sentences with three moods into the sample. The first cue holds the whole voice card, and
the others hold only the mood.

```text
[六十八歲的台灣漁港老船長，講日常的台灣國語，咬字放鬆，不捲舌。聲音粗，沙啞，有海風吹過的乾，對著無線電講話] 欸，有人在聽嗎？我這邊風很大喔。 [屏住氣，仔細聽] 剛剛那個聲音，不是引擎。 [慌了，壓低聲音，發抖] 你們先不要靠過來，拜託。
```

- For Mandarin, spell sh, zh, ch and r in this sample. The cue alone does not give the accent:
  [a Taiwanese accent](taiwanese-accent.md). The example above shows the words before that step.
- `max_tokens` 700. Try up to four seeds, and keep the first take of 6 to 14.8 seconds.
- Make several attempts part of the plan. In the game, 2 of 8 samples with three moods were usable: the
  others were too long or never ended. If four seeds fail, use two moods: that worked at the first seed for
  both voices that tried it. An English sample of 28 words needed the fourth seed (14.2 to 18.9 seconds),
  so stay near 24 words.
- Save it as WAV. The clone reads no other format.

## 4. Record one sentence per request

Several moods in one request failed in 3 of 4 takes: the model did not stop. One sentence per
request gave a usable length in 16 of 18 first takes.

```json
{"kind": "voice", "backend": "drama_3", "mode": "clone",
 "text": "[慌了，對著風大喊，聲音沙啞] 阿明，不要再往前開了！",
 "ref_text": "<the exact words of the sample, without the cues>",
 "reference": {"name": "sample.wav", "wav_base64": "..."},
 "temperature": 0.85, "top_p": 0.8, "top_k": 40, "seed": 101, "max_tokens": 341}
```

- **The direction is something to do, not an adjective.** Say what the speaker does, how the body does
  it, and what changes: 「愣住，不敢相信，喃喃自語」, 「笑到一半停住，很心疼」, 「貼著麥克風，用氣音，很急」. "Sad"
  or "scary" alone gives a reading voice.
- **Let the moods move.** Three sentences with the same whisper are flat. Stunned, then a shout into the
  dark, then a whisper: the last one works because of the shout before it.
- **`max_tokens`** for Chinese is `(characters * 0.42 + 2) * 45 + 60`. For English use
  `(words * 0.7 + 2) * 45 + 60`. A take that never stops then fails in seconds.
- **Count from one seed for all sentences**, such as 101. Go to the next seed only for the sentence that
  failed.
- **A word that comes out wrong gets phonemes**, only that word: `餅乾<|phoneme_start|>xie4<|phoneme_end|>`.
  嬤 and 屑 needed them. A nickname with phonemes on every syllable was wrong in 4 of 4 takes, and it came out
  right without them.

## 5. Check the words, then let a person listen

Transcribe each take and compare the sounds, not the characters: toneless pinyin, at 0.93 likeness or
more. The transcriber writes 8 for 八 and 40 for 四十, so compare a number by hand. Without that, five good
takes of one sentence were turned down here.

This check says nothing about the acting. Say that you did not hear it, and give the producer the takes.

## 6. Join the sentences

Write one entry per sentence and run the tool. It trims both ends, shortens a held pause to 2.4 seconds,
sets each level and adds your pause.

```json
[{"take": "1.wav", "level": -17, "pause": 1.1},
 {"take": "2.wav", "level": -13, "pause": 1.5},
 {"take": "3.wav", "level": -18, "pause": 0.3}]
```

```bash
python3 ../studio-video/scripts/sound_edit.py say line.json line.wav
```

- **Levels follow the acting.** The approved game lines run from -13 LUFS for the shout to -18 for a
  whisper, and most of them stand at -17. The same loudness for every sentence took the drama away.
- **Pauses are part of the acting.** 0.7 to 0.9 seconds between two thoughts, 1.1 to 1.3 before a change of
  mood, 1.5 to 1.7 before the sentence that hurts. Leave 0.3 at the end.
- **Test the line in its real place.** Effects such as a tape or a radio filter come after this step, on a
  copy. Under tape hiss the words needed more level than they needed alone.

## 7. Keep what made it

Store the sample, every chosen take, the direction, the seed and the levels with the project. The same
seed can give another take on another machine, so the script alone does not bring a voice back.
