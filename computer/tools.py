from .controller import DesktopController


class ComputerTools:

    def __init__(self, desktop: DesktopController):
        self.desktop = desktop

    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[dict]:

        elements = self.desktop.find(
            role=role,
            name=name,
        )

        return [
            element.to_dict()
            for element in elements
        ]

    def click(self, element_id: str) -> str:

        element = self.desktop.find_by_id(element_id)

        if element is None:
            return f"Element '{element_id}' not found."

        self.desktop.click(element)

        return f"Clicked '{element.name}'."

    def type(
        self,
        element_id: str,
        text: str,
    ) -> str:

        elements = self.desktop.find()

        element = next(
            (
                element
                for element in elements
                if element.id == element_id
            ),
            None,
        )

        if element is None:
            return f"Element '{element_id}' not found."

        self.desktop.type_text(element, text)

        return f"Typed text into '{element.name}'."

    def press(self, key: str) -> str:

        self.desktop.press(key)

        return f"Pressed '{key}'."