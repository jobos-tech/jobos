/* The downloads of a job: files that the server builds of a stretch. This file is the timeline's
   own, as `stretch.js` is. It has the question that the page puts before a file is built, in the
   panel of the chosen stretch, and the list of the downloads at the end of the view.

   What a file would hold and which one cannot be is the server's to know. So the page asks it for
   both, and says of a stretch that is too long or too short what the server says. */

import {
  byId, empty, joined, lines, make, ordered, pressed, put, sentence
} from "./common.js";
import { dayOf, nearDay, time, timed, whose } from "./clock.js";

/* The list is asked for again after so many milliseconds while a download waits or is built. While
   none does, it is asked for with the question of the minute (`again`). */
const SOON = 2000;

/* For how many milliseconds the button that deletes asks whether it is meant. */
const ASKS = 3000;

/* For how many milliseconds the page says of a file that the browser saves it. A pass is good for
   as long. */
const SAVES = 60000;

/* What is said under the list of how long a download lasts. */
const LASTS = "A download is a copy: it is kept until you delete it here, also when the " +
  "recording is deleted for its age. It goes when you delete a recording that it is made from.";

/* Why something is not in a file, by the server's word for it: what stands behind the two ends of
   that time. */
const WHY = {
  nothing: "where there is no recording",
  sound: "where there is sound and no picture",
  not_kept: "whose picture is no longer kept",
  deleted: "whose recording was deleted by a person"
};

/* What the timeline gives this file (`init`): the object `page` of the entry module, what the
   computer of a pairing is called (`name`), and from when to when a stretch lasts (`ends`). */
let view = null;

/* What stands in the panel, or null: the `stretch` that it is about, the digits by which the server
   knows a `request` that it was sent before, the button to which the keyboard's place goes `back`,
   what has the stretch `begin` at another moment and asks again, and whether it is a question that
   `waits` for the person. */
let question = null;

/* The lines of the list. Each has the `number` of its download, how that stood last (`state`), and
   the elements that change. */
let rows = [];

/* Whether the view is in sight, and what asks for the list again while a download waits or is
   built. A question that is answered after a later one was asked is dropped. */
let sight = false;
let next = null;
let turn = 0;

export function init(given) {
  view = given;
}

/* Change what stands in an element. Where the keyboard's place is in there, it goes to the element
   that `act` gives. */
function replaced(holder, act) {
  const within = holder.contains(document.activeElement);
  const next = act();
  if (within) {
    next.focus({ preventScroll: true });
  }
}

/* The question */

/* Say what a file of this stretch would hold, and ask whether it is to be built. The question names
   times, so the page asks first which time zone the job has. Where that is another one by now the
   view was left and shown anew. That took the question away with the stretch, and the stretch comes
   back, so the question does too. */
export async function ask(stretch, back, begin) {
  const mine = { stretch: stretch, request: digits(), back: back, begin: begin, waits: true };
  const clock = whose();
  looks(mine);
  let plan;
  try {
    await view.page.renew();
    if (whose() !== clock) {
      looks(mine);
    }
    if (question !== mine) {
      return;
    }
    plan = (await sent(mine, { dry: true })).plan;
  } catch (found) {
    if (question === mine) {
      mine.waits = false;
      told(make("p", "trouble", refusal(found)), ...beginnings(mine, found.answer || {}));
    }
    return;
  }
  if (question === mine) {
    puts(mine, plan);
  }
}

function looks(mine) {
  question = mine;
  told(make("p", "hint", "Looking."));
}

/* 32 hexadecimal digits that nobody has had before. */
function digits() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (byte) {
    return byte.toString(16).padStart(2, "0");
  }).join("");
}

/* Ask the server for a file of the stretch, or with `dry` what it would hold. */
function sent(mine, more) {
  const { clients, from, to } = mine.stretch;
  return view.page.change("build", { job: view.page.job().slug },
    Object.assign({ from: from, to: to, clients: clients }, more));
}

/* What the server refused, in its own words. A server that does not answer has none. */
function refusal(found) {
  return found.answer && found.answer.message
    ? "The server answered: " + found.answer.message + "." : sentence(found);
}

/* Where the picture cannot be cut near the beginning of the stretch, the server says at which
   moments before and after it one can be. The stretch begins at one of them once the person has
   pressed its button. At the later one it can have ended already. */
function beginnings(mine, { before, after }) {
  const moments = [before, after].filter(function (moment) {
    return moment && moment < mine.stretch.to;
  });
  return moments.length ? [joined(make("p", "controls"), moments.map(function (moment) {
    return pressed("Begin at " + time(moment), function () {
      mine.back.focus({ preventScroll: true });
      return mine.begin(moment);
    });
  }))] : [];
}

/* Have these elements in the place of the question. */
function told(...parts) {
  byId("question").replaceChildren(...parts);
  grown();
}

/* What stands in the panel has another height. It comes into sight whole, and the picture under the
   panel gives way to it. */
function grown() {
  view.page.player.fit();
  byId("question").scrollIntoView({ block: "nearest" });
}

function puts(mine, plan) {
  const trouble = make("p", "trouble");
  told(make("p", "", holds(plan)), ...plan.gaps.map(function (gap) {
    return make("p", "", "Not in it: " + missing(gap) + ".");
  }), joined(make("p", "controls"), [pressed("Build it", function () {
    return build(mine, trouble);
  }, "button"), pressed("Cancel", dropped)]), trouble);
}

/* A time that a file leaves out, and why. */
function missing(gap) {
  return time(gap.from) + " to " + time(gap.to) + ", " + WHY[gap.why];
}

/* From when to when the file goes, each end with its offset, and how much it takes. */
function holds(plan) {
  const before = plan.from - Math.floor(plan.begins);
  return "The file begins at " + timed(plan.begins) + (before > 0
    ? ", " + before + (before === 1 ? " second" : " seconds") + " before the stretch, because " +
      "the picture can be cut there," : "") +
    " and ends at " + timed(plan.ends) + ". It takes up to about " + about(plan.size) + ".";
}

function about(bytes) {
  return bytes < 1e9 ? Math.max(1, Math.round(bytes / 1e6)) + " MB"
    : (bytes / 1e9).toFixed(1) + " GB";
}

/* Have the file built. Where no answer comes, the server can have got the request all the same. So
   the question stays, and another press sends the same digits, by which the server tells that it is
   one file. */
async function build(mine, trouble) {
  trouble.textContent = "";
  try {
    await sent(mine, { request: mine.request });
  } catch (found) {
    if (question === mine) {
      trouble.textContent = refusal(found);
      grown();
    }
    return;
  }
  if (question === mine) {
    mine.waits = false;
    returned(function () {
      told(make("p", "", "The file is asked for. How it stands is said under Downloads, at the " +
        "end of this view."));
    });
  }
  await listed();
}

/* Take the question back. False where none waits for the person. */
export function dropped() {
  if (!question || !question.waits) {
    return false;
  }
  returned(gone);
  return true;
}

function gone() {
  question = null;
  empty(byId("question"));
  view.page.player.fit();
}

/* Change what stands in the panel. The keyboard's place goes back from there to the button that led
   to the question. */
function returned(act) {
  const back = question.back;
  replaced(byId("question"), function () {
    act();
    return back;
  });
}

/* Another stretch is chosen, or none. What stands there about the one before goes with it. */
export function chosen(stretch) {
  if (question && JSON.stringify(stretch) !== JSON.stringify(question.stretch)) {
    gone();
  }
}

/* The list */

/* The view is in sight, and the list is asked for from now on. */
export function show() {
  const first = !sight;
  sight = true;
  return first ? listed() : null;
}

/* The question of the minute was answered, and the list is asked for with it. */
export function again() {
  return sight ? listed() : null;
}

/* The view is left. The list goes, because it is asked for anew when the view comes into sight
   again, for another job or by another clock. */
export function left() {
  turn += 1;
  clearTimeout(next);
  next = null;
  sight = false;
  rows = [];
  empty(byId("downloads"));
  put(byId("takes"), "");
  put(byId("unlisted"), "");
}

/* Ask for the list, and soon again where something in it changes. One that got no answer waits for
   the question of the minute, so a server that fails is not asked every two seconds. */
async function listed() {
  const mine = ++turn;
  clearTimeout(next);
  next = null;
  let trouble = "";
  try {
    const answer = await view.page.ask("downloads", { job: view.page.job().slug });
    const found = await answer.json();
    if (mine !== turn) {
      return;
    }
    shown(found);
    if (found.downloads.some(function (one) {
      return one.state === "waiting" || one.state === "running";
    })) {
      soon();
    }
  } catch (found) {
    if (mine !== turn) {
      return;
    }
    trouble = sentence(found);
  }
  put(byId("unlisted"), trouble);
}

/* By itself the page asks while somebody can see it, as for the tasks. A view that has failed is
   not told that it is left, and there is no list any more. */
function soon() {
  next = setTimeout(function () {
    if (!byId("downloads")) {
      return null;
    }
    return document.visibilityState === "visible" ? listed() : soon();
  }, SOON);
}

/* Show the downloads, the newest first. A line that is there already stays with what is open in it
   and with the keyboard's place. Where that was on a line which goes, it is the heading. */
function shown({ downloads, taken, most }) {
  const before = rows;
  rows = downloads.map(function (one) {
    const row = before.filter(function (other) {
      return other.number === one.number;
    })[0] || made(one.number);
    written(row, one);
    return row;
  });
  if (before.some(function (row) {
    return rows.indexOf(row) < 0 && row.item.contains(document.activeElement);
  })) {
    byId("downloads-head").focus({ preventScroll: true });
  }
  ordered(byId("downloads"), rows.map(function (row) {
    return row.item;
  }));
  const changes = view.page.changes();
  put(byId("takes"), rows.length
    ? size(taken) + " of " + most / 1e9 + " GB." + (changes ? " " + LASTS : "")
    : "No file was asked for yet." + (changes ? " Choose a stretch above." : ""));
}

/* The line of a download, with nothing in it yet. */
function made(number) {
  const row = {
    number: number, state: null, item: make("li", "download"), which: make("p", "which"),
    stands: make("p", "stands"), controls: make("p", "controls"), saving: make("p", "saving"),
    within: make("details"), pieces: make("ol", "pieces"), trouble: make("p", "trouble"),
    saves: null
  };
  row.which.id = "download-" + number;
  row.saving.setAttribute("role", "status");
  row.trouble.setAttribute("role", "alert");
  joined(row.within, [make("summary", "", "What is in it"), row.pieces]);
  joined(row.item, [row.which, row.stands, row.controls, row.saving, row.within, row.trouble]);
  return row;
}

/* Write what the server says of a download into its line. */
function written(row, one) {
  put(row.which, nearDay(dayOf(one.first)) + ", " + view.ends({ from: one.first, to: one.last }) +
    ", " + view.name(one.clients[0]));
  put(row.stands, stands(one));
  row.within.hidden = !one.pieces;
  lines(row.pieces, "li", "", one.pieces ? contents(one) : []);
  if (row.state !== one.state) {
    row.state = one.state;
    controlled(row, one.files || []);
  }
}

/* How a download stands, in words. */
function stands(one) {
  if (one.state === "running") {
    return "is being built, " + one.done + " of " + one.count;
  }
  if (one.state === "ready") {
    const more = one.files.slice(1).map(function (file) {
      return time(file.begins);
    });
    return size(one.bytes) + (more.length ? " in " + one.files.length + " files, because the " +
      "picture changed its form at " + more.join(" and at ") : "");
  }
  return { waiting: "waits", failed: "failed: " + one.reason }[one.state] || one.state;
}

function size(bytes) {
  return bytes < 1e9 ? (bytes / 1e6).toFixed(1) + " MB" : (bytes / 1e9).toFixed(1) + " GB";
}

/* What is in a download: a line for each piece, with what is missing before it, and one for the end
   of each file, with what of the stretch is missing behind that. What lies between two files is
   said before the second one. Where there are several, the lines of each stand under its number. */
function contents(one) {
  return one.files.flatMap(function (file, index) {
    const pieces = one.pieces.filter(function (piece) {
      return piece.file === index + 1;
    });
    const last = pieces[pieces.length - 1];
    return (one.files.length > 1 ? [["File " + (index + 1)]] : []).concat(
      pieces.map(function (piece) {
        return [inFile(piece.second, piece.moment, "", piece.gap)];
      }),
      [[inFile(last.second + (file.ends - last.moment), file.ends, ", the end", file.gap)]]);
  });
}

/* A place in a file, the moment that it shows there, and the times that are left out there. */
function inFile(second, moment, more, gaps) {
  return place(second) + "  " + time(moment) + more + gaps.map(function (gap) {
    return ", not in it: " + missing(gap);
  }).join("");
}

/* A place in a file as a player shows it, 0:05:05. */
function place(second) {
  const whole = Math.floor(second);
  return [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60]
    .map(function (part, index) {
      return String(part).padStart(index ? 2 : 1, "0");
    }).join(":");
}

/* The buttons of a download, by how it stands: one that is ready has one to save each of its files.
   A page that only reads has none. The keyboard's place goes from one that was there to the first
   of the new ones. */
function controlled(row, files) {
  if (!view.page.changes()) {
    return;
  }
  const unfinished = row.state === "waiting" || row.state === "running";
  const buttons = files.map(function (file, index) {
    return pressed(files.length > 1 ? "Save file " + (index + 1) : "Save", function () {
      return save(row, index + 1);
    });
  }).concat(unfinished ? pressed("Cancel", function () {
    return changed(row, view.page.change("cancel", which(row), {}));
  }) : deleter(row));
  buttons.forEach(function (button) {
    button.setAttribute("aria-describedby", row.which.id);
  });
  replaced(row.controls, function () {
    empty(row.controls);
    joined(row.controls, buttons);
    return buttons[0];
  });
}

/* The button that deletes a download. A press makes it ask, and another one while it asks
   deletes. */
function deleter(row) {
  let asking = null;
  const button = pressed("Delete", function () {
    if (asking === null) {
      button.textContent = "Delete?";
      asking = setTimeout(rest, ASKS);
      return null;
    }
    rest();
    return changed(row, view.page.change("delete", which(row), {}));
  });
  function rest() {
    clearTimeout(asking);
    asking = null;
    button.textContent = "Delete";
  }
  return button;
}

/* A browser sends no key with a link, and a script that got the file itself would have all of it in
   the memory of the browser. So the server gives a pass for one file, and a link to its address
   has the browser save it. Null where the server gives none, and the line says why. */
async function linked(row, number, text) {
  row.trouble.textContent = "";
  try {
    const link = make("a", "", text);
    link.href = view.page.file((await view.page.change("pass", which(row), { file: number })).pass);
    link.download = "";
    return link;
  } catch (found) {
    failed(row, found);
    return null;
  }
}

/* Have the browser save a file. Some do not let a script begin that, and nothing tells the script
   so. The person can have a link in its place, and click that. */
async function save(row, number) {
  const link = await linked(row, number);
  if (link) {
    link.click();
    says(row, number, ["Your browser saves it. If it does not, get it ",
                       pressed("by a link", function () {
                         return led(row, number);
                       }, ""), "."]);
  }
}

/* Put a link to a file into the place of the button that asked for it. */
async function led(row, number) {
  const link = await linked(row, number, "Save the file");
  if (link) {
    replaced(row.saving, function () {
      says(row, number, [link, " by this link. It is good once, and for a minute."]);
      return link;
    });
  }
}

/* Say something of the saving of a file, for a minute. The keyboard's place goes from there to the
   button that saves the file. The line can stand at the end of the window. */
function says(row, number, parts) {
  clearTimeout(row.saves);
  row.saving.replaceChildren(...parts);
  row.saving.scrollIntoView({ block: "nearest" });
  row.saves = setTimeout(function () {
    replaced(row.saving, function () {
      empty(row.saving);
      return row.controls.children[number - 1];
    });
  }, SAVES);
}

/* Say what went wrong with a press on a button of the line. */
function failed(row, found) {
  row.trouble.textContent = refusal(found);
  row.trouble.scrollIntoView({ block: "nearest" });
}

/* The download of a line in an address of the server. */
function which(row) {
  return { job: view.page.job().slug, download: row.number };
}

/* The server is asked to cancel or to delete a download. The list is asked for after a trouble as
   well: the server can have done it before its answer was lost. */
async function changed(row, answer) {
  row.trouble.textContent = "";
  try {
    await answer;
  } catch (found) {
    failed(row, found);
  }
  await listed();
}
