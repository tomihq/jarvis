
from computer.controller import DesktopController
from computer.fake_provider import FakeUIProvider

ui_provider = FakeUIProvider()
desktop = DesktopController(ui_provider)

play = desktop.find(role="button", name="Play")[0]
desktop.click(play)

search = desktop.find(role="textbox", name="Search")[0]
desktop.type_text(search, "Daft Punk")

desktop.press("ENTER")