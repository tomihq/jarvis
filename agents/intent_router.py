import time

import numpy as np
from sentence_transformers import SentenceTransformer


MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

# Similarity mínima para considerar que realmente existe un intent.
INTENT_THRESHOLD = 0.62

# Diferencia mínima entre el mejor intent y el segundo.
# Evita ejecutar algo cuando el resultado es ambiguo.
INTENT_MARGIN = 0.06

_embedding_model: SentenceTransformer | None = None


def get_embedding_model() -> SentenceTransformer:
    """Shared MiniLM encoder (intent router + Spotify track ranking)."""
    global _embedding_model
    if _embedding_model is None:
        _embedding_model = SentenceTransformer(MODEL_NAME)
    return _embedding_model


INTENT_EXAMPLES = {
    "unlock": [
        "unlock my computer",
        "unlock the computer",
        "unlock my session",
        "let me back into my computer",
        "please unlock the computer",
        "can you unlock my computer",
    ],

    "lock": [
        "lock my computer",
        "lock the computer",
        "lock my session",
        "secure my computer",
        "please lock the computer",
        "can you lock my computer",
    ],

    "terminal": [
        "open the terminal",
        "open a terminal",
        "launch the terminal",
        "start a terminal",
        "open the command line",
    ],

    "firefox": [
        "open firefox",
        "launch firefox",
        "start firefox",
        "open the firefox browser",
        "open my browser in firefox",
    ],

    "volume_up": [
        "turn the volume up",
        "increase the volume",
        "raise the volume",
        "make it louder",
        "turn the sound up",
    ],

    "volume_down": [
        "turn the volume down",
        "decrease the volume",
        "lower the volume",
        "make it quieter",
        "turn the sound down",
    ],

    "mute": [
        "mute the computer",
        "mute the audio",
        "mute the sound",
        "turn the sound off",
        "toggle mute",
    ],

    "spotify_pause": [
        "pause the music",
        "pause the song",
        "pause spotify",
        "please pause the music",
        "pause playback",
    ],

    "spotify_resume": [
        "play the music",
        "play the music again",
        "please play the music",
        "play the music please",
        "resume the music",
        "resume spotify",
        "unpause the music",
        "continue the music",
        "keep playing the music",
    ],

    "spotify_next": [
        "next song",
        "skip this song",
        "skip to the next track",
        "play the next song",
        "next track",
    ],

    "spotify_previous": [
        "previous song",
        "go back a song",
        "play the previous song",
        "previous track",
        "last song again",
    ],

    "reset_layout": [
        "reset the layout",
        "reset the ui",
        "reset the canvas",
        "reset the hud",
        "restore the layout",
        "put the widgets back",
        "put everything back",
        "reset the widgets",
        "restore the widgets",
        "leave the ui as it was",
        "reinicia el layout",
        "resetea la interfaz",
        "resetea el canvas",
        "vuelve a poner los widgets",
        "restablece el layout",
        "deja la ui como al principio",
        "pon los widgets como estaban",
    ],

    "help": [
        "what can you do",
        "what are your capabilities",
        "what commands can you execute",
        "tell me what you can do",
        "show me your capabilities",
    ],
}


class IntentRouter:
    def __init__(self):
        print(
            f"[router] Loading embedding model "
            f"{MODEL_NAME!r}..."
        )

        self.model = get_embedding_model()

        self.intents = []
        self.centroids = {}

        self._build_index()

        print(
            f"[router] Ready "
            f"({len(self.intents)} intents)"
        )

    def _build_index(self) -> None:
        for intent, examples in INTENT_EXAMPLES.items():

            embeddings = self.model.encode(
                examples,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )

            # Semantic centroid of this intent.
            centroid = embeddings.mean(axis=0)

            norm = np.linalg.norm(centroid)

            if norm > 0:
                centroid /= norm

            self.centroids[intent] = centroid
            self.intents.append(intent)

    def detect(self, text: str) -> str | None:
        if not text.strip():
            return None

        start = time.perf_counter()

        embedding = self.model.encode(
            text,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )

        scores = []

        for intent, centroid in self.centroids.items():
            score = float(
                np.dot(
                    embedding,
                    centroid,
                )
            )

            scores.append(
                (score, intent)
            )

        scores.sort(
            reverse=True
        )

        best_score, best_intent = scores[0]

        second_score = (
            scores[1][0]
            if len(scores) > 1
            else 0.0
        )

        margin = (
            best_score
            - second_score
        )

        elapsed = (
            time.perf_counter()
            - start
        )

        print(
            f"[router] "
            f"best={best_intent} "
            f"score={best_score:.3f} "
            f"second={second_score:.3f} "
            f"margin={margin:.3f} "
            f"time={elapsed * 1000:.1f}ms"
        )

        # Not similar enough to any known command.
        if best_score < INTENT_THRESHOLD:
            print(
                "[router] no local action "
                "(low similarity)"
            )

            return None

        # Too ambiguous.
        if margin < INTENT_MARGIN:
            print(
                "[router] no local action "
                "(ambiguous)"
            )

            return None

        print(
            f"[router] action={best_intent}"
        )

        return best_intent