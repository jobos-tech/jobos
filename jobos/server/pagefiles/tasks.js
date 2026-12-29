/* The view of the tasks: the messages of the job's chats under the headings that say whose each of
   them is, and what the job's readers reported.

   Its one word in the address is the task that is open. */

import { SAYS, byId, copier, empty, joined, line, lines, make, ordered, put, quoted, sentence,
         worded } from "./common.js";
import { dayOf, minute, nearDay, shortDay, when, whose } from "./clock.js";

/* How many events of the job's readers are listed, the newest. */
const EVENTS = 10;

/* How many characters of its message the line of a task shows, as the line of
   `jobos server tasks` does. */
const FIRST = 80;

/* For how many milliseconds the button that dismisses a task asks whether it is meant, and for how
   many of them, the first ones, it takes no click, so that a double click does not confirm. */
const ASKS = 3000;
const PAUSE = 500;

/* The headings of the list in their order, each with the states of the tasks that stand under it.
   What is the person's comes first. What is set aside or closed stands there only while it is open
   on the page. */
const NEW = { says: "New", states: ["new"] };
const HEADINGS = [
  { says: "Yours", states: ["ready", "yours"] },
  { says: "With your agent", states: ["working"] },
  { says: "You wait for", states: ["waiting"] },
  NEW,
  { says: "Set aside", states: ["aside"], alone: true },
  { says: "Closed", states: ["closed"], alone: true }
];

/* What a reader reported, in the words of `jobos server reader`. */
const REPORTED = {
  mark_lost: "an unread mark was lost",
  incomplete: "messages may be missing",
  stuck: "cannot be read",
  failing: "the reader keeps failing",
  working: "the reader works again"
};

/* Why a task is closed, and how a draft was sent, in the words of `jobos server task`. */
const CLOSED = {
  sent: "its draft was sent",
  answered: "it was answered without its draft",
  no_reply: "there was nothing to send",
  dismissed: "it was dismissed"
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
  empty(byId("open"));
  empty(byId("failing"));
  empty(byId("events"));
  byId("reported").hidden = true;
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
        })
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
  put(awaited, shown.length ? ""
    : (answers[0].readers.length ? SAYS.nothing_open : SAYS.nothing_read));
}

/* The list */

/* The headings in their order. Where no task is with an agent and none has a reply, no agent works
   on this list. The new ones are the person's as well then, and stand first. */
function headings() {
  return shown.some(function (task) {
    return task.state === "working" || task.state === "ready";
  }) ? HEADINGS : [NEW].concat(HEADINGS.filter(function (heading) { return heading !== NEW; }));
}

/* Which of two tasks of the person comes first: the one that is due sooner, before any that has no
   day, and else the one that has waited longer. */
function sooner(one, other) {
  if (one.by !== other.by) {
    return !other.by || one.by && one.by < other.by ? -1 : 1;
  }
  return one.filed - other.filed || one.id - other.id;
}

/* The tasks that stand under a heading, in their order: the server gives the newest first. */
function under(heading, tasks) {
  const found = tasks.filter(function (task) {
    return heading.states.indexOf(task.state) >= 0;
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
  put(row.number, String(task.id));
  put(row.who, line(task.who === "other" && task.whom || task.author));
  /* A conversation with one person goes by that person's name, which the line has. */
  put(row.where, line(task.title) === line(task.author) ? "" : line(task.title));
  put(row.words, asks(task));
  put(row.stands, standing(task));
  put(row.came, came(task.filed));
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

/* What there is to do with a task, in words, where its heading does not say it. Only a task that is
   open on the page can be closed: the list holds none that is. */
function standing(task) {
  if (task.state === "closed") {
    return "closed: " + (CLOSED[task.why] || task.why);
  }
  if (task.state === "ready") {
    return "a reply is ready";
  }
  return task.missing ? "something is missing" : task.to_do ? "to do" + due(task) : "";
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
   is the task's last. */
function became(draft, newest) {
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
  /* A draft stops waiting when a newer one takes its place or when its task is closed. */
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

/* The view of an open task: what the server says of it, which `told` writes, and under
   that what dismisses it. That is a button where this sign-in may change something, in the
   lighter style because it takes something away, and the command where it may not. */
function viewOf(number) {
  const view = { block: make("div", "whole"), said: make("div", "said"),
                 dismiss: make("div", "dismiss"), stands: "" };
  const button = make("button", page.changes() ? "quiet" : "button");
  const denied = make("p", "trouble");
  button.type = "button";
  denied.setAttribute("role", "alert");
  if (page.changes()) {
    dismisser(button, number, denied);
    view.dismiss.appendChild(button);
  } else {
    const command = make("code", "", "jobos server dismiss " + page.job().slug + " " + number);
    button.textContent = "Copy the command";
    copier(button, command, denied, page.aloud);
    view.dismiss.appendChild(make("p", "", SAYS.only_reads));
    joined(view.dismiss.appendChild(make("p", "command")), [command, button]);
  }
  view.dismiss.appendChild(denied);
  view.block.appendChild(view.said);
  view.block.appendChild(view.dismiss);
  return view;
}

/* Have a button dismiss the task of that number. A click makes it ask, and a second one while
   it asks sends the change. The second half of a double click comes too early to be meant, and does
   nothing. Neither does a click while the answer is on its way. What goes wrong is said in
   `denied`, and the task stays open. */
function dismisser(button, number, denied) {
  let asking = null;
  let early = false;
  let sent = null;

  function rest() {
    clearTimeout(asking);
    asking = null;
    button.textContent = "Dismiss";
  }

  rest();
  /* Enter clicks again and again while it is held down, and that is one click all the same. */
  button.addEventListener("keydown", function (event) {
    if (event.repeat && event.key === "Enter") {
      event.preventDefault();
    }
  });
  button.addEventListener("click", async function () {
    if (early || sent === left) {
      return;
    }
    denied.textContent = "";
    if (asking === null) {
      button.textContent = "Dismiss?";
      asking = setTimeout(rest, ASKS);
      early = true;
      setTimeout(function () {
        early = false;
      }, PAUSE);
      return;
    }
    sent = left;
    let trouble = null;
    try {
      await page.change("close", { job: page.job().slug, task: number }, { why: "dismissed" });
    } catch (found) {
      trouble = found;
    }
    sent = null;
    rest();
    if (trouble) {
      denied.textContent = sentence(trouble);
    } else if (opened === number) {
      open(null);
    }
    /* After a trouble as well: the server can have closed the task before its answer was lost. */
    look();
  });
}

/* Write what the server said of the open task into its view, unless it stands there: a
   view that says the same is left alone, and with it what is selected in it. A task that
   is closed has nothing to dismiss. */
function told(row, task) {
  const view = row.whole;
  const now = JSON.stringify(task);
  const closed = task.state === "closed";
  if (closed && view.dismiss.contains(document.activeElement)) {
    row.line.focus();
  }
  view.dismiss.hidden = closed;
  if (view.stands === now) {
    return;
  }
  view.stands = now;
  empty(view.said);
  [["Something is missing: ", task.missing], ["To do" + due(task) + ": ", task.to_do]].forEach(
    function (part) {
      if (part[1]) {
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
      became(draft, index === task.drafts.length - 1)));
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

/* Bring the list to what the server said last, heading by heading. A task that is listed
   keeps its item, and only what has changed of it is written anew. The task that is open
   stays in the list when it is no longer among the open ones, under the last heading: the person
   has it open. Where the keyboard's place is in a task that is gone, it goes to the line of
   the next one, or of the one before, and to the heading of the page where none is left. */
function lay() {
  const kept = {};
  const tasks = shown.slice();
  const before = Array.from(byId("open").children);
  const place = before.findIndex(function (item) {
    return item.contains(document.activeElement);
  });
  if (whole && !tasks.some(function (task) {
    return task.id === whole.id;
  })) {
    tasks.push(whole);
  }
  const items = [];
  headings().forEach(function (heading) {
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
  ordered(byId("open"), items);
  listed = kept;
  if (place >= 0 && items.indexOf(before[place]) < 0) {
    const near = before.slice(place).concat(before.slice(0, place).reverse()).filter(
      function (item) { return items.indexOf(item) >= 0 && item.matches(".task"); })[0];
    page.focus(near ? near.firstChild : byId("title"));
  }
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
