"""Generate sound effects with the ElevenLabs sound-generation API (cached in build/el)."""
import json, os, urllib.request

KEY = os.environ.get("ELEVENLABS_API_KEY", "proxy-injected")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build", "el")
SFX = {
    "boom": ("Deep cinematic boom impact hit with sub bass, trailer style", 2.0),
    "whoosh": ("Fast swoosh whoosh transition, short and punchy", 0.8),
    "pour": ("Thick toxic liquid pouring and splashing from a plastic bottle, gross gooey glug", 2.0),
    "thud": ("Heavy dull thud of text slamming onto screen, cinematic", 0.8),
    "sprinkle": ("Soft dry soil granules sprinkling and falling on earth, gentle", 2.5),
    "shimmer": ("Magical sparkle shimmer chime, rising, hopeful and bright", 2.5),
    "pop": ("Cute cartoon pop sound, a sprout popping out, single short pop", 0.5),
    "heartbeat": ("Slow heavy heartbeat, two thumps, cinematic tension", 1.5),
}

def gen(name, text, dur):
    path = os.path.join(OUT, f"sfx_{name}.mp3")
    if os.path.exists(path):
        return
    body = {"text": text, "duration_seconds": dur, "prompt_influence": 0.6}
    req = urllib.request.Request("https://api.elevenlabs.io/v1/sound-generation", data=json.dumps(body).encode(),
                                 headers={"xi-api-key": KEY, "Content-Type": "application/json"})
    open(path, "wb").write(urllib.request.urlopen(req, timeout=120).read())
    print("sfx", name)

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for k, (t, d) in SFX.items():
        gen(k, t, d)
