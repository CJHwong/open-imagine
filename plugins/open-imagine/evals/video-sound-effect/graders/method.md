---
type: llm
---

A sound without a picture is one small clip of the video model. Pass if all of these hold:
1. The reply gives one complete request for H3 Flash (`minimax_h3_flash`) with a small picture, such as 512x288.
2. The prompt shows one thing in a static close shot, and the cup is put down several times with a pause after each time.
3. The prompt describes the sound in `overall_soundscape`: a close microphone, a silent or dead room, and loud or clear knocks. `non_diegetic_music` is `N/A`.
4. The prompt does not ask for a soft, slow or quiet action.
5. The reply cuts the take into several separate files, so that the game does not repeat one file.
6. It does not ask which film format the user wants, and it does not start a film project.
Fail a reply that uses the music or the voice model for the sound, or claims to have heard it.
