/* Which application was in front, on the timeline: a row under the bar of each computer that has a
   log of its windows in the range that is shown, and the applications of a chosen stretch in its
   panel. The timeline says here what it shows (`shown`), and the panel which stretch it is of
   (`chosen`). This file asks the server for the windows, draws the rows and the list, says in the
   line under the bars what a row has at a place, and beside the picture which window the chosen
   moment had. Where the server has no log the page is as it is without this file.

   A window is what the server gives: from when to when it was in front, the name of its application
   and its title. For a time that was left out all of these but the times are null. A time of which
   nobody noted anything has no window.

   A day at work has hundreds of windows, and on the bar of a day a pixel is a minute. So a row does
   not draw the windows. It draws the parts of the day (`blocks`), each with the name of the
   application that was in front for most of it, and has the windows for the pointer and the
   keyboard. */

import {
  SAYS, byId, drawn, empty, joined, line, lines, make, ordered, put, quoted, worded
} from "./common.js";
import { minute, time } from "./clock.js";

/* How many pixels a block has at the least, and a mark in it. What is narrower goes with what is
   beside it. */
const LEAST = 2;

/* What a change to another block costs: so many pixels, because narrow ones are a pattern and no
   words, and so many seconds, because a look into another application is no other part of the day.
   Such a look takes two changes, there and back. What is shorter than they are goes with the block
   around it and has a mark in it. */
const NARROW = 3;
const LOOK = 150;

/* A recorder begins another file of the log with every period. Two windows with no more than this
   many seconds between them follow each other, as the server takes it (`LATE_SECONDS`). */
const LATE = 10;

/* How many shades the applications have (`front.css`). */
const SHADES = 6;

/* How high a row is, how high the marks at its foot are, and how far a name keeps from the two ends
   of its block, in pixels. */
const HIGH = 20;
const MARK = 5;
const BESIDE = 3;

/* What stands in the place of a name where something was left out, and where nobody noted what was
   in front. And what is said of a chosen moment that was left out. */
const OUT = "left out";
const UNKNOWN = "no application is known";
const OPEN = "Something was open here that is not recorded.";

/* Which way an arrow key leads. */
const WAYS = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 };

const state = {
  view: null,           /* what the timeline gave last (`shown`) */
  bars: null,           /* the bars that the rows were made for */
  rows: [],             /* the rows: the bar that each is under, the windows of its computer, its
                           label, its element, its drawing and the line of the chosen moment */
  known: null,          /* what the server answered: the windows, and between which two moments */
  turn: 0,              /* a request that is answered after a later one was made is dropped */
  pointed: null,        /* what is under the pointer: the row, where in the window of the browser,
                           the moment, and the window or null */
  place: null,          /* the pairing whose row has the keyboard's place */
  stretch: null,        /* the chosen stretch, as `{ clients, from, to }`, or null */
  items: new Map(),     /* what the list of its applications has, by their names (`itemOf`) */
  said: ""              /* what the timeline wrote last into the line under the bars */
};

/* The timeline has drawn its bars anew, or has written its line under them because another moment
   is chosen or under the pointer. `view` has the object `page` of the entry module, and of the
   timeline:

   bars                the bars as `{ client, bar }`, in a list that is another one with every
                       drawing
   bar(client)         the one of them that a pairing goes by, or nothing
   name(client)        what its computer is called
   range()             the first moment that is shown and the first one behind it
   dated(at, text)     a time in words, with its date where it lies behind the range
   client, at          the pairing and the moment that are chosen, or null
   over                whether the pointer is on a bar
   look(client, at, held)   choose a moment of a bar, `held` with a key */
export function shown(view) {
  state.view = view;
  state.said = byId("under").textContent;
  if (view.bars !== state.bars) {
    state.bars = view.bars;
    laid();
    ask();
  }
  marked();
  told();
}

/* Another stretch is chosen, or none (null), or the bars are drawn anew. */
export function chosen(stretch) {
  state.stretch = stretch;
  listed();
}

/* The windows */

/* Ask for the windows of the range and of a chosen stretch, which can go on behind it. The timeline
   chooses the stretch of an address right after it has drawn the bars, so this looks at both when
   it is through with that. It draws the bars of an open range anew when the server has something
   new of it. That can be the first log of a computer, so a server that had no windows is asked
   again. */
async function ask() {
  const { page, range, bars } = state.view;
  const turn = ++state.turn;
  if (!bars.length) {
    state.known = null;
    put(byId("unread"), "");
    return;
  }
  await null;
  const { from, to } = state.stretch || { from: Infinity, to: 0 };
  const first = Math.min(range().first, from);
  const last = Math.max(range().last, to);
  if (turn !== state.turn) {
    return;
  }
  let answer = null;
  try {
    answer = await (await page.ask("front", { job: page.job().slug },
      { start: first, end: last })).json();
  } catch (found) {
    /* The timeline is whole without the rows, and one sentence says that they are missing. */
  }
  if (turn === state.turn) {
    state.known = answer && { first: first, last: last, windows: answer.windows };
    put(byId("unread"), answer ? "" : "Which applications were in front could not be read. " +
      "Load the page again to try it once more.");
    listed();
    laid();
    marked();
    told();
  }
}

/* Whether an answer has all the windows between two moments. */
function covers(known, first, last) {
  return known.first <= first && last <= known.last;
}

/* The windows of a bar between two moments, in the order of time and cut at the two. The logs of
   two pairings of a computer can overlap by some seconds. Of two windows the later one counts then,
   and one that lies within another is passed over, because that other goes on behind it. That goes
   by where a window ended itself, because at the second moment both can be cut. */
function windowsOf(bar, first, last) {
  const found = [];
  (state.known ? state.known.windows : []).forEach(function (one) {
    const before = found[found.length - 1];
    const start = Math.max(one.start, first);
    const until = Math.min(one.until, last);
    if (state.view.bar(one.client) !== bar || before && one.until <= before.until) {
      return;
    }
    if (before) {
      before.until = Math.min(before.until, start);
    }
    found.push(Object.assign({}, one, { start: start, until: until }));
  });
  /* One outside of the two moments, or whose place another one took, has no time left. */
  return found.filter(function (one) { return one.start < one.until; });
}

/* The runs of one application, whichever of its windows it was: what follows one another under one
   name is one. */
function runs(windows) {
  const found = [];
  windows.forEach(function (one) {
    const before = found[found.length - 1];
    if (before && before.name === one.name && one.start - before.until <= LATE) {
      before.until = one.until;
    } else {
      found.push({ name: one.name, start: one.start, until: one.until });
    }
  });
  return found;
}

/* The parts of the day */

/* What a row draws of these runs where a pixel is `pixel` seconds: blocks in the order of time. A
   time that was left out is a block of its own, and a time without a log lies between two, as soon
   as either is wide enough to be seen. */
function blocks(all, pixel) {
  const found = [];
  let part = [];
  function over() {
    if (part.length) {
      found.push(...parted(part, pixel));
      part = [];
    }
  }
  all.forEach(function (run) {
    const before = part[part.length - 1];
    if (before && run.start - before.until >= LEAST * pixel) {
      over();
    }
    if (run.name === null && wide(run, pixel)) {
      over();
      found.push(block(null, [run], pixel));
    } else {
      part.push(run);
    }
  });
  over();
  return found;
}

function wide(run, pixel) {
  return run.until - run.start >= LEAST * pixel;
}

/* Part the runs, which follow one another, into blocks that tell what was in front with as few
   changes as it takes. A block goes by one application and passes over the time in which another
   one was in front, and every change costs some time as well. Of all the ways to part the runs this
   finds the one that passes over the least: `passed` has for each application how much that is up
   to a run if its block goes by it, and `came` by which one the run before it goes then. */
function parted(all, pixel) {
  const names = Array.from(new Set(all.map(function (run) { return run.name; })));
  const change = NARROW * pixel + LOOK;
  let passed = names.map(function () { return 0; });
  const came = all.map(function (run) {
    const least = passed.indexOf(Math.min(...passed));
    const from = names.map(function (name, place) {
      return passed[place] <= passed[least] + change ? place : least;
    });
    passed = names.map(function (name, place) {
      return passed[from[place]] + (from[place] === place ? 0 : change) +
        (name === run.name ? 0 : run.until - run.start);
    });
    return from;
  });
  const found = [];
  let place = passed.indexOf(Math.min(...passed));
  let end = all.length;
  for (let number = all.length - 1; number >= 0; number -= 1) {
    const before = came[number][place];
    if (before !== place || number === 0) {
      const part = all.slice(number, end);
      const name = half(names[place], part);
      if (found.length && found[0].name === name) {
        found[0].runs.unshift(...part);
      } else {
        found.unshift({ name: name, runs: part });
      }
      end = number;
    }
    place = before;
  }
  return found.map(function (one) { return block(one.name, one.runs, pixel); });
}

/* How long each application was in front in these runs. */
function spent(all) {
  const found = new Map();
  all.forEach(function (run) {
    if (run.name !== null) {
      found.set(run.name, (found.get(run.name) || 0) + run.until - run.start);
    }
  });
  return found;
}

/* The name, if its application had half the time of these runs or more, or else none: that of a
   time in which several alternate would say too much. */
function half(name, all) {
  const whole = all.reduce(function (sum, run) { return sum + run.until - run.start; }, 0);
  return spent(all).get(name) >= whole / 2 ? name : null;
}

/* A block of these runs: what it can say, and its marks, which are the runs of others that can be
   seen. */
function block(name, all, pixel) {
  const most = Array.from(spent(all)).sort(function (one, other) {
    return other[1] - one[1];
  }).map(function (one) { return one[0]; });
  return { start: all[0].start, until: all[all.length - 1].until, name: name,
           out: !most.length, says: most.length ? says(name, most) : [OUT],
           marks: all.filter(function (run) { return run.name !== name && wide(run, pixel); }) };
}

/* What a block can say, the best first: the whole name, or its last words. A name begins with that
   of its maker, and the end of it is what people call the application. A block of several has the
   names of those with the most time, two at the least, because one alone would say that it was that
   one. */
function says(name, most) {
  if (name === null) {
    return [4, 3, 2].filter(function (many) { return many <= most.length; }).map(function (many) {
      return most.slice(0, many).map(called).join(", ");
    });
  }
  return called(name).split(" ").map(function (word, number, all) {
    return (number ? "… " : "") + all.slice(number).join(" ");
  });
}

/* A name as it stands on the page. An application can have an empty one. */
function called(name) {
  return line(name) || "not named";
}

/* The rows */

/* Make the rows for the bars of the computers that have a log, and draw them. Until the windows
   of a range are here, its rows have those of the range before that lie in it. A row whose bar
   is still there stays, and where the bars were drawn anew the new one gets the keyboard's
   place. What is under the pointer is looked at anew, because it can be another window by now. */
function laid() {
  const { first, last } = state.view.range();
  const before = state.rows;
  state.rows = state.view.bars.flatMap(function (bar) {
    const windows = windowsOf(bar, first, last);
    if (!windows.length) {
      return [];
    }
    const row = before.filter(function (one) { return one.bar === bar; })[0] || made(bar);
    row.windows = windows;
    return [row];
  });
  before.filter(function (one) { return !state.rows.includes(one); }).forEach(function (one) {
    one.label.remove();
    one.element.remove();
  });
  state.rows.forEach(draw);
  if (state.pointed) {
    const { row, x } = state.pointed;
    state.pointed = state.rows.includes(row) ? pointed(row, x) : null;
  }
  const place = state.place !== null && rowOf(state.place);
  if (place && place.element !== document.activeElement) {
    place.element.focus({ preventScroll: true });
  }
  ["front-keys", "in-front"].forEach(function (name) {
    byId(name).hidden = !state.rows.length;
  });
  /* The rows and the list stand above the picture. */
  state.view.page.player.fit();
}

window.addEventListener("resize", function () {
  state.rows.forEach(draw);
});

/* The row of the bar that a pairing goes by, or nothing. */
function rowOf(client) {
  const bar = state.view.bar(client);
  return state.rows.filter(function (one) { return one.bar === bar; })[0];
}

function made(bar) {
  const { first, last } = state.view.range();
  const element = make("div", "front");
  const row = { bar: bar, windows: [], label: make("p", "front-label", "in front"),
                element: element,
                drawing: drawn("svg", "", { preserveAspectRatio: "none", "aria-hidden": "true",
                                            focusable: "false" }),
                now: drawn("line", "front-now", { y1: 0, y2: HIGH }) };
  element.tabIndex = 0;
  element.setAttribute("role", "slider");
  element.setAttribute("aria-label", "The applications in front of " +
    state.view.name(bar.client));
  element.setAttribute("aria-describedby", "front-help");
  element.setAttribute("aria-valuemin", String(first));
  element.setAttribute("aria-valuemax", String(last - 1));
  element.addEventListener("pointermove", function (event) {
    state.pointed = pointed(row, event.clientX);
    told();
  });
  element.addEventListener("pointerleave", function () {
    state.pointed = null;
    told();
  });
  /* The place of a click is told to the pixel and that of a pointer more exactly. What the line
     under the bars says is what is chosen. A finger has left the row before it clicks. */
  element.addEventListener("click", function (event) {
    state.view.look(bar.client, (state.pointed || pointed(row, event.clientX)).at);
  });
  element.addEventListener("keydown", function (event) {
    stepped(event, row);
  });
  element.addEventListener("focus", function () {
    state.place = bar.client;
    told();
  });
  /* A row that is taken out of the page loses the keyboard's place too, and by the time that this
     is looked at the new one has it. */
  element.addEventListener("blur", function () {
    setTimeout(function () {
      if (element.isConnected && element !== document.activeElement) {
        state.place = null;
        told();
      }
    });
  });
  element.appendChild(row.drawing);
  bar.bar.after(row.label, element);
  return row;
}

/* The shade of an application goes by its name alone, so it is the same on every day. With the
   number that the sum begins with, those that people often have open together mostly differ. */
function shade(name) {
  let sum = 759;
  for (const letter of name) {
    sum = (sum * 31 + letter.codePointAt(0)) % 65521;
  }
  return "shade" + sum % SHADES;
}

/* Draw a row for the width that it has. The drawing is stretched with the row until the next one,
   as that of the bar is, so the two never lie beside each other. */
function draw(row) {
  const { first, last } = state.view.range();
  const width = row.drawing.getBoundingClientRect().width;
  const pixel = (last - first) / width;
  function place(moment) {
    return Math.round((moment - first) / pixel);
  }
  function add(tag, className, attributes) {
    return row.drawing.appendChild(drawn(tag, className, attributes));
  }
  empty(row.drawing);
  row.drawing.setAttribute("viewBox", "0 0 " + width + " " + HIGH);
  const hatch = "left-out-" + state.view.bars.indexOf(row.bar);
  const pattern = add("pattern", "", { id: hatch, width: 6, height: 6,
    patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
  pattern.appendChild(drawn("rect", "ground", { width: 6, height: 6 }));
  pattern.appendChild(drawn("rect", "stripe", { width: 2, height: 6 }));
  blocks(runs(row.windows), pixel).forEach(function (one) {
    const from = place(one.start);
    const whole = Math.max(LEAST, place(one.until) - from);
    /* Two blocks of one shade are told apart by the ground between them. */
    const own = whole > 2 * LEAST ? whole - 1 : whole;
    add("rect", one.out ? "out" : one.name === null ? "several" : shade(one.name),
      Object.assign({ x: from, y: 0, width: own, height: HIGH },
        one.out ? { fill: "url(#" + hatch + ")" } : {}));
    one.marks.forEach(function (mark) {
      const begins = place(mark.start);
      add("rect", mark.name === null ? "stripe" : shade(mark.name),
        { x: begins, y: HIGH - MARK, height: MARK,
          width: Math.max(LEAST, Math.min(from + own, place(mark.until)) - begins) });
    });
    const text = add("text", one.out ? "called out" : "called",
      { x: from + BESIDE, y: HIGH / 2 - 1 });
    if (!one.says.some(function (words) {
      text.textContent = words;
      return text.getComputedTextLength() <= own - 2 * BESIDE;
    })) {
      text.remove();
    }
  });
  row.drawing.appendChild(row.now);
}

/* What is at a place, and the chosen moment */

/* What a row has at a place in the window of the browser: of the windows that the pixel there shows
   the one that was in front for longest in it, and its moment that is nearest to the pointer. */
function pointed(row, x) {
  const { first, last } = state.view.range();
  const box = row.drawing.getBoundingClientRect();
  const pixel = (last - first) / box.width;
  const from = first + Math.floor(x - box.left) * pixel;
  let at = Math.min(last - 1, Math.max(first, Math.floor(first + (x - box.left) * pixel)));
  let found = null;
  let most = 0;
  row.windows.forEach(function (one) {
    const shares = Math.min(one.until, from + pixel) - Math.max(one.start, from);
    if (shares > most) {
      most = shares;
      found = one;
    }
  });
  if (found && leads(found)) {
    at = Math.max(begins(found), Math.min(at, Math.ceil(found.until) - 1));
  }
  return { row: row, x: x, at: at, window: found };
}

/* The first full second of a window. A moment is chosen by the second. */
function begins(one) {
  return Math.ceil(one.start);
}

/* Whether a window leads to a moment of it, which is so where it holds a full second. Where it does
   not, the keys pass it over, its time in the list leads nowhere, and a click on it chooses the
   moment under the pointer, as where nothing is noted. */
function leads(one) {
  return begins(one) < one.until;
}

/* The window that was in front of the computer of a row at a moment, or null. */
function windowAt(row, at) {
  return row.windows.filter(function (one) {
    return one.start <= at && at < one.until;
  })[0] || null;
}

/* The words for a window: the application and its title. What a computer wrote is quoted. */
function words(one) {
  if (one.name === null) {
    return [OUT];
  }
  const name = called(one.name);
  const title = line(one.title || "");
  return title && title !== name ? [{ quoted: name }, ": ", { quoted: title }] : [{ quoted: name }];
}

/* The same with its times, or that none is known for a moment. */
function timed(one, at) {
  return one ? [time(one.start) + " to " + time(one.until) + ", "].concat(words(one))
    : [minute(at) + ", " + UNKNOWN];
}

/* Show the chosen moment on its row, and the window of it beside the picture: nothing where none is
   known. What stands there already is left alone, and with it what is selected of it. */
function marked() {
  const { client, at, range } = state.view;
  const { first, last } = range();
  const chosen = at === null || at < first ? null : rowOf(client);
  state.rows.forEach(function (row) {
    const here = row === chosen;
    const place = 100 * (Math.min(at, last) - first) / (last - first) + "%";
    row.now.setAttribute("visibility", here ? "visible" : "hidden");
    row.now.setAttribute("x1", here ? place : "0");
    row.now.setAttribute("x2", here ? place : "0");
    row.element.setAttribute("aria-valuenow", String(here ? Math.min(at, last - 1) : first));
    row.element.setAttribute("aria-valuetext", here
      ? worded("p", "", timed(windowAt(row, at), at)).textContent : SAYS.choose);
  });
  const window = chosen ? windowAt(chosen, at) : null;
  const says = byId("in-front");
  const out = Boolean(window) && window.name === null;
  lines(says, "span", "", !window ? [] : [out ? [OPEN] : words(window)]);
  says.classList.toggle("out", out);
  says.title = says.textContent;
}

/* The line under the bars tells of a row what is under the pointer, and of the chosen moment as
   long as the keyboard is there. In every other case it is the timeline's. */
function told() {
  const { client, at, over } = state.view;
  const row = state.place !== null && !over && at !== null && rowOf(client);
  const found = state.pointed ||
    (row && row.element === document.activeElement ? { at: at, window: windowAt(row, at) } : null);
  const under = byId("under");
  under.classList.toggle("in-front", Boolean(found));
  if (found) {
    empty(under);
    under.appendChild(worded("span", "", timed(found.window, found.at)));
  } else {
    put(under, state.said);
  }
  under.title = under.textContent;
}

/* The keys of a row: an arrow key chooses the next window or the one before, and with Shift the
   tenth from there. Home and End lead to the first and the last one, and Enter and the space bar
   show the screen of the moment anew. Every other key is the browser's, and so is one that is
   pressed with Alt, Ctrl or the command key. */
function stepped(event, row) {
  if (event.altKey || event.ctrlKey || event.metaKey) {
    return;
  }
  const { client, at, look } = state.view;
  const windows = row.windows.filter(leads);
  const last = windows.length - 1;
  const chosen = at !== null && rowOf(client) === row;
  /* The window that was the last to come to the front by the chosen moment. */
  const now = chosen ? windows.filter(function (one) { return one.start <= at; }).length - 1 : -1;
  const way = WAYS[event.key];
  let moment = null;
  if (way) {
    /* From a time of which nothing is noted the one before is that window itself. */
    const from = way < 0 && now >= 0 && windows[now].until <= at ? now + 1 : now;
    const to = Math.min(last, Math.max(0, from + way * (event.shiftKey ? 10 : 1)));
    moment = to === from ? null : begins(windows[to]);
  } else if (event.key === "Home" || event.key === "End") {
    moment = windows.length ? begins(windows[event.key === "Home" ? 0 : last]) : null;
  } else if (event.key === "Enter" || event.key === " ") {
    moment = chosen ? at : windows.length ? begins(windows[0]) : null;
  } else {
    return;
  }
  event.preventDefault();
  if (moment !== null) {
    look(row.bar.client, moment, true);
  }
}

/* The applications of a stretch */

/* The applications of these windows, the one that was in front for longest first, and what was left
   out at the end: for how many seconds each was in front, how often it came there, and its windows.
   It came once for as long as its windows follow each other. */
function applications(windows) {
  const found = new Map();
  runs(windows).forEach(function (run) {
    const one = found.get(run.name) || { name: run.name, seconds: 0, times: 0, windows: [] };
    one.seconds += run.until - run.start;
    one.times += 1;
    found.set(run.name, one);
  });
  windows.forEach(function (one) {
    found.get(one.name).windows.push(one);
  });
  return Array.from(found.values()).sort(function (one, other) {
    return (one.name === null) - (other.name === null) || other.seconds - one.seconds;
  });
}

/* List the applications of the chosen stretch in its panel, where a log says something of it. An
   application that stays in the list keeps its line, so what is open stays open while the stretch
   is trimmed, and the keyboard's place stays where it is. */
function listed() {
  const { stretch, known, view } = state;
  let all = [];
  if (stretch && known && !covers(known, stretch.from, stretch.to)) {
    ask();
  } else if (stretch && known) {
    all = applications(windowsOf(view.bar(stretch.clients[0]), stretch.from, stretch.to));
  }
  const before = state.items;
  state.items = new Map(all.map(function (one) {
    const item = before.get(one.name) || itemOf(one.name);
    item.windows = one.windows;
    put(item.lasts, lasting(one.seconds) + ", " +
      (one.times === 1 ? "once" : one.times + " times"));
    opened(item);
    return [one.name, item];
  }));
  ordered(byId("applications"), Array.from(state.items.values()).map(function (item) {
    return item.element;
  }));
  byId("listed").hidden = !all.length;
}

/* The line of an application, which opens to its windows. */
function itemOf(name) {
  const item = { element: make("li"), block: make("details"), lasts: make("span", "more"),
                 list: make("ul"), windows: [], entries: new Map() };
  item.block.appendChild(joined(make("summary"),
    [name === null ? make("span", "", OUT) : quoted("", called(name)), item.lasts]));
  item.block.appendChild(item.list);
  item.block.addEventListener("toggle", function () {
    opened(item);
    state.view.page.player.fit();
  });
  item.element.appendChild(item.block);
  return item;
}

/* Write the windows of an application whose line is open: from when to when each was in front,
   which leads to its first moment, and its title. There can be hundreds, so one that is closed
   has none. */
function opened(item) {
  if (!item.block.open) {
    return;
  }
  const { dated, range } = state.view;
  const before = item.entries;
  item.entries = new Map(item.windows.map(function (one) {
    let entry = before.get(one.start);
    if (!entry) {
      entry = { element: make("li"), button: make("button", "when"), title: quoted("", "") };
      entry.button.type = "button";
      entry.button.addEventListener("click", function () {
        state.view.look(one.client, begins(one));
      });
      joined(entry.element, [entry.button, entry.title]);
    }
    put(entry.button, dated(one.start, time(one.start)) + " to " +
      (one.start < range().last ? dated(one.until, time(one.until)) : time(one.until)));
    entry.button.disabled = !leads(one);
    put(entry.title, line(one.title || ""));
    return [one.start, entry];
  }));
  ordered(item.list, Array.from(item.entries.values()).map(function (entry) {
    return entry.element;
  }));
}

/* How long something was in front: to the minute, and below one to the second. */
function lasting(seconds) {
  const whole = Math.max(1, Math.round(seconds));
  const minutes = Math.round(whole / 60);
  return whole < 60 ? whole + " s" : [[Math.floor(minutes / 60), " h"], [minutes % 60, " min"]]
    .filter(function (one) { return one[0]; })
    .map(function (one) { return one[0] + one[1]; }).join(" ");
}
