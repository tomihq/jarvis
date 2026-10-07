import time
import pyautogui
import pyperclip

print("Tenés 3 segundos para hacer click en el buscador de Spotify...")

time.sleep(3)

pyperclip.copy("Manchild")
pyautogui.hotkey("ctrl", "v")

print("Texto enviado.")