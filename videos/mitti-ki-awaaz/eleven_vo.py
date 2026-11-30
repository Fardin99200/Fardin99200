"""ElevenLabs voiceover with character timestamps. Key is injected by the network proxy
(or set ELEVENLABS_API_KEY yourself when running elsewhere)."""
import base64, json, os, sys, urllib.request

KEY = os.environ.get("ELEVENLABS_API_KEY", "proxy-injected")
VOICE_ID = os.environ.get("VOICE_ID", "pFZP5JQG7iQjIQuC4Bku")  # Lily - velvety, mature female
MODEL = os.environ.get("EL_MODEL", "eleven_multilingual_v2")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build", "el")

LINES = [
    "मैं मिट्टी हूँ...",
    "सालों से मैंने आपके लिए अनाज उगाया, सब्ज़ियाँ दीं, फल दिए।",
    "लेकिन हर साल, आपने मुझ पर केमिकल डाला...",
    "और धीरे-धीरे, मैं थकती गई।",
    "मेरी नमी चली गई। मेरे अंदर के कीड़े मर गए।",
    "फिर एक दिन, किसी ने मुझ पर वर्मीकम्पोस्ट डाला।",
    "मुझे लगा, जैसे किसी ने मुझे फिर से साँस दी हो।",
    "मेरे अंदर जान लौटी, कीड़े वापस आए...",
    "और मेरी गोद, फिर से हरी हो गई!",
    "मैं आपको सब कुछ देती हूँ... बस बदले में, थोड़ा प्यार चाहिए।",
]

def tts(text, path_prefix):
    body = {"text": text, "model_id": MODEL, "language_code": "hi",
            "voice_settings": {"stability": 0.38, "similarity_boost": 0.8, "style": 0.45,
                               "use_speaker_boost": True, "speed": 1.08}}
    if MODEL != "eleven_multilingual_v2":
        body.pop("language_code")
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}/with-timestamps?output_format=mp3_44100_128",
        data=json.dumps(body).encode(), headers={"xi-api-key": KEY, "Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=120))
    open(path_prefix + ".mp3", "wb").write(base64.b64decode(d["audio_base64"]))
    json.dump(d["alignment"], open(path_prefix + ".json", "w"), ensure_ascii=False)

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    tts(" ".join(LINES), os.path.join(OUT, "full"))
    print("ok")
