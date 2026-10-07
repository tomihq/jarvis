from agents.agent import Agent
from config import DEFAULT_TIMEZONE
from state.jarvis_state import JarvisState


state = JarvisState.create()

agent = Agent(
    cfg={
        "calendar_timezone": DEFAULT_TIMEZONE,
        "home_city": "Buenos Aires",
        "home_country": "Argentina",
    },
    state=state,
)

answer = agent.ask(
    "Press CTRL+C"
)

print("\nJARVIS:")
print(answer)
