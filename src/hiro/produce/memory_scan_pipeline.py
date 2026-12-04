"""Read-only memory scan: pager and selection stay on the producer's hot path."""

import logging

from hiro.produce import memory_picker as mp
from hiro.produce.scan_pipeline import ScanBatch, difference, thumbnail

logger = logging.getLogger(__name__)
PAGER = (332, 511, 390, mp.DETAIL_OCR_BOTTOM)


class MemoryReads:
    def __init__(self, picker):
        self.picker = picker
        self.batch = ScanBatch()
        self.pending = {}
        self.pagers = None

    @staticmethod
    def _page(img, pagers):
        patch = thumbnail(img, PAGER, (29, 24))
        one, two = (difference(patch, ref) for ref in pagers)
        if min(one, two) > 13 or abs(one - two) < 1.25:
            return None
        return 1 if one < two else 2

    def _calibrate(self):
        frames = []
        for page in (1, 2):
            img, boxes = self.picker.to_page(page)
            if mp.detail_page(boxes) != page:
                return None
            frames.append(thumbnail(img, PAGER, (29, 24)))
        return frames if difference(*frames) >= 2.5 else None

    def capture(self, cell, meta):
        picker = self.picker
        self.pending[meta["slot"]] = (cell, meta, None)
        pagers = self.pagers
        if pagers is None:
            pagers = self.pagers = self._calibrate()
        if pagers is None:
            return
        changed, first = picker.select_checked(cell)
        picker.ensure_open(img=first)
        page = self._page(first, pagers)
        if page is None or not mp.cell_selected(first, cell):
            return
        picker.click(*(mp.PAGE_NEXT if page == 1 else mp.PAGE_PREV))
        _, second = picker._wait_change(first, mp.DETAIL_ROI)
        picker.ensure_open(img=second)
        if self._page(second, pagers) != 3 - page or not mp.cell_selected(second, cell):
            return
        a, b = (first, second) if page == 1 else (second, first)
        self.pending[meta["slot"]] = (cell, {**meta, "refreshed": changed}, self.batch.submit(self._read, a, b))

    def _read(self, a, b):
        picker = self.picker
        one, two = picker._detail_ocr(a), picker._detail_ocr(b)
        if mp.detail_page(one) != 1 or mp.detail_page(two) != 2:
            return {}
        return {
            "stats": mp.stats_with_fallback(a, one, picker.ocr),
            **mp.read_card_page(one),
            "abilities": mp.read_ability_page(two),
        }

    @staticmethod
    def _problem(record):
        if not record:
            return "detail_capture_incomplete"
        if not (record.get("card") or {}).get("card_id"):
            return "card_unread"
        if any(v is None for v in record["stats"].values()):
            return "stats_unread"
        if not record["abilities"]:
            return "abilities_unread"
        return None

    def records(self, *, drain=False):
        if drain:
            self.batch.flush()
        out = []
        for _, meta, job in self.pending.values():
            if not drain and (job is None or not job.done()):
                continue
            read = job.result() if job is not None else {}
            problem = self._problem(read)
            out.append({**read, **meta, **({"suspect": problem} if problem else {})})
        return out

    def recall(self, entries):
        bad = {r["slot"]: i for i, r in enumerate(entries) if r.get("suspect")}
        if not bad:
            return
        logger.info("回忆扫描：仅补读 %d 格", len(bad))
        for row, cells in mp.iter_rows(self.picker):
            for cell in cells:
                slot = row * 3 + cell["col"]
                if slot not in bad:
                    continue
                first, meta, _ = self.pending[slot]
                if difference(first["thumb"], cell["thumb"]) > mp.CELL_MATCH_MAX:
                    continue
                changed, _ = self.picker.select_checked(cell)
                read = self.picker.read_selected()
                if not self._problem(read):
                    entries[bad.pop(slot)] = {**read, **meta, "refreshed": changed}
            if not bad or row * 3 > max(bad):
                break
