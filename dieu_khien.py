"""Cờ dừng tải dùng chung giữa giao diện và các tiến trình tải."""
import threading

STOP = threading.Event()


class DungTai(Exception):
    """Người dùng bấm Dừng tải."""


def kiem_tra():
    if STOP.is_set():
        raise DungTai("Đã dừng theo yêu cầu")
