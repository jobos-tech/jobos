/* The view of the job's computers: for each one whose pairing is in force, what it does now, when
   it reported last, and the commands that can be typed for it. Below them it says when there is a
   newer JobOS than the one on the server's computer, where the person has it look for one.

   The page asks for the computers every minute, so this view asks for nothing by itself. Nothing in
   it changes anything: a computer that is recorded calls the server and takes no command from it.
   A report is the computer's own, and the server keeps it as it came. So whatever is read out of
   one here can be missing or have another form, and what it says is put into the page as text. */

import {
  byId, copier, empty, joined, lines, make, ordered, put, quoted, sentence
} from "./common.js";
import { dayOf, minute, time, when, whose } from "./clock.js";

const SYSTEMS = { linux: "Linux", macos: "macOS", windows: "Windows" };

/* What a computer does, by the word that the server has for it (`timeline.state`). The timeline has
   the same words in short (`NOW`). */
const DOES = {
  recording: "It records.",
  paused: "Recording is paused there.",
  locked: "Its screen is locked, so nothing is recorded.",
  dark: "Its screen is off, so nothing is recorded.",
  no_session: "Nobody is logged in at its screen, so nothing is recorded.",
  consent_needed: "Its desktop has not allowed the recording yet. The command " +
    "jobos client allow there asks for it.",
  opening: "Its recorder is opening the share of the screen.",
  share_ended: "Its desktop has ended the sharing of the screen.",
  unbound: "Its recorder waits for the pairing.",
  ring_away: "Its recorder does not find the directory of its ring, so nothing is recorded. " +
    "The command jobos client status there says where it looks.",
  disk_full: "Its disk has too little room, so nothing is recorded until there is more. The " +
    "command jobos client status there says how much it needs.",
  stopped: "Its recorder was stopped.",
  unreadable: "Its last report cannot be read."
};

/* What is said as well of a Mac that is locked while macOS does not let its recorder see the
   screen. macOS's questions stand behind the lock, so unlocking alone brings no recording back. */
const ASKED = "macOS does not let JobOS record the screen either, so unlocking it is not enough: " +
  "after that, somebody at the Mac has to answer macOS's questions. Where none is on the screen, " +
  "the command jobos client allow there has macOS ask.";

/* What is said as well of a computer whose desktop no longer tells JobOS its windows. By then the
   person has left things out there and relies on it (`jobos.client.recorder.counted`). */
const COUNTED = "But it leaves nothing out anymore, and password managers are recorded: GNOME " +
  "there does not run JobOS's extension. The command jobos client status there says how to " +
  "change that.";

/* What the entry module gives this view (`init`). */
let page = null;

/* Whose clock the times in the view go by. */
let clock = null;

/* The elements that the view has whatever it lists: the holder of the blocks, the sentence that
   there is no computer, what holds that and the line on pairing another one, and the holder of the
   line on a newer JobOS, with the date that stands in it. Null until the first answer has come. */
let parts = null;

/* The block of each computer that is listed, by the identifier of its pairing, with those elements
   of it that change. They are kept from one answer to the next, so that a new one takes neither the
   keyboard's place nor what is selected of a command. */
let listed = {};

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(heard, missed);
}

/* No word of the address belongs to this view, so `words` has none. */
export function show(words) {
  if (clock !== whose()) {
    clock = whose();
    emptied();
  }
}

/* What was listed stays while another view is shown. With `over` nothing of the job stays. */
export function leave(over) {
  if (over) {
    emptied();
  }
}

function emptied() {
  parts = null;
  listed = {};
  empty(byId("view-computers"));
}

/* The computers have come. */
function heard(found) {
  const own = found.clients.filter(function (one) {
    return one.job === page.job().slug && one.revoked_at === null && one.left_at === null;
  }).sort(function (one, other) {
    return one.name.localeCompare(other.name);
  });
  const before = listed;
  page.say("");
  if (!parts) {
    made();
  }
  listed = {};
  own.forEach(function (one) {
    listed[one.id] = before[one.id] || blockOf(one);
    told(listed[one.id], one);
  });
  ordered(parts.blocks, own.map(function (one) { return listed[one.id].whole; }));
  put(parts.none, own.length ? "" : "No computer records for this job yet.");
  parts.foot.classList.toggle("part", own.length > 0);
  outdated(found.newer);
}

/* No answer came. The page says so and keeps what it shows. */
function missed(trouble) {
  page.say(sentence(trouble));
}

/* What a computer says of itself */

/* What the computer does now, as parts of a sentence (`lines`). A word that this page does not know
   is one of a capture module. The report can bring a sentence for it, as the client's own commands
   take it (`jobos.client.describe`). */
function does(one) {
  const word = one.state;
  if (word === null) {
    return [one.status === null ? "It is paired and has not reported yet."
      : "No recorder runs there."];
  }
  if (word === "silent") {
    return ["It has not reported since " + dated(one.seen_at, minute) + ": it is off, asleep or " +
            "offline, or JobOS does not run there."];
  }
  if (word === "locked" && one.system === "macos" &&
      one.status?.recorder?.capture?.consent === "needed") {
    return [DOES[word] + " " + ASKED];
  }
  if (word === "recording" && one.status?.recorder?.capture?.list?.counts === false) {
    return [DOES[word] + " " + COUNTED];
  }
  if (Object.keys(DOES).includes(word)) {
    return [DOES[word]];
  }
  const said = one.status?.recorder?.sentences?.[word];
  return typeof said === "string" && said ? [{ quoted: said }]
    : ["It records nothing (", { quoted: word }, ")."];
}

/* A moment of today in this form of the clock, and any other one with its date. */
function dated(at, form) {
  return dayOf(at) === dayOf() ? form(at) : when(at);
}

/* Write into the block of a computer what the server says of it now. */
function told(block, one) {
  const version = one.status?.client?.version;
  const waiting = one.status?.waiting;
  let last = "";
  if (one.seen_at !== null) {
    last = "Last report: " + dated(one.seen_at, time) + ".";
  }
  if (Number.isInteger(waiting) && waiting > 0) {
    last += " " + waiting + (waiting === 1 ? " recording waits" : " recordings wait") +
      " there to be sent.";
  }
  lines(block.about, "p", "hint", [[SYSTEMS[one.system] || one.system].concat(
    typeof version === "string" ? [", JobOS ", { quoted: version }] : [])]);
  lines(block.now, "p", "", [["Now: "].concat(does(one))]);
  lines(block.last, "p", "hint", last ? [[last]] : []);
  put(block.pause, "jobos client " + (one.state === "paused" ? "resume" : "pause"));
}

/* Making the view */

function made() {
  const section = byId("view-computers");
  const denied = refusing();
  parts = { blocks: section.appendChild(make("div")), foot: section.appendChild(make("div")),
            newer: section.appendChild(make("div")), none: make("p"), date: null };
  parts.foot.appendChild(parts.none);
  parts.foot.appendChild(joined(make("p", "command"), [
    make("span", "", "To pair another computer:"),
    ...copied(make("code", "", "jobos server invite " + page.job().slug), denied)
  ]));
  parts.foot.appendChild(denied);
}

/* Say that there is a newer JobOS, of this date in the server's words, and what brings it. Null is
   for none that is known. */
function outdated(date) {
  if (parts.date === date) {
    return;
  }
  parts.date = date;
  empty(parts.newer);
  if (date !== null) {
    const denied = refusing();
    const [code, button] = copied(make("code", "", "jobos update"), denied);
    parts.newer.append(joined(make("p", "command newer"), [
      make("span", "", "There is a newer JobOS, from " + date + "."), code,
      make("span", "", "brings it."), button
    ]), denied);
  }
}

function blockOf(one) {
  const denied = refusing();
  const block = { whole: make("div", "part"), about: make("div"), now: make("div"),
                  last: make("div"), pause: make("code") };
  block.whole.appendChild(make("h2")).appendChild(quoted("", one.name));
  block.whole.append(block.about, block.now, block.last,
    command(block.pause, "on that computer", denied),
    command(make("code", "", "jobos server revoke " + one.id),
      "ends its pairing; what it sent stays", denied),
    denied);
  return block;
}

/* A command, what it does, and the button that copies it. */
function command(code, words, denied) {
  const [text, button] = copied(code, denied);
  return joined(make("p", "command"), [text, make("span", "", words), button]);
}

/* A command and the button that copies it. */
function copied(code, denied) {
  const button = make("button", "quiet", "Copy the command");
  button.type = "button";
  copier(button, code, denied, page.aloud);
  return [code, button];
}

/* Where the page says that the browser did not let it copy. */
function refusing() {
  const denied = make("p", "trouble");
  denied.setAttribute("role", "alert");
  return denied;
}
