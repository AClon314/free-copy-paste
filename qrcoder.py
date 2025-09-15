#!/bin/env python
import os
import sys
import time
import logging
from pathlib import Path
from hashlib import md5
from typing import Literal

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(asctime)s %(filename)s:%(lineno)d\t%(message)s",
    datefmt="%M:%S",
)
Log = logging.getLogger(__name__)
TMP_PATH = Path("tmp").absolute()


def main(PARSER):
    ns, args = PARSER
    Log.setLevel(logging.DEBUG) if ns.verbose else None
    try:
        list(qrcoder(*ns.text, sync_clipboard=ns.copy))
    except KeyboardInterrupt:
        exit(0)


def parser():
    import argparse

    parse = argparse.ArgumentParser("qrcode generator")
    parse.add_argument(
        "-c", "--copy", action="store_true", help="copy decoded text/data to clipboard"
    )
    parse.add_argument("--verbose", action="store_true", help="print log debug message")
    parse.add_argument("text", nargs="*")
    return parse.parse_known_args()


if __name__ == "__main__":
    PARSER = parser()

TIME = time.time()
LOADED = 1


def load_ok():
    global TIME, LOADED
    t = time.time()
    print(f"{LOADED}th modules loaded, cost {t-TIME:.0f}s")
    TIME = t
    LOADED += 1


print("loading python modules...")
import segno
from qrconsole import QRConsole
import pyperclip

load_ok()
from pyzbar import pyzbar
import deqr

DECODER = deqr.QRdecDecoder()

load_ok()
from PIL import ImageGrab, Image
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QObject, QPoint, QRect, QSize
from PyQt6.QtGui import QPixmap, QImage
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QSizePolicy,
    QLayout,
    QWidget,
    QLabel,
)

load_ok()


GEN_PER_PIXEL = 1
SCALE = 2
SPLIT = 2000  # 800, 2000, 2500
SLEEP = 1000  # X ms
REFRESH = 1 / 60  # X seconds
MAX_W = 1920
TTY = QRConsole(char="█")  # https://www.runoob.com/charsets/ref-utf-block.html


def elipse(text: str | bytes, max_width=32):
    if not text:
        return type(text)
    if len(text) <= max_width:
        return text
    half = max_width // 2
    return f"{text[:half]}...{text[half:]}"


def qrcoder(
    *texts: str, output: Literal["image", "ascii"] = "image", sync_clipboard=True
):
    """
    实时生成/识别二维码，监听剪贴板
    """
    Q: list[str | Path | Image.Image] = list(texts)
    loop = False if texts else True
    last = None

    # 创建 QApplication 和窗口（只创建一次）
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    window = ImgViewer()
    if output == "image":
        window.show()

    # 信号机制
    watcher = ClipboardWatcher()

    def check_clipboard():
        nonlocal last
        _paste = paste()
        path_1st = (
            _paste[0] if len(_paste) > 0 and isinstance(_paste[0], Path) else None
        )
        if _paste == last or path_1st == TMP_PATH:
            return
        last = _paste
        Log.debug(f"✂Clipboard: {elipse(_paste) if isinstance(_paste,str) else _paste}")
        watcher.text.emit(_paste)

    # 连接信号
    def on_new_paste(paste: str | list[Image.Image]):
        Q.append(paste) if isinstance(paste, str) else Q.extend(paste)

    if loop:
        Log.info("Start listening to clipboard...")
        watcher.text.connect(on_new_paste)
        # 使用 QTimer 定期检查剪贴板
        timer = QTimer()
        timer.timeout.connect(check_clipboard)
        timer.start(SLEEP)  # 每 X ms 检查一次
    else:
        timer = None

    # 主生成循环
    while Q or loop:
        # 处理队列
        while Q:
            buffer = Q.pop(0)
            if isinstance(buffer, Image.Image):
                data = read_qrcode(buffer)
                if sync_clipboard:
                    copy(data)
                yield data
                break
            elif isinstance(buffer, Path):
                # TODO: currently only support 1 file per Q.pop
                try:
                    with open(buffer, "rb") as f:
                        buffer = f.read()
                except Exception as e:
                    Log.warning("", exc_info=e)
            img = list(gen_qrcode(buffer))  # type: ignore

            if output == "image":
                window.draw(*img)
                yield img
            elif output == "ascii":
                ascii_texts = list(gen_qr_ascii(*img))
                if sync_clipboard:
                    copy("".join(ascii_texts))
                yield ascii_texts

        # 处理事件循环（非阻塞）
        app.processEvents()
        if not loop:
            break
        time.sleep(REFRESH)  # 防止 CPU 占用过高


def read_qrcode(img: Image.Image):
    texts: list[str] = []
    only_str = True
    qrs = pyzbar.decode(img)
    qrs.sort(key=from_top_left)
    for i, barcode in enumerate(qrs):
        try:
            text = str(barcode.data.decode("utf-8"))
            only_str = not is_bin(text)
        except UnicodeDecodeError:
            only_str = False
        if not only_str:
            break
        texts.append(text)
    if only_str:
        text = "".join([d for d in texts if isinstance(d, str)])
        return text

    del texts
    datas: list[bytes] = []
    _qrs: list[deqr.QRCode] = DECODER.decode(img, byte_charset=None)
    _qrs.sort(key=from_top_left)
    for i, barcode in enumerate(_qrs):
        data = [entry.data for entry in barcode.data_entries]
        datas.extend(data)
        Log.debug(f"{i} {barcode.corners=}")
    data = b"".join([d for d in datas if isinstance(d, bytes)])
    if Log.level == logging.DEBUG:
        Log.debug(f"{len(data)=} {md5(data).hexdigest()=} {len(_qrs)=}")
    return data


def is_bin(text: str, bigger_than=0.2):
    text = text[: 1 << 13]
    count = 0
    for c in text:
        if not c.isprintable():
            count += 1
    ratio = count / len(text)
    IS_BIN = True if ratio > bigger_than else False
    Log.debug(f"{IS_BIN=} {ratio=}")
    return IS_BIN


def from_top_left(qr, bigger_then_newline=100):
    """sort → ↓, not very universal."""
    if hasattr(qr, "rect"):
        x, y, w, h = qr.rect
    elif isinstance(qr, deqr.QRCode):
        tl, tr, bl, br = qr.corners
        x, y = tl
    else:
        raise ValueError(f"{locals()=}")
    return y, x


def gen_qrcode(data: str | bytes):
    """auto split text to multi images if exceed qrcode maximum size"""
    Log.info(f"🎛 gen qrcode img for data={elipse(data)}")
    if Log.level == logging.DEBUG and isinstance(data, bytes):
        Log.debug(f"{len(data)=} {md5(data).hexdigest()=}")
    for i in range(0, len(data), SPLIT):
        t = data[i : i + SPLIT]
        qr = segno.make(t, error="L")
        img = qr.to_pil()  # type:ignore
        yield img


def gen_qr_ascii(*qr_img: Image.Image):
    for img in qr_img:
        qr_text = TTY.consoleify(qr_img=img, resize_factor=1)
        Log.info(f"\n{qr_text}\n")
        yield qr_text


def copy(data: str | bytes, tmp_path=TMP_PATH):
    if isinstance(data, str):
        return pyperclip.copy(data)
    elif isinstance(data, bytes):
        Log.info(f"Write bytes to {tmp_path}")
        with open("tmp", "wb") as f:
            f.write(data)
    normalized_path = os.path.normpath(tmp_path)
    command = (
        f'powershell.exe -Command "Set-Clipboard -LiteralPath \\"{normalized_path}\\""'
    )
    ret = os.system(command)
    if ret != 0:
        Log.error(f"powershell copy {tmp_path} failed!")
    else:
        Log.info(f"Copy {tmp_path} to clipboard as file!")
    return ret


def paste():
    """剪贴板 get clipbard update"""
    imageGrab = ImageGrab.grabclipboard()
    imgs: list[Image.Image] = []
    paths: list[Path] = []
    if isinstance(imageGrab, list):
        for p in imageGrab:
            try:
                imgs.append(Image.open(p))
            except:
                if os.path.exists(p):
                    paths.append(Path(p))
                else:
                    Log.warning(f"file not exist, skip: {p}")
        return imgs or paths
    buffer = [imageGrab] if imageGrab else None
    return buffer or pyperclip.paste()


def pil_to_qimage(pil_img: Image.Image) -> QImage:
    """将 PIL 图像转为 QImage（保持 1:1 像素）"""
    if pil_img.mode == "RGB":
        return QImage(
            pil_img.tobytes(),
            pil_img.width,
            pil_img.height,
            pil_img.width * 3,
            QImage.Format.Format_RGB888,
        )
    elif pil_img.mode == "RGBA":
        return QImage(
            pil_img.tobytes(),
            pil_img.width,
            pil_img.height,
            pil_img.width * 4,
            QImage.Format.Format_RGBA8888,
        )
    else:
        pil_img = pil_img.convert("RGBA")
        return QImage(
            pil_img.tobytes(),
            pil_img.width,
            pil_img.height,
            pil_img.width * 4,
            QImage.Format.Format_RGBA8888,
        )


class ImgViewer(QMainWindow):
    def __init__(self, spacing=10, margin=10):
        super().__init__()
        self.setWindowTitle("QRcode")
        self.setWindowFlags(Qt.WindowType.Window)  # 保留标题栏
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

        self.spacing = spacing
        self.margin = margin
        self.images = []  # 存储图像用于重用

        # 创建中心部件并设置布局
        central_widget = QWidget(self)
        self._layout = FlowLayout()
        self._layout.setSpacing(spacing)
        central_widget.setContentsMargins(margin, margin, margin, margin)
        central_widget.setLayout(self._layout)
        self.setCentralWidget(central_widget)

        # 图像标签列表
        self.labels = []

        # 鼠标拖动支持
        self._dragging = False
        self._drag_start_position = QPoint()
        self.setMouseTracking(True)

    def draw(self, *imgs: Image.Image):
        """清空并显示所有传入的图像"""
        self.clear()
        self.images = list(imgs)  # 保存引用

        for img in imgs:
            label = QLabel(self)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            W, H = int(img.width * SCALE), int(img.height * SCALE)
            interpolation = Qt.TransformationMode.FastTransformation

            # 转换为 QPixmap 并缩放
            qimage = pil_to_qimage(img)
            pixmap = QPixmap.fromImage(qimage)
            pixmap = pixmap.scaled(
                W, H, Qt.AspectRatioMode.KeepAspectRatio, interpolation
            )

            label.setPixmap(pixmap)
            label.setFixedSize(W, H)  # 设置放大后的尺寸
            self._layout.addWidget(label)
            self.labels.append(label)

        # 调整窗口大小
        # self.adjustSize()
        self._resize_to_content()

    def _resize_to_content(self):
        """根据图像总尺寸调整窗口大小"""
        if not self.images:
            return

        total_W = sum(img.size[0] for img in self.images) + self.spacing * (
            len(self.images) - 1
        )
        total_H = max(img.size[1] for img in self.images)

        # 加上边距和窗口框架
        window_W = total_W + 2 * self.margin
        window_H = total_H + 2 * self.margin

        # 限制最小大小
        window_W = min(max(window_W, 100), MAX_W)
        window_H = max(window_H, 100)

        self.resize(window_W, window_H)
        self.show()
        self.raise_()
        self.activateWindow()

    def clear(self):
        """清除所有图像"""
        for label in self.labels:
            label.setParent(None)  # 从布局移除
        self.labels.clear()

    def append(self, *imgs: Image.Image):
        """追加图像（不清空）"""
        for img in imgs:
            label = QLabel(self)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pixmap = QPixmap.fromImage(pil_to_qimage(img))
            label.setPixmap(pixmap)
            label.setFixedSize(int(img.size[0] * SCALE), int(img.size[1] * SCALE))
            self._layout.addWidget(label)
            self.labels.append(label)
        self._resize_to_content()

    def update(self):
        """重新计算布局和大小"""
        self._resize_to_content()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_start_position = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging and event.buttons() == Qt.MouseButton.LeftButton:
            # 移动窗口
            self.move(event.globalPosition().toPoint() - self._drag_start_position)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()


class FlowLayout(QLayout):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._item_list = []

    def __del__(self):
        item = self.takeAt(0)
        while item:
            item = self.takeAt(0)

    def addItem(self, item):
        self._item_list.append(item)

    def count(self):
        return len(self._item_list)

    def itemAt(self, index):
        if 0 <= index < len(self._item_list):
            return self._item_list[index]

        return None

    def takeAt(self, index):
        if 0 <= index < len(self._item_list):
            return self._item_list.pop(index)

        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        height = self._do_layout(QRect(0, 0, width, 0), True)
        return height

    def setGeometry(self, rect):
        super(FlowLayout, self).setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()

        for item in self._item_list:
            size = size.expandedTo(item.minimumSize())

        size += QSize(
            2 * self.contentsMargins().top(), 2 * self.contentsMargins().top()
        )
        return size

    def _do_layout(self, rect, test_only):
        x = rect.x()
        y = rect.y()
        line_height = 0
        spacing = self.spacing()

        for item in self._item_list:
            sz = item
            style = item.widget().style()
            layout_spacing_x = style.layoutSpacing(
                QSizePolicy.ControlType.PushButton,
                QSizePolicy.ControlType.PushButton,
                Qt.Orientation.Horizontal,
            )
            layout_spacing_y = style.layoutSpacing(
                QSizePolicy.ControlType.PushButton,
                QSizePolicy.ControlType.PushButton,
                Qt.Orientation.Vertical,
            )
            space_x = spacing + layout_spacing_x
            space_y = spacing + layout_spacing_y
            next_x = x + item.sizeHint().width() + space_x
            if next_x - space_x > rect.right() and line_height > 0:
                x = rect.x()
                y = y + line_height + space_y
                next_x = x + item.sizeHint().width() + space_x
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))

            x = next_x
            line_height = max(line_height, item.sizeHint().height())

        return y + line_height - rect.y()


class ClipboardWatcher(QObject):
    text = pyqtSignal(object)


if __name__ == "__main__":
    main(PARSER)
