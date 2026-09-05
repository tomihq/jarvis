from agents.agent import Agent
from features.session.session_memory import SessionMemory


memory = SessionMemory()

agent = Agent(
    cfg={
        "calendar_timezone": "America/Argentina/Buenos_Aires",
        "home_city": "Buenos Aires",
        "home_country": "Argentina",
    },
    memory=memory,
)

answer = agent.ask(
    "Use the computer to search for Daft Punk in Spotify."
)

print("\nJARVIS:")
print(answer)