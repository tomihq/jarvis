from pathlib import Path

import mss
import mss.tools


class ScreenshotProvider:
    def __init__(self, output_path: str = "/tmp/jarvis_screen.png"):
        self.output_path = Path(output_path)

    def capture(self) -> str:
        with mss.MSS() as sct:
            monitor = sct.monitors[1]

            print(f"Capturing monitor: {monitor}")

            screenshot = sct.grab(monitor)

            print(
                f"Screenshot size: "
                f"{screenshot.width}x{screenshot.height}"
            )

            mss.tools.to_png(
                screenshot.rgb,
                screenshot.size,
                output=str(self.output_path),
            )

        print(f"Screenshot saved to: {self.output_path}")

        return str(self.output_path)