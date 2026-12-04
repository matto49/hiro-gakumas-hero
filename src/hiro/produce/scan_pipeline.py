"""A bounded recognition queue for read-only scans; only the producer can touch the device."""

from __future__ import annotations

import logging
import os
import time
from concurrent.futures import Future
from queue import Empty, Queue
from threading import Thread

import cv2
import numpy as np

logger = logging.getLogger(__name__)
BATCH_SIZE = 16
BATCH_AGE_S = 6.0
_FLUSH = object()


def enabled() -> bool:
    return os.getenv("HIRO_SCAN_PIPELINE") == "1"


class ScanBatch:
    """Start with a full batch, an expired oldest frame, or an explicit drain.

    The OCR backends still consume one image per call. Bucketing is scheduling,
    not multi-image inference. The bounded queue applies backpressure if capture outruns OCR.
    """

    def __init__(self, size=BATCH_SIZE, age=BATCH_AGE_S):
        self.size, self.age = size, age
        self.work = Queue(maxsize=size)
        self.thread = Thread(target=self._run, name="read-only-scan-ocr")

    def start(self):
        self.thread.start()
        return self

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.work.put(None)
        self.thread.join()

    def submit(self, read, *args) -> Future:
        result = Future()
        self.work.put((time.monotonic(), read, args, result))
        return result

    def _run(self):
        while (first := self.work.get()) is not None:
            if first is _FLUSH:
                continue
            deadline = first[0] + self.age
            group, end = [first], False
            while len(group) < self.size:
                try:
                    item = self.work.get(timeout=max(0, deadline - time.monotonic()))
                except Empty:
                    break
                if item is None:
                    end = True
                    break
                if item is _FLUSH:
                    break
                group.append(item)
                if time.monotonic() >= deadline:
                    break
            logger.debug("扫描识别批次：%d 项", len(group))
            for _, read, args, result in group:
                try:
                    result.set_result(read(*args))
                except Exception as exc:
                    result.set_exception(exc)
            if end:
                break

    def flush(self):
        """Start a short batch at a safe boundary where the next action needs its results."""
        self.work.put(_FLUSH)


def thumbnail(image, region, size=(72, 48)):
    x1, y1, x2, y2 = region
    crop = image[y1:y2, x1:x2]
    return cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), size).astype("float32")


def difference(a, b):
    return float(np.abs(a - b).mean())


def settled(shoot, sleep, region, *, before=None):
    """Accept the latest frame only when two samples agree; never click while waiting."""
    image = shoot()
    previous = thumbnail(image, region)
    deadline = time.monotonic() + 1.6
    while time.monotonic() < deadline:
        sleep(0.12)
        image = shoot()
        current = thumbnail(image, region)
        moved = before is None or difference(before, current) >= 2
        if moved and difference(previous, current) < 1:
            return image
        previous = current
    return None
