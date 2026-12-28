/* The view of one day: a bar for each computer with the stretches of its recording and its
   meetings, the screen at the chosen moment and the recording played from there, the transcript
   of the meeting that holds the moment, and the list of the meetings.

   Its words in the address are the day, the pairing that is asked and the moment, so that a link
   to a moment can be kept. */

import { SAYS, Trouble, byId, drawn, empty, make, reveal, sentence } from "./common.js";
import { dayOf, longDay, marks, minute, moved, startOf, time, whose } from "./clock.js";

/* A key that is held down moves the moment many times a second, and each picture is cut
   by a program that the server starts. So the picture is asked for once the moment has
   rested for this many milliseconds. */
const REST = 200;

/* A meeting that began on the day before can reach into this one. The day's meetings
   are asked for from this many seconds before its start. */
const REACH = 12 * 3600;

/* A recorder goes on with a file until the next one is open, and the server believes an
   end of up to this many seconds after the file's period (`LATE_SECONDS` of its timeline).
   Where the next pairing of a computer sent a file that the one before had left, the
   recordings of the two can overlap by as much. A file that begins up to this many seconds
   after another one's end is the one that follows it. */
const LATE = 10;

/* Where the transcript of a meeting stands, in words. */
const STANDS = {
  ready: "transcript ready",
  waiting: "waiting for its transcript",
  running: "its transcript is being made",
  unavailable: "no transcript",
  failed: "no transcript"
};

/* What the entry module gives this view (`init`). */
let page = null;

const state = {
  fresh: true,          /* whether nothing was asked for yet since the view came into sight */
  clock: null,          /* whose clock the times in the view go by */
  day: null,            /* the day shown, as YYYY-MM-DD by that clock */
  start: 0,             /* its first second and the first of the next day, since 1970 */
  end: 0,
  clients: {},          /* the pairings of the job, by identifier */
  apart: [],            /* the computers that have a bar for each pairing on this day */
  rows: [],             /* the bars, with the stretches that each shows */
  meetings: [],
  client: null,         /* the pairing and the moment chosen */
  at: null,
  written: null,        /* the moment as the address writes it (`chose`) */
  heard: null,          /* the meeting whose transcript is shown, and its turns */
  turns: [],
  played: null          /* the recording in the player: its pairing, start and end */
};

/* A request that is answered after a later one was made is dropped: each kind of
   request counts its own. */
const turnOf = { day: 0, screen: 0, heard: 0 };

/* The request for the screen that is under way: a picture or a recording. Once the
   person has chosen something else it is given up. The browser then closes it, and the
   server, which sees that its asker has gone, ends the program that was making the
   recording. */
let underWay = new AbortController();

function turned() {
  underWay.abort();
  underWay = new AbortController();
  turnOf.screen += 1;
  return turnOf.screen;
}

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  byId("play").addEventListener("click", function () {
    if (state.client && state.at !== null) {
      play([state.client], Math.floor(state.at), null);
    }
  });
  byId("day").addEventListener("change", function () {
    if (startOf(byId("day").value) !== null) {
      load(byId("day").value, null, null);
    }
  });
  byId("earlier").addEventListener("click", function () {
    load(moved(state.day, -1), null, null);
  });
  byId("later").addEventListener("click", function () {
    load(moved(state.day, 1), null, null);
  });
}

/* Show the day and the moment that the address names. A moment decides its own date, whatever day
   stands beside it, and has a fraction of three digits at most. An address with neither leads to
   the day that was shown before, or to today. It ends once all of that is there, so that the entry
   module learns of an error on the way. */
export async function show(words) {
  const at = /^\d{1,12}(\.\d{1,3})?$/.test(words.at || "") ? words.at : null;
  const named = at !== null ? dayOf(Number(at)) : words.day;
  const day = startOf(named) === null ? state.day || dayOf() : named;
  if (state.fresh || day !== state.day) {
    await load(day, words.client, at);
  } else if (words.client && at !== null &&
             (words.client !== state.client || at !== state.written)) {
    await choose(words.client, at);
  } else {
    note();
  }
}

/* No recording plays on. The day is asked for anew when the view comes into sight again, and the
   moment is chosen again that the address has kept. With `over` nothing of the job stays, and
   which day of the next one is shown, the address says. */
export function leave(over) {
  state.fresh = true;
  quiet();
  if (over) {
    Object.assign(state, { day: null, clients: {}, apart: [], rows: [], meetings: [] });
    empty(byId("bars"));
    empty(byId("meetings"));
    byId("met").textContent = "";
    byId("day").value = "";
    byId("shown").hidden = true;
  }
}

/* One day */

async function load(day, client, at) {
  const turn = ++turnOf.day;
  const job = page.job();
  state.fresh = false;
  state.day = day;
  state.start = startOf(day);
  state.end = startOf(moved(day, 1));
  quiet();
  if (state.clock !== whose()) {
    state.clock = whose();
    byId("shown").hidden = true;
  }
  byId("day").value = day;
  page.title(longDay(day));
  /* In the name of the tab the day is short. */
  document.title = "JobOS: " + job.name + ", " + day;
  /* The moment stays in the address until it is known whether there is a bar for it. */
  page.note({ day: day, client: client, at: at });
  let answers;
  try {
    answers = await Promise.all([
      page.ask("clients"),
      page.ask("timeline", { job: job.slug }, { start: state.start, end: state.end }),
      page.ask("meetings", { job: job.slug }, { start: state.start - REACH, end: state.end })
    ]);
    answers = await Promise.all(answers.map(function (answer) {
      return answer.json();
    }));
  } catch (found) {
    if (turn === turnOf.day) {
      byId("shown").hidden = true;
      page.say(sentence(found));
    }
    return;
  }
  if (turn !== turnOf.day) {
    return;
  }
  state.clients = {};
  answers[0].clients.forEach(function (one) {
    if (one.job === job.slug) {
      state.clients[one.id] = one;
    }
  });
  const stretches = answers[1].stretches.filter(function (stretch) {
    return stretch.end > state.start && stretch.start < state.end;
  });
  state.meetings = answers[2].meetings.filter(function (meeting) {
    return meeting.end > state.start && meeting.start < state.end;
  });
  draw(stretches);
  list();
  page.say(stretches.length ? "" : SAYS.nothing);
  byId("shown").hidden = false;
  if (client && at !== null && rowOf(client)) {
    await choose(client, at);
  } else {
    note();
  }
}

/* Write the day and the chosen moment into the address. */
function note() {
  page.note({ day: state.day, client: state.client, at: state.written });
}

/* The pairing and the moment that are chosen from now on. The moment is a number, or a text where
   the address names it. How it is written decides what the server gives for it: with a fraction,
   also with `.000`, it is the picture that was read for its words at exactly that moment. */
function chose(client, at) {
  state.client = client;
  state.at = at === null ? null : Number(at);
  state.written = at === null ? null : String(at);
}

function nameOf(client) {
  return state.clients[client] ? state.clients[client].name : client;
}

/* The computer that a pairing is one of. A computer that is paired anew leaves its
   earlier pairings behind, and the server says which one stands for them all. */
function computerOf(client) {
  return state.clients[client] ? state.clients[client].computer : client;
}

/* The pairing that a bar goes by. The bar of a computer shows what all of its pairings
   recorded, and goes by the one that stands for them. Where a computer has a bar for
   each pairing, each goes by its own. */
function barOf(client) {
  const computer = computerOf(client);
  return state.apart.indexOf(computer) < 0 ? computer : client;
}

function rowOf(client) {
  return state.rows.filter(function (row) {
    return row.client === barOf(client);
  })[0];
}

/* The computers of which two pairings recorded at the same time on this day, for longer
   than the files of one recorder can overlap. Only the name says that pairings are one
   computer's, and these are taken for two computers that had one name. One bar could not
   say whose picture a click on it means, so each of the pairings has a bar of its own on
   such a day. */
function doubled(stretches) {
  const found = [];
  stretches.forEach(function (one) {
    stretches.forEach(function (other) {
      if (one.client !== other.client && one.start <= other.start &&
          other.start < one.end - LATE &&
          computerOf(one.client) === computerOf(other.client)) {
        found.push(computerOf(one.client));
      }
    });
  });
  return found;
}

/* The pairing to ask for a moment of a bar: the one whose stretch holds it, or else the
   one that recorded last before it. Both are the one whose stretch was the last to begin
   by then, because the stretches of one bar follow one another, and where two overlap by
   some seconds the later one holds them too. Where none had begun on this day, it is
   `client`, the pairing that was named. */
function askedOf(client, at) {
  const row = rowOf(client);
  let found = client;
  if (row) {
    row.own.forEach(function (stretch) {
      if (stretch.start <= at) {
        found = stretch.client;
      }
    });
  }
  return found;
}

/* The pairings to ask, in turn, for what follows a recording of the pairing `client` that
   ended at the moment `at`: those of its bar whose stretch holds the moment, or begins no
   more than LATE seconds after it, the earliest first. The first of them need not have a
   picture after the moment. A stretch lasts as long as its sound does, and to the end of a
   period where nobody said when its last file ended. Where the bar has none, it is
   `client`, and the server says that nothing follows. */
function askedAfter(client, at) {
  const row = rowOf(client);
  const next = (row ? row.own : []).filter(function (stretch) {
    return stretch.start <= at + LATE && at < stretch.end;
  });
  return next.length ? next.map(function (stretch) { return stretch.client; }) : [client];
}

/* A stretch or a meeting as it lies within the day: where it begins, counted from the
   day's start, and how long it is. */
function within(from, to) {
  const first = Math.max(from, state.start);
  return { x: first - state.start, width: Math.max(0, Math.min(to, state.end) - first) };
}

function draw(stretches) {
  const bars = byId("bars");
  const length = state.end - state.start;
  const began = {};
  state.apart = doubled(stretches);
  /* The server gives the stretches in the order of time, so the first of each bar is
     where its recording of the day began. A bar can have a meeting and no stretch: a
     meeting is widened, and one of the evening before can reach into the day. */
  stretches.concat(state.meetings).forEach(function (found) {
    const client = barOf(found.client);
    if (began[client] === undefined) {
      began[client] = found.start;
    }
  });
  const clients = Object.keys(began).sort(function (one, other) {
    return nameOf(one).localeCompare(nameOf(other)) || began[one] - began[other] ||
      (one < other ? -1 : 1);
  });
  empty(bars);
  state.rows = clients.map(function (client) {
    const row = make("div", "row");
    const name = make("p", "computer", nameOf(client));
    /* Two bars of one name are told apart by the identifiers of their pairings. */
    if (clients.some(function (other) {
      return other !== client && nameOf(other) === nameOf(client);
    })) {
      name.appendChild(make("span", "which", client));
    }
    const bar = make("div", "bar");
    bar.tabIndex = 0;
    bar.setAttribute("role", "slider");
    bar.setAttribute("aria-label", "The day of " + nameOf(client));
    bar.setAttribute("aria-describedby", "keys");
    bar.setAttribute("aria-valuemin", String(state.start));
    bar.setAttribute("aria-valuemax", String(state.end - 1));
    bar.setAttribute("aria-valuenow", String(state.start));
    bar.setAttribute("aria-valuetext", SAYS.choose);
    const drawing = drawn("svg", "day", {
      viewBox: "0 0 " + length + " 12", preserveAspectRatio: "none",
      "aria-hidden": "true", focusable: "false"
    });
    const own = stretches.filter(function (stretch) {
      return barOf(stretch.client) === client;
    });
    own.forEach(function (stretch) {
      const place = within(stretch.start, stretch.end);
      drawing.appendChild(drawn("rect", "stretch",
        { x: place.x, y: 5, width: place.width, height: 7 }));
    });
    state.meetings.forEach(function (meeting) {
      if (barOf(meeting.client) === client) {
        const place = within(meeting.start, meeting.end);
        drawing.appendChild(drawn("rect", "meeting",
          { x: place.x, y: 0, width: place.width, height: 3 }));
      }
    });
    const now = drawn("line", "now", { x1: 0, x2: 0, y1: 0, y2: 12 });
    now.setAttribute("visibility", "hidden");
    drawing.appendChild(now);
    bar.appendChild(drawing);
    bar.addEventListener("click", function (event) {
      choose(client, pointed(event.clientX, drawing.getBoundingClientRect(), own));
    });
    bar.addEventListener("keydown", function (event) {
      stepped(event, client, own);
    });
    row.appendChild(name);
    row.appendChild(bar);
    bars.appendChild(row);
    return { client: client, own: own, bar: bar, now: now };
  });
  if (clients.length) {
    bars.appendChild(ruler());
  }
}

/* The hours of the day, as the clock shows them. Each begins where it does on the bars, because it
   takes as much of the row as it is long: an hour that a change of the clock cuts short has a class
   for that (`q1` to `q3`, the quarters of an hour that it has). The other classes say which hours
   show their number (`page.css`). Behind the name of one that comes twice stands its offset. */
function ruler() {
  const list = make("ol", "hours");
  list.setAttribute("aria-hidden", "true");
  marks(state.start, state.end).forEach(function (one, index, all) {
    const next = all[index + 1];
    const quarters = Math.round(((next ? next.start : state.end) - one.start) / 900);
    const number = parseInt(one.name, 10);
    const item = make("li", quarters < 4 ? "q" + quarters : "");
    item.classList.toggle("third", number % 3 === 0);
    item.classList.toggle("sixth", number % 6 === 0);
    item.classList.toggle("twice", one.name !== String(number));
    item.appendChild(make("span", "", one.label));
    list.appendChild(item);
  });
  return list;
}

/* The moment that a click on a bar chooses: the one under the pointer, or, where that
   one was not recorded, the nearest recorded moment that the pointer's pixel shows. The
   bar of a whole day shows about a minute in each pixel and draws a pixel as recorded
   when any second of it was, so the first second of a pixel that looks recorded need
   not be. A pixel that shows no recorded moment gives the one under the pointer. `x` is
   where the pointer is, `box` where the drawing lies, which is the bar without its
   border, and `own` the stretches of the bar's computer. */
function pointed(x, box, own) {
  const length = state.end - state.start;
  function second(place) {
    return state.start + Math.max(0, (place - box.left) * length / box.width);
  }
  const at = Math.min(state.end - 1, Math.floor(second(x)));
  const first = Math.floor(second(Math.floor(x)));
  const last = Math.min(state.end, Math.ceil(second(Math.floor(x) + 1))) - 1;
  let chosen = at;
  let away = Infinity;
  own.forEach(function (stretch) {
    const from = Math.max(stretch.start, first);
    const to = Math.min(stretch.end - 1, last);
    const near = Math.min(to, Math.max(from, at));
    if (from <= to && Math.abs(near - at) < away) {
      chosen = near;
      away = Math.abs(near - at);
    }
  });
  return chosen;
}

/* Where a step to the moment `at` lands: there where it was recorded, and else at the
   nearest recorded moment of the day in the direction of the step, `way`, which is 1 for
   forward and -1 for back. That is where the next stretch begins, or the last second of
   the stretch before. Null where nothing was recorded in that direction. */
function landed(at, way, own) {
  let found = null;
  let away = Infinity;
  own.forEach(function (stretch) {
    const last = Math.min(state.end, stretch.end) - 1;
    const near = way > 0 ? Math.max(stretch.start, at) : Math.min(last, at);
    if (stretch.start <= near && near <= last && Math.abs(near - at) < away) {
      found = near;
      away = Math.abs(near - at);
    }
  });
  return found;
}

/* The keys of a bar. An arrow key moves the moment by a minute, and with Shift by ten:
   right and up lead forward, left and down lead back. A step lands on a recorded moment
   (`landed`), and where there is none in its direction the moment stays. Home and End
   lead to where the computer's recording of the day begins and ends, and Enter and the
   space bar show the screen of the moment anew. Every other key is the browser's, the
   page keys among them, which scroll the page. So is every key that is pressed with Alt,
   Ctrl or the command key: Alt with an arrow key is a browser's way back and forward. */
function stepped(event, client, own) {
  if (event.altKey || event.ctrlKey || event.metaKey) {
    return;
  }
  const ways = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 };
  const way = ways[event.key];
  const first = own.length ? Math.max(state.start, own[0].start) : state.start;
  const last = own.length ? Math.min(state.end, own[own.length - 1].end) - 1 : state.end - 1;
  const here = barOf(state.client) === client && state.at !== null;
  let at = here ? state.written : first;
  if (way) {
    at = landed(Math.floor(at) + way * (event.shiftKey ? 600 : 60), way, own);
  } else if (event.key === "Home") {
    at = first;
  } else if (event.key === "End") {
    at = last;
  } else if (event.key !== "Enter" && event.key !== " ") {
    return;
  }
  event.preventDefault();
  if (at !== null) {
    choose(client, at, true);
  }
}

function list() {
  const meetings = byId("meetings");
  empty(meetings);
  state.meetings.forEach(function (meeting) {
    const button = make("button", "");
    button.type = "button";
    button.appendChild(make("span", "span",
      minute(meeting.start) + " to " + minute(meeting.end)));
    button.appendChild(document.createTextNode(" "));
    let more = Math.round((meeting.end - meeting.start) / 60) + " min, " +
      nameOf(meeting.client) + ", " + (STANDS[meeting.transcript] || meeting.transcript);
    if (meeting.reason) {
      more += ": " + meeting.reason;
    }
    if (meeting.long) {
      more += " (a long one: it may be more than one meeting)";
    }
    button.appendChild(make("span", "more", more));
    button.addEventListener("click", function () {
      /* This meeting is meant, also where another one holds the moment too. */
      if (meeting.id !== state.heard) {
        hear(meeting);
      }
      choose(meeting.client, Math.max(meeting.start, state.start));
      byId("screen-head").scrollIntoView({ block: "nearest" });
    });
    const item = make("li");
    item.appendChild(button);
    meetings.appendChild(item);
    meeting.button = button;
  });
  byId("met").textContent = state.meetings.length ? "" : "No meeting was found on this day.";
}

/* The screen at a moment, and the recording played from there */

/* Back to a page on which no moment is chosen. */
function quiet() {
  turned();
  turnOf.heard += 1;
  chose(null, null);
  state.played = null;
  page.player.stop();
  page.player.still(null);
  byId("play").disabled = true;
  byId("trouble").textContent = "";
  byId("moment").textContent = SAYS.choose;
  state.heard = null;
  state.turns = [];
  empty(byId("turns"));
  byId("heard").textContent = SAYS.heard;
}

/* Show where the chosen moment lies: on the bars, in words, in the address, in the
   list of meetings and among the turns. */
function marked() {
  const client = barOf(state.client);
  state.rows.forEach(function (row) {
    const chosen = row.client === client && state.at !== null;
    row.now.setAttribute("visibility", chosen ? "visible" : "hidden");
    if (chosen) {
      row.now.setAttribute("x1", String(state.at - state.start));
      row.now.setAttribute("x2", String(state.at - state.start));
      row.bar.setAttribute("aria-valuenow", String(state.at));
      row.bar.setAttribute("aria-valuetext", time(state.at));
    } else {
      row.bar.setAttribute("aria-valuenow", String(state.start));
      row.bar.setAttribute("aria-valuetext", SAYS.choose);
    }
  });
  byId("moment").textContent = nameOf(state.client) + ", " + time(state.at);
  note();
  /* The server finds the meetings pairing by pairing and widens each a little, so two of
     one computer can hold the same moment. The one that is shown already stays. */
  const held = state.meetings.filter(function (one) {
    return barOf(one.client) === client && one.start <= state.at && state.at < one.end;
  });
  const meeting = held.filter(function (one) {
    return one.id === state.heard;
  })[0] || held[0] || null;
  state.meetings.forEach(function (one) {
    if (one === meeting) {
      one.button.setAttribute("aria-current", "true");
    } else {
      one.button.removeAttribute("aria-current");
    }
  });
  if ((meeting ? meeting.id : null) !== state.heard) {
    hear(meeting);
  }
  let spoken = null;
  state.turns.forEach(function (turn) {
    if (turn.start <= state.at + 1) {
      spoken = turn;
    }
    turn.button.removeAttribute("aria-current");
  });
  if (spoken) {
    spoken.button.setAttribute("aria-current", "true");
  }
}

function rested() {
  return new Promise(function (resolve) {
    setTimeout(resolve, REST);
  });
}

/* A click on a bar or on a meeting, a key on a bar, or an address: the screen of a
   computer at that moment, as a picture. `named` is a pairing of the computer, and the
   one that recorded the moment is asked. `at` is what `chose` takes. `held` says that the moment
   may move on at once, as it does under a key. */
async function choose(named, at, held) {
  const trouble = byId("trouble");
  const turn = turned();
  const signal = underWay.signal;
  const client = askedOf(named, Number(at));
  state.played = null;
  page.player.stop();
  chose(client, at);
  trouble.textContent = "";
  byId("play").disabled = false;
  marked();
  if (held) {
    await rested();
    if (turn !== turnOf.screen) {
      return;
    }
  }
  let blob;
  try {
    const width = Math.round(byId("screen").clientWidth * (window.devicePixelRatio || 1));
    blob = await (await page.ask("frame", { job: page.job().slug },
      { at: at, client: client, width: Math.max(320, Math.min(1920, width)) },
      signal)).blob();
  } catch (found) {
    if (turn === turnOf.screen) {
      page.player.still(null);
      trouble.textContent = sentence(found);
      reveal(trouble);
    }
    return;
  }
  if (turn !== turnOf.screen) {
    return;
  }
  page.player.still(blob, "The screen of " + nameOf(client) + " at " + time(at));
}

/* Play the recording that holds the moment, from the moment on, which is a whole second here. It is
   asked of the first of the pairings `clients`. `after` is the recording that was played to its
   end, when this one is to follow it. The next pairing is asked then where one has nothing that
   follows. */
async function play(clients, at, after) {
  const button = byId("play");
  const trouble = byId("trouble");
  const turn = turned();
  const signal = underWay.signal;
  const client = clients[0];
  trouble.textContent = "";
  button.disabled = true;
  let response;
  let blob;
  try {
    response = await page.ask("play", { job: page.job().slug }, { client: client, at: at },
      signal);
    blob = await response.blob();
  } catch (found) {
    if (turn === turnOf.screen) {
      const over = after && found instanceof Trouble && found.error === "no_picture";
      if (over && clients.length > 1) {
        return play(clients.slice(1), at, after);
      }
      button.disabled = false;
      trouble.textContent = over ? SAYS.ends : sentence(found);
      /* A recording that ends while the person reads something else on the page does not
         take the page away from it. */
      if (!after) {
        reveal(trouble);
      }
    }
    return;
  }
  if (turn !== turnOf.screen) {
    return;
  }
  button.disabled = false;
  const start = Number(response.headers.get("X-JobOS-Start"));
  if (after && start <= after.start) {
    trouble.textContent = SAYS.ends;
    return;
  }
  state.client = client;
  const played = { client: client, start: start,
                   end: Number(response.headers.get("X-JobOS-End")) };
  state.played = played;
  page.player.play(blob, {
    start: start,
    /* A recording that follows another is played from its first picture. */
    from: after ? 0 : Number(response.headers.get("X-JobOS-At")),
    end: null,
    moved: function (second) {
      if (second !== state.at && second >= state.start && second < state.end) {
        chose(client, second);
        marked();
      }
    },
    over: function () {
      const next = Math.ceil(played.end);
      return play(askedAfter(client, next), next, played);
    },
    failed: function () {
      trouble.textContent = SAYS.unplayable;
    }
  });
}

/* A click on a turn: move the player there. A moment that the recording in the player
   holds needs no new file. */
function moveTo(client, at) {
  const played = state.played;
  if (!(played && played.client === client && at < played.end && page.player.seek(at))) {
    chose(client, at);
    byId("play").disabled = false;
    marked();
    play([client], at, null);
  }
}

/* What was said in the meeting that holds the chosen moment */

async function hear(meeting) {
  const turn = ++turnOf.heard;
  const turns = byId("turns");
  const heard = byId("heard");
  state.heard = meeting ? meeting.id : null;
  state.turns = [];
  empty(turns);
  if (!meeting) {
    heard.textContent = SAYS.heard;
    return;
  }
  heard.textContent = "";
  let answer;
  try {
    answer = await (await page.ask("transcript",
      { job: page.job().slug, meeting: meeting.id })).json();
  } catch (found) {
    if (turn === turnOf.heard) {
      heard.textContent = sentence(found);
    }
    return;
  }
  if (turn !== turnOf.heard) {
    return;
  }
  const stands = answer.meeting.transcript;
  if (stands !== "ready") {
    heard.textContent = "This meeting has " + (STANDS[stands] || stands) +
      (answer.meeting.reason ? ": " + answer.meeting.reason : ".");
    return;
  }
  if (!answer.turns.length) {
    heard.textContent = SAYS.unsaid;
    return;
  }
  answer.turns.forEach(function (said) {
    const button = make("button", "turn " + (said.side === "me" ? "me" : "them"));
    button.type = "button";
    button.appendChild(make("span", "when", time(said.start)));
    button.appendChild(document.createTextNode(" "));
    button.appendChild(make("span", "who", said.side === "me" ? "me" : "them"));
    button.appendChild(document.createTextNode(" "));
    button.appendChild(make("span", "words", said.text));
    button.addEventListener("click", function () {
      moveTo(meeting.client, Math.floor(said.start));
    });
    const item = make("li");
    item.appendChild(button);
    turns.appendChild(item);
    state.turns.push({ start: said.start, button: button });
  });
  if (state.at !== null) {
    marked();
  }
}
