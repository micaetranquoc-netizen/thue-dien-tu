"""Cờ dừng tải dùng chung giữa giao diện và các tiến trình tải."""
import threading

STOP = threading.Event()


class DungTai(Exception):
    """Người dùng bấm Dừng tải."""


def kiem_tra():
    if STOP.is_set():
        raise DungTai("Đã dừng theo yêu cầu")


# Tiến độ hiển thị trên thanh %: phần việc hiện tại (0..1) + mô tả
PROG = {"sub": 0.0, "text": ""}


def tien_do(frac, text=None):
    PROG["sub"] = max(0.0, min(1.0, float(frac)))
    if text is not None:
        PROG["text"] = text
