import json

import ollama

from config import SCREEN_WIDTH, SCREEN_HEIGHT
from .screenshot import ScreenshotProvider
from .vision_provider import VisionProvider


class OllamaVisionProvider(VisionProvider):
    def __init__(self, model: str = "qwen3-vl:4b-instruct"):
        self.model = model
        self.screenshot = ScreenshotProvider()

    def inspect_screen(self, prompt: str) -> str:
        image_path = self.screenshot.capture()

        response = ollama.chat(
            model=self.model,
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                    "images": [image_path],
                }
            ],
        )

        return response.message.content

    def locate(self, prompt: str) -> dict:
        image_path = self.screenshot.capture()

        response = ollama.chat(
            model=self.model,
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Analyze the ENTIRE screenshot.\n"
                        "Search the whole image, including all edges and corners.\n"
                        "Do not assume that a small UI element is absent.\n\n"
                        + prompt
                        + "\n\n"
                        # Ollama/Qwen returns visual coordinates in a normalized
                        # 0-1000 coordinate system rather than real screen pixels.
                        # Therefore, coordinates must be converted to the user's
                        # actual screen resolution before being used by PyAutoGUI.
                        #
                        # Limitation: this normalization behavior is a limitation
                        # of the Ollama/VLM coordinate output and should not leak
                        # into the rest of the computer-control architecture.
                        "Return coordinates normalized from 0 to 1000.\n"
                        "The coordinates must refer to the ORIGINAL screenshot "
                        "and not to a resized or cropped image.\n"
                        "Return ONLY valid JSON in this exact format:\n"
                        '{"found": true, "x": 0, "y": 0, '
                        '"x2": 0, "y2": 0, "description": ""}\n'
                        'If the element cannot be found, return:\n'
                        '{"found": false, "x": 0, "y": 0, '
                        '"x2": 0, "y2": 0, "description": ""}'
                    ),
                    "images": [image_path],
                }
            ],
        )

        content = response.message.content.strip()
        result = json.loads(content)

        if not result.get("found"):
            return result

        # Ollama/Qwen uses normalized coordinates in the range [0, 1000].
        # Convert them to the user's actual screen resolution.
        result["x"] = int(result["x"] / 1000 * SCREEN_WIDTH)
        result["y"] = int(result["y"] / 1000 * SCREEN_HEIGHT)
        result["x2"] = int(result["x2"] / 1000 * SCREEN_WIDTH)
        result["y2"] = int(result["y2"] / 1000 * SCREEN_HEIGHT)

        return result