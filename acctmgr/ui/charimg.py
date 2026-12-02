"""캐릭터 이미지: 정사각형으로 잘라 작게 줄여 저장하고, 현황판에서 바뀐 것만 받아 보여 준다.

- encode_image: 고른 그림 → 가운데 정사각형 → SIZE px → PNG(투명 배경이 있으면) 또는 JPEG → base64
- CharImages: {캐릭터 id: 그림} 보관. fetch()는 뒤 작업 줄에서(서버 읽기), apply()는 화면 줄에서
- image_menu: 이미지 칸을 눌렀을 때의 메뉴 (파일 고르기 / 복사한 이미지 붙여넣기 / 지우기)
"""
from __future__ import annotations

import base64
import threading

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox

from ..db import RepoError

SIZE = 192           # 저장하는 크기 (가로·세로 px)
MAX_B64 = 450_000    # 이 길이를 넘으면 JPEG 품질을 낮춘다 (서버 제한 600,000)
FILTER = "이미지 (*.png *.jpg *.jpeg *.bmp *.gif *.webp)"


def square(img: QImage) -> QImage:
    """가운데를 정사각형으로 잘라 SIZE로 줄인다."""
    w, h = img.width(), img.height()
    n = min(w, h)
    img = img.copy(QRect((w - n) // 2, (h - n) // 2, n, n))
    return img.scaled(SIZE, SIZE, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def encode_image(img: QImage) -> str:
    """저장할 base64 글자. 빈 그림이면 ''."""
    if img is None or img.isNull():
        return ""
    img = square(img)
    alpha = img.hasAlphaChannel()
    for fmt, quality in (("PNG", -1), ("JPG", 90), ("JPG", 75), ("JPG", 55)) if alpha else \
            (("JPG", 90), ("JPG", 75), ("JPG", 55)):
        src = img
        if fmt == "JPG" and alpha:           # 투명한 부분은 흰 바탕으로
            src = QImage(img.size(), QImage.Format_RGB32)
            src.fill(Qt.white)
            from PySide6.QtGui import QPainter
            p = QPainter(src)
            p.drawImage(0, 0, img)
            p.end()
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        src.save(buf, fmt, quality)
        b64 = base64.b64encode(bytes(data)).decode("ascii")
        if len(b64) <= MAX_B64:
            return b64
    return b64


def decode_image(b64: str) -> QImage:
    img = QImage()
    try:
        img.loadFromData(base64.b64decode(b64))
    except (ValueError, TypeError):
        return QImage()
    return img


class CharImages:
    """현황판이 보여 줄 캐릭터 이미지 보관 (프로그램 전체에 하나)."""

    def __init__(self):
        self.hashes: dict[int, str] = {}
        self.images: dict[int, QImage] = {}
        self._pix: dict[tuple[int, int], QPixmap] = {}
        self._lock = threading.Lock()

    def fetch(self, repo):
        """뒤 작업 줄에서: 바뀐 이미지만 받아 온다. 결과는 apply()에 넘긴다."""
        if not hasattr(repo, "char_image_hashes"):
            return None
        hashes = repo.char_image_hashes()
        with self._lock:
            want = [cid for cid, h in hashes.items() if self.hashes.get(cid) != h]
        data = {cid: decode_image(b64) for cid, b64 in repo.char_images(want).items()} if want else {}
        return hashes, data

    def apply(self, res) -> bool:
        """화면 줄에서: 받아 온 결과 반영. 바뀐 게 있으면 True."""
        if not res:
            return False
        hashes, data = res
        changed = False
        with self._lock:
            for cid in [c for c in self.hashes if c not in hashes]:
                self._forget(cid)
                changed = True
            for cid, img in data.items():
                self._forget(cid)
                if not img.isNull():
                    self.images[cid] = img
                changed = True
            self.hashes = {cid: h for cid, h in hashes.items() if cid in self.images or cid in data}
        return changed

    def _forget(self, cid: int) -> None:
        self.hashes.pop(cid, None)
        self.images.pop(cid, None)
        for k in [k for k in self._pix if k[0] == cid]:
            del self._pix[k]

    def put(self, cid: int, b64: str) -> None:
        """방금 내가 넣거나 지운 이미지를 서버를 다시 읽지 않고 바로 반영."""
        with self._lock:
            self._forget(cid)
            if b64:
                import hashlib
                self.images[cid] = decode_image(b64)
                self.hashes[cid] = hashlib.md5(b64.encode()).hexdigest()

    def has(self, cid) -> bool:
        return cid in self.images

    def pixmap(self, cid, size: int) -> QPixmap | None:
        img = self.images.get(cid) if cid is not None else None
        if img is None:
            return None
        key = (cid, size)
        if key not in self._pix:
            ratio = QApplication.primaryScreen().devicePixelRatio() if QApplication.primaryScreen() else 1.0
            pm = QPixmap.fromImage(img.scaled(round(size * ratio), round(size * ratio), Qt.IgnoreAspectRatio,
                                              Qt.SmoothTransformation))
            pm.setDevicePixelRatio(ratio)
            self._pix[key] = pm
        return self._pix[key]


_images = CharImages()


def images() -> CharImages:
    return _images


def clipboard_image() -> QImage:
    """복사한 그림 (그림 파일을 복사한 경우도). 없으면 빈 그림."""
    md = QApplication.clipboard().mimeData()
    if md is None:
        return QImage()
    if md.hasImage():
        img = QImage(md.imageData())
        if not img.isNull():
            return img
    for url in md.urls() if md.hasUrls() else []:
        if url.isLocalFile():
            img = QImage(url.toLocalFile())
            if not img.isNull():
                return img
    return QImage()


def image_menu(parent, repo, char_id: int | None, what: str, on_done=None) -> QMenu:
    """이미지 칸을 눌렀을 때의 메뉴. char_id가 없으면 (캐릭터가 아직 없거나 저장 전) 안내만."""
    m = QMenu(parent)
    m.setAttribute(Qt.WA_DeleteOnClose)
    if char_id is None:
        a = m.addAction(what or "캐릭터가 없어서 이미지를 넣을 수 없어요")
        a.setEnabled(False)
        return m
    m.addSection(what)
    if not repo.me.can("can_edit_account"):
        m.addAction("계정 수정 권한이 없어서 이미지를 바꿀 수 없어요").setEnabled(False)
        return m

    def save(img: QImage) -> None:
        b64 = encode_image(img)
        if not b64:
            QMessageBox.information(parent, "이미지", "그림을 읽을 수 없어요. 다른 파일을 골라 주세요.")
            return
        _send(b64)

    def _send(b64: str) -> None:
        try:
            repo.set_char_image(char_id, b64)
        except RepoError as e:
            QMessageBox.warning(parent, "이미지 저장 안 됨", str(e))
            return
        images().put(char_id, b64)
        if on_done:
            on_done()

    def pick() -> None:
        path, _ = QFileDialog.getOpenFileName(parent, f"{what} 이미지 고르기", "", FILTER)
        if path:
            save(QImage(path))

    m.addAction("이미지 파일 고르기...", pick)
    paste = m.addAction("복사한 이미지 붙여넣기", lambda: save(clipboard_image()))
    paste.setEnabled(not clipboard_image().isNull())
    if paste.isEnabled():
        paste.setToolTip("캡처 도구나 그림판에서 복사한 그림, 또는 복사한 그림 파일")
    else:
        paste.setText("복사한 이미지 붙여넣기 (복사한 그림이 없어요)")
    clear = m.addAction("이미지 지우기", lambda: _send(""))
    clear.setEnabled(images().has(char_id))
    return m
