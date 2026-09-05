from computer.ollama_vision import OllamaVisionProvider


vision = OllamaVisionProvider()

result = vision.locate(
    "Find the VS Code Explorer panel on the left side of the screen. "
    "Return the coordinates of its center."
)
print("\nVISION:")
print(result)