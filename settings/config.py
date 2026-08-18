try:
    from speechbrain.inference.speaker import SpeakerRecognition
except Exception:
    SpeakerRecognition = None
    
ENROLL_PHRASES = [
    "Hey Jarvis, open Visual Studio Code.",
    "What's on my calendar today?",
    "Turn the volume down please.",
    "Good morning Jarvis, how are you?",
    "I need to remember something for tomorrow.",
    "Open the terminal.",
    "What time is my next meeting?",
    "Jarvis, I'm testing my voice recognition system.",
]

def load_speaker_model():
    if SpeakerRecognition is None:
        raise SystemExit(
            "speechbrain no está instalado."
        )

    print("[model] Loading speaker recognition model...")

    return SpeakerRecognition.from_hparams(
        source="speechbrain/spkrec-ecapa-voxceleb",
        savedir=str(
            DATA_DIR / "speechbrain-spkrec"
        ),
    )