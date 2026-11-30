# PC agent ke liye ek prompt (copy karke paste karo)

Kahan paste karna hai: apne PC par Chrome me Google Flow (labs.google/fx/tools/flow) me login karo,
phir **Claude in Chrome** extension (ya Claude desktop app me computer use) kholo aur neeche wala
poora box ek saath paste kar do.

---

```
You are working in my Chrome browser where I am already logged in to Google Flow
(https://labs.google/fx/tools/flow) with my own subscription. Your job: generate 11 short video
clips for my Instagram reel "Mitti ki Awaaz" and download them. Work carefully and do not
change any account, billing or subscription settings. If Flow asks to buy credits or upgrade,
stop and tell me instead.

STEP 1 - Setup
- Open Flow and create a new project named "Mitti ki Awaaz".
- In the settings use the Veo model (Veo 3.1 / latest; "Quality" if credits allow, otherwise
  "Fast"), aspect ratio 9:16 (portrait), 2 outputs per prompt.

STEP 2 - Character image (for consistency)
- Generate an IMAGE with this prompt and keep the best one as the character reference
  ("ingredient"):
A photorealistic 3D animated character made of real dark brown moist farm soil, chunky rounded clump body about knee-high, soil clods, small pebbles, dry straw bits and tiny white roots on its skin, expressive human-like face sculpted from soil with big warm brown eyes and soft wrinkles, short soil arms with fingers, stubby legs with roots at the feet. Pixar-quality render, cinematic soft light, standing on a farm field, full body, front view, 9:16 vertical.

STEP 3 - Video clips
- For each prompt below create a video. Use "Ingredients to Video" with the character image
  from Step 2 added as an ingredient for every clip that shows the soil creature (C01-C05,
  C07, C08, C10, C11). For C06 and C09 (underground macro shots) use plain "Text to Video".
- Paste each prompt exactly. Wait for each generation to finish before starting the next
  if Flow limits parallel jobs.
- If a result clearly fails (wrong character, text on screen, broken body), regenerate once.

C01:
Extreme close-up of the soil creature's face in a dry farm field at dusk. Its eyes are closed, then slowly open and look straight into the camera, sad and tired. Fine dust floats in a single warm backlight. Slow push-in. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C02:
The soil creature stands alone in the middle of a huge dry cracked farmland under a harsh midday sun, dead dry crop stubble around it, heat haze and dust blowing. Camera starts close on the creature and pulls back fast into a wide aerial view. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C03:
The soil creature proudly holds up its arms as golden wheat, red tomatoes, green chillies and ripe mangoes grow quickly out of the soil around it in a time-lapse, warm morning light, camera slowly circles around it. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C04:
Low-angle dramatic shot: a giant menacing chemical fertilizer jerrycan character with angry glowing eyes towers over the small soil creature on a cracked field under a dark greenish stormy sky. The jerrycan tilts and pours thick toxic neon-green liquid onto the creature, which flinches and shields its face. Camera shakes slightly. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C05:
The soil creature slowly sits down on dry cracked ground, exhausted. Deep cracks spread across its body and its colour fades from dark brown to pale dusty grey. It lets out a long sigh, a tear rolls down. Grey overcast light, slow push-in on its face. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C06:
Macro underground cross-section of dry, grey, compacted soil: thin weak brittle roots, cracks, dead dried-up earthworms lying still, no moisture at all. The camera moves slowly downward through the soil layers. Dim, cold, desaturated light. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C07:
A farmer's hand in a cream kurta sleeve sprinkles dark rich crumbly vermicompost onto the tired soil creature's head in slow motion. Golden morning sunlight, light rays, glowing particles in the air. The creature looks up in surprise. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C08:
Close-up: the soil creature takes a deep breath, its eyes open wide, the cracks on its body heal and close, its colour turns rich dark moist brown again, tiny golden sparkles of light around it. Camera slowly orbits. Warm golden light. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C09:
Macro underground cross-section of dark, moist, living soil: healthy pink earthworms wriggling through tunnels, thick white roots spreading and growing fast in a time-lapse, water droplets glistening, a green seedling sprouting at the surface above. Camera glides slowly. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C10:
The happy soil creature stands in a lush green farm field at golden hour, fresh green sprouts pop out of its head, it smiles widely and opens its arms with joy. Low-angle camera dollies around it, rows of green crops behind, warm sun flare. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

C11:
Close-up of the soil creature looking into the camera with a warm, soft, emotional smile, small green sprouts on its head, blurred green field and golden bokeh behind. Slow push-in. Photorealistic 3D animation, Pixar-quality, cinematic lighting, shallow depth of field, real soil texture, 9:16 vertical, no text, no subtitles, no dialogue.

STEP 4 - Download
- For each clip pick the better of the outputs and download it (1080p / upscaled if offered,
  otherwise 720p).
- Rename the files C01.mp4 ... C11.mp4 (same numbers as above) and keep them together in one
  folder called "Mitti_Clips" in Downloads.
- At the end, give me a short list: which clips are done, which needed a retry, and any that
  failed.
```

---

Clips download ho jaayein to `Mitti_Clips` folder ki saari 11 files yahan Claude Code chat me upload
kar dena. Edit, voiceover, captions, music aur end card main laga dunga.
