import json

import ollama

from .screenshot import ScreenshotProvider
from .vision_provider import VisionProvider


class OllamaVisionProvider(VisionProvider):

    def __init__(
        self,
        model: str = "qwen3-vl:4b-instruct",
    ):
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
                        prompt
                        + "\n\n"
                        + "Return ONLY valid JSON in this exact format:"
                        + '\n{"found": true, "x": 0, "y": 0, "description": ""}'
                        + "\nIf the element cannot be found, return:"
                        + '\n{"found": false, "x": 0, "y": 0, "description": ""}'
                    ),
                    "images": [image_path],
                }
            ],
        )

        content = response.message.content.strip()

        return json.loads(content)