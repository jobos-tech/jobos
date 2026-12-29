/* The view of the tasks: the messages of the job's chats under the headings that say whose each of
   them is, what was set aside and why, and what the job's readers reported.

   Its one word in the address is the task that is open. */

import { SAYS, byId, copier, empty, joined, line, lines, make, ordered, pressed, put, quoted,
         sentence, worded } from "./common.js";
import { dayOf, minute, nearDay, shortDay, when, whose } from "./clock.js";

/* How many events of the job's readers are listed, the newest. */
const EVENTS = 10;

/* How many characters of its message the line of a task shows, as the line of
   `jobos server tasks` does. */
const FIRST = 80;

/* For how many milliseconds a button that closes a task asks whether it is meant, and for how
   many of them, the first ones, it takes no click, so that a double click does not confirm. */
const ASKS = 3000;
const PAUSE = 500;

/* The headings of the list in their order, each with the states of the tasks that stand under it.
   What is the person's comes first. What is set aside or closed stands there only while it is open
   on the page. */
const NEW = { says: "New", by: "state", of: ["new"] };
const HEADINGS = [
  { says: "Yours", by: "state", of: ["ready", "yours"] },
  { says: "With your agent", by: "state", of: ["working"] },
  { says: "You wait for", by: "state", of: ["waiting"] },
  NEW,
  { says: "Set aside", by: "state", of: ["aside"], alone: true },
  { says: "Closed", by: "state", of: ["closed"], alone: true }
];

/* The headings of what is set aside, each for the reason that the server gives by a word. What
   JobOS guessed comes first, and last what is most of it. `one` and `more` are what the page says
   behind a number of such tasks. */
const REASONS = [
  { says: "You answered in your own words", by: "why", of: ["own_words"],
    one: "you answered in your own words", more: "you answered in your own words" },
  { says: "No reply needed", by: "why", of: ["no_reply"],
    one: "needs no reply", more: "need no reply" },
  { says: "Only a word or two", by: "why", of: ["short"],
    one: "is only a word or two", more: "are only a word or two" },
  { says: "You are not named", by: "why", of: ["not_named"],
    one: "does not name you", more: "do not name you" }
];

/* What can count in one chat, each by the word that the server has for it: what the button says
   that sets it, and what the page says where it holds. */
const COUNTS = [
  { how: "all", says: "Every message is for me", means: "Every message in this chat is for you." },
  { how: "named", says: "Only when I am named",
    means: "Only a message that names you is for you in this chat." },
  { how: "none", says: "Nothing", means: "No message in this chat becomes a task." }
];

/* What a reader reported, in the words of `jobos server reader`. */
const REPORTED = {
  mark_lost: "an unread mark was lost",
  incomplete: "messages may be missing",
  stuck: "cannot be read",
  failing: "the reader keeps failing",
  working: "the reader works again"
};

/* Why a task is set aside or closed, and how a draft was sent, in the words of
   `jobos server task`. */
const WHY = {
  sent: "its draft was sent",
  answered: "you answered it in your own words",
  dismissed: "it was dismissed",
  done: "it is done",
  replaced: "the message was edited, and its new version is a task of its own",
  gone: "its author deleted the message",
  no_reply: "it needs no reply",
  own_words: "you answered in your own words",
  not_named: "it does not name you",
  short: "it is only a word or two"
};
const SENT = {
  same: "sent as it was written",
  respaced: "sent with other spaces, line breaks or capitals",
  quoted: "not sent: the message was answered in other words"
};

/* The errors of a delivery that read nothing through nobody's fault: another program had
   the browser, or the person was looking at the reader's tab. */
const NO_FAULT = ["busy", "shown"];

/* What the entry module gives this view (`init`), and its function that asks for the open tasks
   and the computers at once. The answer comes to `heard`. */
let page = null;
let again = null;

/* Whether nothing was asked for yet since the view came into sight. */
let fresh = true;

/* Whose clock the times in the view go by. */
let clock = null;

/* The task that is open, by its number as the address writes it. */
let opened = null;

/* The tasks that are listed, by their number: the item of each and the elements of it
   that are filled in. They are kept from one asking to the next and changed in place,
   so that a list which is asked for again takes neither the keyboard's place nor what
   is selected. */
let listed = {};

/* The items of the headings, by what they say. They are kept as those of the tasks are. */
const heads = {};

/* The open tasks as the server listed them last, in the order of the page, and what it
   said last of the task that is open: nothing while no task is open, and until the
   server has answered. */
let shown = [];
let whole = null;

/* What is set aside: how many tasks for each reason, and these tasks themselves where the person
   has them shown (`asked`), else null. `toggle` is the button that shows and
   hides them. */
let aside = { many: {}, asked: false, tasks: null };
let toggle = null;

/* The task that the address named, until the keyboard's place has been brought to it. */
let sought = null;

/* How often this view was left. No answer comes any more to what was sent before that. */
let left = 0;

/* A request that is answered after a later one was made is dropped. */
let turn = 0;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  again = page.minute(heard, missed);
  byId("again").addEventListener("click", look);
  toggle = pressed("Show", toggled, "quiet show");
}

/* Show the task that the address names, and close the one that it no longer names. A task goes by
   its number, however the address writes it: 012 is 12. */
export function show(words) {
  const task = /^\d{1,15}$/.test(words.task || "") ? String(Number(words.task)) : null;
  if (clock !== whose()) {
    clock = whose();
    emptied();
  }
  if (fresh || task !== opened) {
    fresh = false;
    sought = task;
    open(task);
  } else {
    page.note({ task: task });
  }
}

/* The list stays as it is while another view is shown, and the address keeps the task that is
   open. With `over` nothing of the job stays. */
export function leave(over) {
  fresh = true;
  left += 1;
  if (over) {
    emptied();
  }
}

function emptied() {
  opened = null;
  sought = null;
  listed = {};
  shown = [];
  whole = null;
  aside = { many: {}, asked: false, tasks: null };
  counted();
  empty(byId("aside-tasks"));
  empty(byId("open"));
  empty(byId("failing"));
  empty(byId("events"));
  byId("reported").hidden = true;
  byId("channels").hidden = true;
  byId("awaited").textContent = "";
  byId("unopened").textContent = "";
}

/* Asking for them */

/* Ask for what awaits the person, and for the task that is open: when a task is opened, and when
   the person asks for it. When the view comes into sight, and once a minute while it is shown, the
   entry module asks by itself. What the page shows stays until the answer is there. */
function look() {
  turn += 1;
  again();
}

/* No answer came. The page says so and keeps what it shows. An answer to what was asked before
   is dropped, or it would take the sentence away. */
function missed(trouble) {
  turn += 1;
  byId("awaited").textContent = sentence(trouble);
}

/* The open tasks and the computers have come. Ask for what the readers reported and for the task
   that is open, and show all of it. */
async function heard(found) {
  const mine = ++turn;
  const asked = opened;
  const wanted = aside.asked;
  const job = page.job().slug;
  const awaited = byId("awaited");
  let answers;
  let none = null;
  try {
    answers = await Promise.all([
      page.ask("reader", { job: job }, { events: EVENTS }),
      /* What the server refuses of the task alone, as it does a number that is no task
         of the job, is no fault of the list, and is said by itself. */
      asked === null ? null
        : page.ask("task", { job: job, task: asked }).catch(function (trouble) {
          none = trouble;
          return null;
        }),
      wanted ? page.ask("tasks", { job: job }, { state: "aside" }) : null
    ]);
    answers = await Promise.all(answers.map(function (answer) {
      return answer && answer.json();
    }));
  } catch (trouble) {
    if (mine === turn) {
      missed(trouble);
    }
    return;
  }
  /* An answer that comes when the page has asked anew, for this job or for another, is
     dropped, and so is the news that none came. */
  if (mine !== turn) {
    return;
  }
  shown = found.tasks;
  /* The person may have hidden them while the answer was under way. */
  aside.many = (wanted ? answers[2] : found).aside;
  aside.tasks = wanted && aside.asked ? answers[2].tasks : null;
  /* The person may have closed the task while the answer for it was under way. */
  if (asked !== null && asked === opened) {
    if (none) {
      opened = null;
      byId("unopened").textContent = sentence(none);
      page.note({ task: null });
    } else {
      whole = answers[1].task;
    }
  }
  const names = {};
  found.clients.forEach(function (client) {
    names[client.id] = line(client.name);
  });
  /* A computer goes by its name, and by its identifier where it is no longer known. */
  function name(row) {
    return names[row.client] || row.client;
  }
  lay();
  if (sought !== null && listed[sought]) {
    page.focus(listed[sought].line);
  }
  sought = null;
  failed(answers[0].readers, name);
  reported(answers[0].events, name);
  byId("channels").hidden = !answers[0].readers.length;
  put(awaited, shown.length ? "" : !answers[0].readers.length ? SAYS.nothing_read
    : SAYS.nothing_open + (found.last === null ? ""
      : " The last message was read " + at(found.last) + "."));
}

/* Show what is set aside, or hide it. A task that is open there is closed with that. */
function toggled() {
  aside.asked = !aside.asked;
  if (aside.asked) {
    look();
  } else {
    aside.tasks = null;
    if (whole && whole.state === "aside") {
      open(null);
    }
  }
  lay();
}

/* The headings of what is set aside. A reason that this page does not know has its word. */
function reasons() {
  return REASONS.concat(Object.keys(aside.many).filter(function (why) {
    return !REASONS.some(function (reason) { return reason.of[0] === why; });
  }).map(function (why) {
    return { says: why, by: "why", of: [why], one: why, more: why };
  }));
}

/* Say how many tasks are set aside, and for which reasons. */
function counted() {
  const many = reasons().filter(function (reason) {
    return aside.many[reason.of[0]];
  }).map(function (reason) {
    const number = aside.many[reason.of[0]];
    return number + " " + (number === 1 ? reason.one : reason.more);
  });
  byId("aside").hidden = !many.length;
  put(byId("aside-says"), many.length ? "Set aside: " + many.join(", ") + "." : "");
  put(toggle, aside.asked ? "Hide" : "Show");
  toggle.setAttribute("aria-expanded", String(aside.asked));
  if (!many.length) {
    toggle.remove();
  } else if (!toggle.parentNode) {
    byId("aside-head").appendChild(toggle);
  }
}

/* The list */

/* The headings in their order. Where no task is with an agent and none has a reply, no agent works
   on this list. The new ones are the person's as well then, and stand first. */
function headings() {
  return shown.some(function (task) {
    return task.state === "working" || task.state === "ready";
  }) ? HEADINGS : [NEW].concat(HEADINGS.filter(function (heading) { return heading !== NEW; }));
}

/* Which of two tasks of the person comes first: the one that is due on the earlier day, and of one
   day the one that has waited longer. Somebody waits for the answer to a task that has no day, so
   it counts as due today: what is overdue stands before it, and what has time after it. */
function sooner(one, other) {
  const today = dayOf();
  const day = one.by || today;
  const its = other.by || today;
  return day === its ? one.filed - other.filed || one.id - other.id : day < its ? -1 : 1;
}

/* The tasks that stand under a heading, in their order: the server gives the newest first. */
function under(heading, tasks) {
  const found = tasks.filter(function (task) {
    return heading.of.indexOf(task[heading.by]) >= 0;
  });
  return heading === HEADINGS[0] ? found.sort(sooner) : found;
}

/* The item of a heading, which says how many tasks stand under it. */
function headOf(heading, many) {
  if (!heads[heading.says]) {
    heads[heading.says] = make("li", "heading");
    heads[heading.says].appendChild(make("h3"));
  }
  put(heads[heading.says].firstChild, heading.says + (heading.alone ? "" : " ·\u00a0" + many));
  return heads[heading.says];
}

/* What is asked: in the words of an agent that has looked at the task, and before that the first
   words of the message between quotation marks, as many as `jobos server tasks` shows. */
function asks(task) {
  const signs = Array.from(line(task.text));
  if (task.what || !signs.length) {
    return line(task.what) || "(no words)";
  }
  return "\"" + signs.slice(0, FIRST).join("") + (signs.length > FIRST ? "...\"" : "\"");
}

/* When a message came: its time where that was today, and its day where it was not. */
function came(moment) {
  const day = dayOf(moment);
  return day === dayOf() ? minute(moment) : shortDay(day);
}

/* When something was, within a sentence. */
function at(moment) {
  const day = dayOf(moment);
  return (day === dayOf() ? "" : "on " + nearDay(day) + " ") + "at " + minute(moment);
}

/* A new item of the list, for the task of that number. Its line is a button that opens
   the task in place and closes it again. `filled` writes into the item what the server
   says of its task. */
function itemOf(number) {
  const row = {
    item: make("li", "task"),
    line: make("button", "line"),
    number: make("span", "number"),
    who: quoted("who"),
    where: quoted("where"),
    words: quoted("words"),
    stands: make("span", "stands"),
    came: make("span", "came"),
    again: null,
    draft: null,
    whole: null
  };
  row.line.type = "button";
  row.line.addEventListener("click", function () {
    open(opened === number ? null : number);
  });
  joined(row.line, [row.number, joined(make("span", "about"), [
    joined(make("span", "from"), [row.who, row.where]), row.words, row.stands, row.came])]);
  row.item.appendChild(row.line);
  return row;
}

/* Write what the server says of a task into its item: who asked, or for whom the person waits, the
   conversation where it has a title of its own, what is asked, what there is to do, and when the
   message came. Under the line stands the draft, while the task has one that awaits the person. */
function filled(row, task) {
  row.item.classList.toggle("ready", task.state === "ready");
  row.item.classList.toggle("aside", task.state === "aside");
  put(row.number, String(task.id));
  put(row.who, line(task.who === "other" && task.whom || task.author));
  /* A conversation with one person goes by that person's name, which the line has. */
  put(row.where, line(task.title) === line(task.author) ? "" : line(task.title));
  put(row.words, asks(task));
  lines(row.stands, "span", "", [standing(task)].filter(function (parts) { return parts.length; }));
  put(row.came, came(task.filed));
  returned(row, task);
  if (task.draft === null) {
    if (row.draft) {
      taken(row, row.draft.block);
      row.draft = null;
    }
    return;
  }
  if (!row.draft) {
    row.draft = drafted();
    row.item.insertBefore(row.draft.block, row.line.nextSibling);
  }
  put(row.draft.words, task.draft);
}

/* The draft of a task, whole and with its line breaks, and beside it the button that
   copies it. */
function drafted() {
  const block = make("div", "draft");
  const words = make("p", "words");
  const button = make("button", "button", "Copy the draft");
  const denied = make("p", "trouble");
  words.dir = "auto";
  button.type = "button";
  denied.setAttribute("role", "alert");
  copier(button, words, denied, page.aloud);
  block.appendChild(words);
  block.appendChild(make("p", "copying")).appendChild(button);
  block.appendChild(denied);
  return { block: block, words: words };
}

/* The button that brings back a task which is set aside or closed, beside its line. */
function returned(row, task) {
  const gone = page.changes() && (task.state === "aside" || task.state === "closed");
  if (gone && !row.again) {
    row.again = { block: make("div", "again"), denied: troubled(), sent: null };
    row.again.block.append(pressed("Open again", function () {
      return mine(row.again, String(task.id));
    }), row.again.denied);
    row.item.insertBefore(row.again.block, row.line.nextSibling);
  }
  if (!gone && row.again) {
    taken(row, row.again.block);
    row.again = null;
  }
}

/* What there is to do with a task, or why nothing is, where its heading does not say it: words of
   the page and what is quoted among them, as `lines` takes them. Only a task that is open on the
   page can be closed: the list holds none that is. */
function standing(task) {
  if (task.state === "closed") {
    return ["closed: " + (WHY[task.why] || task.why)];
  }
  if (task.state === "aside") {
    return task.own ? ["You wrote here " + at(task.own.sent / 1000) + ", after the question: \"",
      { quoted: line(task.own.text) }, "\""] : aside.tasks ? [] : [WHY[task.why] || task.why];
  }
  if (task.state === "ready") {
    return ["a reply is ready"];
  }
  return task.missing ? ["something is missing"] : task.to_do ? ["to do" + due(task)] : [];
}

/* By when there is something to do, where a day was named. */
function due(task) {
  return task.by ? " by " + nearDay(task.by) : "";
}

/* Take a part of a task out of its item. Where the keyboard's place is in that part, it
   goes to the task's line and not to nowhere. */
function taken(row, part) {
  if (part.contains(document.activeElement)) {
    row.line.focus();
  }
  row.item.removeChild(part);
}

/* What became of a draft, in the words of `jobos server task`. `newest` says whether it
   is the task's last, and `closed` when the task was closed. */
function became(draft, newest, closed) {
  if (draft.state === "ready") {
    return "waits for you to send it";
  }
  if (draft.sent !== null) {
    if (draft.sent.how === "words") {
      return "sent with changes (" + Math.round(draft.sent.share * 100) +
        "% of its words are in the message)";
    }
    return SENT[draft.sent.how] || "sent (" + draft.sent.how + ")";
  }
  /* A draft stops waiting when a newer one takes its place, when its task is closed, or when that
     goes elsewhere, as it does when the person takes it. */
  if (newest && draft.replaced !== closed) {
    return "no longer offered since " + when(draft.replaced);
  }
  return (newest ? "set aside when the task was closed" : "replaced by a newer draft") +
    ", " + when(draft.replaced);
}

/* A text that somebody else wrote, whole and with its line breaks, in a direction of
   its own. */
function passage(className, text) {
  const element = make("p", className, text);
  element.dir = "auto";
  return element;
}

/* One message of a conversation: when it was sent and by whom, and under that its words,
   what it quotes, the names of its files and how many pictures it has. A message of the
   person's own says so in words. */
function messageOf(said) {
  const block = make("div", said.own ? "message own" : "message");
  block.appendChild(worded("p", "by", [
    when(said.sent / 1000) + (said.own ? ", your own, as " : ", from "),
    { quoted: line(said.author) }
  ]));
  if (said.text) {
    block.appendChild(passage("words", said.text));
  }
  if (said.quote) {
    block.appendChild(make("p", "label", "it quotes:"));
    block.appendChild(passage("quote", said.quote));
  }
  if (said.files.length) {
    const files = ["files: "];
    said.files.forEach(function (name, index) {
      if (index) {
        files.push(", ");
      }
      files.push({ quoted: line(name) });
    });
    block.appendChild(worded("p", "files", files));
  }
  if (said.images) {
    block.appendChild(make("p", "pictures", "pictures: " + said.images));
  }
  return block;
}

/* The address that opens the chat of a task, as the reader on another computer gave it. Null for
   what is no address of the web: a link can hold a script as well. */
function chatOf(task) {
  try {
    const found = new URL(task.link);
    return found.protocol === "https:" ? found.href : null;
  } catch (error) {
    return null;
  }
}

/* The view of an open task: what the server says of it, which `told` writes, and under that what
   the person can say of it. These are buttons where this sign-in may change something, in the
   lighter style because they take the task away, and commands where it may not. */
function viewOf(number) {
  const view = { block: make("div", "whole"), said: make("div", "said"),
                 dismiss: make("div", "dismiss"), denied: troubled(), stands: "", sent: null,
                 open: null, own: null, again: null };
  view.block.append(view.said, view.dismiss);
  if (page.changes()) {
    view.open = make("p", "controls");
    view.own = pressed("I do it myself", function () { return mine(view, number); });
    view.dismiss.appendChild(joined(view.open, [
      closer(view, number, "No reply needed", "dismissed"), closer(view, number, "Done", "done"),
      view.own]));
  } else {
    const named = page.job().slug + " " + number;
    view.open = commandOf(SAYS.only_reads, "dismiss " + named, view.denied);
    view.again = commandOf(SAYS.only_reads_again, "task " + named + " --mine", view.denied);
    view.dismiss.append(view.open, view.again);
  }
  view.dismiss.appendChild(view.denied);
  view.chat = followed(number);
  view.block.appendChild(view.chat.block);
  return view;
}

/* What counts in the chat of a task, which holds for every task of that chat: a button for each of
   the three, or on a page that only reads the sentence alone. */
function followed(number) {
  const part = { block: make("div", "follows"), buttons: [], means: make("p", "hint"),
                 denied: troubled(), sent: null };
  part.block.append(make("h3", "", "In this chat"), part.means);
  if (page.changes()) {
    part.buttons = COUNTS.map(function (one) {
      return pressed(one.says, async function () {
        if (part.sent !== left && await answered(part,
          page.change("chat", { job: page.job().slug, task: number }, { follow: one.how }))) {
          page.aloud(one.means);
        }
      });
    });
    part.block.insertBefore(joined(make("p", "controls"), part.buttons), part.means);
    part.block.append(make("p", "hint",
      "What you choose holds for the messages that come from then on."), part.denied);
  }
  return part;
}

/* What counts in the chat of a task, by the rule of the server (`addressing.meant`): the person's
   word, and without one every message of a chat with one other person, and in any other chat the
   messages that name the person. A chat that goes by the name of who wrote is one with that person,
   and one of which neither the kind nor the title is known counts as such a chat. */
function holds(task) {
  const title = line(task.title).toLowerCase();
  const two = task.kind ? task.kind === "two"
    : !title || title === line(task.author).toLowerCase();
  return task.follow || (two ? "all" : "named");
}

/* Where the page says what went wrong with something that was pressed there. */
function troubled() {
  const trouble = make("p", "trouble");
  trouble.setAttribute("role", "alert");
  return trouble;
}

/* The command that does what this page does not, with the button that copies it. */
function commandOf(says, does, denied) {
  const block = make("div");
  const button = make("button", "button", "Copy the command");
  const command = make("code", "", "jobos server " + does);
  button.type = "button";
  copier(button, command, denied, page.aloud);
  block.append(make("p", "", says), joined(make("p", "command"), [command, button]));
  return block;
}

/* Wait for the answer to a change that was pressed in `part`, and ask for the list again. After a
   trouble as well: the server can have made the change before its answer was lost. `part` says what
   went wrong, and that an answer is on its way: `sent` is the number of times that the view had
   been left by then, because no answer comes to what was sent before it is left again. */
async function answered(part, request) {
  let trouble = null;
  part.sent = left;
  part.denied.textContent = "";
  try {
    await request;
  } catch (found) {
    trouble = found;
  }
  part.sent = null;
  look();
  if (trouble) {
    part.denied.textContent = sentence(trouble);
  }
  return !trouble;
}

/* Make the task of that number the person's, from wherever it is. */
async function mine(part, number) {
  if (part.sent !== left && await answered(part,
    page.change("mine", { job: page.job().slug, task: number }, {}))) {
    page.aloud("Task " + number + " is yours.");
  }
}

/* A button that closes the task of that number, with the word `why`. A click makes it ask, and a
   second one while it asks sends the change. The second half of a double click comes too early to
   be meant, and does nothing. Neither does a click while the answer is on its way. What goes wrong
   is said in the view, and the task stays open. */
function closer(view, number, says, why) {
  const button = make("button", "quiet");
  let asking = null;
  let early = false;

  function rest() {
    clearTimeout(asking);
    asking = null;
    button.textContent = says;
  }

  rest();
  button.type = "button";
  /* Enter clicks again and again while it is held down, and that is one click all the same. */
  button.addEventListener("keydown", function (event) {
    if (event.repeat && event.key === "Enter") {
      event.preventDefault();
    }
  });
  button.addEventListener("click", async function () {
    if (early || view.sent === left) {
      return;
    }
    view.denied.textContent = "";
    if (asking === null) {
      button.textContent = says + "?";
      asking = setTimeout(rest, ASKS);
      early = true;
      setTimeout(function () {
        early = false;
      }, PAUSE);
      return;
    }
    const closed = await answered(view,
      page.change("close", { job: page.job().slug, task: number }, { why: why }));
    rest();
    if (closed && opened === number) {
      open(null);
    }
  });
  return button;
}

/* Show a part of the view of a task, or hide it. The keyboard's place goes from what is hidden to
   the line of the task. */
function offers(row, part, shows) {
  if (part) {
    if (!shows && part.contains(document.activeElement)) {
      row.line.focus();
    }
    part.hidden = !shows;
  }
}

/* Write what the server said of the open task into its view, unless it stands there: a
   view that says the same is left alone, and with it what is selected in it. A task that
   is set aside or closed can only be opened again. */
function told(row, task) {
  const view = row.whole;
  const now = JSON.stringify(task);
  const gone = task.state === "aside" || task.state === "closed";
  offers(row, view.open, !gone);
  offers(row, view.own, !gone && task.state !== "yours");
  offers(row, view.again, gone);
  offers(row, view.dismiss, !gone || view.again);
  COUNTS.forEach(function (one, index) {
    const chosen = one.how === holds(task);
    if (view.chat.buttons.length) {
      view.chat.buttons[index].setAttribute("aria-pressed", String(chosen));
    }
    if (chosen) {
      put(view.chat.means, one.means);
    }
  });
  if (view.stands === now) {
    return;
  }
  view.stands = now;
  empty(view.said);
  [["Something is missing: ", task.missing], ["To do" + due(task) + ": ", task.to_do]].forEach(
    function (part) {
      if (part[1] && !gone) {
        view.said.appendChild(worded("p", "needs", [part[0], { quoted: line(part[1]) }]));
      }
    });
  view.said.appendChild(make("h3", "", "The message"));
  view.said.appendChild(task.asked
    ? messageOf(task.asked) : make("p", "none", "It is no longer in the records."));
  [
    [task.earlier, "Before it", "Nothing is stored of what was said before it."],
    [task.later, "After it", "Nothing was said after it."]
  ].forEach(function (part) {
    view.said.appendChild(part[0].length
      ? make("h3", "", part[1]) : make("p", "none", part[2]));
    part[0].forEach(function (said) {
      view.said.appendChild(messageOf(said));
    });
  });
  view.said.appendChild(task.drafts.length
    ? make("h3", "", "Drafts") : make("p", "none", "It has no draft yet."));
  task.drafts.forEach(function (draft, index) {
    const block = make("div", "message");
    block.appendChild(make("p", "by", when(draft.created) + ", " +
      became(draft, index === task.drafts.length - 1, task.closed)));
    block.appendChild(passage("words", draft.text));
    view.said.appendChild(block);
  });
  const chat = chatOf(task);
  if (chat) {
    const link = make("a", "button", "Open the chat");
    link.href = chat;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    view.said.appendChild(make("p", "chat")).appendChild(link);
  }
}

/* Show a task as open or as closed. Its line says which, and while it is open its view
   stands under it, with what the server said of the task once that is known. */
function unfolded(row, number) {
  const unfolds = number === opened;
  row.line.setAttribute("aria-expanded", String(unfolds));
  if (unfolds && !row.whole) {
    row.whole = viewOf(number);
    row.item.appendChild(row.whole.block);
  }
  if (!unfolds && row.whole) {
    taken(row, row.whole.block);
    row.whole = null;
  }
  if (unfolds && whole) {
    told(row, whole);
  }
}

/* Bring both lists to what the server said last, heading by heading. A task that is listed
   keeps its item, and only what has changed of it is written anew. The task that is open
   stays on the front when it is in neither list any more, under the last heading: the person
   has it open. */
function lay() {
  const kept = {};
  const away = aside.tasks || [];
  const front = shown.filter(function (task) { return !within(away, task); });
  if (whole && !within(front.concat(away), whole)) {
    front.push(whole);
  }
  const lists = [[byId("open"), headings(), front], [byId("aside-tasks"), reasons(), away]].map(
    function (one) {
      const before = Array.from(one[0].children);
      return { list: one[0], before: before, items: itemsOf(one[1], one[2], kept),
               place: before.findIndex(function (item) {
                 return item.contains(document.activeElement);
               }) };
    });
  lists.forEach(function (one) { ordered(one.list, one.items); });
  listed = kept;
  counted();
  lists.forEach(goesOn);
}

function within(tasks, one) {
  return tasks.some(function (task) { return task.id === one.id; });
}

/* The items of a list: its headings, and under each the tasks that stand there. They are written,
   and kept in `kept`. */
function itemsOf(all, tasks, kept) {
  const items = [];
  all.forEach(function (heading) {
    const own = under(heading, tasks);
    if (own.length) {
      items.push(headOf(heading, own.length));
    }
    own.forEach(function (task) {
      const number = String(task.id);
      const row = listed[number] || itemOf(number);
      filled(row, task);
      unfolded(row, number);
      kept[number] = row;
      items.push(row.item);
    });
  });
  return items;
}

/* Where the keyboard's place was in a task that is no longer in this list, it goes to the line of
   the next one there, or of the one before, and to the heading of the page where none is left. The
   place goes along with a task that is open, because that is the one the person works on. */
function goesOn(one) {
  const item = one.before[one.place];
  if (!item || one.items.indexOf(item) >= 0) {
    return;
  }
  const near = opened && listed[opened] && listed[opened].item === item ? item
    : one.before.slice(one.place).concat(one.before.slice(0, one.place).reverse()).filter(
      function (other) { return one.items.indexOf(other) >= 0 && other.matches(".task"); })[0];
  page.focus(near ? near.firstChild : byId("title"));
}

/* Open the task of that number in place, or close the one that is open (null). One task
   is open at a time, and the address names it. */
function open(number) {
  opened = number;
  whole = null;
  byId("unopened").textContent = "";
  page.note({ task: opened });
  lay();
  if (number !== null) {
    look();
  }
}

/* The readers */

/* Where the last delivery of a reader failed, the page says so above the list, in the
   words of `jobos server reader`. A delivery that read nothing through nobody's fault
   is no failure. */
function failed(readers, name) {
  lines(byId("failing"), "p", "trouble", readers.filter(function (reader) {
    return reader.error && NO_FAULT.indexOf(reader.error) < 0;
  }).map(function (reader) {
    return [
      { quoted: name(reader) },
      ", " + reader.source + ": last delivery " + when(reader.last) + ", " +
        (reader.good === null ? "no good one yet" : "last good one " + when(reader.good)) +
        "; the last one failed, ",
      { quoted: [reader.error, reader.detail].map(line).filter(Boolean).join(": ") },
      " (" + reader.failed + " failed in a row)"
    ];
  }));
}

/* The newest events of the job's readers stand under the tasks, in the words of
   `jobos server reader`. A kind of event that the page does not know is shown by its
   word. */
function reported(events, name) {
  lines(byId("events"), "li", "", events.map(function (event) {
    const parts = [
      when(event.at) + ", ",
      { quoted: name(event) },
      ": " + (REPORTED[event.kind] || event.kind)
    ];
    return event.title ? parts.concat([", ", { quoted: line(event.title) }]) : parts;
  }));
  byId("reported").hidden = !events.length;
}
