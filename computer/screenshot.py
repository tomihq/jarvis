from pathlib import Path

import mss
import mss.tools


class ScreenshotProvider:
    def __init__(self, output_path: str = "/tmp/jarvis_screen.png"):
        self.output_path = Path(output_path)

    def capture(self) -> str:
        with mss.mss() as sct:
            monitor = sct.monitors[1]
            screenshot = sct.grab(monitor)

            mss.tools.to_png(
                screenshot.rgb,
                screenshot.size,
                output=str(self.output_path),
            )

        return str(self.output_path)