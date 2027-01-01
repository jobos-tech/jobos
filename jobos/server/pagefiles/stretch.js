/* The chosen stretch of the timeline: a part of one bar with a first and a last moment. This file
   is the timeline's own, which gives it what it needs of the view (`init`). It takes the pointer
   that is dragged over a bar and the times that are typed above the bars, draws the stretch on its
   bar, and has the panel under the bars, with six pictures of the stretch, a link to the search of
   it and the button that asks for a file of it (`downloads.js`), and the keys that trim the stretch
   or take it back. And it has the stretch watched from its first to its last moment.

   A stretch names its pairings: those of its computer that recorded in it. Every request about it
   asks for these, so that all that the page shows of it is of one computer. It is one minute long
   at the least, and lies in the range that is shown where it is chosen on the page. One that an
   address names may reach past the end of the range, as a call over midnight does. The bar shows
   the part of it that lies in the range, and all else is of the whole. */

import {
  SAYS, Trouble, byId, drawn, empty, fetching, joined, make, pressed, put, reveal, sentence
} from "./common.js";
import * as clock from "./clock.js";
import * as downloads from "./downloads.js";
import * as front from "./front.js";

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

/* The two fields above the bars, by the end of the stretch that each is for. */
const ENDS = ["from", "to"];

/* How many pictures the panel has of the stretch, and how wide each is, in its own pixels. */
const PICTURES = 6;
const WIDE = 320;

/* A stretch that is trimmed is another one with every press of a key, and each picture is cut by a
   program that the server starts. So the pictures are asked for once the stretch has rested for
   this many milliseconds, and this many of them at a time. */
const REST = 500;
const AT_ONCE = 2;

/* What a computer records is on the server after this many seconds at the latest, if it records. */
const COMES = 600;

/* Why there is no picture, by the server's word for it. For any other word its sentence stands
   there. */
const WHY = { no_picture: "no recording", not_kept: "no longer kept" };

/* A recorder begins another file where the clock passes a multiple of this many seconds. A file of
   which nobody said when it ended is taken to reach that moment, as on the timeline. */
const PERIOD = 300;

/* What is said of a time that has no picture to play, by the server's word for why: what stands
   before its two ends, and what stands behind them. */
const PASSES = {
  nothing: ["There is no recording from ", "."],
  sound: ["From ", " there is sound and no picture, which is not played here."],
  not_kept: ["The picture from ", " is no longer kept."],
  deleted: ["The recording from ", " was deleted by a person."]
};

/* What the timeline gives this file (`init`). */
let view = null;

const state = {
  chosen: null,         /* the stretch, as `{ clients, from, to }`, or null. It is replaced and
                           never changed */
  first: 0,             /* where it began and ended when it was chosen. It can grow as far again,
                           also where the range ends before that */
  last: 0,
  held: false,          /* whether something was recorded in it then */
  press: null,          /* the press on a bar that can become a drag: its bar and pointer, where it
                           began, and the stretch that it marks once it is a drag */
  dragged: false,       /* whether a drag has just ended, whose click is none */
  typed: { from: null, to: null },   /* the moments that the two fields say, where they are known */
  band: [],             /* what is drawn of the stretch */
  meetings: [],         /* the meetings in the panel */
  search: null,         /* the link in the panel to the search of the stretch */
  download: null,       /* the button that asks for a file of it. A page that only reads has none */
  frames: [],           /* the places of the pictures: the button, the picture or the word in its
                           place, and which of the two that is, the time under it, and the moment
                           that it is of */
  asks: new AbortController(),   /* what gives up the requests for them */
  watched: null         /* while the stretch is watched, how far that has come (`begun`) */
};

/* `given` has the object `page` of the entry module, and of the view:

   range()               the first moment that is shown and the first one behind it
   row(client)           the bar of a pairing as `{ client, bar, drawing, now }`, or nothing
   client()              the pairing by whose bar a stretch goes where none is chosen, or nothing
   name(client)          what its computer is called
   recorded(client, from, to)   the pairings of that bar that recorded between two moments
   held(client, from, to)       whether anything was recorded there, or without `to` at a moment
   meetings(stretch)     the meetings of the bar that overlap a stretch
   entry(meeting, pressed)      a button that says of a meeting what the list says of it
   hear(meeting, stretch)       show the transcript of a meeting of the stretch
   look(client, at)      choose a moment of a bar
   still(calm)           show the picture of the chosen moment in the place of a recording. With
                         `calm` nobody has asked for that, and the page does not move
   turn()                have the screen for what is watched. Gives the signal that ends the
                         requests for it once something else is to be there
   moved(client, at)     the player has come to that second of a recording of the pairing
   changed()             another stretch is chosen, or a drag marks another time */
export function init(given) {
  view = given;
  byId("close").addEventListener("click", close);
  byId("watch").addEventListener("click", toggled);
  ENDS.forEach(function (end) {
    byId(end).addEventListener("change", function () {
      typed(end);
    });
  });
  Object.keys(TRIMS).forEach(function (name) {
    byId(name).addEventListener("click", function () {
      trim(name);
    });
  });
  state.frames = Array.from({ length: PICTURES }, function () {
    const one = { button: make("button", ""), place: make("span", "place"),
                  when: make("span", "when"), at: 0, has: false };
    one.button.type = "button";
    joined(one.button, [one.place, one.when]);
    one.button.addEventListener("click", function () {
      view.look(state.chosen.clients[0], one.at);
    });
    byId("pictures").appendChild(make("li")).appendChild(one.button);
    return one;
  });
  state.search = make("a");
  byId("watch").after(" ", state.search);
  byId("key-d").hidden = !view.page.changes();
  if (view.page.changes()) {
    state.download = pressed("", asked);
    state.download.id = "download";
    byId("watch").after(" ", state.download);
  }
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
function choose(stretch) {
  state.first = stretch ? stretch.from : 0;
  state.last = stretch ? stretch.to : 0;
  become(stretch);
  view.changed();
}

/* What is watched is one stretch, and ends with it. */
function become(stretch) {
  const watched = state.watched;
  state.chosen = stretch;
  state.held = stretch !== null && view.held(stretch.clients[0], stretch.from, stretch.to);
  downloads.chosen(stretch);
  if (watched) {
    unwatched();
    view.still();
  }
  written();
  pictured();
  refresh();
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
  return between(client, Math.max(range.first, Math.min(from, range.last - MINUTE)),
    Math.min(range.last, to));
}

/* The stretch of a bar between two moments: a minute long at the least, and as long as one can be
   at the most. */
function between(client, from, to) {
  const last = Math.min(from + MOST, Math.max(to, from + MINUTE));
  return { clients: view.recorded(client, from, last), from: from, to: last };
}

/* No stretch is chosen any more, and no press on a bar counts. Another day is to be shown, or
   another view, and what the address says then the caller knows. */
export function quiet() {
  state.press = null;
  become(null);
}

/* Something was deleted. The stretch is taken back where nothing is left of what was recorded in
   it, but not one in which nothing was before: a person can choose any time. Of another one those
   pictures go, and the file that is watched, that no recording has any more. What is left is let
   be, and not asked for again. */
export function gone() {
  const stretch = state.chosen;
  if (!stretch) {
    return;
  }
  const client = stretch.clients[0];
  const all = state.held && !view.held(client, stretch.from, stretch.to);
  const file = state.watched && state.watched.here;
  if (file && !view.held(file.client, file.start)) {
    unwatched();
    view.still(true);
  }
  if (all) {
    close();
    return;
  }
  filled(state.frames.filter(function (one) {
    return one.has && !view.held(client, one.at);
  }), stretch.clients, state.asks.signal);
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
    become(stretch);
    view.changed();
  }
}

/* Ask what a file of the stretch would hold, before it is built. Where the picture cannot be cut
   near its beginning, the person can have it begin at another moment, which need be no full
   minute. */
function asked() {
  return downloads.ask(state.chosen, state.download, function (from) {
    const { clients, to } = state.chosen;
    choose({ clients: view.recorded(clients[0], from, to), from: from, to: to });
    return asked();
  });
}

/* The keys of a stretch. Without one they are the browser's. One that is held down trims on, and
   does nothing else a second time. Escape goes back by one step: it takes back the question about a
   file, or stops the watching, or takes the stretch back. */
export function keyed(event) {
  const name = KEYS[event.key];
  const asks = event.key === "d" && state.download;
  if (!state.chosen || !name && !asks && event.key !== "w" && event.key !== "Escape") {
    return null;
  }
  event.preventDefault();
  if (name) {
    trim(name);
  } else if (event.repeat || event.key === "Escape" && downloads.dropped()) {
    return null;
  } else if (asks) {
    state.download.focus({ preventScroll: true });
    return asked();
  } else if (state.watched || event.key === "w") {
    toggled();
  } else {
    close();
  }
  return null;
}

/* The two fields */

/* Write the two ends of the stretch into the fields, or nothing where none is chosen. A field that
   has the time already is left alone, because somebody can be typing in it. */
function written() {
  ENDS.forEach(function (end) {
    const text = state.chosen ? clock.wall(state.chosen[end]).slice(0, 5) : "";
    state.typed[end] = state.chosen && state.chosen[end];
    empty(byId(end + "-says"));
    if (byId(end).value !== text) {
      byId(end).value = text;
    }
  });
}

/* The moments that the clock shows as the time that was typed for an end, among those of the range
   that is shown. The last hours have two dates, and a day ends with the 0:00 of the next one. A
   time that its day has not is one moment, at which the clock shows another time. */
function meant(end, text) {
  const { first, last } = view.range();
  return Array.from(new Set([first, last].map(function (moment) {
    return clock.dayOf(moment);
  }))).flatMap(function (day) {
    return clock.read(day, text);
  }).filter(function (moment) {
    return end === "from" ? first <= moment && moment < last : first < moment && moment <= last;
  });
}

/* A time was typed for one end, or taken out of its field. Where it is no moment, or two, the page
   says so beside the field, and the stretch stays as it is until the person has chosen one. What
   was said of the two ends together goes with it. */
function typed(end) {
  const text = byId(end).value;
  const found = text ? meant(end, text) : [];
  const says = byId(end + "-says");
  ENDS.forEach(function (one) {
    if (one === end || state.typed[one] !== null) {
      empty(byId(one + "-says"));
    }
  });
  state.typed[end] = null;
  if (found.length > 1) {
    found.forEach(function (moment) {
      const button = says.appendChild(make("button", "quiet", clock.minute(moment)));
      button.type = "button";
      button.addEventListener("click", function () {
        empty(says);
        byId(end).focus();
        ended(end, moment);
      });
    });
  } else if (found.length && clock.wall(found[0]).slice(0, 5) === text) {
    ended(end, found[0]);
  } else if (text) {
    put(says, "There is no " + text + (found.length
      ? " on this day: the clocks were put forward." : " in the last 12 hours."));
  }
  view.page.player.fit();
}

/* One end is known now. With the other one it is a stretch: of the bar of the one before, or of the
   bar of the chosen moment. */
function ended(end, moment) {
  state.typed[end] = moment;
  const { from, to } = state.typed;
  if (from !== null && to !== null) {
    if (from < to) {
      choose(between(state.chosen ? state.chosen.clients[0] : view.client(), from, to));
    } else {
      put(byId("to-says"), "The end has to come after the beginning.");
    }
  }
}

/* The six pictures */

/* The stretch is cut into six equal parts, and each picture is of the middle of one, to the second.
   The time under each is there at once, and the picture once the stretch has rested. What is still
   on its way for the stretch before is given up. */
function pictured() {
  const stretch = state.chosen;
  state.asks.abort();
  state.asks = new AbortController();
  state.frames.forEach(function (one, number) {
    empty(one.place);
    one.has = false;
    if (stretch) {
      one.at = Math.floor(stretch.from + (number + 0.5) * (stretch.to - stretch.from) / PICTURES);
      put(one.when, clock.time(one.at));
    }
  });
  if (stretch) {
    const signal = state.asks.signal;
    const waiting = state.frames.slice();
    setTimeout(function () {
      for (let number = 0; number < AT_ONCE; number += 1) {
        filled(waiting, stretch.clients, signal);
      }
    }, REST);
  }
}

/* The content of an answer, read as `kind`. An answer that breaks off is none. */
async function content(answer, kind) {
  try {
    return await answer[kind]();
  } catch (error) {
    throw new Trouble("unreachable");
  }
}

/* Get the pictures of the places that wait, one after the other, until none does. What stands in a
   place stays there until then. */
async function filled(waiting, clients, signal) {
  while (waiting.length && !signal.aborted) {
    const one = waiting.shift();
    let shown;
    let has = true;
    try {
      const blob = await content(await view.page.ask("frame", { job: view.page.job().slug },
        { at: one.at, client: clients, width: WIDE }, signal), "blob");
      shown = make("img");
      shown.alt = "";
      shown.addEventListener("load", function () {
        URL.revokeObjectURL(shown.src);
      });
      shown.src = URL.createObjectURL(blob);
    } catch (found) {
      has = false;
      shown = make("span", "", found.error === "no_picture"
        && (found.answer.coming || clock.ago(one.at) < COMES)
        ? "not here yet" : WHY[found.error] || sentence(found));
    }
    if (!signal.aborted) {
      one.place.replaceChildren(shown);
      one.has = has;
      /* A sentence can need more room than a picture. */
      view.page.player.fit();
    }
  }
}

/* Watching */

/* The files of the stretch are played one after the other, by a list that the server gives once.
   The line under the player says what was passed over on the way.

   How far that has come, before anything is known of the stretch: the `files` of it and the times
   without one (`gaps`), the files that still have their turn (`next`) and the one that the player
   has (`here`), the moment from which on it is watched (`from`), the moment up to which the gaps
   were said (`told`), the `lines` under the player, and whether the page is still to move to the
   player (`led`). */
function begun() {
  return { files: null, gaps: [], next: [], here: null, from: 0, told: 0, lines: [], led: false };
}

/* Watch the stretch from its beginning, or stop where it is watched. */
function toggled() {
  if (state.watched) {
    unwatched();
    view.still();
  } else {
    state.watched = begun();
    labeled();
    view.page.player.stop();
    watch(state.chosen.from);
  }
}

/* The stretch is not watched any more. */
export function unwatched() {
  state.watched = null;
  labeled();
}

function labeled() {
  put(byId("watch"), state.watched ? "Stop" : "Watch");
}

/* Whether the stretch is watched, and holds this moment of this bar. */
export function watches(client, at) {
  const stretch = state.chosen;
  return state.watched !== null && view.row(client) === view.row(stretch.clients[0]) &&
    stretch.from <= at && at < stretch.to;
}

/* Wait until the player has its next file, or there is none. */
async function comes(file) {
  const came = fetching(byId("watching"));
  try {
    await file;
  } finally {
    came();
  }
}

/* Watch the stretch from one of its moments on. */
export function watch(at) {
  return comes(started(at));
}

async function started(at) {
  const watched = state.watched;
  const { clients, from, to } = state.chosen;
  const signal = view.turn();
  leads(at);
  if (!watched.files) {
    try {
      const list = await content(await view.page.ask("pieces", { job: view.page.job().slug },
        { start: from, end: to, client: clients }, signal), "json");
      watched.files = list.pieces;
      watched.gaps = list.gaps;
    } catch (found) {
      if (!signal.aborted) {
        over(sentence(found));
      }
      return;
    }
  }
  watched.next = left(watched.files, at);
  await follow();
}

/* Go to a moment of the stretch in the file that the player has. False where that does not hold it.
   The files behind that one have their turn after it, also one that was on its way. */
export function sought(at) {
  const watched = state.watched;
  if (!view.page.player.seek(at)) {
    return false;
  }
  leads(at);
  watched.next = left(watched.files.slice(watched.files.indexOf(watched.here) + 1), at);
  return true;
}

/* The person has the stretch watched from this moment on. */
function leads(at) {
  Object.assign(state.watched, { from: at, told: at, lines: [], led: true });
  said();
}

/* Those of the files that may hold something from a moment on. */
function left(files, at) {
  return files.filter(function (one) {
    return endOf(one) >= at;
  });
}

/* When a file ends, as the timeline takes it. */
export function endOf(file) {
  return file.end === null ? (Math.floor(file.start / PERIOD) + 1) * PERIOD : file.end;
}

/* Play the file that has its turn, or say that the stretch ends. A file that cannot be played is
   passed over. A server that does not answer ends the watching: the page knows nothing of the file
   then, and every other one would be passed over for the same reason. */
async function follow() {
  const watched = state.watched;
  const { to } = state.chosen;
  const signal = view.turn();
  while (watched.next.length) {
    let file = watched.next[0];
    let answer;
    let blob;
    passed(file.start);
    try {
      answer = await view.page.ask("play", { job: view.page.job().slug },
        { client: file.client, at: Math.max(file.start, watched.from) }, signal);
      blob = await content(answer, "blob");
    } catch (found) {
      if (signal.aborted) {
        return;
      }
      if (found.error === "unreachable") {
        over(sentence(found));
        return;
      }
      watched.next.shift();
      failed(file, sentence(found));
      continue;
    }
    if (signal.aborted) {
      return;
    }
    watched.next.shift();
    const start = Number(answer.headers.get("X-JobOS-Start"));
    if (start !== file.start) {
      /* The file had ended before that moment. The one that came has its own turn. Mostly that is
         the next one, and then the page does not have the server make it a second time. */
      const came = watched.next[0];
      if (!came || came.client !== file.client || came.start !== start) {
        continue;
      }
      file = watched.next.shift();
    }
    plays(file, blob, Number(answer.headers.get("X-JobOS-At")), to);
    return;
  }
  passed(to);
  over("The stretch ends here.");
}

/* Put a file into the player, to be played from its second `from` on and up to the moment `to`. */
function plays(file, blob, from, to) {
  const watched = state.watched;
  watched.here = file;
  view.page.player.play(blob, {
    start: file.start,
    from: from,
    end: to,
    moved: function (at) {
      view.moved(file.client, at);
      /* Where the person has just asked for this the page moves to the player. At a border it stays
         where it is, because the person can be reading something else on it. */
      if (watched.led) {
        watched.led = false;
        reveal(byId(watched.lines.length ? "trouble" : "controls"));
      }
    },
    over: function (at) {
      if (state.watched === watched) {
        watched.lines = [];
        watched.next = at < to ? watched.next : [];
        comes(follow());
      }
    },
    failed: function () {
      if (state.watched === watched) {
        failed(file, SAYS.unplayable);
        comes(follow());
      }
    }
  });
}

/* Say which times without a picture lie before a moment, of those that were not said yet. */
function passed(at) {
  const watched = state.watched;
  watched.gaps.forEach(function (gap) {
    if (gap.to > watched.told && gap.from < at) {
      const [before, behind] = PASSES[gap.why];
      watched.lines.push({ text: before + ends(gap) + behind });
    }
  });
  watched.told = Math.max(watched.told, at);
  said();
}

/* Say that a file is passed over, and why: with the times of the part of it that was to be watched,
   if it has one. Files that follow one another and are passed over for one reason have one line. */
function failed(file, why) {
  const lines = state.watched.lines;
  const last = lines[lines.length - 1];
  const from = Math.max(file.start, state.watched.from);
  const to = Math.min(endOf(file), state.chosen.to);
  if (last && last.why === why) {
    last.to = Math.max(last.to, to);
  } else if (from < to) {
    lines.push({ from: from, to: to, why: why });
  }
  said();
}

function said() {
  put(byId("trouble"), state.watched.lines.map(function (line) {
    return line.text || ends(line) + " could not be played: " + line.why;
  }).join(" "));
}

/* The watching is over, and the line under the player says why. The player stands where it is. */
function over(why) {
  const watched = state.watched;
  watched.lines.push({ text: why });
  said();
  if (watched.led) {
    reveal(byId("trouble"));
  }
  unwatched();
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
function under(row, one, other) {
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
    refresh();
    view.changed();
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
    press.marks = under(row, press.x, event.clientX);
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

/* From when to when a stretch lasts, or a time that lies in it: to the second where both ends lie
   in one minute, and else by the minute of its beginning and the nearest one to its end. That of a
   meeting then says what the list says of it. */
export function ends(stretch) {
  return clock.minute(stretch.from) === clock.minute(stretch.to)
    ? clock.time(stretch.from) + " to " + clock.time(stretch.to)
    : clock.minute(stretch.from) + " to " + clock.minute(clock.nearest(stretch.to));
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
  byId("times").hidden = !view.client();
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
  /* Without a stretch the link is empty, because its address names the job and the pairings, and so
     is the button beside it. */
  put(state.search, stretch ? "Search this stretch" : "");
  if (state.download) {
    put(state.download, stretch ? "Download" : "");
  }
  if (stretch) {
    put(byId("stretched"),
      view.name(stretch.clients[0]) + ", " + ends(stretch) + ", " + long(stretch));
    state.search.href = view.page.link("search",
      { since: stretch.from, until: stretch.to, of: stretch.clients.join(",") });
    Object.keys(TRIMS).forEach(function (name) {
      byId(name).setAttribute("aria-disabled", String(!trimmed(name)));
    });
  } else {
    state.search.removeAttribute("href");
  }
  front.chosen(stretch);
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
