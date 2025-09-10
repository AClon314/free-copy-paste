#!/bin/python
"""copy, ocr"""
import time
import signal
import argparse
import logging
from contextlib import contextmanager
from functools import partial

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(asctime)s %(filename)s:%(lineno)d\t%(message)s",
)
Log = logging.getLogger(__name__)

try:
    from pynput.keyboard import (
        GlobalHotKeys,
        Controller as KeyboardController,
        Key,
        KeyCode,
        Listener,
    )
    import win32api
    import win32con
    import win32gui
    import win32process
    import pyperclip
except ImportError as e:
    Log.error("You need to run: pip install pynput pywin32 pyperclip")
    raise e
SLEEP = 0.000
INTERVAL = 0.05  # increase when cpu is slow
# ALT = 0x39  # "alt" # 38/39
LAYOUT_LOCALE = 0x4090409
_NUMPAD_HID = {
    0: 0x52,
    1: 0x4F,
    2: 0x50,
    3: 0x51,
    4: 0x4B,
    5: 0x4C,
    6: 0x4D,
    7: 0x47,
    8: 0x48,
    9: 0x49,
}
_NUMPAD_VK = {i: 0x60 + i for i in range(10)}
VK_NUMPAD = {str(i): KeyCode.from_vk(v) for i, v in _NUMPAD_VK.items()}
keyboard = KeyboardController()
KEY_V = KeyCode.from_char("v")
LISTEN_TO_KEYS = [Key.ctrl_l, Key.alt_l, Key.shift_l, KEY_V]
LOCK = {k: False for k in LISTEN_TO_KEYS}


def Exit(sig=0, frame=None):
    [keyboard.release(k) for k in [KEY_V, Key.alt, Key.ctrl, Key.shift]]
    Log.debug("😕Exit")


def main():
    ns, arg = parser()
    Log.setLevel(logging.DEBUG) if ns.verbose else None
    paste_by_type()


def paste_by_type():
    Log.info(
        "left alt+v to paste, alt+(shift/ctrl)+v to paste \\n with (shift/ctrl)+enter, Ctrl+C in terminal to exit"
    )
    signal.signal(signal.SIGTERM, Exit)
    HOTKEYS = {
        "<alt>+v": type_str,
    }
    with GlobalHotKeys(HOTKEYS) as h, Listener(
        on_press=on_press,
        on_release=on_release,
        # suppress=True,
    ) as l:
        h.join()
        l.join()  # block here


def parser():
    parse = argparse.ArgumentParser("Copr. PC helper")
    parse.add_argument("--verbose", action="store_true", help="show DEBUG log")
    return parse.parse_known_args()


def on_press(key: Key | KeyCode | None):
    if key in LOCK.keys():
        LOCK[key] = True  # type: ignore


def on_release(key: Key | KeyCode | None):
    if key in LOCK.keys():
        LOCK[key] = False  # type: ignore
    Log.debug(f"{key=}")


def gen_qrcode():
    """"""


def scan_qrcode():
    """extract text/bin from qrcode"""


def tap(*keys: str | Key | KeyCode, sleep=SLEEP):
    """
    tap(Key.ctrl, 'c')
    """
    for key in keys:
        time.sleep(sleep)
        keyboard.press(key)
    # 释放所有键（逆序释放）
    for key in reversed(keys):
        keyboard.release(key)
        time.sleep(sleep)


def type_str(
    Str: str | None = None,
    sleep=SLEEP,
    enter_with: list[Key] | None = None,
    multiline=None,
):
    """🪟Windows only: press <kbd>Alt</kbd>+<kbd>Num0~9</kbd> to enter unicode char"""
    time.sleep(INTERVAL)
    if multiline is None:
        multiline = LOCK[Key.ctrl_l] or LOCK[Key.shift_l]
    if enter_with is None:
        enter_with = []
        enter_with.append(Key.shift_l) if LOCK[Key.shift_l] else None
        enter_with.append(Key.ctrl_l) if LOCK[Key.ctrl_l] else None
    Log.debug(f"{locals()=}")
    need_continue = debounce()
    Exit()
    if not need_continue:
        return
    if Str is None:
        Str = pyperclip.paste()
        Str = Str.replace("\r\n", "\n").replace("\n\n\n", "\n\n")
        if not multiline:
            Str = Str.replace("\n", " ")
        Log.debug(f"paste:{Str}")
    with GetCodec() as codec:
        for ch in Str:
            ord_ch = ord(ch)
            if ch == "\n":
                tap(*enter_with, Key.enter)
            elif ord_ch < 256:
                keyboard.type(ch)
            else:
                try:
                    nums = int.from_bytes(ch.encode(codec))
                except UnicodeEncodeError:
                    nums = ord_ch
                nums = str(nums)
                numpad(nums, sleep=sleep)
                # Log.debug(f"{ch}{nums}")


def is_trigger():
    _is = LOCK[Key.alt_l] and (
        (LOCK[KEY_V] and not (LOCK[Key.ctrl_l] or LOCK[Key.shift_l]))
        or (not LOCK[KEY_V] and (LOCK[Key.ctrl_l] or LOCK[Key.shift_l]))
    )
    Log.debug(f"{_is=} {LOCK}")
    return _is


def debounce():
    # time.sleep(INTERVAL)
    _is = is_trigger()
    if _is:
        while is_trigger():
            time.sleep(INTERVAL)
    for i in LOCK.keys():
        LOCK[i] = False
    return _is


def GetKeyboardLayoutList():
    im_list = win32api.GetKeyboardLayoutList()
    return list(map(hex, im_list))


def GetLayout(process_name="chrome.exe") -> tuple[int, int]:
    hwnd = win32gui.GetForegroundWindow()  # 获取前台窗口
    thread_id = win32process.GetWindowThreadProcessId(hwnd)[0]  # 获取窗口线程ID
    layout_id = win32api.GetKeyboardLayout(thread_id)  # 获取键盘布局
    Log.debug(f"{locals()=}")
    return layout_id, hwnd


@contextmanager
def SetLayoutEng():
    old_layout, hwnd = GetLayout()
    win32gui.PostMessage(hwnd, win32con.WM_INPUTLANGCHANGEREQUEST, 0, 0x0409)
    yield
    try:
        win32gui.PostMessage(hwnd, win32con.WM_INPUTLANGCHANGEREQUEST, 0, old_layout)
    except Exception as e:
        Log.error("", exc_info=e)


@contextmanager
def GetCodec():
    with SetLayoutEng():
        # TODO: 获取本地代码页，转为codec
        yield "gbk"
        time.sleep(INTERVAL)


def numpad(numbers: str | int, sleep=SLEEP, with_alt=True):
    numbers = str(numbers)
    numpads = [VK_NUMPAD[n] for n in numbers]
    # Log.debug(f"{locals()=}")
    keyboard.press(Key.alt)
    for vk in numpads:
        keyboard.press(vk)
        time.sleep(sleep)
        keyboard.release(vk)
    keyboard.release(Key.alt)


if __name__ == "__main__":
    main()
