/* The view of the tasks: the messages of the job's chats under the headings that say whose each of
   them is, what was set aside and why, and what the job's readers reported. A task that is open has
   the reply that an agent wrote, with what it rests on, in a field in which the person changes it
   before they copy it. They send it themselves, in the chat: nothing here does. What they promised
   in a meeting stands on the same list, in the words of its statement.

   Its one word in the address is the task that is open. */

import { SAYS, byId, copier, copy, empty, joined, line, lines, make, ordered, pressed, put, quoted,
         sentence, teller, worded } from "./common.js";
import { ago, dayOf, minute, nearDay, shortDay, when, whose } from "./clock.js";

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
  short: "it is only a word or two",
  no_promise: "it is no promise of yours any more"
};
const SENT = {
  same: "sent as it was written",
  respaced: "sent with other spaces, line breaks or capitals",
  quoted: "not sent: the message was answered in other words"
};

/* What the page says of a reply that the person called wrong, and of a task in which they wait for
   somebody. */
const WRONG = "You said that this reply was wrong.";
const WAITS = "The task is yours again when they write, in any chat that JobOS reads.";

/* What stands in the place of the words of a message that its author has deleted. */
const DELETED = "deleted by its author";

/* Who has given a task its workstream, by the word that the server has for them, and the same where
   the task has a chat of its own. Behind the words of an agent stands its reason. */
const PLACED = { you: "You put it there.", past: "It stays where the message was before.",
                 agent: "Your agent put it there", nobody: "" };
const ALONE = { you: "You gave it a chat of its own.",
                past: "It has a chat of its own, as the message had before.",
                agent: "Your agent gave it a chat of its own",
                nobody: "It has a chat of its own. Your agent was asked twice where it belongs, " +
                  "and did not say." };
const NOWHERE = "It is in none yet. Your agent is asked once you hand the task to it.";

/* Who said something in a meeting, by the word that the server has for the side. */
const SIDES = { me: "you", them: "the others" };

/* What stands under the reply: what becomes of what is typed there, and in the same place that
   something came meanwhile (`noted`). And what is said of words that the person typed: into a reply
   that awaits them no longer, into one in whose place there is a newer one, and before they opened
   the task again. */
const KEPT = "What you change here is kept nowhere. JobOS reads in the chat what you sent.";
const NEWS = "Something new has come for this task. It is shown when you leave the field.";
const STAYS = " What you typed stays here until you put it away.";
const OVER = "This reply awaits you no longer." + STAYS;
const NEWER = "Your agent has written a newer reply." + STAYS;
const AGAIN = "You changed what your agent wrote." + STAYS;

/* What stands at a task for which the person asked for a reply, before the reason why there is
   none, and in its line where that reason stands above the list. */
const WANTED = "You asked for a reply.";

/* What stands under the field for a word on a reply. */
const BACK = "Your agent reads this and writes another reply. It does not go into the chat.";

/* A gap that an agent left in a reply, for something that the person knows alone: `[...]`, or one
   sign for the three dots. */
const GAP = "\\[\\s*[.\\u2026]+\\s*\\]";

/* How many of the messages that came after a reply are shown above it, the last ones, and how many
   characters of each. All of them stand whole in the view. */
const LAST = 3;
const CUT = 200;

/* For how many seconds after its last question for work an agent counts as one that asks. It does
   so several times a minute (`jobos.server.looks`). */
const ASKED = 120;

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

/* What the server said last of the looks that an agent takes at the chats by itself: how many of
   the day are used of how many, and when an agent last asked for work, or null where none ever
   has. Then the view says nothing of all that. */
let looks = { asked_at: null };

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

/* Whether something came that is not shown yet, because the person was typing (`heard`). */
let behind = false;

/* What each part of the view of a task says, so that only a part that says something else is
   written anew (`anew`). */
let says = null;

/* What the person made of the replies, by the number of each draft: the whole text of its field,
   where that is another one than the agent wrote. It is there again when the task is opened again,
   for as long as the page is in this tab, and is neither stored nor sent anywhere. */
let typed = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  says = new WeakMap();
  typed = new Map();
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
   open. With `over` nothing of the job stays but what the person typed (`typed`), which stands
   nowhere else. */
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
  looks = { asked_at: null };
  aside = { many: {}, asked: false, tasks: null };
  counted();
  empty(byId("aside-tasks"));
  empty(byId("open"));
  empty(byId("failing"));
  empty(byId("events"));
  byId("reported").hidden = true;
  byId("channels").hidden = byId("promises").hidden = true;
  byId("read-meetings").textContent = "";
  byId("awaited").textContent = "";
  byId("unopened").textContent = "";
  byId("looks").textContent = "";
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
  behind = page.typing();
  if (!behind) {
    byId("awaited").textContent = sentence(trouble);
  }
}

/* The open tasks and the computers have come. Ask for what the readers reported and for the task
   that is open, and show all of it. While the person types, nothing of it is shown, because it
   would move the field under their hands. The view says then that something is new of the open
   task, in a place that is kept for that, and asks again when they leave the field (`viewOf`). */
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
  behind = page.typing();
  if (behind) {
    if (answers[1] && textOf(answers[1].task) !== listed[asked].whole.task) {
      listed[asked].whole.block.classList.add("news");
      page.aloud(NEWS);
    }
    return;
  }
  shown = found.tasks;
  looks = found.looks;
  /* The person may have hidden them while the answer was under way. */
  aside.many = (wanted ? answers[2] : found).aside;
  aside.tasks = wanted && aside.asked ? answers[2].tasks : null;
  /* The person may have closed the task while the answer for it was under way. Where the server
     does not give a task that is shown already, that one stays as it is. */
  if (asked !== null && asked === opened) {
    byId("unopened").textContent = none ? sentence(none) : "";
    if (!none) {
      whole = answers[1].task;
    } else if (!whole) {
      opened = null;
      page.note({ task: null });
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
  failed(answers[0].readers, name, found.not_sent);
  put(byId("looks"), used());
  reported(answers[0].events, name);
  byId("channels").hidden = !answers[0].readers.length;
  /* Nobody would miss them otherwise: no agent looks for them. */
  byId("promises").hidden = found.read_meetings || shown.some(function (task) {
    return task.promised;
  });
  put(byId("read-meetings"), "jobos server job set " + page.job().slug + " --read-meetings on");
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

/* What the server says of a task, as a text to compare it by. Why nobody has looked at it yet is
   left out: that changes by itself while the person reads, and is no news of the task. */
function textOf(task) {
  return JSON.stringify(Object.assign({}, task, { standing: null }));
}

/* How many looks of the day are used, or that no agent asks for work any more. */
function used() {
  const asks = asking();
  if (asks === null) {
    return "";
  }
  if (!asks) {
    return stopped();
  }
  if (!looks.most) {
    return "Your agent looks at nothing by itself, as you have set it.";
  }
  if (looks.used > looks.most) {
    return looks.used + " looks of today are used, more than the " + looks.most +
      " that are set for a day.";
  }
  return looks.most === 1 ? "The one look of today is " + (looks.used ? "used." : "not used yet.")
    : looks.used + " of the " + looks.most + " looks of today " +
      (looks.used === 1 ? "is" : "are") + " used.";
}

function stopped() {
  const day = dayOf(looks.asked_at);
  return "No agent asks for work since " + (day === dayOf() ? "" : nearDay(day) + " at ") +
    minute(looks.asked_at) + ". Replies are drafted while they are on and Hermes's gateway runs.";
}

/* Why nobody has looked at a task yet, in the words of the server. Only since when no agent asks is
   said as the page writes a time. */
function reason(task) {
  const stands = asking() === null ? null : task.standing;
  return !stands ? "" : stands.word === "nobody" ? stopped() : stands.sentence;
}

/* Whether an agent asks for work, or null where none ever has. */
function asking() {
  return looks.asked_at === null ? null : ago(looks.asked_at) <= ASKED;
}

/* The headings in their order. Where no agent looks at the new ones by itself they are the
   person's as well, and stand first. For somebody whose agent has never done so it does work on
   this list if a task is with it or has a reply. */
function headings() {
  const asks = asking();
  const works = asks !== null ? asks : shown.some(function (task) {
    return task.state === "working" || task.state === "ready";
  });
  return works ? HEADINGS
    : [NEW].concat(HEADINGS.filter(function (heading) { return heading !== NEW; }));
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

/* The first characters of a text, as many as `most`, on one line. */
function shortened(text, most) {
  const signs = Array.from(line(text));
  return signs.slice(0, most).join("") + (signs.length > most ? "..." : "");
}

/* The same of a message, between quotation marks. */
function begins(text, most) {
  const first = shortened(text, most);
  return first ? "\"" + first + "\"" : "(no words)";
}

/* What is asked: in the words of an agent that has looked at the task, and before that the first
   words of the message, as many as `jobos server tasks` shows. */
function asks(task) {
  return line(task.what) || firstOf(task, FIRST);
}

/* The first words of a task. Those of a message are what somebody wrote. A promise has the words of
   its statement, which nobody said like that, so they stand in no quotation marks. */
function firstOf(task, most) {
  return isWritten(task) ? begins(task.text, most) : shortened(task.text, most) || "(no words)";
}

/* Whether somebody wrote a task in a chat. The person promised it otherwise, or JobOS filed it
   itself, such as a run of what repeats: where it comes from stands in the place of the author. */
function isWritten(task) {
  return !isPromise(task) && task.source !== "jobos";
}

/* Whether a task is something that the person promised, and no message. */
function isPromise(task) {
  return task.source === "memory";
}

/* Where a promise comes from, as `worded` takes it: the meeting by when it began, or by when the
   words were said where there is no meeting any more, the document by its title, or the day for
   which it was noted. */
function madeIn(said) {
  const moment = said.began === null ? said.at : said.began;
  const day = dayOf(moment);
  if (said.source === "document") {
    return said.title === null ? ["document that is gone"]
      : ["document ", { quoted: line(said.title) }];
  }
  return [said.source === "day" ? "noted for " + nearDay(said.day)
    : "meeting of " + (day === dayOf() ? "today" : nearDay(day)) + ", " + minute(moment)];
}

/* The same in the line of the list, which has room for a few signs: the day and the time, or the
   title. */
function madeShort(said) {
  const moment = said.began === null ? said.at : said.began;
  if (said.source === "document") {
    return line(said.title || "") || "a document";
  }
  return said.source === "day" ? shortDay(said.day)
    : shortDay(dayOf(moment)) + ", " + minute(moment);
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
   message came. That a reply is ready stands there, and the reply itself in the open task alone:
   whoever copies one has it before them with what it rests on. A promise says in the place of the
   first two that it is one, and where it was made. */
function filled(row, task) {
  row.item.classList.toggle("ready", task.state === "ready");
  row.item.classList.toggle("aside", task.state === "aside");
  put(row.number, String(task.id));
  put(row.who, line(task.who === "other" && task.whom ||
    (isPromise(task) ? "You promised it" : task.author)));
  /* A conversation with one person goes by that person's name, which the line has. */
  put(row.where, isPromise(task) ? task.promised ? madeShort(task.promised) : ""
    : line(task.title) === line(task.author) ? "" : line(task.title));
  put(row.words, asks(task));
  lines(row.stands, "span", "", [known(task)].filter(function (parts) { return parts.length; }));
  put(row.came, came(task.filed));
  returned(row, task);
}

/* Whether the person can bring a task back. The line of a statement that is no promise of theirs
   any more comes back with the statement alone. */
function opens(task) {
  return task.state === "aside" || task.state === "closed" && task.why !== "no_promise";
}

/* The button that brings back a task which is set aside or closed, beside its line. */
function returned(row, task) {
  const gone = page.changes() && opens(task);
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
   page can be closed: the list holds none that is. That no agent asks for work stands above the
   list, and in the line of no task. */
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
  const stands = asking() === null ? null : task.standing;
  if (stands && (stands.word !== "nobody" || stands.asked)) {
    return [stands.word === "nobody" ? WANTED : stands.sentence];
  }
  return task.missing ? ["something is missing"] : task.to_do ? ["to do" + due(task)] : [];
}

/* The same with what is to be known of a promise: that nobody but an agent has read it, or at the
   message about the same thing that there is one. */
function known(task) {
  const parts = standing(task);
  const said = task.state === "aside" || task.state === "closed" ? null : task.promised;
  const more = !said ? "" : !isPromise(task) ? "you promised it too"
    : said.standing === "unread" ? "not checked by you" : "";
  return !more ? parts : parts.length ? parts.concat(", " + more) : [more];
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

/* What became of a draft of a task, in the words of `jobos server task`. The drafts of one round
   were written together, and the person sends one of them. */
function became(draft, task) {
  const round = task.drafts.filter(function (one) { return one.round === draft.round; });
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
  if (round.some(function (one) { return one.sent !== null; })) {
    return "not taken";
  }
  if (draft.back) {
    return ["you sent it back " + when(draft.back.at) + ": \"", { quoted: line(draft.back.word) },
      "\""];
  }
  /* A draft stops waiting when a newer one takes its place, when its task is closed, or when that
     goes elsewhere, as it does when the person takes it. */
  const newest = round.indexOf(task.drafts[task.drafts.length - 1]) >= 0;
  if (newest && draft.replaced !== task.closed) {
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
   person's own says so in words, and so does one that its author has deleted: the server
   gives nothing of what it held. */
function messageOf(said) {
  const block = make("div", said.own ? "message own" : "message");
  block.appendChild(worded("p", "by", [
    when(said.sent / 1000) + (said.own ? ", your own, as " : ", from "),
    { quoted: line(said.author) }
  ]));
  if (said.gone) {
    block.appendChild(make("p", "label", DELETED));
  }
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
   lighter style because they take the task away, and commands where it may not. `messages` has the
   block of each message by its identifier, and `task` what the server said last. Once the person
   leaves a field, what came meanwhile is asked for again. That waits a moment, because they can
   have left it for a button, which has to stay where it is until it is pressed. */
function viewOf(number) {
  const view = { block: make("div", "whole"), task: "", beside: make("div", "beside"),
                 said: make("div", "said"), messages: {}, parts: make("div", "parts"),
                 reply: replyOf(number),
                 chats: make("p", "chat"), link: make("a", "button", "Open the chat"),
                 drafts: make("div", "drafts"), asks: null, word: wordOf(number),
                 dismiss: make("div", "dismiss"), denied: troubled(), sent: null,
                 open: null, none: null, done: null, own: null, other: null, same: null,
                 again: null, stream: null };
  view.link.target = "_blank";
  view.link.rel = "noopener noreferrer";
  view.block.append(view.beside, view.said, view.parts, view.reply.block, view.chats,
    view.drafts, view.word.block, view.dismiss);
  if (page.changes()) {
    const waits = waiterOf(view, number);
    const same = sameOf(view, number);
    view.none = closer(view, number, "No reply needed", "dismissed");
    view.done = closer(view, number, "Done", "done");
    view.own = pressed("I do it myself", function () { return mine(view, number); });
    view.same = same.button;
    view.same.hidden = true;
    view.open = joined(make("div"), [joined(make("p", "controls"), [
      view.none, view.done, view.own, waits.button, view.same]), waits.form, same.form]);
    view.dismiss.appendChild(view.open);
  } else {
    const named = page.job().slug + " " + number;
    view.open = commandOf(SAYS.only_reads, "dismiss " + named, view.denied);
    view.again = commandOf(SAYS.only_reads_again, "task " + named + " --mine", view.denied);
    view.dismiss.append(view.open, view.again);
  }
  view.dismiss.appendChild(view.denied);
  view.chat = followed(number);
  view.block.appendChild(view.chat.block);
  view.block.addEventListener("focusout", function () {
    setTimeout(function () {
      if (behind) {
        look();
      }
    }, PAUSE);
  });
  return view;
}

/* What stands under a field: a sentence, and in the same place that something came meanwhile. */
function noted(text) {
  return joined(make("div", "notes"), [make("p", "hint", text), make("p", "hint", NEWS)]);
}

/* What is said of a task beside its replies, each as `worded` takes it: what is missing for one,
   what there is to do, and for whom the person waits, or will wait once the reply is sent. Of a
   task that is off the list only its note counts, such as why it needed no reply. */
function besideOf(task) {
  const whom = task.state === "waiting" ? "You wait for "
    : task.state === "ready" ? "Once you have sent your reply, you wait for " : null;
  const parts = task.state === "aside" || task.state === "closed" ? [["Note: ", task.note]] : [
    ["Something is missing: ", task.missing], ["To do" + due(task) + ": ", task.to_do],
    [whom, whom && task.whom, "."]];
  return parts.filter(function (part) { return part[1]; }).map(function (part) {
    return [part[0], { quoted: line(part[1]) }].concat(part.slice(2));
  });
}

/* What a reply rests on */

/* The address at which the page shows where a thing stands, or null where it has no place for it.
   What was said is shown from its second on, as with a press on its turn there, and a screen at the
   moment of the picture that was read, which a fraction alone can name. The record of a day leads
   to that day. Any other note has no link: no view shows one by itself. The address keeps the task,
   so that the link of this view leads back to it. */
function leads(thing) {
  const words = { task: opened };
  if (thing.client) {
    words.client = thing.client;
    words.at = thing.kind === "screen" ? thing.at.toFixed(3) : Math.floor(thing.at);
  } else if (thing.kind === "note" && thing.at !== null) {
    words.day = dayOf(thing.at);
  }
  const gone = thing.kind === "note" && thing.title === null;
  return !gone && (words.client || words.day) ? page.link("timeline", words) : null;
}

/* Where a thing stands, in words, as `worded` takes them. Of a note, and of the window that a
   screen showed, the title is there as well. */
function placeOf(thing) {
  const said = thing.side ? " " + at(thing.at) + ", " + SIDES[thing.side] : "";
  const title = thing.title ? [", ", { quoted: line(thing.title) }] : [];
  if (thing.kind === "meeting") {
    return ["In a meeting" + said];
  }
  if (thing.kind === "statement") {
    return ["In a statement" + (said ? " from the meeting" + said : " of the memory")];
  }
  if (thing.kind !== "note") {
    return [(thing.kind === "screen" ? "On your screen " : "In this chat ") + at(thing.at)]
      .concat(title);
  }
  return [thing.at === null ? "In a note" : "In the record of " + (thing.client
    ? "the meeting " + at(thing.at) : nearDay(dayOf(thing.at)))]
    .concat(thing.title === null ? [", which is gone"] : title);
}

/* The same within this view: a message of the chat stands in it, if it is not older than those that
   are shown. */
function addressOf(view, thing) {
  return view.messages[thing.message] ? page.link("tasks", { task: opened }) : leads(thing);
}

function addressesOf(view, things) {
  return things.map(function (thing) { return addressOf(view, thing); });
}

/* The things on which a reply rests, each with its number, its place and its words. The place is a
   link to where the page shows it. A message that stands in this view is looked up when the link is
   pressed, because the talk can be written anew meanwhile. One that its author has deleted since
   has no words. */
function restsOf(view, things) {
  const list = make("ol", "rests");
  things.forEach(function (thing) {
    const address = addressOf(view, thing);
    const place = worded(address ? "a" : "span", "place", placeOf(thing));
    if (address) {
      place.href = address;
      place.addEventListener("click", function (event) {
        const block = view.messages[thing.message];
        if (block) {
          event.preventDefault();
          block.tabIndex = -1;
          page.focus(block);
        }
      });
    }
    const item = list.appendChild(make("li"));
    item.append(make("span", "number", String(thing.number)),
      joined(make("div"), [place, thing.gone ? make("p", "words", DELETED)
        : passage("words", "\"" + thing.quote + "\"")]));
  });
  return list;
}

/* The reply */

/* The replies of a task that await the person. One whose words were taken out is none that could be
   sent. */
function awaiting(task) {
  return task.drafts.filter(function (draft) {
    return draft.state === "ready" && draft.gone === null;
  });
}

/* What the others wrote since an agent read the chat for a reply: after the message that it had
   been given last, and where nobody knows which one that was, after the reply was made. What its
   author has deleted is not counted. */
function since(task, draft) {
  return task.later.filter(function (said) {
    return !said.own && !said.gone &&
      (draft.read ? said.id > draft.read : said.sent / 1000 > draft.created);
  });
}

/* The last of these messages, under a sentence that says how many there are. */
function sinceOf(came) {
  const many = came.length === 1 ? "1 message" : came.length + " messages";
  const head = make("p", "", many + " came after this reply was written" +
    (came.length > LAST ? ". The last " + LAST + ":" : ":"));
  return !came.length ? [] : [head].concat(came.slice(-LAST).map(function (said) {
    return worded("p", "", [{ quoted: line(said.author) }, ": ",
      { quoted: begins(said.text, CUT) }]);
  }));
}

/* Whether the person has changed a reply, and what they made of it stands nowhere but in its field.
   What they sent in the chat of the task stands there. */
function changed(task, draft) {
  return typed.has(draft.id) && !task.later.some(function (said) {
    return said.own && line(said.text) === line(typed.get(draft.id));
  });
}

/* The part of the view with the replies that await the person: what they rest on, what came since,
   a field for each, and what stands under them all. `which` names those that are shown. */
function replyOf(number) {
  const part = { block: make("div", "reply"), which: "", rests: make("div"),
                 since: make("div", "since"), list: make("div"), fields: [],
                 over: make("div", "over"), was: make("div", "was"),
                 form: page.changes() ? backOf(number) : null };
  part.over.append(make("p"), pressed("Put it away", function () {
    part.fields.forEach(function (one) { one.back(); });
    told(listed[number], whole);
    page.focus(part.fields.length ? part.fields[0].field : listed[number].line);
  }));
  part.block.append(part.rests, part.since, part.list, part.over, noted(KEPT), part.was);
  part.block.hidden = true;
  return part;
}

/* Show the replies that await the person, what they rest on, and what came since. Where the person
   has changed one that awaits them no longer, or in whose place there is a newer one, it is that
   one until they put it away, with what it rests on itself. The field of a reply that is shown
   already stays, and the keyboard's place with it. */
function replied(row, task) {
  const part = row.whole.reply;
  const ready = awaiting(task);
  const over = task.drafts.filter(function (draft) {
    return ready.indexOf(draft) < 0 && changed(task, draft);
  });
  const stand = over.length ? over : ready;
  const which = stand.map(function (draft) { return draft.id; }).join(" ");
  const things = stand.length ? stand[0].rests_on : [];
  anew(row, part.rests, [which, things, addressesOf(row.whole, things), dayOf()], function () {
    return stand.length ? [make("h3", "", "What your reply rests on"), things.length
      ? restsOf(row.whole, things) : make("p", "none", "It rests on nothing that is recorded.")]
      : [];
  });
  const came = stand.length ? since(task, stand[0]) : [];
  anew(row, part.since, came, function () { return sinceOf(came); });
  if (which !== part.which) {
    part.which = which;
    part.fields = stand.map(function (draft) {
      return part.fields.filter(function (one) { return one.draft.id === draft.id; })[0] ||
        fieldOf(draft);
    });
    const blocks = part.fields.map(function (one) { return one.block; });
    if (part.list.contains(document.activeElement) &&
        !blocks.some(function (block) { return block.contains(document.activeElement); })) {
      row.line.focus();
    }
    ordered(part.list, (over.length || ready.length < 2 ? [] : [make("p", "hint several",
      ready.length + " replies to choose from. You send one of them.")]).concat(blocks));
  }
  part.fields.forEach(dated);
  part.over.hidden = !over.length && !part.fields.some(function (one) {
    return one.again && typed.has(one.draft.id);
  });
  put(part.over.firstChild, !over.length ? AGAIN : ready.length ? NEWER : OVER);
  backed(row, task, over.length ? null : ready[0]);
  part.block.hidden = !part.fields.length;
}

/* Show what the person said of the reply that awaits them, if they wanted another one: that waits
   for an agent, or an agent stored none. Under it stands the field for another word, where an agent
   looks at the chats by itself. */
function backed(row, task, draft) {
  const part = row.whole.reply;
  const back = draft && asking() !== null ? draft.back : null;
  const why = draft ? reason(task) : "";
  anew(row, part.was, [back, why], function () {
    return !back && !why ? [] : [worded("p", "", (back
      ? ["You sent it back: \"", { quoted: line(back.word) }, "\"."]
      : ["You asked for another reply."]).concat(why ? " " + why : []))];
  });
  if (part.form && !part.form.parentNode && asking() !== null) {
    part.block.appendChild(part.form);
  }
  offers(row, part.form, Boolean(draft));
}

/* The form with which the person sends a reply back, with a word on what should be different. */
function backOf(number) {
  const form = make("form", "field back");
  const [label, word] = typedIn("back-" + number, "What should be different?", 1500);
  const part = { denied: troubled(), sent: null };
  form.append(label, joined(make("p", "controls"), [word, make("button", "quiet", "Send back")]),
    noted(BACK), part.denied);
  form.addEventListener("submit", async function (event) {
    const said = line(word.value);
    event.preventDefault();
    if (!said) {
      part.denied.textContent = "There is nothing in the field.";
      page.focus(word);
    } else if (await asked(part, number, { word: said })) {
      word.value = "";
      page.focus(listed[number].line);
    }
  });
  return form;
}

/* Say when a reply was written, and which of its words stand in nothing that its writer had. What
   it says of "tomorrow" holds for the day on which it was written alone. */
function dated(one) {
  const words = ["Written " + at(one.draft.created) + " by your agent." +
    (dayOf(one.draft.created) === dayOf() ? "" : " Read the days in it once more.")];
  one.draft.loose.forEach(function (word, index) {
    words.push(index ? ", " : " In none of its sources: ", { quoted: "\"" + word + "\"" });
  });
  lines(one.written, "span", "", [words.concat(one.draft.loose.length ? "." : [])]);
}

/* The places in a text that the person has to look at, in their order: each gap, and each of these
   words where it stands whole. */
function places(text, words) {
  const signs = words.map(function (word) {
    return word.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&");
  });
  return Array.from(text.matchAll(new RegExp([GAP].concat(signs).join("|"), "gu"))).filter(
    function (found) {
      return empties(found[0]) || !(/[\p{L}\p{N}]$/u.test(text.slice(0, found.index)) ||
        /^[\p{L}\p{N}]/u.test(text.slice(found.index + found[0].length)));
    });
}

/* Whether what was found is a gap. No word that the server names begins with a bracket. */
function empties(text) {
  return text.charAt(0) === "[";
}

/* What the button says that copies a reply: which words of it nobody has checked, two of them by
   name, and before that how many gaps are to be filled first. */
function copying(found) {
  const gaps = found.filter(empties).length;
  const words = Array.from(new Set(found)).map(function (word) { return "\"" + word + "\""; });
  if (gaps) {
    return gaps === 1 ? "Fill in the gap first" : "Fill in the " + gaps + " gaps first";
  }
  return !words.length ? "Copy" : "Copy with " + (words.length < 3 ? words.join(" and ")
    : words.slice(0, 2).join(", ") + " and " + (words.length - 2) + " more") + " unchecked";
}

/* A reply in a field in which the person can change it, and the button that copies what stands
   there. The same words lie behind the field, in the same type: they give it its height, so that
   the whole reply is always in sight, and what is marked in them is seen through it. While there is
   a gap, the button leads to it and copies nothing. What the person made of the reply before stands
   there `again`, and `back` brings the words of the agent back. The browser is asked neither to
   keep what is typed nor to check it, because some have that done elsewhere. */
function fieldOf(draft) {
  const one = { draft: draft, block: make("div"), field: make("textarea"),
                again: typed.has(draft.id), back: null,
                behind: make("div", "behind"), written: make("p", "hint"),
                controls: make("p", "controls"), denied: troubled() };
  const label = worded("label", "", draft.label
    ? ["Your reply: ", { quoted: line(draft.label) }] : ["Your reply"]);
  const button = make("button", "button");
  const word = button.appendChild(make("span"));
  let told = null;

  /* The button says what it does now. What it said of a copy before goes with that. */
  function says(text) {
    if (told) {
      told(false);
    }
    word.textContent = text;
    told = teller(word, "Copied", SAYS.copied, page.aloud);
  }

  function filled() {
    const text = one.field.value;
    const found = places(text, draft.loose);
    let from = 0;
    empty(one.behind);
    found.forEach(function (place) {
      one.behind.append(text.slice(from, place.index), make("mark", "", place[0]));
      from = place.index + place[0].length;
    });
    /* A line break at the end takes a line in the field, and none elsewhere without a sign. */
    one.behind.append(text.slice(from) + "\u200b");
    says(copying(found.map(function (place) { return place[0]; })));
  }

  label.htmlFor = one.field.id = "reply-" + draft.id;
  one.written.id = one.field.id + "-written";
  one.field.setAttribute("aria-describedby", one.written.id);
  one.field.dir = one.behind.dir = "auto";
  one.field.rows = 1;
  one.field.autocomplete = "off";
  one.field.setAttribute("spellcheck", "false");
  one.behind.setAttribute("aria-hidden", "true");
  one.field.value = draft.text;
  /* The browser writes the breaks of the lines in one way. */
  const agents = one.field.value;
  function keeps() {
    if (one.field.value === agents) {
      typed.delete(draft.id);
    } else {
      typed.set(draft.id, one.field.value);
    }
    filled();
  }
  one.field.addEventListener("input", keeps);
  one.back = function () {
    one.field.value = agents;
    keeps();
  };
  if (one.again) {
    one.field.value = typed.get(draft.id);
  }
  filled();
  button.type = "button";
  button.addEventListener("click", function () {
    const text = one.field.value;
    const [gap] = places(text, []);
    one.denied.textContent = "";
    if (gap) {
      page.focus(one.field);
      one.field.setSelectionRange(gap.index, gap.index + gap[0].length);
      return;
    }
    told(false);
    /* The person can type on while the browser copies. What is said of a copy, and that its text is
       selected, is for that text alone. */
    copy(text).then(function () {
      if (one.field.value === text) {
        told(true);
      }
    }, function () {
      if (one.field.value === text) {
        one.denied.textContent = SAYS.not_copied;
        page.focus(one.field);
        one.field.select();
      }
    });
  });
  one.controls.appendChild(button);
  one.block.append(joined(make("h3"), [label]), one.written,
    joined(make("div", "paper"), [one.behind, one.field]), one.controls, one.denied);
  return one;
}

/* What the person says of a reply. That it was wrong changes nothing else. Once the task is closed
   its words can be forgotten, and the page asks before that: `question` has the question while it
   stands there. `went` says how much was forgotten. */
function wordOf(number) {
  const part = { block: make("div", "word"), was: make("p", "hint", WRONG),
                 controls: make("p", "controls"), wrong: null, forget: null,
                 question: make("div", "question"), went: make("p", "hint"), denied: troubled(),
                 sent: null };
  part.question.setAttribute("role", "alert");
  part.block.append(part.was, part.controls, part.question, part.went, part.denied);
  if (page.changes()) {
    part.wrong = surely(part, "This was wrong", async function () {
      if (await answered(part,
        page.change("wrong", { job: page.job().slug, task: number }, {}))) {
        page.aloud(WRONG);
      }
    });
    part.forget = pressed("Forget this", function () {
      const rounds = new Set(whole.drafts.filter(worth).map(function (one) { return one.round; }));
      part.question.replaceChildren(make("p", "", "This takes the words of " +
        (rounds.size === 1 ? "the reply" : "all its replies") + " out of JobOS, with what " +
        (rounds.size === 1 ? "it" : "they") + " rested on and what was said of the task. " +
        "Nothing changes in Teams. It cannot be undone."),
      joined(make("p", "controls"), [pressed("Forget them", async function () {
        settled(part);
        const found = part.sent !== left && await answered(part,
          page.change("forget", { job: page.job().slug }, { task: Number(number) }));
        if (found) {
          part.went.textContent = forgotten(found);
          page.aloud(part.went.textContent);
        }
      }), pressed("Keep them", function () { settled(part); })]));
    });
    /* Until the server has said what the task has. */
    part.wrong.hidden = part.forget.hidden = true;
    joined(part.controls, [part.wrong, part.forget]);
  }
  return part;
}

/* Whether a draft has words. */
function worth(draft) {
  return draft.gone === null;
}

/* Take the question away. The keyboard's place goes back to the button that led to it. */
function settled(part) {
  const within = part.question.contains(document.activeElement);
  empty(part.question);
  if (within) {
    page.focus(part.forget);
  }
}

/* How much was forgotten. A reply can lead those to other messages, and what was said of these goes
   with it. A server of an older version does not count them. */
function forgotten(found) {
  const others = found.tasks || 0;
  return [found.forgotten ? "The words of " + (found.forgotten === 1 ? "1 reply"
    : found.forgotten + " replies") + " are forgotten." : "",
  others ? "What was said of " + (others === 1 ? "1 other task" : others + " other tasks") +
    " is forgotten as well." : ""].filter(Boolean).join(" ");
}

/* Show what the person can say of the last reply of a task, and that they have called it wrong. It
   stands under the reply that awaits them, behind the way to the chat, and else under what became
   of the last one. Several to choose from are one reply here: the server knows which of them was
   sent and is meant (`drafts.wrong`). */
function judged(row, task) {
  const view = row.whole;
  const part = view.word;
  const last = task.drafts.filter(function (draft) {
    return draft.round === task.drafts[task.drafts.length - 1].round;
  });
  const wrong = last.some(function (draft) { return draft.wrong; });
  const words = task.drafts.some(worth);
  const goes = task.state === "closed" && words;
  const before = view.reply.block.hidden ? view.dismiss : view.drafts;
  if (part.block.nextSibling !== before) {
    if (part.block.contains(document.activeElement)) {
      row.line.focus();
    }
    view.block.insertBefore(part.block, before);
  }
  part.was.hidden = !wrong;
  offers(row, part.wrong, !wrong && last.some(worth));
  offers(row, part.forget, goes);
  if (!goes) {
    settled(part);
  }
  if (words) {
    part.went.textContent = "";
  }
}

/* The button with which the person says that they wait for somebody, and the form that it opens, in
   which they say for whom. The one for whom they wait already is proposed, or who asked them. */
function waiterOf(view, number) {
  const form = make("form", "field waits");
  const [label, name] = typedIn("waits-" + number, "Whom do you wait for?", 80);
  const button = pressed("I wait for somebody", function () { shows(form.hidden); });

  function shows(whether) {
    form.hidden = !whether;
    button.setAttribute("aria-expanded", String(whether));
    view.denied.textContent = "";
    page.focus(whether ? name : button);
    if (whether) {
      name.value = whole ? line(whole.whom || whole.author) : "";
      name.select();
    }
  }

  form.hidden = true;
  button.setAttribute("aria-expanded", "false");
  form.append(label, name, noted(WAITS), joined(make("p", "controls"), [
    make("button", "quiet", "Wait for them"),
    pressed("Cancel", function () { shows(false); })]));
  form.addEventListener("submit", async function (event) {
    const whom = line(name.value);
    event.preventDefault();
    if (!whom) {
      view.denied.textContent = "There is no name in the field.";
      page.focus(name);
    } else if (view.sent !== left && await answered(view,
      page.change("wait", { job: page.job().slug, task: number }, { whom: whom }))) {
      shows(false);
      page.aloud("Task " + number + " waits for " + whom + ".");
    }
  });
  return { button: button, form: form };
}

/* The open tasks that can be the same thing as the task of that number. */
function othersOf(number) {
  return shown.filter(function (task) { return String(task.id) !== number; });
}

/* The button with which the person says that another open task is the same thing, and the form that
   it opens, in which they choose which. The two are one line from then on, and the one that leads
   is opened. What there is to choose is written when the form opens, and stays while it is. */
function sameOf(view, number) {
  const form = make("form", "field same");
  const label = make("label", "", "Which one is the same?");
  const which = make("select");
  const button = pressed("The same as ...", function () { shows(form.hidden); });

  function shows(whether) {
    form.hidden = !whether;
    button.setAttribute("aria-expanded", String(whether));
    view.denied.textContent = "";
    if (whether) {
      which.replaceChildren(...othersOf(number).map(function (task) {
        const option = make("option", "", task.id + " · " + (isPromise(task) ? "You promised it"
          : line(task.author)) + ": " + asks(task));
        option.value = String(task.id);
        return option;
      }));
    }
    page.focus(whether ? which : button);
  }

  form.hidden = true;
  button.setAttribute("aria-expanded", "false");
  label.htmlFor = which.id = "same-" + number;
  form.append(label, joined(make("p", "choose"), [which]), make("p", "hint",
    "Both are one line then. Each can be made a task of its own again."), joined(
    make("p", "controls"), [make("button", "quiet", "They are the same"),
      pressed("Cancel", function () { shows(false); })]));
  form.addEventListener("submit", async function (event) {
    const other = which.value;
    event.preventDefault();
    const found = view.sent === left ? null : await answered(view,
      page.change("same", { job: page.job().slug, task: number }, { as: Number(other) }));
    if (found) {
      const leads = String(found.task.id);
      shows(false);
      page.aloud("Tasks " + number + " and " + other + " are one line now, that of task " + leads +
        ".");
      if (opened === number && leads !== number) {
        open(leads);
      }
    }
  });
  return { button: button, form: form };
}

/* In which workstream the task is worked, who said so and why, with a form to put it into another
   one, and one for another title. Which ones there are is asked for when the form opens. */
function streamOf(number) {
  const part = { block: make("div", "stream"), says: make("div"), controls: null, title: null,
                 denied: troubled(), sent: null };
  part.block.append(make("h3", "", "Workstream"), part.says);
  if (page.changes()) {
    const moves = movesOf(part, number);
    const calls = callsOf(part, number);
    part.title = calls.button;
    part.controls = joined(make("div"), [joined(make("p", "controls"), [moves.button,
      calls.button]), moves.form, calls.form]);
    part.block.append(part.controls, part.denied);
  }
  return part;
}

/* A button that opens a form under it. `opened` fills the form in and gives the field that gets the
   keyboard's place, or null where it cannot be opened. `sends` takes what is in it to the server,
   and says whether that was done. */
function formOf(part, says, does, kind, fields, opened, sends) {
  const form = make("form", kind);
  const button = pressed(says, function () { shows(form.hidden); });

  async function shows(whether) {
    part.denied.textContent = "";
    const first = whether ? await opened() : null;
    if (!whether || first) {
      form.hidden = !whether;
      button.setAttribute("aria-expanded", String(whether));
      page.focus(first || button);
    }
  }

  form.hidden = true;
  button.setAttribute("aria-expanded", "false");
  form.append(...fields, joined(make("p", "controls"), [make("button", "quiet", does),
    pressed("Cancel", function () { shows(false); })]));
  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (part.sent !== left && await sends()) {
      shows(false);
    }
  });
  return { button: button, form: form };
}

/* The form in which the person says where the task belongs: one of the workstreams that are there,
   a new one, for whose title there is a field then, or a chat of its own. */
function movesOf(part, number) {
  const label = make("label", "", "Where does it belong?");
  const which = make("select");
  const [named, title] = typedIn("stream-title-" + number, "What is the new one called?", 60);

  function option(value, says) {
    const one = make("option", "", says);
    one.value = value;
    return one;
  }

  function chosen() {
    named.hidden = title.hidden = which.value !== "new";
  }

  async function opened() {
    let found;
    try {
      found = await (await page.ask("workstreams", { job: page.job().slug })).json();
    } catch (trouble) {
      part.denied.textContent = sentence(trouble);
      return null;
    }
    const now = whole && whole.workstream;
    const all = found.workstreams.filter(function (one) {
      return one.title && !(now && one.id === now.workstream);
    });
    function those(state, more) {
      return all.filter(function (one) { return one.state === state; }).map(function (one) {
        return option(String(one.id), one.id + " · " + line(one.title) + more);
      });
    }
    which.replaceChildren(...those("open", ""), option("new", "A new workstream"),
      ...(now && now.who && now.workstream === null ? [] : [option("alone", "A chat of its own")]),
      ...those("finished", " (finished)"));
    title.value = "";
    chosen();
    return which;
  }

  async function sends() {
    const value = which.value;
    const called = line(title.value);
    if (value === "new" && !called) {
      part.denied.textContent = "There is no title in the field.";
      page.focus(title);
      return false;
    }
    const found = await answered(part, page.change("move", { job: page.job().slug },
      Object.assign({ task: Number(number) }, value === "new" ? { new: called }
        : { to: value === "alone" ? null : Number(value) })));
    if (found) {
      page.aloud("Task " + number + (found.workstream.workstream === null
        ? " has a chat of its own." : " is in workstream " + line(found.workstream.title) + "."));
    }
    return found !== null;
  }

  label.htmlFor = which.id = "stream-" + number;
  which.addEventListener("change", chosen);
  return formOf(part, "Move it ...", "Move it", "field same",
    [label, joined(make("p", "choose"), [which]), named, title], opened, sends);
}

/* The form in which the person gives the workstream of the task another title. */
function callsOf(part, number) {
  const [label, title] = typedIn("stream-name-" + number, "What is this workstream called?", 60);

  async function sends() {
    const called = line(title.value);
    if (!called) {
      part.denied.textContent = "There is no title in the field.";
      page.focus(title);
      return false;
    }
    const found = await answered(part, page.change("title", { job: page.job().slug },
      { workstream: whole.workstream.workstream, title: called }));
    if (found) {
      page.aloud("The workstream is called " + line(found.workstream.title) + ".");
    }
    return found !== null;
  }

  return formOf(part, "Another title ...", "Call it this", "field", [label, title], function () {
    const place = whole.workstream;
    if (!place || place.title === null) {
      return null;
    }
    title.value = line(place.title);
    title.select();
    return title;
  }, sends);
}

/* Write where the task is worked. The server says it only where the agent of the job works tasks,
   and nobody else has this part in a task. One that is set aside or closed is not moved here. */
function placed(row, task) {
  const view = row.whole;
  const place = task.workstream;
  if (!place) {
    offers(row, view.stream && view.stream.block, false);
    return;
  }
  const part = view.stream = view.stream || streamOf(String(task.id));
  const inOne = place.workstream !== null;
  if (!part.block.parentNode) {
    view.chat.block.before(part.block);
  }
  offers(row, part.block, true);
  offers(row, part.controls, task.state !== "aside" && task.state !== "closed");
  offers(row, part.title, inOne);
  anew(row, part.says, place, function () {
    const who = !place.who ? NOWHERE : (inOne ? PLACED : ALONE)[place.who];
    const why = place.who !== "agent" ? [who]
      : place.reason ? [who + ": ", { quoted: line(place.reason) }] : [who + "."];
    return (inOne ? [worded("p", "", [{ quoted: line(place.title) }].concat(
      place.covers ? [": ", { quoted: line(place.covers) }] : []))] : []).concat(
      who ? [worded("p", "hint", why)] : []);
  });
}

/* A field for one line with its label. What is typed there is neither kept nor checked by the
   browser, because some have that done elsewhere. */
function typedIn(id, says, most) {
  const label = make("label", "", says);
  const field = make("input");
  field.type = "text";
  field.maxLength = most;
  field.autocomplete = "off";
  field.dir = "auto";
  field.setAttribute("spellcheck", "false");
  label.htmlFor = field.id = id;
  return [label, field];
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
   word, and without one every message of a chat with one other person, or of one whose kind the
   reader could not tell, and in any other chat the messages that name the person. */
function holds(task) {
  return task.follow || (task.kind === "two" || !task.kind ? "all" : "named");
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
   been left by then, because no answer comes to what was sent before it is left again. -> the
   answer, or null. */
async function answered(part, request) {
  let trouble = null;
  let answer = null;
  part.sent = left;
  part.denied.textContent = "";
  try {
    answer = await request;
  } catch (found) {
    trouble = found;
  }
  part.sent = null;
  look();
  if (trouble) {
    part.denied.textContent = sentence(trouble);
  }
  return answer;
}

/* Make the task of that number the person's, from wherever it is. */
async function mine(part, number) {
  if (part.sent !== left && await answered(part,
    page.change("mine", { job: page.job().slug, task: number }, {}))) {
    page.aloud("Task " + number + " is yours.");
  }
}

/* Ask for a reply to the task of that number, or with a `word` in `body` for another one than the
   last. -> whether the server has kept that. Where no agent asks for work the task stays where it
   is until one does. */
async function asked(part, number, body) {
  const found = part.sent === left ? null : await answered(part,
    page.change("ask", { job: page.job().slug, task: number }, body));
  if (found) {
    page.aloud("Task " + number + (found.task.state !== "working"
      ? " is looked at first once an agent asks for work again."
      : " is with your agent" + (body.word ? " again." : ".")));
  }
  return found !== null;
}

/* A button for something that nobody is to do by mistake (`act`). A click makes it ask, and a
   second one while it asks does it. The second half of a double click comes too early to be meant,
   and does nothing. Neither does a click while the answer to what was sent in this `part` is on its
   way. What goes wrong is said there. */
function surely(part, says, act) {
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
    if (early || part.sent === left) {
      return;
    }
    part.denied.textContent = "";
    if (asking === null) {
      button.textContent = says + "?";
      asking = setTimeout(rest, ASKS);
      early = true;
      setTimeout(function () {
        early = false;
      }, PAUSE);
      return;
    }
    await act();
    rest();
  });
  return button;
}

/* A button that closes the task of that number, with the word `why`. Where that goes wrong, the
   task stays open on the page, and so it does while the person is typing in it. */
function closer(view, number, says, why) {
  return surely(view, says, async function () {
    if (await answered(view, page.change("close", { job: page.job().slug, task: number },
      { why: why })) && opened === number && !page.typing()) {
      open(null);
    }
  });
}

/* The button that says of a promise that it is not the person's. The statement says so from then
   on, as after a correction in Memory, and the line goes with it. Whose it is can be said there. */
function disowned(view, number) {
  return surely(view, "Not mine", async function () {
    if (await answered(view, page.change("correct", { job: page.job().slug,
      statement: whole.message }, { whose: "" })) && opened === number && !page.typing()) {
      open(null);
    }
  });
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

/* Write a part of the view of a task anew, where it is to say something else than it does: `now` is
   what, and `write` gives the elements that say it. A part that says the same is left alone, and
   with it what is selected in it. Where the keyboard's place was in a part that is written anew, it
   goes to the line of the task. */
function anew(row, part, now, write) {
  const text = JSON.stringify(now);
  if (says.get(part) === text) {
    return;
  }
  if (part.contains(document.activeElement)) {
    row.line.focus();
  }
  says.set(part, text);
  part.replaceChildren(...write());
}

/* Write what the server said of the open task into its view: what is said of it, the message and
   what was said around it, the replies that await the person, and the other drafts. A task that is
   set aside or closed can only be opened again, and the words of its replies be forgotten. A
   promise has no chat, and nothing is said or asked there of a reply. */
function told(row, task) {
  const view = row.whole;
  const gone = task.state === "aside" || task.state === "closed";
  const chat = chatOf(task);
  const promise = isPromise(task);
  view.task = textOf(task);
  offers(row, view.open, !gone);
  offers(row, view.none, isWritten(task));
  if (!isWritten(task) && view.done && !view.other) {
    view.other = promise ? disowned(view, String(task.id))
      : closer(view, String(task.id), "Not needed", "dismissed");
    view.done.after(" ", view.other);
  }
  offers(row, view.same, !gone && task.part_of === null && othersOf(String(task.id)).length > 0);
  offers(row, view.own, !gone && task.state !== "yours");
  offers(row, view.again, opens(task));
  offers(row, view.dismiss, !gone || view.again && opens(task));
  offers(row, view.chat.block, isWritten(task));
  COUNTS.forEach(function (one, index) {
    const chosen = one.how === holds(task);
    if (view.chat.buttons.length) {
      view.chat.buttons[index].setAttribute("aria-pressed", String(chosen));
    }
    if (chosen) {
      put(view.chat.means, one.means);
    }
  });
  anew(row, view.said, promise ? [task.promised, task.why, dayOf()]
    : [task.asked, task.earlier, task.later], function () {
    view.messages = {};
    return promise ? promiseOf(task) : saidOf(view, task);
  });
  anew(row, view.parts, [task.part_of, task.parts], function () { return partsOf(view, task); });
  const beside = besideOf(task);
  const things = beside.length ? task.rests_on : [];
  anew(row, view.beside, [beside, things, addressesOf(view, things), dayOf()], function () {
    return beside.map(function (parts) { return worded("p", "needs", parts); }).concat(
      things.length ? [make("h3", "", "What this rests on"), restsOf(view, things)] : []);
  });
  replied(row, task);
  judged(row, task);
  placed(row, task);
  view.block.classList.remove("news");
  /* Beside the button that copies, where there is one reply. */
  const place = view.reply.fields.length === 1 ? view.reply.fields[0].controls : view.chats;
  view.chats.hidden = !chat || place !== view.chats;
  if (!chat) {
    view.link.remove();
  } else {
    view.link.href = chat;
    if (view.link.parentNode !== place) {
      place.append(" ", view.link);
    }
  }
  anew(row, view.drafts, [task.drafts, task.lost, task.closed, task.part_of, dayOf()],
    function () { return draftsOf(task); });
  if (asking() !== null && isWritten(task)) {
    unlooked(row, task);
  }
  worked(row, task);
}

/* Say why the open task has no reply yet, and let the person ask for one, if they have not. Only
   somebody whose agent looks at the chats by itself has this place in a task. A task that goes with
   another one has its reply there. */
function unlooked(row, task) {
  const view = row.whole;
  const part = view.asks = view.asks || asksOf(String(task.id));
  const none = !awaiting(task).length;
  const stands = none && task.standing || {};
  const why = [stands.asked && stands.word !== "asked" ? WANTED : "", none && reason(task) ||
    (task.state === "working" ? "It is with your agent." : "")].filter(Boolean).join(" ");
  if (!part.block.parentNode) {
    view.drafts.after(part.block);
  }
  anew(row, part.why, why, function () { return why ? [make("p", "none", why)] : []; });
  offers(row, part.button, none && !stands.asked && task.part_of === null &&
    ["new", "yours", "ready"].indexOf(task.state) >= 0);
}

/* That place: the reason, and where this sign-in may change something the button that asks for a
   reply. */
function asksOf(number) {
  const part = { block: make("div", "asks"), why: make("div"), button: null, denied: troubled(),
                 sent: null };
  part.block.append(part.why);
  if (page.changes()) {
    part.button = pressed("Draft a reply", function () { return asked(part, number, {}); });
    part.block.append(joined(make("p", "controls"), [part.button]), part.denied);
  }
  return part;
}

/* A task that is handed to the agent */

/* Say how the newest turn of the agent at the open task stands and what was said in it, in the
   words of the server, and offer what the person can do about that, which the server says as well
   (`can`). None of this is there where no agent was at the task and none can be given it. */
function worked(row, task) {
  const view = row.whole;
  if (!task.autopilot && !view.turns) {
    return;
  }
  const pilot = task.autopilot || { turn: null, can: [] };
  const part = view.turns = view.turns || turnsOf(view, String(task.id));
  const turn = part.turn = pilot.turn;
  function can(what) {
    return pilot.can.indexOf(what) >= 0;
  }
  anew(row, part.says, turn && [turn.says, turn.at, turn.details, turn.title, dayOf()],
    function () { return turn ? turnOf(turn) : []; });
  offers(row, part.answer, can("answer"));
  offers(row, part.step, can("answer") && turn.step !== "");
  offers(row, part.stop, can("stop"));
  offers(row, part.work, can("work"));
  if (part.form && !can("work")) {
    offers(row, part.form, false);
  }
}

/* A turn: how it stands, with the time in its place, each thing that was said in it under what it
   is about, and the name by which the person finds the chat in Hermes. */
function turnOf(turn) {
  const day = turn.at === null ? null : dayOf(turn.at);
  const time = day === null ? "" : (day === dayOf() ? "" : nearDay(day) + " ") + minute(turn.at);
  const parts = [make("p", "", turn.says.split("{at}").join(time))];
  turn.details.forEach(function (detail) {
    parts.push(make("p", "label", detail.about + ":"));
    detail.words.forEach(function (words) { parts.push(passage("words", words)); });
  });
  return parts.concat(turn.title
    ? [worded("p", "hint", ["Its chat in Hermes: ", { quoted: turn.title }])] : []);
}

/* The place of it in the view of a task, and where this sign-in may change something the ways in
   which the person hands the task over, answers what the agent asks, and stops it. `turn` is what
   the server said last. */
function turnsOf(view, number) {
  const part = { block: make("div", "turns"), says: make("div"), answer: null, step: null,
                 stop: null, work: null, form: null, turn: null, denied: troubled(), sent: null };
  view.word.block.before(part.block);
  part.block.append(make("h3", "", "Your agent at this task"), part.says);
  if (!page.changes()) {
    return part;
  }
  const [asks, answer] = typedIn("answer-" + number, "Your answer", 1000);
  const [adds, words] = typedIn("adds-" + number, "What you want to say with it, if anything",
    1000);

  async function says(text) {
    if (part.sent !== left && await answered(part, page.change("answerTurn",
      { job: page.job().slug }, { turn: part.turn.turn, words: text }))) {
      answer.value = "";
      page.aloud("Your answer goes to your agent.");
    }
  }
  function opens(whether) {
    part.form.hidden = !whether;
    part.open.setAttribute("aria-expanded", String(whether));
    part.denied.textContent = "";
    page.focus(whether ? words : part.open);
  }

  part.step = joined(make("p", "controls"), [
    surely(part, "Yes, to this step", function () { return says("yes"); }),
    pressed("No", function () { return says("no"); })]);
  part.answer = make("form", "field");
  part.answer.append(asks, answer, make("p", "hint",
    "Your agent goes on with it in the same chat."),
  joined(make("p", "controls"), [make("button", "quiet", "Answer")]), part.step);
  part.answer.addEventListener("submit", function (event) {
    event.preventDefault();
    says(answer.value);
  });
  part.stop = joined(make("p", "controls"), [surely(part, "Stop", async function () {
    if (await answered(part, page.change("stopTurn", { job: page.job().slug },
      { turn: part.turn.turn }))) {
      page.aloud("Task " + number + " is yours again.");
    }
  })]);
  part.open = pressed("Have it worked", function () { opens(part.form.hidden); });
  part.open.setAttribute("aria-expanded", "false");
  part.work = joined(make("p", "controls"), [part.open]);
  part.form = make("form", "field");
  part.form.hidden = true;
  part.form.append(adds, words, make("p", "hint", "Your agent works it with all of its tools. " +
    "What you say here goes to it in your words."), joined(make("p", "controls"), [
    make("button", "quiet", "Hand it over"), pressed("Cancel", function () { opens(false); })]));
  part.form.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (part.sent !== left && await answered(part, page.change("workTask",
      { job: page.job().slug }, { task: Number(number), words: words.value }))) {
      words.value = "";
      opens(false);
      page.aloud("Your agent has task " + number + " now.");
    }
  });
  part.block.append(part.answer, part.stop, part.work, part.form, part.denied);
  return part;
}

/* The message of a task, and what was said before it and after it. */
function saidOf(view, task) {
  if (!isWritten(task)) {
    return [make("h3", "", "What is to be done"), passage("words", task.asked.text)];
  }
  const parts = [make("h3", "", "The message"), task.asked
    ? shownOf(view, task.asked) : make("p", "none", "It is no longer in the records.")];
  [
    [task.earlier, "Before it", "Nothing is stored of what was said before it."],
    [task.later, "After it", "Nothing was said after it."]
  ].forEach(function (part) {
    parts.push(part[0].length ? make("h3", "", part[1]) : make("p", "none", part[2]));
    parts.push(...part[0].map(function (said) { return shownOf(view, said); }));
  });
  return parts;
}

/* What the person promised: the words of the statement, where it was made, with the way to that
   moment of the meeting, and what was said there. That nobody but an agent has read it stands
   below, with the way to where the person accepts it. */
function promiseOf(task) {
  const said = task.promised;
  const block = make("div", "message own");
  if (!said) {
    return [make("p", "none", "The statement is no longer in the memory.")];
  }
  const stands = task.why !== "no_promise";
  const address = said.began === null ? null
    : leads({ kind: "meeting", client: said.client, at: said.at });
  const place = worded(address ? "a" : "span", "place",
    [stands ? "You promised it, " : "It was noted as a promise of yours, "].concat(madeIn(said)));
  if (address) {
    place.href = address;
  }
  block.append(joined(make("p", "by"), [place]), passage("words", said.text));
  if (said.quote) {
    block.append(make("p", "label", "in the words:"), passage("quote", said.quote));
  }
  if (stands && said.standing === "unread") {
    const unread = make("p", "label", "Noted by your agent, not checked by you. ");
    const memory = make("a", "", "Memory");
    memory.href = page.link("memory", {});
    unread.append(memory, " has it to accept or correct.");
    block.append(unread);
  }
  return [make("h3", "", stands ? "What you promised" : "The statement"), block];
}

/* The messages that go with a task, because one result is for them all or because they ask the
   same. They stand on no list, so the task that leads has their words, each with the way to its own
   view, and the view of such a part has the way back. When a part came onto the list is not said,
   because that is not when it was written. */
function partsOf(view, task) {
  function apart(number) {
    return !page.changes() ? [] : [pressed("Make it a task of its own", function () {
      return mine(view, number);
    })];
  }

  if (task.part_of !== null) {
    const says = make("p", "", "This is part of ");
    const leads = make("a", "", "task " + task.part_of);
    leads.href = page.link("tasks", { task: task.part_of });
    says.append(leads, " and goes where that one goes.");
    return [says].concat(apart(task.id));
  }
  const list = make("ol", "rests");
  task.parts.forEach(function (part) {
    const title = line(part.title) === line(part.author) ? "" : line(part.title);
    const place = worded("a", "place", isPromise(part)
      ? ["You promised it"].concat(part.promised ? [", "].concat(madeIn(part.promised)) : [])
      : !isWritten(part) ? [line(part.author)]
      : ["From ", { quoted: line(part.author) }].concat(title ? [" in ", { quoted: title }] : []));
    place.href = page.link("tasks", { task: part.id });
    list.appendChild(joined(make("li"), [make("span", "number", String(part.id)),
      joined(make("div"), [place, passage("words", firstOf(part, CUT))].concat(
        apart(part.id)))]));
  });
  return task.parts.length ? [make("h3", "", "Also part of this task"), list] : [];
}

/* A message in the view of a task, to which what a reply rests on can lead. */
function shownOf(view, said) {
  view.messages[said.id] = messageOf(said);
  return view.messages[said.id];
}

/* The message of the person's own that a draft became, where the server gives it with the task. It
   does so for one that they sent in the chat of the task. */
function sentOf(task, draft) {
  return draft.sent && draft.sent.conversation === task.conversation &&
    task.later.filter(function (said) { return said.id === draft.sent.message; })[0] || null;
}

/* A draft that awaits nobody: when it was written, which choice it was, what became of it, and its
   words. Of one whose words were taken out it says when. */
function draftOf(task, draft) {
  const block = make("div", "message");
  block.append(worded("p", "by", [when(draft.created) + ", "].concat(
    draft.label ? [{ quoted: line(draft.label) }, ": "] : [], became(draft, task))),
  worth(draft) ? passage("words", draft.text)
    : make("p", "none", "Its words were taken out " + at(draft.gone) + "."));
  return block;
}

/* The drafts of a task that await nobody. One that the person sent stands above what they made of
   it, and the others follow. Of a reply that a deletion took the page says so. */
function draftsOf(task) {
  const ready = awaiting(task);
  const others = task.drafts.filter(function (draft) { return ready.indexOf(draft) < 0; });
  const rest = others.filter(function (draft) { return !sentOf(task, draft); });
  const parts = [];
  if (task.lost !== null) {
    parts.push(make("p", "none", "A deletion took " + (isPromise(task)
      ? "what your agent said of it " : "its reply ") + at(task.lost) +
      ", with what it rested on."));
  }
  if (!task.drafts.length && task.part_of === null && isWritten(task)) {
    parts.push(make("p", "none", "It has no draft yet."));
  }
  others.forEach(function (draft) {
    const said = sentOf(task, draft);
    if (said) {
      parts.push(make("h3", "", "What your agent wrote"), draftOf(task, draft),
        make("h3", "", "What you sent"), messageOf(said));
    }
  });
  return parts.concat(rest.length ? make("h3", "", "Drafts") : [], rest.map(function (draft) {
    return draftOf(task, draft);
  }));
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
   is no failure. A message to the person that could not be sent stands there as well, by the
   numbers of the tasks that it was about. */
function failed(readers, name, unsent) {
  const last = unsent.length - 1;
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
  }).concat(!unsent.length ? [] : [["The message" + (last ? "s about the tasks " +
    unsent.slice(0, last).join(", ") + " and " : " about task ") + unsent[last] +
    " could not be sent. The command hermes send --list shows the places."]]));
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
