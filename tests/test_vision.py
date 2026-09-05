from computer.ollama_vision import OllamaVisionProvider


vision = OllamaVisionProvider()

result = vision.inspect_screen(
    "Describe what is currently visible on the screen. "
    "Mention the main application and important UI elements."
)

print("\nVISION:")
print(result)