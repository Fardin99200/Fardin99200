# Mitti ki Awaaz – fast-paced reel (9:16)

Final video: `Mitti_ki_Awaaz_FAST_9x16.mp4` (1080x1920, 30 fps, ~35 sec)

## Kya hai isme
- 11 scenes, har line me 2-3 camera shots (zoom punch, dutch angle, close-up/wide cuts)
- Whip-pan blur transitions, flash cuts, camera shake (chemical gira, text slam, etc.)
- Word-by-word Hinglish captions (bolte hue word yellow, keywords colour me: CHEMICAL, VERMICOMPOST, PYAAR...)
- Pop-up info: ANAAJ / SABZIYAN / PHAL bubbles, "NAMI: 0%" / "KEEDE: 0", baad me green "NAMI: 100%"
- "MITTI THAK GAYI" aur "MITTI KO PYAAR DO" screen text, end card me logo + numbers
- Voiceover: ElevenLabs (voice "Lily", eleven_multilingual_v2, Hindi), SFX bhi ElevenLabs se
- Music: code se banaya gaya (sad tension -> scene 6 se upbeat drums + piano + flute)

## Badalna ho to
- `config.json`: phone numbers, tagline, logo. Asli logo `logo.png` naam se is folder me rakh do,
  apne aap har frame (bottom-right) aur end card me lag jayega.
- Voice badalni ho: `VOICE_ID=<id> python3 eleven_vo.py`
- Captions / timing / camera shots: `reel.py` (CAPTIONS, SHOTS, overlays)
- Character aur scenes ki drawing: `render.py`

## Dobara banana
```
pip install skia-python numpy soundfile pillow    # + ffmpeg
export ELEVENLABS_API_KEY=...                    # cloud session me ye apne aap proxy se lagti hai
python3 eleven_vo.py && python3 eleven_sfx.py && python3 reel.py
```
