/* The chosen stretch of the timeline: a part of one bar with a first and a last moment. This file
   is the timeline's own, which gives it what it needs of the view (`init`). It takes the pointer
   that is dragged over a bar, draws the stretch on the bar, and has the panel under the bars and
   the keys that trim the stretch or take it back.

   A stretch names its pairings: those of its computer that recorded in it. Every request about it
   asks for these, so that all that the page shows of it is of one computer. It is one minute long
   at the least, and lies in the range that is shown where it is chosen on the page. One that an
   address names may reach past the end of the range, as a call over midnight does. The bar shows
   the part of it that lies in the range, and all else is of the whole. */

import { byId, drawn, empty, put } from "./common.js";
import { minute } from "./clock.js";

const MINUTE = 60;

/* No stretch is longer than this many seconds, which are the longest day on which the clock is put
   back by an hour. */
const MOST = 25 * 3600;

/* A press on a bar that moves by fewer pixels than these is a click. */
const MOVES = 4;

/* The buttons that trim the stretch: which end each moves, and which way. And the keys that do the
   same. */
const TRIMS = {
  "begin-back": ["from", -1], "begin-on": ["from", 1], "end-back": ["to", -1], "end-on": ["to", 1]
};
const KEYS = { "[": "begin-back", "]": "begin-on", "{": "end-back", "}": "end-on" };

/* What the timeline gives this file (`init`). */
let view = null;

const state = {
  chosen: null,         /* the stretch, as `{ clients, from, to }`, or null. It is replaced and
                           never changed */
  first: 0,             /* where it began and ended when it was chosen. It can grow as far again,
                           also where the range ends before that */
  last: 0,
  press: null,          /* the press on a bar that can become a drag: its bar and pointer, where it
                           began, and the stretch that it marks once it is a drag */
  dragged: false,       /* whether a drag has just ended, whose click is none */
  band: [],             /* what is drawn of the stretch */
  meetings: []          /* the meetings in the panel */
};

/* `given` has the object `page` of the entry module, and of the view:

   range()               the first moment that is shown and the first one behind it
   row(client)           the bar of a pairing as `{ client, bar, drawing, now }`, or nothing
   name(client)          what its computer is called
   recorded(client, from, to)   the pairings of that bar that recorded between two moments
   meetings(stretch)     the meetings of the bar that overlap a stretch
   entry(meeting, pressed)      a button that says of a meeting what the list says of it
   hear(meeting, stretch)       show the transcript of a meeting of the stretch
   changed()             another stretch is chosen, or a drag marks another time */
export function init(given) {
  view = given;
  byId("close").addEventListener("click", close);
  Object.keys(TRIMS).forEach(function (name) {
    byId(name).addEventListener("click", function () {
      trim(name);
    });
  });
}

/* The stretch that is chosen, as `{ clients, from, to }`, or null. */
export function chosen() {
  return state.chosen;
}

/* The address */

/* The stretch that the words of an address name. Null where they name none, one that ends before it
   begins, or one that is longer than a stretch can be. */
export function read(words) {
  const [from, to] = [words.from, words.to].map(function (text) {
    return /^\d{1,12}$/.test(text || "") ? Number(text) : NaN;
  });
  return words.clients && from < to && to - from <= MOST
    ? { clients: words.clients.split(","), from: from, to: to } : null;
}

/* The words of the address for a stretch, or for none. */
export function words(stretch) {
  return stretch ? { from: stretch.from, to: stretch.to, clients: stretch.clients.join(",") } : {};
}

/* Whether a stretch is the chosen one. */
export function same(stretch) {
  return JSON.stringify(stretch) === JSON.stringify(state.chosen);
}

/* Choosing */

/* Choose a stretch, or none (null). */
export function choose(stretch) {
  state.chosen = stretch;
  state.first = stretch ? stretch.from : 0;
  state.last = stretch ? stretch.to : 0;
  changed();
}

/* Choose the stretch that an address names, if there is a bar for it. The pairings that are not of
   that bar are passed over. */
export function open(stretch) {
  const row = stretch.clients.map(view.row).filter(Boolean)[0];
  if (row) {
    choose({ clients: stretch.clients.filter(function (client) {
      return view.row(client) === row;
    }), from: stretch.from, to: stretch.to });
  }
}

/* Choose a stretch of a bar on the page, which lies in the range that is shown. */
export function pick(client, from, to) {
  choose(within(client, from, to));
}

function within(client, from, to) {
  const range = view.range();
  const first = Math.max(range.first, Math.min(from, range.last - MINUTE));
  const last = Math.min(range.last, first + MOST, Math.max(to, first + MINUTE));
  return { clients: view.recorded(client, first, last), from: first, to: last };
}

function changed() {
  refresh();
  view.changed();
}

/* No stretch is chosen any more, and no press on a bar counts. Another day is to be shown, or
   another view, and what the address says then the caller knows. */
export function quiet() {
  state.chosen = null;
  state.press = null;
  refresh();
}

/* Take the stretch back. Where the keyboard's place is in its panel it goes to its bar. */
function close() {
  const row = view.row(state.chosen.clients[0]);
  const inside = byId("stretch").contains(document.activeElement);
  choose(null);
  if (inside) {
    (row ? row.bar : byId("title")).focus({ preventScroll: true });
  }
}

/* The stretch with one of its ends a minute earlier or later. Null where that end can go no
   further: to less than a minute from the other, to more than a stretch can have, or out of the
   range. */
function trimmed(name) {
  const [end, way] = TRIMS[name];
  const { clients, from, to } = state.chosen;
  const range = view.range();
  const first = Math.max(Math.min(range.first, state.first), to - MOST);
  const last = Math.min(Math.max(range.last, state.last), from + MOST);
  const by = way * MINUTE;
  const begins = end === "from" ? Math.max(first, Math.min(to - MINUTE, from + by)) : from;
  const ends = end === "to" ? Math.min(last, Math.max(from + MINUTE, to + by)) : to;
  return (begins - from + ends - to) * way > 0
    ? { clients: view.recorded(clients[0], begins, ends), from: begins, to: ends } : null;
}

function trim(name) {
  const stretch = trimmed(name);
  if (stretch) {
    state.chosen = stretch;
    changed();
  }
}

/* The keys of a stretch. Without one they are the browser's. */
export function keyed(event) {
  const name = KEYS[event.key];
  if (!state.chosen || !name && event.key !== "Escape") {
    return;
  }
  event.preventDefault();
  if (name) {
    trim(name);
  } else {
    close();
  }
}

/* Dragging over a bar */

/* The moment that a bar shows at a place in the window. Beside the bar it lies beside the range. */
function momentAt(row, x) {
  const range = view.range();
  const box = row.drawing.getBoundingClientRect();
  return range.first + (x - box.left) * (range.last - range.first) / box.width;
}

/* What a drag from one place to another marks: from the full minute before the first moment under
   it to the full minute after the last one. */
function between(row, one, other) {
  const first = momentAt(row, Math.min(one, other));
  const last = momentAt(row, Math.max(one, other));
  return within(row.client, Math.floor(first / MINUTE) * MINUTE, Math.ceil(last / MINUTE) * MINUTE);
}

/* Have a bar take a pointer that is dragged over it. A drag has the pointer to its end, also beside
   the bar. A press that leaves the bar before it is a drag is none, nor is one that the browser
   takes away because the finger scrolls the page, or one of whose end the page was not told. */
export function draggable(row) {
  const bar = row.bar;
  function gone() {
    state.press = null;
    changed();
  }
  bar.addEventListener("pointerdown", function (event) {
    if (event.isPrimary) {
      state.press = { row: row, pointer: event.pointerId, x: event.clientX, marks: null };
    }
  });
  bar.addEventListener("pointermove", function (event) {
    const press = state.press;
    if (!press || press.pointer !== event.pointerId || event.buttons !== 1 ||
        !press.marks && Math.abs(event.clientX - press.x) < MOVES) {
      return;
    }
    if (!press.marks) {
      bar.setPointerCapture(event.pointerId);
    }
    press.marks = between(row, press.x, event.clientX);
    band();
  });
  bar.addEventListener("pointerleave", function () {
    if (state.press && !state.press.marks) {
      state.press = null;
    }
  });
  bar.addEventListener("pointercancel", gone);
  bar.addEventListener("pointerup", function (event) {
    const press = state.press;
    if (!press || press.pointer !== event.pointerId) {
      return;
    }
    state.press = null;
    if (press.marks) {
      state.dragged = true;
      setTimeout(function () { state.dragged = false; });
      choose(press.marks);
      byId("stretch").scrollIntoView({ block: "nearest" });
    }
  });
  /* The browser makes a click of every press, also of one that was a drag. */
  bar.addEventListener("click", function (event) {
    if (state.dragged) {
      event.stopImmediatePropagation();
    }
  }, true);
}

/* The stretch that a drag marks while it lasts, or null. */
export function dragging() {
  return state.press && state.press.marks;
}

/* Showing */

/* From when to when a stretch lasts. */
export function ends(stretch) {
  return minute(stretch.from) + " to " + minute(stretch.to);
}

/* How long a stretch is, in words. */
function long(stretch) {
  const minutes = Math.max(1, Math.round((stretch.to - stretch.from) / MINUTE));
  return [[Math.floor(minutes / 60), "hour"], [minutes % 60, "minute"]].filter(function (one) {
    return one[0];
  }).map(function (one) {
    return one[0] + " " + one[1] + (one[0] > 1 ? "s" : "");
  }).join(" ");
}

/* Show the stretch anew: in its panel and on its bar. The timeline calls this when it has drawn the
   bars anew. The keyboard's place stays, also on a meeting in the panel. */
export function refresh() {
  const stretch = state.chosen;
  const list = byId("within");
  const place = state.meetings.filter(function (one) {
    return one.within === document.activeElement;
  })[0];
  byId("stretch").hidden = !stretch;
  empty(list);
  state.meetings = stretch ? view.meetings(stretch) : [];
  state.meetings.forEach(function (meeting) {
    meeting.within = view.entry(meeting, function () {
      return view.hear(meeting, stretch);
    });
    list.appendChild(document.createElement("li")).appendChild(meeting.within);
    if (place && place.id === meeting.id) {
      meeting.within.focus({ preventScroll: true });
    }
  });
  if (stretch) {
    put(byId("stretched"),
      view.name(stretch.clients[0]) + ", " + ends(stretch) + ", " + long(stretch));
    Object.keys(TRIMS).forEach(function (name) {
      byId(name).setAttribute("aria-disabled", String(!trimmed(name)));
    });
  }
  band();
  /* The panel stands above the picture. */
  view.page.player.fit();
}

/* Draw the stretch on its bar, or what a drag marks. A line stands at each end that lies in the
   range. */
function band() {
  state.band.forEach(function (one) {
    one.remove();
  });
  state.band = [];
  const stretch = dragging() || state.chosen;
  const row = stretch && view.row(stretch.clients[0]);
  const { first, last } = view.range();
  if (!row || stretch.to <= first || stretch.from >= last) {
    return;
  }
  const from = Math.max(stretch.from, first) - first;
  const lies = drawn("rect", "band", { x: from, y: 0,
    width: Math.min(stretch.to, last) - first - from, height: 12 });
  row.drawing.prepend(lies);
  state.band = [stretch.from, stretch.to].filter(function (at) {
    return at >= first && at <= last;
  }).map(function (at) {
    const line = drawn("line", "edge", { x1: at - first, x2: at - first, y1: 0, y2: 12 });
    row.drawing.insertBefore(line, row.now);
    return line;
  }).concat(lies);
}
