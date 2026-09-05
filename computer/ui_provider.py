from abc import ABC, abstractmethod

from .models import UIElement


class UIProvider(ABC):

    @abstractmethod
    def get_desktop(self) -> UIElement:
        """
        Return the root of the desktop UI tree.
        """
        raise NotImplementedError

    @abstractmethod
    def get_active_window(self) -> UIElement | None:
        """
        Return the currently focused/active window.
        """
        raise NotImplementedError

    @abstractmethod
    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[UIElement]:
        """
        Find UI elements matching the given criteria.
        """
        raise NotImplementedError

    @abstractmethod
    def click(self, element: UIElement) -> None:
        """
        Activate/click a UI element.
        """
        raise NotImplementedError

    @abstractmethod
    def type_text(
        self,
        element: UIElement,
        text: str,
    ) -> None:
        """
        Type text into a UI element.
        """
        raise NotImplementedError

    @abstractmethod
    def press(self, key: str) -> None:
        """
        Press a keyboard key.
        """
        raise NotImplementedError