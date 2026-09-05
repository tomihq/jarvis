from abc import ABC, abstractmethod


class VisionProvider(ABC):

    @abstractmethod
    def inspect_screen(self, prompt: str) -> str:
        """
        Analyze the current screen and return a description
        relevant to the given prompt.
        """
        raise NotImplementedError