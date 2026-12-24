// Made on this server for this page. The recipe of each is what its own library entry kept.
export const EXAMPLES = [
 {
  "says": "A cat asleep on a scooter, rain outside",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "An orange cat asleep on the seat of a parked scooter under an arcade in Taipei at night, heavy rain falling in the street behind it, a red paper lantern and warm shop light on its fur, wet asphalt with coloured reflections, photographed from close by at seat height",
   "settings": {
    "size": "1024x576"
   }
  },
  "ratio": 1.778,
  "file": "cat.jpg"
 },
 {
  "says": "A paper boat races down a rain gutter",
  "recipe": {
   "action": "clip",
   "kind": "clip",
   "mode": "generate",
   "model": "minimax_h3_flash",
   "text": "A small folded paper boat races down a rain gutter beside a cobbled street, camera low and close behind it, water splashing, evening reflections, it tips over a little edge and keeps going. Rushing water and rain.",
   "settings": {
    "size": "1024x576",
    "num_frames": 73
   }
  },
  "ratio": 1.778,
  "file": "boat.mp4",
  "still": "boat.jpg"
 },
 {
  "says": "A two-ink poster for a forest railway",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "Two-ink risograph travel poster of a small red mountain train crossing a wooden trestle bridge between giant cypress trees in the mist, a huge sun behind, forest green and warm orange inks, visible grain and slight misregistration, the words 「森林鐵路」 in heavy bold characters along the bottom, no other text",
   "settings": {
    "size": "576x1024"
   }
  },
  "ratio": 0.562,
  "file": "railway.jpg"
 },
 {
  "says": "Portrait of a laughing barber in Dakar",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "Portrait of a laughing barber in his sixties in front of his small turquoise shop in Dakar, dark skin, short white beard, white barber's coat, a comb in his chest pocket, soft morning light, 85mm",
   "settings": {
    "size": "576x1024"
   }
  },
  "ratio": 0.562,
  "file": "barber.jpg"
 },
 {
  "says": "Dreamy synth pop with a soft voice",
  "recipe": {
   "action": "song",
   "kind": "song",
   "mode": "generate",
   "model": "ace_music_v1_flash",
   "text": "Dreamy synth pop, warm analog pads, steady drum machine, soft female vocal, 96 bpm",
   "settings": {
    "duration": 30
   },
   "lyrics": "[verse]\nPaper boats on Harbour Street\nCarry all my summer down\n[chorus]\nHold the light, hold the light\nTill the morning comes around"
  },
  "ratio": 1.5,
  "file": "song.m4a",
  "bars": [
   41,
   52,
   70,
   100,
   67,
   64,
   80,
   53,
   66,
   59,
   56,
   85,
   58,
   84,
   74,
   75,
   45,
   60,
   52,
   45,
   72,
   69,
   65,
   76,
   74,
   68,
   66,
   78,
   51,
   67,
   65,
   68,
   74,
   60,
   61,
   74,
   59,
   71,
   57,
   67,
   44,
   56,
   25,
   4,
   4,
   4,
   4,
   4
  ]
 },
 {
  "says": "One swimmer in a desert pool, from above",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "One swimmer crossing a long turquoise concrete pool in the middle of a red desert, seen from directly above, crisp shadow of a single palm, minimal composition",
   "settings": {
    "size": "1024x576"
   }
  },
  "ratio": 1.778,
  "file": "pool.jpg"
 },
 {
  "says": "A pottery studio inside a walnut shell",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "A tiny working pottery studio built inside half a walnut shell, shelves of bowls the size of rice grains, a lit kiln, a stool, macro photograph with very shallow depth of field on a wooden table",
   "settings": {
    "size": "1024x1024"
   }
  },
  "ratio": 1.0,
  "file": "walnut.jpg"
 },
 {
  "says": "A cook tosses noodles over a flaming wok",
  "recipe": {
   "action": "clip",
   "kind": "clip",
   "mode": "generate",
   "model": "minimax_h3_flash",
   "text": "At a night market stall a cook tosses noodles high from a flaming wok, sparks and steam rise past red lanterns, handheld camera, shallow focus. Sizzling, a gas flame, a busy crowd.",
   "settings": {
    "size": "1024x576",
    "num_frames": 73
   }
  },
  "ratio": 1.778,
  "file": "noodles.mp4",
  "still": "noodles.jpg"
 },
 {
  "says": "A heron in the reeds, loose watercolor",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "A grey heron standing in reeds at dawn, loose watercolor on cold-pressed paper, wet washes, a few sharp ink lines, large areas of white paper",
   "settings": {
    "size": "576x1024"
   }
  },
  "ratio": 0.562,
  "file": "heron.jpg"
 },
 {
  "says": "Iced hibiscus tea in hard noon sun",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "A tall glass of iced hibiscus tea on a pale terrazzo counter, hard noon sun, long ruby-coloured shadow with bright caustics, one lime wheel, clean editorial food photograph",
   "settings": {
    "size": "896x672"
   }
  },
  "ratio": 1.333,
  "file": "tea.jpg"
 },
 {
  "says": "An old storyteller and a dark lighthouse",
  "recipe": {
   "action": "voice",
   "kind": "voice",
   "mode": "design",
   "model": "auk_flash",
   "text": "The lighthouse had not been lit for thirty years. So when the beam crossed my window that night, I put on my boots and went to see who was home.",
   "settings": {
    "voice": "An old storyteller with a rich, slightly rough voice, slow pace, full of quiet drama."
   }
  },
  "ratio": 1.5,
  "file": "voice.m4a",
  "bars": [
   86,
   96,
   61,
   45,
   4,
   91,
   100,
   86,
   95,
   56,
   86,
   73,
   85,
   58,
   4,
   4,
   4,
   84,
   94,
   89,
   94,
   73,
   79,
   73,
   93,
   80,
   52,
   58,
   54,
   4,
   4,
   4,
   83,
   85,
   76,
   71,
   90,
   4,
   4,
   14,
   94,
   70,
   71,
   70,
   83,
   70,
   73,
   21
  ]
 },
 {
  "says": "Wet hands raise a bowl on the wheel",
  "recipe": {
   "action": "clip",
   "kind": "clip",
   "mode": "generate",
   "model": "minimax_h3_flash",
   "text": "Close on two wet hands raising a clay bowl on a spinning wheel, the wall of the bowl grows thinner and taller, slow push in, soft window light. The low hum of the wheel.",
   "settings": {
    "size": "1024x576",
    "num_frames": 73
   }
  },
  "ratio": 1.778,
  "file": "potter.mp4",
  "still": "potter.jpg"
 },
 {
  "says": "A flamingo waits in line for lunch",
  "recipe": {
   "action": "picture",
   "kind": "picture",
   "mode": "generate",
   "model": "qwen_image_2_1_turbo",
   "text": "A flamingo waits in line at a food stall in a busy hawker centre in Singapore with a tray in front of it, the people around it behave as if this is normal, plastic stools, ceiling fans, deadpan documentary photograph, flat fluorescent light",
   "settings": {
    "size": "1024x576"
   }
  },
  "ratio": 1.778,
  "file": "flamingo.jpg"
 }
];
export const LOOKS = new Set(["Camera-Close-up_85mm", "Camera-Deep_focus", "Camera-Low_angle", "Camera-Telephoto", "Camera-Top-down", "Camera-Wide_24mm", "Color-Cool", "Color-Muted", "Color-Vivid", "Color-Warm", "Film-Black_and_white", "Film-Ektachrome", "Film-Fuji_400H", "Film-Portra_400", "Light-Golden_hour", "Light-Night_with_neon", "Light-Overcast", "Light-Soft_window_light", "Light-Studio", "Medium-3D_render", "Medium-Documentary", "Medium-Ink_drawing", "Medium-Phone_snapshot", "Medium-Skeleton", "Medium-Watercolor", "Portrait-Candid_glance", "Portrait-Over_the_shoulder", "Realism-Real_person", "Room_for_text-Left", "Room_for_text-Right", "Room_for_text-Top"]);
