"""An invented hour of one screen, for the tests of the text that `jobos.server.digest` makes.

`asked()` gives the hour in the form that `digest.tell` takes: the 135 pictures of the computer
`studio` that were read between 14:00 and 15:00 UTC on 2026-03-14, with their lines. What stood on
the screen:

    14:00  a text that is written, some words at a time
    14:12  a mail
    14:16  a table that is scrolled, by four rows every half a minute
    14:24  the mail again, with a reply that is typed
    14:26  nothing that was recorded
    14:31  a call in which three slides are shown
    14:50  a search and the two pages that it led to
    14:52  the text again, which gets two more sentences

A panel with a clock stands above all of it. `text_digest_hour_whole.txt` beside this file is the
text of the hour.
"""

from pathlib import Path

from jobos import ring

START = 1773496800  # 2026-03-14 14:00:00 UTC
CLIENT = "c_9f2ab01c77de"

# The pictures, those of one recording in a row: when each was taken and, after a hyphen, how long
# before that its stretch began, which ends where the next one begins. After the colon, the end of
# the last one. All in seconds, and the moments from 14:00 on.
RECORDINGS = """
5 50 70 90 110 125-5 150-15 170-10 190 210 230 250 270 290 :300
300 310-5 330-10 350-10 370 390 410 430 450 470 490-10 510-10 530-10 550 570 590 :600
600 610 630 650 670-10 685-5 720 :900
900 960 990 1020 1050 1080 1110 1140 1170 :1200
1200 1230 1260 1290 1320 1350 1380 1410 1440 1475-25 1480 :1500
1500 :1560
1860 1890-25 1920-25 1950-25 1980-25 2010-25 2040-25 2070-25 2095-20 :2100
2100 2130-25 2160-25 2190-25 2220-25 2250-25 2280-25 2310-25 2340-25 2370-25 2395-20 :2400
2400 2430-25 2460-25 2490-25 2520-25 2550-25 2580-25 2610-25 2640-25 2670-25 2695-20 :2700
2700 2730-25 2760-25 2790-25 2820-25 2850-25 2880-25 2910-25 2940-25 2970-25 2995-20 :3000
3000 3030 3090 3120 3135 3145 3160 3170 3180 3195 3205 3220 3230 3240 3255 3265 3280 3290 :3300
3300 3315 3325 3340 3350 3360 3375 3385 3400 3410 3420 3435 3445 3460 3470 3480 3495 :3600
"""

MENU = "File Edit View Insert Format Tools Window Help"

WRITTEN = """\
North shelves count
The count of the north shelves began on Monday and ended two days later than planned.
Most of the delay came from the third aisle, where the labels of two deliveries were swapped.
All 214 pallets are counted now. Seven of them are not in the ledger and stand in row C.
The ledger of the week is intake_ledger_07.csv and its sum is 35,582.99 without the seven.
Next steps
Ask Globex for the delivery notes of QF-20817 and QF-20822 before Thursday.
Move the labels of the third aisle back and photograph each of them once.
"""
ADDED = """\
Agreed in the planning call: the seven pallets are booked as found stock on Friday.
The south shelves are counted from the 23rd on, by two people and not by one.
"""

MAIL = """\
From the warehouse of Globex, to user@example.com, 13:41
Thank you for the numbers. Two pallets of QF-20817 went out on the wrong day,
so your count is right and our note is wrong. A corrected note follows on Tuesday.
Could you send us the photographs of the labels in the third aisle?
"""
REPLY = "The photographs follow today. Please number the corrected note QF-20817-B."

SLIDES = (
    ("Weekly planning", "Open points", "Seven pallets in row C", "Photographs of the third aisle"),
    ("Found stock", "Seven pallets are booked on Friday",
     "The ledger gets a line of its own for them"),
    ("South shelves", "Counted from the 23rd on", "Two people, three days"))

PAGES = (
    ("found stock booking rules - Search", "Booking found stock: a short guide",
     "When a pallet is found that no delivery note names", "Questions about found stock"),
    ("Booking found stock: a short guide - Browser", "Booking found stock: a short guide",
     "Book the pallet with the date on which it was found and not with that of the delivery.",
     "Keep the photograph of its label with the line."),
    ("Pallet label sizes - Browser", "Pallet label sizes",
     "A label of 105 by 148 millimeters is read from four meters."))

LEDGER = """\
QF-20800 2026-03-06 A7 11 149.1 9,096.46 not checked
QF-20801 2026-03-01 C4 1 188.6 7,071.30 north team
QF-20802 2026-03-09 B1 10 226.3 1,590.74 south team
QF-20803 2026-03-01 A1 9 236.4 7,147.69 north team
QF-20804 2026-03-10 B9 11 285.1 4,381.12 not checked
QF-20805 2026-03-12 A1 10 310.7 9,437.99 south team
QF-20806 2026-03-08 C8 6 406.3 3,715.99 north team
QF-20807 2026-03-02 C5 9 606.5 8,294.77 north team
QF-20808 2026-03-02 C7 3 875.5 3,955.62 south team
QF-20809 2026-03-01 C2 9 686.5 6,711.44 not checked
QF-20810 2026-03-08 C8 2 195.4 8,713.85 north team
QF-20811 2026-03-01 C5 11 691.7 5,733.49 not checked
QF-20812 2026-03-06 A8 6 272.9 2,505.07 north team
QF-20813 2026-03-13 B3 12 353.6 7,938.63 north team
QF-20814 2026-03-03 B7 9 384.2 7,884.70 south team
QF-20815 2026-03-12 B6 11 489.3 3,084.22 north team
QF-20816 2026-03-04 C4 1 596.9 3,269.36 north team
QF-20817 2026-03-03 B9 6 724.9 6,975.16 not checked
QF-20818 2026-03-09 C1 8 898.8 7,407.51 south team
QF-20819 2026-03-02 B7 1 295.1 4,451.20 north team
QF-20820 2026-03-06 C1 2 100.9 3,549.12 south team
QF-20821 2026-03-10 A2 4 728.6 3,649.32 south team
QF-20822 2026-03-10 B8 2 218.7 8,491.61 south team
QF-20823 2026-03-02 A2 12 450.4 8,848.88 north team
QF-20824 2026-03-09 A4 9 470.2 9,936.03 not checked
QF-20825 2026-03-05 C2 12 367.8 6,930.21 south team
QF-20826 2026-03-13 A9 9 897.8 6,651.28 not checked
QF-20827 2026-03-13 A4 7 857.3 4,530.63 south team
QF-20828 2026-03-12 A1 5 583.4 4,709.77 south team
QF-20829 2026-03-08 C6 6 182.3 2,232.60 north team
QF-20830 2026-03-06 A8 10 724.0 8,931.83 south team
QF-20831 2026-03-13 C2 11 222.6 4,489.22 south team
QF-20832 2026-03-13 C6 2 839.6 8,411.95 north team
QF-20833 2026-03-12 A3 3 128.2 8,825.83 north team
QF-20834 2026-03-10 C8 11 458.2 9,561.16 north team
QF-20835 2026-03-01 C2 9 867.2 7,892.24 north team
QF-20836 2026-03-01 B4 5 613.3 6,265.69 south team
QF-20837 2026-03-03 A6 8 778.9 9,430.64 north team
QF-20838 2026-03-09 A9 9 119.7 3,623.00 north team
QF-20839 2026-03-03 A8 10 842.1 9,063.41 not checked
QF-20840 2026-03-09 C9 8 895.1 9,058.31 north team
QF-20841 2026-03-05 A2 9 563.8 1,778.08 south team
QF-20842 2026-03-06 C9 10 624.3 5,463.65 not checked
QF-20843 2026-03-13 B9 4 815.8 5,944.71 north team
QF-20844 2026-03-08 A7 2 501.7 6,074.85 north team
QF-20845 2026-03-07 A4 11 410.1 3,962.91 not checked
QF-20846 2026-03-11 B3 5 240.7 4,764.12 south team
QF-20847 2026-03-08 A4 3 823.6 9,413.43 south team
QF-20848 2026-03-04 B6 2 839.5 1,346.70 south team
QF-20849 2026-03-08 C1 7 439.8 5,524.08 north team
QF-20850 2026-03-13 A2 2 371.4 1,927.99 north team
QF-20851 2026-03-05 A7 11 364.6 3,549.65 not checked
QF-20852 2026-03-08 C6 2 385.0 3,435.09 south team
QF-20853 2026-03-01 C2 5 185.9 4,068.33 north team
QF-20854 2026-03-08 A6 9 527.4 3,044.67 not checked
QF-20855 2026-03-04 A3 5 151.2 4,954.39 not checked
QF-20856 2026-03-05 C4 5 556.8 3,277.44 north team
QF-20857 2026-03-05 A1 1 850.8 9,194.65 south team
QF-20858 2026-03-04 B2 11 765.6 8,559.50 not checked
QF-20859 2026-03-05 C4 4 450.3 3,414.44 north team
QF-20860 2026-03-03 A2 11 858.4 7,167.07 north team
QF-20861 2026-03-11 B9 11 388.9 4,709.37 north team
QF-20862 2026-03-08 A3 5 556.0 5,372.42 not checked
QF-20863 2026-03-06 A1 5 323.5 3,001.42 south team
QF-20864 2026-03-02 B5 9 771.3 4,516.99 north team
QF-20865 2026-03-02 B2 3 509.9 1,403.02 south team
QF-20866 2026-03-05 C4 2 699.8 3,673.91 not checked
QF-20867 2026-03-07 B8 3 390.9 3,044.91 not checked
QF-20868 2026-03-11 B9 3 636.8 1,846.87 not checked
QF-20869 2026-03-13 C4 2 131.0 3,652.46 north team
QF-20870 2026-03-07 B9 1 742.0 9,697.31 south team
QF-20871 2026-03-05 A8 2 866.8 9,094.84 not checked
QF-20872 2026-03-02 C8 5 176.4 4,746.96 north team
QF-20873 2026-03-04 C8 8 491.1 8,932.87 south team
QF-20874 2026-03-13 A4 2 714.2 6,260.83 not checked
QF-20875 2026-03-12 B3 1 593.0 8,275.86 north team
QF-20876 2026-03-12 A8 5 825.8 5,475.59 south team
QF-20877 2026-03-13 A9 4 419.1 8,017.37 south team
QF-20878 2026-03-02 C8 5 496.3 4,076.74 north team
QF-20879 2026-03-03 C9 5 468.2 9,286.14 not checked
QF-20880 2026-03-06 A8 8 503.0 3,003.62 not checked
QF-20881 2026-03-08 B5 12 244.6 6,385.40 north team
QF-20882 2026-03-06 A6 6 507.1 4,730.01 not checked
QF-20883 2026-03-05 B6 2 502.6 2,369.54 south team
QF-20884 2026-03-01 B2 1 777.4 3,255.34 south team
QF-20885 2026-03-09 B4 6 538.0 7,935.70 not checked
QF-20886 2026-03-04 C2 1 849.6 8,629.96 north team
QF-20887 2026-03-11 B8 1 663.2 3,483.53 south team
"""


def _line(left: int, top: int, text: str, height: int = 18, letter: int = 9) -> dict:
    return {"text": text, "left": left, "top": top, "width": letter * len(text), "height": height}


def _menu() -> list[dict]:
    return [_line(20 + 70 * place, 60, word) for place, word in enumerate(MENU.split())]


def _text(words: int) -> list[dict]:
    """The window of the text when it has so many words."""
    lines = [_line(760, 34, "north-shelves-count.md - Notes"), *_menu(), _line(20, 120, "Today"),
             _line(20, 150, "Open points"), _line(20, 180, "Suppliers"), _line(20, 210, "Archive")]
    left = words
    for place, sentence in enumerate((WRITTEN + ADDED).splitlines()):
        said = sentence.split()
        if left > 0:
            lines.append(_line(320, 130 + 60 * place, " ".join(said[:left]),
                               30 if len(said) < 4 else 18))
        left -= len(said)
    return [*lines, _line(20, 1050, f"{words} words, 1 of 2 pages")]


def _mail(words: int) -> list[dict]:
    """The window of the mail when the reply has so many words."""
    lines = [_line(840, 34, "Mail - user@example.com")]
    lines += [_line(20, 90 + 30 * place, name) for place, name in enumerate(
        ("Inbox 12", "Drafts 1", "Sent", "Archive", "Compose"))]
    lines.append(_line(260, 90, "Re: Count of the north shelves", 26))
    lines += [_line(260, top, said) for top, said in zip((130, 190, 216, 242), MAIL.splitlines())]
    lines += [_line(260, 300, "Reply"), _line(330, 300, "Forward")]
    if words:
        lines.append(_line(260, 360, " ".join(REPLY.split()[:words])))
    return lines


def _table(first: int) -> list[dict]:
    """The window of the ledger when so many of its rows are scrolled out of sight."""
    lines = [_line(780, 34, "intake_ledger_07.csv - Table"), *_menu()]
    head = ["Delivery", "Date", "Shelf", "Pallets", "Weight", "Sum", "Checked by"]
    rows = [head, *(row.split(" ", 6) for row in LEDGER.splitlines()[first:first + 28])]
    for place, cells in enumerate(rows):
        lines += [_line(60 + 190 * column, 98 + 32 * place if place else 100, cell)
                  for column, cell in enumerate(cells)]
    return [*lines, _line(20, 1050, f"Row {first + 1} of 90")]


def _call(slide: int) -> list[dict]:
    """The window of the call while this slide is shown."""
    return [_line(820, 34, "Weekly planning - Call"), _line(60, 1010, "Mute"),
            _line(160, 1010, "Camera"), _line(270, 1010, "Share"), _line(380, 1010, "Leave"),
            _line(1700, 90, "4 people"),
            *(_line(420, 300 + 90 * place, said, 34 if place else 48, 20)
              for place, said in enumerate(SLIDES[slide]))]


def _page(number: int) -> list[dict]:
    """The window of the browser with this one of the pages."""
    title, *said = PAGES[number]
    return [_line(700, 34, title), _line(200, 64, f"https://example.com/stock/{number}"),
            *(_line(300, 160 + 50 * place, words, 18 if place else 28)
              for place, words in enumerate(said))]


def _screen(at: int) -> list[dict]:
    """The lines on the screen, so many seconds after 14:00."""
    written = len(WRITTEN.split())
    if at < 720:
        # In two of three minutes the words come three at a time.
        words = min(written, max(0, at - 30) * 3 // 20)
        shown = _text(words - words % 3 if at % 180 < 120 else words)
    elif at < 960:
        shown = _mail(0)
    elif at < 1440:
        shown = _table(min(60, (at - 960) // 30 * 4))
    elif at < 1560:
        shown = _mail((at - 1440) * 4 // 15)
    elif at < 3000:
        shown = _call(0 if at < 2220 else 1 if at < 2640 else 2)
    elif at < 3120:
        shown = _page(0 if at < 3030 else 1 if at < 3090 else 2)
    else:
        shown = _text(written + min(len(ADDED.split()), (at - 3120) // 12))
    return [_line(12, 4, "Activities"), _line(900, 4, f"Sat 14 Mar 14:{at // 60:02}"), *shown]


def pictures() -> list[dict]:
    """The pictures of the hour, in the order of time."""
    made = []
    for recording in RECORDINGS.split("\n")[1:-1]:
        taken, ends = recording.split(":")
        moments = [[int(number) for number in f"{one}-0".split("-")[:2]] for one in taken.split()]
        period = START + moments[0][0] // ring.PERIOD * ring.PERIOD
        name = ring.segment_name(ring.VIDEO, period)
        stretches = [at - before for at, before in moments] + [int(ends)]
        made += [{"recording": [CLIENT, name], "at": float(START + at),
                  "from": float(START + first), "to": float(START + last), "lines": _screen(at)}
                 for (at, _), first, last in zip(moments, stretches, stretches[1:])]
    return made


def met(identifier: str, first: float, last: float, transcript: str = "ready") -> dict:
    """A meeting as `digest.tell` is given it. It lasted for all of the time of its recordings."""
    return {"id": identifier, "start": first, "end": last, "began": first, "ended": last,
            "transcript": transcript}


def asked() -> dict:
    """The hour as `digest.tell` is asked about it."""
    return {"start": START, "end": START + 3600, "now": START + 3600.0, "offset": 0,
            "computers": [{
                "client": CLIENT, "name": "studio",
                "recorded": [[START + 5, START + 1560], [START + 1860, START + 3600]],
                "deleted": [], "unread": [], "failed": [], "pictures": pictures(),
                "meetings": [met("20260314T1431-9f2a", START + 1860, START + 3000)]}]}


def text(name: str) -> str:
    """What `tell` says of the hour: `whole` in the room of a whole answer."""
    path = Path(__file__).with_name(f"text_digest_hour_{name}.txt")
    return path.read_text(encoding="utf-8").removesuffix("\n")
