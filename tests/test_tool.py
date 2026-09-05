import ollama

def computer_find(role: str | None = None, name: str | None = None):
    """
    Find UI elements in the current desktop interface.

    Args:
        role: Optional UI role, such as button, textbox, window, or panel.
        name: Optional visible name of the element.
    """
    print("TOOL EJECUTADA")
    return [{"id": "search-input", "role": "textbox", "name": "Search"}]


response = ollama.chat(
    model="qwen3:4b-instruct",
    messages=[
        {
            "role": "user",
            "content": "Find the Spotify search box."
        }
    ],
    tools=[computer_find],
)

print("CONTENT:")
print(response.message.content)

print("\nTOOL CALLS:")
print(response.message.tool_calls)