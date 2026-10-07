from computer.ollama_vision import OllamaVisionProvider

vision = OllamaVisionProvider()

result = vision.locate(
    "Find the Visual Studio Code logo/icon in the dock at the bottom of the screen. "
    "Return the bounding box of the icon as x1, y1, x2, y2. "
    "The box must tightly surround ONLY the Visual Studio Code icon."
)

print("\nLOCATION:")
print(result)