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