/* The view of the last hours or of one day: a bar for each computer with the stretches of its
   recording and its meetings, the screen at the chosen moment and the recording played from there,
   the transcript of the meeting that holds the moment, and the list of the meetings.

   Its words in the address are the day, the pairing that is asked and the moment, so that a link
   to a moment can be kept, and those of the chosen stretch (`stretch.js`). The last hours have no
   day in the address. They are asked for again every minute, and so is the day that runs, with the
   words of the meeting whose transcript is shown: that one may still be going on. What is deleted
   while the page is open goes from the view as well, on every day. */

import {
  SAYS, Trouble, byId, drawn, empty, fetching, make, presses, quoted, reveal, sentence
} from "./common.js";
import {
  dayOf, lastHours, longDay, marks, minute, moved, nearest, shortDay, startOf, time, whose
} from "./clock.js";
import * as downloads from "./downloads.js";
import * as front from "./front.js";
import * as records from "./records.js";
import * as stretch from "./stretch.js";

/* A key that is held down moves the moment many times a second, and each picture is cut
   by a program that the server starts. So the picture is asked for once the moment has
   rested for this many milliseconds. */
const REST = 200;

/* A meeting that began before the stretch that is shown can reach into it. So the meetings are
   asked for from this many seconds before its start. */
const REACH = 12 * 3600;

/* A recorder goes on with a file until the next one is open, and the server believes an
   end of up to this many seconds after the file's period (`LATE_SECONDS` of its timeline).
   Where the next pairing of a computer sent a file that the one before had left, the
   recordings of the two can overlap by as much. A file that begins up to this many seconds
   after another one's end is the one that follows it.
   A client takes the moment at which a file was closed for its end, unless the last picture lies
   more than this many seconds before it (`recording_end` of its uploader). */
const LATE = 10;

/* The server gives the files that begin in the time that is asked for. One that holds a moment
   began no more than this many seconds before it: a period, and LATE. */
const BEFORE = 300 + LATE;

/* Where the transcript of a meeting stands, in words. */
const STANDS = {
  ready: "transcript ready",
  waiting: "waiting for its transcript",
  running: "its transcript is being made",
  unavailable: "no transcript",
  failed: "no transcript"
};

/* Where it stands while a recording of the meeting is still to be heard. */
const COMING = ["waiting", "running"];

/* Why a stretch of a meeting has no words that will have some, as the server says it (`BEING_MADE`
   of its `hearing`). */
const BEING_MADE = "being made into words";

/* What a sound file holds, in words, by the word that the server has for it. A video counts as
   speech, because the measurement cannot tell the two apart. */
const HEARD = {
  speech: "somebody spoke or a video played",
  quiet: "quiet",
  unheard: "recorded, its sound is not measured"
};

/* What stands behind the name of a computer that does not record now, by the word that the server
   has for what it does (`timeline.state`). The view of the computers has a sentence for each. */
const NOW = {
  paused: "paused now",
  locked: "locked now",
  dark: "screen off now",
  no_session: "nobody logged in now",
  consent_needed: "not allowed yet",
  opening: "opening now",
  share_ended: "sharing ended",
  unbound: "not paired yet",
  ring_away: "ring not found",
  disk_full: "disk full",
  stopped: "stopped",
  unreadable: "report not readable"
};

/* What the entry module gives this view (`init`), and the place of the record over the words. */
let page = null;
let record = null;

const state = {
  fresh: true,          /* whether nothing was asked for since the view came into sight, or no
                           answer came */
  answered: false,      /* whether a question of the minute was answered since then */
  deleted: null,        /* the newest deletion of the job that what is shown goes by */
  clock: null,          /* whose clock the times in the view go by */
  day: null,            /* the day shown, as YYYY-MM-DD by that clock, or null: the last hours */
  start: 0,             /* the first second that is shown and the first one behind it, since 1970 */
  end: 0,
  drawn: null,          /* what the bars and the list say, or null while they wait for it */
  loads: null,          /* the day, the moment and the stretch that are waited for, as a text */
  clients: {},          /* the pairings of the job, by identifier */
  apart: [],            /* the computers that have a bar for each pairing now */
  rows: [],             /* the bars, with the stretches that each shows and what is heard in them */
  pointer: null,        /* the bar and the moment under the pointer */
  meetings: [],
  known: { stretches: [], meetings: [] },   /* all that was answered of the recordings and the
                           meetings, which is more than is shown where the chosen stretch is */
  named: null,          /* the stretch of the address that no answer came for */
  client: null,         /* the pairing and the moment chosen */
  at: null,
  written: null,        /* the moment as the address writes it (`chose`) */
  offered: false,       /* whether the page chose the moment by itself (`newest`) */
  heard: null,          /* the meeting whose transcript is shown, and its lines (`spelled`) */
  lines: [],
  spoken: null,         /* the turn among them to which their list has followed the moment */
  pictured: 0,          /* the request (`turnOf.screen`) whose picture is shown */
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

/* Something else is to be on the screen from now on. That ends the watching of a stretch, unless it
   is `watched`, a file or a moment of that stretch. */
function turned(watched) {
  underWay.abort();
  underWay = new AbortController();
  turnOf.screen += 1;
  if (!watched) {
    stretch.unwatched();
  }
  return turnOf.screen;
}

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(again, missed);
  page.keys(keyed);
  record = records.room(page, byId("record"), function (at) {
    const { client } = state.known.meetings.find(function (one) { return one.id === state.heard; });
    return page.link("timeline", { client: client, at: at, day: state.day && dayOf(at) });
  });
  downloads.init({ page: page, name: nameOf, ends: stretch.ends });
  stretch.init({
    page: page, range: range, row: rowOf, client: foremost, name: nameOf, recorded: recorded,
    held: held, meetings: overlapping, entry: entry, hear: listen, look: choose, still: still,
    turn: function () {
      turned(true);
      state.played = null;
      return underWay.signal;
    },
    moved: function (client, second) {
      byId("play").disabled = false;
      reached(client, second);
    },
    changed: function () {
      note();
      under();
    }
  });
  byId("play").addEventListener("click", function () {
    if (state.client && state.at !== null) {
      play([state.client], Math.floor(state.at), null);
    }
  });
  presses(byId("enlarge"), enlarged);
  byId("day").addEventListener("change", function () {
    if (startOf(byId("day").value) !== null) {
      load(byId("day").value, null, null);
    }
  });
  byId("last").addEventListener("click", function () {
    load(null, null, null);
  });
  byId("earlier").addEventListener("click", function () {
    load(moved(state.day || dayOf(), -1), null, null);
  });
  byId("later").addEventListener("click", function () {
    load(state.day ? moved(state.day, 1) : dayOf(), null, null);
  });
}

/* Show the day, the moment and the stretch that the address names, or the last hours where it names
   no day. A moment decides its own date, whatever day stands beside it, and so does a stretch by
   its first moment, also for a moment that lies in it. One without a day is shown in the last hours
   if it lies in them. A moment has a fraction of three digits at most. All of that is there when
   this ends, so that the entry module learns of an error on the way. */
export async function show(words) {
  const at = /^\d{1,12}(\.\d{1,3})?$/.test(words.at || "") ? words.at : null;
  const named = stretch.read(words);
  const lies = named && (at === null || named.from <= Number(at) && Number(at) <= named.to);
  let day = startOf(words.day) === null ? null : words.day;
  if (at !== null || named) {
    const last = lastHours();
    const moment = at === null ? named.from : Number(at);
    if (day !== null || moment < last.start || moment >= last.end) {
      day = dayOf(lies ? named.from : moment);
    }
  }
  const other = named && !stretch.same(named);
  /* While the bars wait for an answer there is none on which a moment or a stretch could be chosen,
     and the answer would choose what was asked for before. So another address is asked for anew. */
  if (!state.fresh && state.loads === waited(day, words.client, at, named)) {
    return;
  }
  if (state.fresh || state.loads || day !== state.day ||
      other && (named.from < state.start || named.to > state.end)) {
    await load(day, words.client, at, named);
    return;
  }
  if (other) {
    stretch.open(named);
  }
  const client = words.client || recordedNear(at);
  if (client && at !== null &&
      (client !== state.client || at !== state.written || state.offered)) {
    await choose(client, at);
  } else {
    note();
  }
}

/* No recording plays on. Everything is asked for anew when the view comes into sight again, and the
   moment is chosen again that the address has kept. With `over` nothing of the job stays, and
   which day of the next one is shown, the address says. */
export function leave(over) {
  state.fresh = true;
  state.answered = false;
  quiet();
  downloads.left();
  if (over) {
    Object.assign(state, { day: null, clients: {}, apart: [], rows: [], meetings: [],
                           known: { stretches: [], meetings: [] } });
    empty(byId("bars"));
    empty(byId("meetings"));
    empty(byId("day-work"));
    byId("met").textContent = "";
    under();
    byId("day").value = "";
    byId("shown").hidden = true;
  }
}

/* The first moment that the view shows and the first one behind it, for what is built on it. */
export function range() {
  return { first: state.start, last: state.end };
}

/* The last hours, or one day */

/* What the server has from one moment to another: the recordings, with what is heard in them and
   the newest one of the job, and the meetings. The stretch `chosen` can reach further, and what it
   needs is asked for with that. What was recorded at the moment `at` is asked for too, which the
   last hours can have left behind. */
async function asked(start, end, chosen, at = null) {
  const job = { job: page.job().slug };
  const first = chosen && chosen.from < start ? chosen.from - BEFORE : start;
  const last = chosen ? Math.max(end, chosen.to) : end;
  const answers = await Promise.all([
    page.ask("timeline", job, { start: first, end: last, sound: 1 }),
    page.ask("meetings", job, { start: first - REACH, end: last, open: 1 })
  ].concat(at === null || first <= at && at < last ? [] : page.ask("timeline", job,
    { start: Math.floor(at) - BEFORE, end: Math.floor(at) + 1 })));
  return Promise.all(answers.map(function (answer) {
    return answer.json();
  }));
}

function waited(day, client, at, named) {
  return JSON.stringify([day, client, at, named || null]);
}

/* Show a day, or the last hours where `day` is null, with a moment of the pairing `client` and with
   a stretch, or without them. */
async function load(day, client, at, named) {
  const turn = ++turnOf.day;
  state.loads = waited(day, client, at, named);
  state.fresh = false;
  state.day = day;
  state.drawn = null;
  if (day === null) {
    Object.assign(state, lastHours());
  } else {
    state.start = startOf(day);
    state.end = startOf(moved(day, 1));
  }
  quiet();
  if (state.clock !== whose()) {
    state.clock = whose();
    byId("shown").hidden = true;
  }
  byId("day").value = day || "";
  byId("later").setAttribute("aria-label", day === null ? "Today" : "The day after");
  empty(byId("day-work"));
  if (day !== null) {
    const link = make("a", "", "The work of this day");
    link.href = page.link("work", { day: day, date: day });
    byId("day-work").append(link);
  }
  if (day === null) {
    page.title(byId("last").textContent);
  } else {
    page.title(longDay(day));
    /* In the name of the tab the day is short. */
    document.title = "JobOS: " + page.job().name + ", " + day;
  }
  /* The moment and the stretch stay in the address until it is known whether there is a bar for
     them. */
  page.note(Object.assign({ day: day, client: client, at: at }, stretch.words(named)));
  let answers;
  try {
    answers = await Promise.all([
      page.ask("clients").then(function (answer) {
        return answer.json();
      }),
      asked(state.start, state.end, named)
    ]);
  } catch (found) {
    if (turn === turnOf.day) {
      /* What was asked for is kept, for when it is asked for again. */
      state.fresh = true;
      state.named = named;
      chose(client, at);
      byId("shown").hidden = true;
      page.say(sentence(found));
    }
    return;
  }
  if (turn !== turnOf.day) {
    return;
  }
  state.loads = null;
  taken(answers[0].clients, answers[1]);
  byId("shown").hidden = false;
  downloads.show();
  if (named) {
    stretch.open(named);
  }
  const shown = client || recordedNear(at);
  if (shown && at !== null && rowOf(shown)) {
    await choose(shown, at);
  } else if (at === null && !named) {
    await newest();
  } else {
    note();
  }
}

/* The bar on which a moment is shown that comes without a computer, as a time in an answer of the
   agent does: the one that was recorded then, or else the one that was recorded nearest to it. Null
   without a moment, and where nothing was recorded. */
function recordedNear(at) {
  const moment = Number(at);
  function far(row) {
    return Math.min(...row.own.map(function (one) {
      return Math.max(one.start - moment, moment - one.end, 0);
    }));
  }
  const row = at === null ? null : state.rows.filter(function (one) {
    return one.own.length;
  }).sort(function (one, other) {
    return far(one) - far(other);
  })[0];
  return row ? row.client : null;
}

/* Choose the last moment that has a picture on the bar of the computer that recorded it. So who
   opens a range and names no moment sees a picture, and need not hit a block of a few pixels. The
   sound of a recording comes before its picture, so a stretch that has sound alone is passed over,
   unless no other has more. */
async function newest() {
  const all = state.rows.flatMap(function (one) {
    return one.own;
  });
  const pictured = all.filter(function (one) {
    return one.video_bytes;
  });
  const last = (pictured.length ? pictured : all).sort(function (one, other) {
    return lastOf([other]) - lastOf([one]);
  })[0];
  if (last) {
    await edge(last.client, lastOf([last]), 1, [last], true);
  }
}

/* Whether what is shown reaches to now: the last hours do, and the day that runs. */
function runs() {
  return state.day === null || state.day === dayOf();
}

/* The question of the minute was answered. While what is shown reaches to now, ask for it again:
   the hour may be another one by now, and a computer that records sends a file every five minutes.
   The first question since the view came into sight was asked together with what `load` asks for.
   Where `load` had no answer it is called again, and while it waits for one it is let be. While a
   bar is dragged over it is not drawn anew, and the next minute does it. The chosen moment stays.
   Where nothing was recorded until now, one is chosen as when the range is opened. The words that
   are shown of a meeting are asked for again as well: there can be more of them. A day that is over
   is asked for again once the record that is shown is another one or gone, and once something was
   deleted, by a command for example: the answer names the newest deletion of the job. Then what was
   deleted goes from the screen as well (`gone`). */
async function again(found) {
  const first = !state.answered;
  const less = found.deleted !== state.deleted;
  state.answered = true;
  if (first) {
    state.deleted = found.deleted;
  } else {
    downloads.again();
  }
  if (first || !runs() && !less && !await record.again()) {
    return;
  }
  if (state.fresh) {
    return load(state.day, state.client, state.written, state.named);
  }
  if (state.drawn === null) {
    return;
  }
  const turn = ++turnOf.day;
  const now = state.day === null ? lastHours() : { start: state.start, end: state.end };
  let answer;
  try {
    answer = await asked(now.start, now.end, stretch.chosen(),
      !less ? null : state.played ? state.played.start : state.at);
  } catch (trouble) {
    if (turn === turnOf.day) {
      missed(trouble);
    }
    return;
  }
  if (turn === turnOf.day && !stretch.dragging()) {
    const bare = !state.known.stretches.length;
    const heard = state.heard;
    Object.assign(state, now, { deleted: found.deleted });
    taken(found.clients, answer);
    if (less) {
      gone();
    }
    if (bare && state.at === null) {
      await newest();
    } else if (heard !== null && heard === state.heard) {
      const shown = state.known.meetings.filter(function (one) { return one.id === heard; })[0];
      await hear(shown, true);
    }
  }
}

/* No answer came. What reaches to now stays as it was drawn, and the page says why nothing new
   comes in. The next answer is drawn whatever it says, which takes the sentence away. */
function missed(trouble) {
  state.answered = true;
  if (runs() && state.drawn !== null) {
    state.drawn = "";
    page.say(sentence(trouble));
  }
}

/* Something was deleted. Where no recording has the picture on the screen any more, or the one that
   is played, the moment is chosen once more, so the view says what it says at every moment without
   a picture. What a recording still has is let be, and not asked for again. */
function gone() {
  const film = state.played;
  if (film ? !held(film.client, film.start)
    : state.pictured === turnOf.screen && !held(state.client, state.at)) {
    still(true);
  }
  stretch.gone();
}

/* Draw what the server answered of the stretch that is shown, for these pairings. Where that is
   drawn already it is left alone. Otherwise the bars and the list are made anew, and the chosen
   moment, its screen, the chosen stretch and the keyboard's place stay. */
function taken(clients, found) {
  const own = clients.filter(function (one) {
    return one.job === page.job().slug;
  });
  const says = JSON.stringify([state.start, state.end, found, own.map(function (one) {
    return [one.id, one.name, one.computer, doing(one)];
  })]);
  if (says === state.drawn) {
    return;
  }
  const place = document.activeElement;
  const bar = state.rows.filter(function (row) { return row.bar === place; })[0];
  const met = state.meetings.filter(function (one) { return one.button === place; })[0];
  state.drawn = says;
  state.clients = {};
  own.forEach(function (one) {
    state.clients[one.id] = one;
  });
  state.known = { stretches: found[0].stretches.concat(found[2] ? found[2].stretches : []),
                  meetings: found[1].meetings };
  const stretches = found[0].stretches.filter(function (one) {
    return one.end > state.start && one.start < state.end;
  });
  state.meetings = found[1].meetings.filter(function (meeting) {
    return meeting.ended > state.start && meeting.began < state.end;
  });
  draw(stretches, found[0].sound);
  list();
  stretch.refresh();
  byId("soon").hidden = !runs();
  if (stretches.length) {
    page.say("");
  } else {
    none(found[0].newest);
  }
  const drawn = bar ? rowOf(bar.client) : met && meetingOf(met.id);
  if (drawn) {
    (drawn.bar || drawn.button).focus({ preventScroll: true });
  }
  if (state.at !== null) {
    marked();
  }
}

function meetingOf(id) {
  return state.meetings.filter(function (one) { return one.id === id; })[0];
}

/* Whether a meeting went on at a moment. One that may still be going on also has what comes after
   its sound: the pictures go on when a call falls silent, and the newest of them is the moment that
   the view chooses by itself. */
function wentOn(meeting, at) {
  return meeting.began <= at && (at < meeting.ended || meeting.so_far);
}

/* The meeting whose transcript belongs to a moment of a bar, or null: one that went on then, or
   else one that has a recording of it, because something can have been said beside the call. The
   server finds the meetings pairing by pairing and widens each a little, so two of one computer can
   hold the same moment. The one whose transcript is shown already stays. */
function meetingAt(client, at) {
  const own = state.known.meetings.filter(function (one) { return barOf(one.client) === client; });
  const held = own.filter(function (one) { return one.start <= at && at < one.end; });
  const on = own.filter(function (one) { return wentOn(one, at); });
  const ended = on.filter(function (one) { return !one.so_far; });
  return [ended, held, on].map(function (found) {
    return found.filter(function (one) { return one.id === state.heard; })[0] || found[0];
  }).filter(Boolean)[0] || null;
}

/* From when to when a meeting lasts, by the minutes that the server gives everybody for it. */
function lasts(meeting) {
  return minute(meeting.began) + " to " + minute(meeting.until) +
    (meeting.so_far ? " so far" : "");
}

/* Whether some words of a meeting are there while others are missing: a recording of it is still to
   be heard, also where nothing on the server can do that now. */
function partly(meeting) {
  return meeting.said_until !== null &&
    (COMING.includes(meeting.transcript) || meeting.transcript === "unavailable");
}

/* Where the transcript of a meeting stands, in words. While more of its words can come, because
   some are missing or because it may still be going on, that is up to when they are there. Of one
   that is over it says "for now", or one would read that it ended then. That is as much as a row of
   the list has room for in one line of a phone. */
function stands(meeting) {
  if (partly(meeting) || meeting.so_far && meeting.transcript === "ready") {
    return "words up to " + minute(nearest(meeting.said_until)) +
      (meeting.so_far ? "" : " for now");
  }
  return STANDS[meeting.transcript] || meeting.transcript;
}

/* Say that nothing was recorded in the stretch that is shown. In the last hours a link leads to the
   day of the job's newest recording, which began at the moment `newest`, if it has one. */
function none(newest) {
  if (state.day !== null) {
    page.say(SAYS.nothing);
  } else if (newest === null) {
    page.say(SAYS.nothing_lately);
  } else {
    const day = dayOf(newest);
    const link = make("a", "", longDay(day));
    link.href = page.link("timeline", { day: day });
    page.say(SAYS.nothing_lately + " The newest recording is of ", link, ".");
  }
}

/* Write the day, the chosen moment and the chosen stretch into the address. A moment that the page
   chose by itself is left out: a tab that is loaded anew the next day shows the last hours of that
   day then, and an address names what a person chose. */
function note() {
  page.note(Object.assign({ day: state.day, client: state.offered ? null : state.client,
                            at: state.offered ? null : state.written },
    stretch.words(stretch.chosen())));
}

/* A time in words, with its date where it lies behind the day that is shown: a stretch that is
   watched or looked at can lead there. */
function dated(at, text) {
  return (at < state.end ? "" : shortDay(dayOf(at)) + ", ") + text;
}

/* The pairing and the moment that are chosen from now on. The moment is a number, or a text where
   the address names it. How it is written decides what the server gives for it: with a fraction,
   also with `.000`, it is the picture that was read for its words at exactly that moment. `offered`
   says that no person chose it. */
function chose(client, at, offered = false) {
  state.client = client;
  state.at = at === null ? null : Number(at);
  state.written = at === null ? null : String(at);
  state.offered = offered;
}

function nameOf(client) {
  return state.clients[client] ? state.clients[client].name : client;
}

/* What a computer does now, in the few words that stand behind its name, or nothing: where it
   records, where its pairing has ended, and on a day that is chosen, because the state is that of
   now and explains no empty stretch. */
function doing(one) {
  if (state.day !== null || one.revoked_at !== null || one.left_at !== null ||
      one.state === "recording") {
    return "";
  }
  if (one.state === null) {
    return one.status === null ? "not here yet" : "no recorder";
  }
  if (one.state === "silent") {
    return "silent since " + minute(one.seen_at);
  }
  return Object.keys(NOW).includes(one.state) ? NOW[one.state] : one.state;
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

/* The pairing by which the bar of the chosen moment goes, or else the first bar. */
function foremost() {
  const row = rowOf(state.client) || state.rows[0];
  return row && row.client;
}

/* The computers of which two pairings recorded at the same time in the stretch that is shown,
   for longer than the files of one recorder can overlap. Only the name says that pairings are
   one computer's, and these are taken for two computers that had one name. One bar could not
   say whose picture a click on it means, so each of the pairings has a bar of its own then. */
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
   some seconds the later one holds them too. Where none had begun by then, it is `client`,
   the pairing that was named. */
function askedOf(client, at) {
  let found = client;
  recordings(client).forEach(function (one) {
    if (one.start <= at) {
      found = one.client;
    }
  });
  return found;
}

/* What was recorded on the bar of a pairing, as far as it was asked for. */
function recordings(client) {
  return state.known.stretches.filter(function (one) {
    return barOf(one.client) === barOf(client);
  });
}

/* What was recorded there between two moments. */
function between(client, from, to) {
  return recordings(client).filter(function (one) {
    return one.start < to && from < one.end;
  });
}

/* Whether anything was, or without `to` at the moment `from`. A moment has three digits behind the
   point at most. */
function held(client, from, to = from + 0.001) {
  return between(client, from, to).length > 0;
}

/* The pairings of the bar of `client` that recorded between two moments, the earliest first. Where
   none did it is the one that the bar goes by. */
function recorded(client, from, to) {
  const found = between(client, from, to).map(function (one) {
    return one.client;
  });
  return found.length ? Array.from(new Set(found)) : [barOf(client)];
}

/* The meetings that went on in a stretch, on its bar. */
function overlapping(one) {
  return state.known.meetings.filter(function (meeting) {
    return barOf(meeting.client) === barOf(one.clients[0]) &&
      meeting.ended > one.from && meeting.began < one.to;
  });
}

/* The pairings to ask, in turn, for what follows a recording of the pairing `client` that
   ended at the moment `at`: those of its bar whose stretch holds the moment, or begins no
   more than LATE seconds after it, the earliest first. The first of them need not have a
   picture after the moment. A stretch lasts as long as its sound does, and to the end of a
   period where nobody said when its last file ended. Where the bar has none, it is
   `client`, and the server says that nothing follows. */
function askedAfter(client, at) {
  const next = recordings(client).filter(function (one) {
    return one.start <= at + LATE && at < one.end;
  });
  return next.length ? next.map(function (one) { return one.client; }) : [client];
}

/* A stretch or a meeting as it lies within what is shown: where it begins, counted from the
   first moment, and how long it is. */
function within(from, to) {
  const first = Math.max(from, state.start);
  return { x: first - state.start, width: Math.max(0, Math.min(to, state.end) - first) };
}

function draw(stretches, sound) {
  const bars = byId("bars");
  const length = state.end - state.start;
  const began = {};
  state.apart = doubled(stretches);
  /* The server gives the stretches in the order of time, so the first of each bar is
     where its recording began. A bar can have a meeting and no stretch, because the two
     are asked for apart. */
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
    const now = state.clients[client] ? doing(state.clients[client]) : "";
    if (now) {
      name.appendChild(make("span", "doing", " · " + now));
    }
    const bar = make("div", "bar");
    bar.tabIndex = 0;
    bar.setAttribute("role", "slider");
    bar.setAttribute("aria-label",
      (state.day === null ? "The last 12 hours of " : "The day of ") + nameOf(client));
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
    const heard = Object.keys(sound).filter(function (one) {
      return barOf(one) === client;
    }).flatMap(function (one) {
      return sound[one];
    });
    /* What was recorded is low, and where somebody spoke it is high. So the two are told apart
       without their color. */
    own.forEach(function (stretch) {
      const place = within(stretch.start, stretch.end);
      drawing.appendChild(drawn("rect", "stretch",
        { x: place.x, y: 10, width: place.width, height: 2 }));
    });
    heard.forEach(function (span) {
      if (span[2] === "speech") {
        const place = within(span[0], span[1]);
        drawing.appendChild(drawn("rect", "speech",
          { x: place.x, y: 5, width: place.width, height: 7 }));
      }
    });
    state.meetings.forEach(function (meeting) {
      if (barOf(meeting.client) === client) {
        const place = within(meeting.began, meeting.ended);
        drawing.appendChild(drawn("rect", "meeting",
          { x: place.x, y: 0, width: place.width, height: 3 }));
      }
    });
    const chosen = drawn("line", "now", { x1: 0, x2: 0, y1: 0, y2: 12 });
    chosen.setAttribute("visibility", "hidden");
    drawing.appendChild(chosen);
    bar.appendChild(drawing);
    const made = { client: client, own: own, heard: heard, bar: bar, drawing: drawing,
                   now: chosen };
    stretch.draggable(made);
    bar.addEventListener("click", function (event) {
      choose(client, pointed(event.clientX, drawing.getBoundingClientRect(), own));
    });
    bar.addEventListener("keydown", function (event) {
      stepped(event, client, own);
    });
    bar.addEventListener("pointermove", function (event) {
      state.pointer = { client: client,
                        at: pointed(event.clientX, drawing.getBoundingClientRect(), own) };
      under();
    });
    bar.addEventListener("pointerleave", function () {
      state.pointer = null;
      under();
    });
    row.appendChild(name);
    row.appendChild(bar);
    bars.appendChild(row);
    return made;
  });
  if (clients.length) {
    bars.appendChild(ruler());
  }
  state.pointer = null;
  under();
}

/* What a bar holds at a moment, and which meeting went on then, in words. Only what was
   measured so is called quiet: a low block can also be sound that nobody has measured, or a picture
   without sound. */
function holds(row, at) {
  function has(from, to) {
    return from <= at && at < to;
  }
  const span = row.heard.filter(function (one) { return has(one[0], one[1]); })[0];
  const recorded = recordings(row.client).some(function (one) { return has(one.start, one.end); });
  const meeting = meetingAt(row.client, at);
  return (span ? HEARD[span[2]] : recorded ? "recorded without sound" : "no recording") +
    (meeting && wentOn(meeting, at) ? ", meeting " + lasts(meeting) : "");
}

/* The line under the bars: what a drag marks, or what is under the pointer, and without a pointer
   what the chosen moment is. Where the bars show neither, and until a person has chosen a moment,
   it says how one is chosen. The line has its sentence as its title too: a window that is wide and
   not high cuts what one line does not hold. */
function under() {
  const place = state.pointer ||
    { client: barOf(state.client), at: state.offered ? null : state.at };
  const row = place.at !== null && place.at >= state.start && rowOf(place.client);
  const marks = stretch.dragging();
  const line = byId("under");
  line.textContent = marks ? stretch.ends(marks)
    : row ? dated(place.at, minute(place.at)) + ", " + holds(row, place.at)
    : state.rows.length ? SAYS.how : "";
  line.title = line.textContent;
  front.shown({ page: page, bars: state.rows, bar: rowOf, name: nameOf, range: range, dated: dated,
                client: state.client, at: state.at, over: state.pointer !== null, look: choose });
}

/* The hours under the bars, as the clock shows them. Each begins where it does on the bars, because
   it takes as much of the row as it is long: an hour that a change of the clock cuts short has a
   class for that (`q0` to `q3`, the quarters of an hour that it has). The other classes say which
   hours show their number (`page.css`). Behind the name of one that comes twice stands its offset.
   In the last hours the first hour of a day has its date. That is the hour 0, or the hour 1 where
   the clock is put forward over it. */
function ruler() {
  const list = make("ol", "hours");
  list.setAttribute("aria-hidden", "true");
  let changed = false;
  marks(state.start, state.end).forEach(function (one, index, all) {
    const next = all[index + 1];
    const quarters = Math.round(((next ? next.start : state.end) - one.start) / 900);
    const number = parseInt(one.name, 10);
    const item = make("li", quarters < 4 ? "q" + quarters : "");
    item.classList.toggle("third", number % 3 === 0);
    item.classList.toggle("sixth", number % 6 === 0);
    const twice = one.name !== String(number);
    item.classList.toggle("twice", twice);
    changed = changed || twice;
    item.appendChild(make("span", "", one.label));
    const day = dayOf(one.start);
    if (state.day === null && index && day !== dayOf(all[index - 1].start)) {
      const date = make("time", "", shortDay(day));
      date.dateTime = day;
      item.classList.add("dated");
      item.appendChild(date);
    }
    list.appendChild(item);
  });
  list.classList.toggle("changed", changed);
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
   nearest recorded moment that is shown in the direction of the step, `way`, which is 1 for
   forward and -1 for back. That is where the next stretch begins, or the last second of
   the stretch before. Null where nothing was recorded in that direction before the moment `end`. */
function landed(at, way, own, end = state.end) {
  let found = null;
  let away = Infinity;
  own.forEach(function (stretch) {
    const last = Math.min(end, stretch.end) - 1;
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
   lead to where the recording on the bar begins and ends. There, and where a step back over a
   break lands, the moment is one that has a picture (`edge`). Enter and the space bar
   show the screen of the moment anew. Every other key is the browser's, the
   page keys among them, which scroll the page. So is every key that is pressed with Alt,
   Ctrl or the command key: Alt with an arrow key is a browser's way back and forward. */
function stepped(event, client, own) {
  if (event.altKey || event.ctrlKey || event.metaKey) {
    return;
  }
  const ways = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 };
  const way = ways[event.key];
  const first = own.length ? Math.max(state.start, own[0].start) : state.start;
  const last = own.length ? lastOf(own) : state.end - 1;
  const here = barOf(state.client) === client && state.at !== null;
  let at = here ? state.written : first;
  let ends = 0;     /* 1 where the key leads to the end of a stretch, -1 for its beginning */
  if (way) {
    const to = Math.floor(at) + way * (event.shiftKey ? 600 : 60);
    at = landed(to, way, own);
    ends = way < 0 && at !== to ? 1 : 0;
  } else if (event.key === "Home") {
    at = first;
    ends = -1;
  } else if (event.key === "End") {
    at = last;
    ends = 1;
  } else if (event.key !== "Enter" && event.key !== " ") {
    return;
  }
  event.preventDefault();
  if (at !== null && ends) {
    edge(client, at, ends, own);
  } else if (at !== null) {
    choose(client, at, true);
  }
}

/* The last second of these stretches of a bar that is shown. */
function lastOf(own) {
  return Math.min(state.end, own[own.length - 1].end) - 1;
}

/* Choose the first (`way` -1) or the last moment with a picture (1) of the stretch that has `at` at
   that end. The server lists the picture and the sound as one stretch, and the sound can go on for
   a second or two behind the picture. So the page asks what the stretch has to play. Where that is
   sound alone, or the server does not say it, the moment is `at`. A key leads there, or the page
   does by itself (`offered`). */
async function edge(client, at, way, own, offered = false) {
  turned(true);
  const signal = underWay.signal;
  const one = own.filter(function (stretch) {
    return stretch.start <= at && at < stretch.end;
  })[0];
  let files = [];
  let moment = at;
  if (one) {
    const from = Math.max(state.start, one.start);
    const to = Math.min(state.end, one.end);
    try {
      const answer = await page.ask("pieces", { job: page.job().slug },
        { start: from, end: to, client: one.client }, signal);
      files = (await answer.json()).pieces.filter(function (file) {
        return stretch.endOf(file) > from;
      });
    } catch (found) {
      /* The moment stays. */
    }
    if (signal.aborted) {
      return;
    }
    if (files.length) {
      moment = way < 0 ? Math.max(from, files[0].start)
        : Math.min(to, stretch.endOf(files[files.length - 1])) - 1;
    }
  }
  await choose(client, moment, !offered, way > 0 && files.length ? LATE : 0, offered);
}

/* A button that says of a meeting when it was, how long, on which computer and where its transcript
   stands. `pressed` is what a click on it does. */
function entry(meeting, pressed) {
  const button = make("button", "");
  button.type = "button";
  button.appendChild(make("span", "span", lasts(meeting)));
  button.appendChild(document.createTextNode(" "));
  if (meeting.title) {
    button.appendChild(quoted("titled", meeting.title));
    button.appendChild(document.createTextNode(" "));
  }
  let more = meeting.minutes + " min, " + nameOf(meeting.client) + ", " + stands(meeting);
  if (meeting.reason) {
    more += ": " + meeting.reason;
  }
  if (meeting.long) {
    more += " (a long one: it may be more than one meeting)";
  }
  button.appendChild(make("span", "more", more));
  button.addEventListener("click", pressed);
  current(button, meeting.id === state.heard);
  return button;
}

/* Say of a button that it is the chosen one of its list, or that it is not. */
function current(button, is) {
  if (is) {
    button.setAttribute("aria-current", "true");
  } else {
    button.removeAttribute("aria-current");
  }
}

function list() {
  const meetings = byId("meetings");
  empty(meetings);
  state.meetings.forEach(function (meeting) {
    meeting.button = entry(meeting, function () {
      chooseMeeting(meeting);
    });
    const item = make("li");
    item.appendChild(meeting.button);
    meetings.appendChild(item);
  });
  byId("met").textContent = state.meetings.length ? "" : "No meeting was found " +
    (state.day === null ? "in the last 12 hours." : "on this day.");
}

/* Choose the first recorded moment of a meeting between two moments, or its first moment there
   where none was recorded: there can be a gap in the middle of it. `held` is that of `choose`. */
function chooseFirst(meeting, from, to, held) {
  /* This meeting is meant, also where another one holds the moment too. */
  if (meeting.id !== state.heard) {
    hear(meeting);
  }
  const first = Math.max(meeting.began, from);
  const found = landed(first, 1, recordings(meeting.client), to);
  return choose(meeting.client, found !== null && found < meeting.ended ? found : first, held);
}

/* Choose a meeting: the stretch from its beginning to its end, and the first moment of it that is
   shown. */
function chooseMeeting(meeting, held) {
  stretch.pick(meeting.client, meeting.began, meeting.ended);
  const chosen = chooseFirst(meeting, state.start, state.end, held);
  byId("stretch").scrollIntoView({ block: "nearest" });
  return chosen;
}

/* Show the transcript of a meeting that overlaps the stretch `one`. The transcript is always that
   of the meeting which holds the chosen moment. So the first moment of this meeting in the stretch
   is chosen, unless the moment lies in the meeting already. */
function listen(meeting, one) {
  const chosen = meeting.id === state.heard ? null : chooseFirst(meeting, one.from, one.to);
  byId("transcript-head").scrollIntoView({ block: "nearest" });
  return chosen;
}

/* The keys of the view: `j` chooses the next meeting of the list, and `k` the one before. Where
   none is chosen both choose the last one. Escape shows the whole picture again where it is shown
   in its own size. The others are those of the chosen stretch, and so is Escape otherwise. */
function keyed(event) {
  const way = { j: 1, k: -1 }[event.key];
  if (state.drawn === null) {
    return null;
  }
  if (event.key === "Escape" && page.player.whole()) {
    event.preventDefault();
    return null;
  }
  if (!way) {
    return stretch.keyed(event);
  }
  if (!state.meetings.length) {
    return null;
  }
  event.preventDefault();
  const here = state.meetings.findIndex(function (one) { return one.id === state.heard; });
  const next = state.meetings[here < 0 ? state.meetings.length - 1 : here + way];
  return next ? chooseMeeting(next, true) : null;
}

/* The screen at a moment, and the recording played from there */

/* Back to a page on which no moment and no stretch is chosen. */
function quiet() {
  turned();
  turnOf.heard += 1;
  chose(null, null);
  state.named = null;
  stretch.quiet();
  state.played = null;
  page.player.stop();
  page.player.still(null);
  byId("play").disabled = true;
  byId("trouble").textContent = "";
  byId("moment").textContent = SAYS.choose;
  state.heard = null;
  titled(null);
  spelled([]);
  byId("heard").textContent = SAYS.heard;
}

/* Show where the chosen moment lies: on the bars, in words, in the address, in the
   list of meetings and among the turns. A moment stays chosen when it is no longer one of the last
   hours, and is on no bar then. One behind the end of the range is a moment of a stretch that
   reaches further, and stands at the edge. Gives the turn that is spoken at the moment, or null. */
function marked() {
  const client = barOf(state.client);
  state.rows.forEach(function (row) {
    const here = row.client === client && state.at !== null && state.at >= state.start;
    row.now.setAttribute("visibility", here ? "visible" : "hidden");
    if (here) {
      const place = String(Math.min(state.at, state.end) - state.start);
      row.now.setAttribute("x1", place);
      row.now.setAttribute("x2", place);
      row.bar.setAttribute("aria-valuenow", String(Math.min(state.at, state.end - 1)));
      row.bar.setAttribute("aria-valuetext",
        dated(state.at, time(state.at)) + ", " + holds(row, state.at));
    } else {
      row.bar.setAttribute("aria-valuenow", String(state.start));
      row.bar.setAttribute("aria-valuetext", SAYS.choose);
    }
  });
  byId("moment").textContent = nameOf(state.client) + ", " + dated(state.at, time(state.at));
  under();
  note();
  const meeting = meetingAt(client, state.at);
  state.known.meetings.forEach(function (one) {
    [one.button, one.within].filter(Boolean).forEach(function (button) {
      current(button, one === meeting);
    });
  });
  if ((meeting ? meeting.id : null) !== state.heard) {
    hear(meeting);
  }
  let spoken = null;
  state.lines.forEach(function (line) {
    if (line.button) {
      if (line.start <= state.at + 1) {
        spoken = line;
      }
      line.button.removeAttribute("aria-current");
    }
  });
  if (spoken) {
    spoken.button.setAttribute("aria-current", "true");
  }
  return spoken;
}

/* Whether a part of a turn can be seen in the list of the words. Without one it is the beginning of
   the list, which is what goes before the first turn. */
function sighted(turn) {
  const list = byId("turns");
  if (!turn) {
    return list.scrollTop < 1;
  }
  const view = list.getBoundingClientRect();
  const box = turn.button.getBoundingClientRect();
  return box.bottom > view.top && box.top < view.bottom;
}

/* Move the list of the words to the turn that is spoken now. A person has `chosen` the moment, or
   the recording has come to it. In the second case the list goes on from turn to turn only while
   the one before is in sight: who has scrolled away from it reads something else. A turn that is in
   sight as a whole moves nothing, and any other one comes into the middle, or to the top where the
   list is too low for it. The list alone is moved. The page stays, on which a person may be looking
   at the picture. */
function follow(spoken, chosen) {
  const before = state.spoken;
  state.spoken = spoken;
  if (spoken === before ? !chosen || sighted(spoken) : !chosen && !sighted(before)) {
    return;
  }
  const list = byId("turns");
  if (!spoken) {
    list.scrollTop = 0;
    return;
  }
  const view = list.getBoundingClientRect();
  const box = spoken.button.getBoundingClientRect();
  if (box.top < view.top || box.bottom > view.bottom) {
    list.scrollTop += box.top - view.top - Math.max(0, (view.height - box.height) / 2);
  }
}

function rested() {
  return new Promise(function (resolve) {
    setTimeout(resolve, REST);
  });
}

/* A click on a bar or on a meeting, a key on a bar, or an address: the screen of a
   computer at that moment, as a picture. `named` is a pairing of the computer, and the
   one that recorded the moment is asked. `at` and `offered` are what `chose` takes. `held` says
   that a key chose the moment, which may move on at once then. Where the moment has no picture, the
   second before is chosen, `back` times at most. While the stretch that holds the moment is
   watched, the player goes there, and at once where the moment lies in the file that it has. Why
   there is no picture is brought into sight, but not where the page chose the moment by itself, or
   asks by itself once more (`calm`). The button that plays from the moment goes gray where there is
   nothing to play. */
async function choose(named, at, held, back = 0, offered = false, calm = offered) {
  const trouble = byId("trouble");
  const watched = stretch.watches(named, Number(at));
  const turn = turned(watched);
  const signal = underWay.signal;
  const client = askedOf(named, Number(at));
  const there = watched && stretch.sought(Number(at));
  if (!there) {
    state.played = null;
    page.player.stop();
  }
  chose(client, at, offered);
  trouble.textContent = "";
  byId("play").disabled = false;
  if (held) {
    /* The line under the bars tells of this moment until the pointer moves again. */
    state.pointer = null;
  }
  follow(marked(), true);
  if (there) {
    return;
  }
  if (held) {
    await rested();
    if (turn !== turnOf.screen) {
      return;
    }
  }
  if (watched) {
    await stretch.watch(Number(at));
    return;
  }
  let blob;
  try {
    const width = Math.round(byId("screen").clientWidth * (window.devicePixelRatio || 1));
    blob = await (await page.ask("frame", { job: page.job().slug },
      { at: at, client: client, width: Math.max(320, Math.min(1920, width)) },
      signal)).blob();
  } catch (found) {
    if (turn !== turnOf.screen) {
      return;
    }
    if (back && found.error === "no_picture") {
      await choose(named, at - 1, false, back - 1, offered);
      return;
    }
    page.player.still(null);
    /* The recording would be taken from the same file as the picture. So where the server has none
       of this moment, and none that comes, a press would lead nowhere. */
    byId("play").disabled = ["no_picture", "not_kept"].includes(found.error) &&
      !found.answer.coming;
    trouble.textContent = sentence(found);
    if (!calm) {
      reveal(trouble);
    }
    return;
  }
  if (turn !== turnOf.screen) {
    return;
  }
  state.pictured = turn;
  page.player.still(blob, "The screen of " + nameOf(client) + " at " + dated(at, time(at)));
}

/* A press on the picture shows it in its own size, and another one shows the whole picture again.
   The server is asked for the same moment without a width. Until it has answered, and while the
   picture of another moment is on its way, a press does nothing. The point under the pointer stays
   where it is. A key presses at no point, and the picture begins in its corner then. */
async function enlarged(event) {
  const button = byId("enlarge");
  const trouble = byId("trouble");
  const turn = turnOf.screen;
  if (page.player.whole() || button.hasAttribute("aria-busy") || state.pictured !== turn) {
    return;
  }
  const box = byId("picture").getBoundingClientRect();
  const point = !event.detail ? [0, 0]
    : [(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height];
  let blob = null;
  trouble.textContent = "";
  button.setAttribute("aria-busy", "true");
  try {
    blob = await (await page.ask("frame", { job: page.job().slug },
      { at: state.written, client: state.client }, underWay.signal)).blob();
  } catch (found) {
    if (turn === turnOf.screen) {
      trouble.textContent = sentence(found);
      reveal(trouble);
    }
  }
  button.removeAttribute("aria-busy");
  if (blob && turn === turnOf.screen) {
    page.player.enlarge(blob, point);
  }
}

/* Show the picture of the chosen moment in the place of what is watched. The moment is the one that
   it was, so the list of the words stays where a person has it. With `calm` the page does this by
   itself, and stays where it is as well. */
function still(calm = false) {
  if (state.at === null) {
    turned();
  } else {
    const list = byId("turns");
    const top = list.scrollTop;
    choose(state.client, state.written, false, 0, state.offered, calm || state.offered);
    list.scrollTop = top;
  }
}

/* The player has come to another second of a recording. */
function reached(client, second) {
  if (second !== state.at || state.offered) {
    chose(client, second);
    follow(marked(), false);
  }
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
  const came = fetching(byId("playing"));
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
      const over = after && found instanceof Trouble && found.error === "no_picture"
        && !found.answer.coming;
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
  } finally {
    came();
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
      if (second >= state.start && second < state.end) {
        reached(client, second);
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
  if (stretch.watches(client, at)) {
    choose(client, at);
  } else if (!(played && played.client === client && at < played.end && page.player.seek(at))) {
    /* The recording that is played would lead back to its own moment until the other one comes. */
    state.played = null;
    page.player.stop();
    chose(client, at);
    byId("play").disabled = false;
    marked();
    play([client], at, null);
  }
}

/* What was said in the meeting that holds the chosen moment */

/* The words in the place of a stretch without any, as `jobos server transcript` prints them. */
function without(hole) {
  return minute(hole.start) + " to " + minute(nearest(hole.end)) + ": this stretch " +
    (hole.reason === BEING_MADE ? "is " : "could not be made into words: ") + hole.reason;
}

/* How far the words of a meeting go of which more can come, as the command says it, and nothing
   where all of them are there. Nobody knows whether a meeting goes on. `spoken` is whether there
   is a word of it. */
function until(meeting, spoken) {
  const upto = minute(nearest(meeting.said_until));
  const words = (spoken ? "These are its words up to " : "Its sound was listened to up to ") + upto;
  if (meeting.so_far) {
    return "The meeting may still be going on. " + words +
      (spoken ? "." : ", and later words come some minutes after they were said.");
  }
  return meeting.transcript === "ready" ? ""
    : words + ", and more of " + (spoken ? "its sound" : "it") + " waits to be made into words.";
}

/* The lines of a transcript: its turns, the stretches without words in their places, and behind
   them how far the words go. `name` tells which line of one answer is which of another. */
function linesOf(answer) {
  const lines = answer.missing.map(function (hole) {
    return { name: "without " + hole.start, start: hole.start, side: null, words: without(hole) };
  }).concat(answer.turns.map(function (said) {
    const side = said.side === "me" ? "me" : "them";
    return { name: side + " " + said.start, start: said.start, side: side, words: said.text };
  })).sort(function (one, other) {
    return one.start - other.start;
  });
  const last = until(answer.meeting, answer.turns.length > 0);
  return last ? lines.concat({ name: "last", start: Infinity, side: null, words: last }) : lines;
}

/* A line for the list of the words. A turn is a button, and leads to its moment on the bar of the
   pairing `client`. There is nothing to go to from the others. */
function entered(line, client) {
  const item = make("li", line.side ? "" : "aside");
  let holder = item;
  let button = null;
  if (line.side) {
    button = make("button", "turn " + line.side);
    button.type = "button";
    button.appendChild(make("span", "when", time(line.start)));
    button.appendChild(document.createTextNode(" "));
    button.appendChild(make("span", "who", line.side));
    button.appendChild(document.createTextNode(" "));
    holder = button.appendChild(make("span", "words"));
    item.appendChild(button);
  }
  const words = holder.appendChild(document.createTextNode(line.words));
  const made = { name: line.name, start: line.start, item: item, button: button, words: words };
  if (button) {
    button.addEventListener("click", function () {
      /* The list does not move under a click. Only with a key a turn can be chosen that is out of
         sight. */
      state.spoken = made;
      follow(made, true);
      moveTo(client, Math.floor(line.start));
    });
  }
  return made;
}

/* Have these lines in the list of the words. Somebody may be reading there. So a line that is there
   already stays the element that it is, and with it what is marked in it and the keyboard's place.
   A turn that goes on in the next recording has the rest of its words added. What a person has in
   sight stays where it is, also where something comes in above it. */
function spelled(lines, client) {
  const list = byId("turns");
  const top = list.getBoundingClientRect().top;
  const sight = state.lines.map(function (one) {
    return { line: one, box: one.item.getBoundingClientRect() };
  }).filter(function (one) {
    return one.box.bottom > top;
  });
  const left = state.lines;
  state.lines = lines.map(function (line) {
    const place = left.findIndex(function (one) { return one.name === line.name; });
    if (place < 0) {
      return entered(line, client);
    }
    const kept = left.splice(place, 1)[0];
    if (line.words.startsWith(kept.words.data)) {
      kept.words.appendData(line.words.slice(kept.words.data.length));
    } else {
      kept.words.data = line.words;
    }
    return kept;
  });
  left.forEach(function (one) {
    one.item.remove();
  });
  if (left.includes(state.spoken)) {
    state.spoken = null;
  }
  let next = list.firstChild;
  state.lines.forEach(function (one) {
    if (one.item === next) {
      next = next.nextSibling;
    } else {
      list.insertBefore(one.item, next);
    }
  });
  const stays = sight.filter(function (one) { return state.lines.includes(one.line); })[0];
  const moved = stays ? stays.line.item.getBoundingClientRect().top - stays.box.top : 0;
  if (moved) {
    list.scrollTop += moved;
  }
}

/* Say over the words of a meeting what it was about: the title of its record, and the record. Of
   none (null) there is nothing to say. `answer` is the one with its words. */
function titled(meeting, answer) {
  const holder = byId("told");
  record.of(answer);
  empty(holder);
  holder.hidden = !(meeting && meeting.title);
  if (!holder.hidden) {
    holder.append(quoted("titled", meeting.title));
  }
}

/* Show what was said in a meeting, or that no meeting holds the chosen moment. The words that are
   shown are asked for `again` every minute, and stay until the answer has come, or where none
   does. */
async function hear(meeting, again = false) {
  const turn = ++turnOf.heard;
  const heard = byId("heard");
  state.heard = meeting ? meeting.id : null;
  if (!again) {
    titled(null);
    spelled([]);
    heard.textContent = meeting ? "" : SAYS.heard;
  }
  if (!meeting) {
    return;
  }
  let answer;
  try {
    answer = await (await page.ask("transcript",
      { job: page.job().slug, meeting: meeting.id }, { open: 1 })).json();
  } catch (found) {
    if (turn === turnOf.heard) {
      heard.textContent = sentence(found);
    }
    return;
  }
  if (turn !== turnOf.heard) {
    return;
  }
  /* Where words are there already the list stays: they are more now, and the moment is the same. */
  const reads = state.lines.length > 0;
  const own = answer.meeting;
  titled(own, answer);
  const why = own.reason ? ": " + own.reason : ".";
  if (own.transcript === "ready" || partly(own)) {
    spelled(linesOf(answer), meeting.client);
    const waits = partly(own) || own.so_far;
    heard.textContent = !answer.turns.length && waits
      ? "No words of this meeting are there yet" + why
      : waits && !own.so_far ? "This meeting has " + stands(own) + why
        : answer.turns.length || answer.missing.length ? "" : SAYS.unsaid;
  } else {
    spelled([]);
    heard.textContent = "This meeting has no " + (COMING.includes(own.transcript)
      ? "words yet: " + STANDS[own.transcript] : "transcript") + why;
  }
  if (state.at !== null) {
    const spoken = marked();
    if (!reads) {
      follow(spoken, false);
    }
  }
}
