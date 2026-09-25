from agents.agent import Agent
from state.jarvis_state import JarvisState


state = JarvisState.create()

agent = Agent(
    cfg={
        "calendar_timezone": "America/Argentina/Buenos_Aires",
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
