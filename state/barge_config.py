"""Named barge-in defaults. Tune here; do not scatter magic numbers."""

TOOL_GRACE_SIGTERM = 3.0
TOOL_ABANDON_TIMEOUT = 10.0
ATOMIC_WAIT_MAX = 2.0
VAD_SUSTAINED_MS = 350
# Below this, speaker bleed does not count as the user talking.
BARGE_RMS_MIN = 0.02
BARGE_RMS_MIN_AEC = 0.006
DUCK_AFTER_MS = 150
DUCK_LEVEL = 0.25
DUCK_RESTORE_MS = 300
PREROLL_MS = 800
PREROLL_TRIM_NO_AEC_MS = 300
PLAYBACK_SAFETY_MS = 50

INTERRUPT_MODES = ("auto", "push-to-interrupt", "off")
