from config import DATA_DIR

try:
    from speechbrain.inference.speaker import SpeakerRecognition
except Exception:
    SpeakerRecognition = None
    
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