#!/usr/bin/env python3
"""LCD viewer and remote control for the on-device menu running in the local emulator.

  python3 view_local.py <control-port> <lcd.ppm>

Arrow keys move, Enter confirms, Esc goes back, Tab switches category, f toggles fullscreen,
q quits the menu. The window polls the emulator screen four times a second and redraws it.
"""
import atexit
import socket
import sys
import time
import tkinter as tk
from pathlib import Path

PORT = int(sys.argv[1])
LCD = sys.argv[2]
LOG = Path(LCD).parent / 'viewer.log'


def log(text):
    with LOG.open('a', encoding='utf-8') as f:
        f.write(f'{time.strftime("%H:%M:%S")} {text}\n')


atexit.register(log, 'process exit')
HINT = '方向键选择 · Enter 确认 · Esc 返回 · Tab 换分类 · f 全屏 · q 退出菜单'
KEYS = {'Up': 'u', 'Down': 'd', 'Left': 'l', 'Right': 'r', 'Return': 'e', 'KP_Enter': 'e',
        'Escape': 'b', 'BackSpace': 'b', 'Tab': 't', 'f': 'f', 'q': 'q'}


def command(text):
    with socket.create_connection(('127.0.0.1', PORT), timeout=5) as sock:
        sock.sendall(text.encode() + b'\n')
        return sock.makefile('rb').readline().strip() == b'ok'


root = tk.Tk()
root.title('Lumix Core · 本地模拟器')
root.configure(bg='black')
canvas = tk.Canvas(root, width=960, height=640, bg='black', highlightthickness=0)
canvas.pack()
# One image item, updated in place: a new layer per refresh used to grow memory without bound.
picture = canvas.create_image(0, 0, anchor='nw')
status = tk.Label(root, text=HINT, fg='#a2a8b0', bg='black')
status.pack(pady=4)
image = None
redraws = 0


def redraw():
    """Take one screenshot and show it. This never schedules anything."""
    global image, redraws
    try:
        if command('shot'):
            image = tk.PhotoImage(file=LCD)
            canvas.config(width=image.width(), height=image.height())
            canvas.itemconfig(picture, image=image)
            redraws += 1
            status.config(text=f'{HINT}    · 已刷新 {redraws} 次 · {time.strftime("%H:%M:%S")}')
    except Exception as error:  # noqa: BLE001 - show connection problems in the window
        status.config(text=f'连接失败：{error}')


def tick():
    redraw()
    root.after(250, tick)  # the only periodic chain; key presses must not add more


def on_key(event):
    key = KEYS.get(event.keysym)
    if not key:
        return
    try:
        command('key ' + key)
    except Exception as error:  # noqa: BLE001
        status.config(text=f'发送失败：{error}')
        return
    log(f'key {key}')
    if key == 'q':
        log('quit key: closing the window')
        root.after(600, root.destroy)


def on_close():
    log('window closed by the user (close button)')
    root.destroy()


root.protocol('WM_DELETE_WINDOW', on_close)
root.bind('<Key>', on_key)
log('window opened')
tick()
root.mainloop()
