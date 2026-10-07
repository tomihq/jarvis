from computer import DesktopController, FakeUIProvider
from computer.tools import ComputerTools


ui_provider = FakeUIProvider()
desktop = DesktopController(ui_provider)

computer = ComputerTools(desktop)


# Find
elements = computer.find(
    role="button",
    name="Play",
)

print("FOUND:")
print(elements)


# Click
print("\nCLICK:")
print(computer.click("play"))


# Type
print("\nTYPE:")
print(computer.type("search-input", "Daft Punk"))


# Press
print("\nPRESS:")
print(computer.press("ENTER"))