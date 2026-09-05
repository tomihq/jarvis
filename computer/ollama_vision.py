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
                        "Analyze the ENTIRE screenshot.\n"
                        "Search the whole image, including all edges and corners.\n"
                        "Do not assume that a small UI element is absent.\n\n"
                        + prompt
                        + "\n\n"
                        "The coordinates must refer to the ORIGINAL screenshot "
                        "(1920x1080), not to a resized or cropped image.\n"
                        "Return ONLY valid JSON in this exact format:\n"
                        '{"found": true, "x": 0, "y": 0, "description": ""}\n'
                        'If the element cannot be found, return:\n'
                        '{"found": false, "x": 0, "y": 0, "description": ""}'
                    ),
                    "images": [image_path],
                }
            ],
        )

        content = response.message.content.strip()

        return json.loads(content)