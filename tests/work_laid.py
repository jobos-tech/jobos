"""Recordings for the tests of the requests and of the view about a day's work, beside those of the
invented Tuesday (`tests/work_case.py`)."""

from jobos import ring
from tests.work_case import ENGINE, SIZE

WORDS = ("parcels", "shelves", "returns", "labels", "drivers", "invoices", "cartons", "pallets",
         "customers", "weights")


def laid(store, job, times, head=None, still=False):
    """Have the records hold these times as recorded, `[client, from, to]` each. With a `head` their
    words are read: a window with that title is in front, and what stands in it changes with every
    minute, or never where the screen stands `still`. Without one nobody has read them yet."""
    for client, first, until in times:
        while first < until:
            end = min(until, first // ring.PERIOD * ring.PERIOD + ring.PERIOD)
            name, digest = ring.segment_name(ring.VIDEO, first), f"{first:064x}"
            store.record_segment(client, job, name, ring.VIDEO, first, 10, digest, end - 1)
            if head is not None:
                _read(store, {"client": client, "name": name, "start": first, "sha256": digest},
                      [first] if still else list(range(first, end, 60)), end, head)
            first = end


def _read(store, recording, views, end, head):
    """The words of a recording, whose pictures were taken at these moments."""
    chosen, read = [], []
    for begins, ends in zip(views, [*views[1:], end]):
        moment, last = (1000 * (one - recording["start"]) for one in (begins, ends))
        minute = 0 if len(views) == 1 else begins // 60
        said = " ".join(WORDS[(minute + place) % len(WORDS)] for place in (0, 3, 7))
        chosen.append([moment, moment, last, 1])
        read.append([moment, [_line(head, 34, 760), _line(said, 130, 320)]])
    if not store.screen_text.write(recording, ENGINE, size=SIZE, chosen=chosen, read=read):
        raise AssertionError(f"the words of {recording['name']} were not kept")


def _line(text, top, left):
    return {"text": text, "left": left, "top": top, "width": 9 * len(text), "height": 18}
