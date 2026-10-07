from computer import DesktopController, FakeUIProvider
from computer.tools import ComputerTools


desktop = DesktopController(FakeUIProvider())
tools = ComputerTools(desktop)

print(tools.click_at(154, 186))