from dataclasses import dataclass, field


MAX_MESSAGES = 20


@dataclass
class SessionMemory:
    messages: list[dict] = field(default_factory=list)

    def remember_user(self, text: str) -> None:
        self.messages.append({
            "role": "user",
            "content": text,
        })
        self._trim()

    def remember_assistant(self, text: str) -> None:
        self.messages.append({
            "role": "assistant",
            "content": text,
        })
        self._trim()

    def remember_system_event(self, text: str) -> None:
        self.messages.append({
            "role": "system",
            "content": text,
        })
        self._trim()

    def history(self) -> list[dict]:
        return list(self.messages)

    def reset(self) -> None:
        self.messages.clear()

    def _trim(self) -> None:
        if len(self.messages) > MAX_MESSAGES:
            self.messages = self.messages[-MAX_MESSAGES:]