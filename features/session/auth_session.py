import time


SESSION_TIMEOUT = 5 * 60


class AuthSession:

    def __init__(self):
        self.last_activity = None

    def is_valid(self) -> bool:
        if self.last_activity is None:
            return False

        return (
            time.monotonic() - self.last_activity
            < SESSION_TIMEOUT
        )

    def refresh(self):
        self.last_activity = time.monotonic()

    def invalidate(self):
        self.last_activity = None

    def is_authenticated(self) -> bool:
        return self.is_valid()