/* The view of the autopilot: what the job's agent does with the tasks of the job. From above it
   says how the autopilot stands and which commands change that, what needs the person, what is
   being worked, what waits in its order and why, what came back today, and what was decided. What
   waits for a later time and the workstreams stand there where the server has them.

   The server makes every sentence about a task and says what the person can do about it now, a word
   each (`can`). This view has a control for each of these words, and none on a page that only
   reads. What a colleague, the agent or the person wrote is put there as a quotation.

   The view asks when it comes into sight, once a minute, and after everything that is done in it.
   While the person types an answer nothing in it moves: what came meanwhile is shown when they
   leave the field. */

import { SAYS, byId, copier, empty, joined, line, lines, make, ordered, pressed, put, quoted,
         sentence, sure, troubled, typedIn, worded } from "./common.js";
import { dayOf, nearDay, whose } from "./clock.js";
import { BESIDE, chatOf, refusing, said, turnOf } from "./turns.js";

/* The lists of the view in their order, each by the word that the server has for it, with what
   stands there while it is empty. One without such words is not there then. */
const LISTS = [
  { name: "needs", says: "Needs you", none: "Nothing needs you now." },
  { name: "working", says: "Being worked" },
  { name: "waits", says: "Waits" },
  { name: "later", says: "Later" },
  { name: "workstreams", says: "Workstreams" },
  { name: "today", says: "Today" },
  { name: "log", says: "The log" }
];

/* So many characters of a message the server gives here at the most. It ends a longer one without a
   sign, and the view of the tasks has all of it. */
const FIRST = 200;

/* The words for how urgent and how large a task is, in the order in which they are offered. */
const RANKS = [
  { name: "urgency", says: "Priority", words: ["urgent", "high", "normal", "low"] },
  { name: "size", says: "Size", words: ["small", "medium", "large"] }
];

/* How many milliseconds after a field was left the view asks again for what came meanwhile. A
   button that was pressed there has taken its click by then. */
const PAUSE = 500;

const GOES_ON = "Your agent goes on with it in the same chat.";
const NEWS = "Something new has come. It is shown when you leave the field.";
const OLDER = "Older lines are kept for ninety days. This command lists them:";

/* What the entry module gives this view (`init`). */
let page = null;

/* The elements of the view that stay. Null while the view is empty. */
let parts = null;

/* The entries that are shown, by the list in which each stands and what it is about, and what the
   server said last, as a text. */
let entries = null;
let shown = null;

/* The clock by which the times in the view are written. */
let clock = null;

/* A question that is answered after a later one was asked is passed over. */
let turn = 0;

/* How many times the view was left: no answer comes to what was sent before that. */
let left = 0;

/* Whether something new came while the person typed. */
let behind = false;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(function () { return read(null); }, missed);
  byId("view-autopilot").addEventListener("focusout", function () {
    setTimeout(function () {
      if (behind && parts) {
        read(null);
      }
    }, PAUSE);
  });
}

/* What the view shows is not asked for here: the page asks the question of the minute for a view
   that comes into sight, and this one asks with each answer to that. */
export function show(words) {
  if (clock !== whose()) {
    clock = whose();
    emptied();
  }
}

export function leave(over) {
  turn += 1;
  left += 1;
  behind = false;
  if (over) {
    emptied();
  }
}

function emptied() {
  parts = entries = shown = null;
  empty(byId("view-autopilot"));
}

function missed(trouble) {
  if (!page.typing()) {
    page.say(sentence(trouble));
  }
}

/* Ask, and show what is new. `own` is the entry in which the person has just done something, or
   null: what they typed there was sent, and what came of it is shown whether they have left its
   field or not. */
async function read(own) {
  const mine = ++turn;
  let found;
  try {
    found = await (await page.ask("autopilot", { job: page.job().slug })).json();
  } catch (trouble) {
    if (mine === turn) {
      missed(trouble);
    }
    return;
  }
  if (mine !== turn) {
    return;
  }
  const text = JSON.stringify([found, dayOf()]);
  const place = document.activeElement;
  behind = text !== shown && page.typing() && !(own && own.item.contains(place));
  if (behind) {
    entries.forEach(function (entry) {
      entry.item.classList.toggle("news", entry.item.contains(place));
    });
    page.aloud(NEWS);
    return;
  }
  page.say("");
  if (text !== shown) {
    told(found);
    /* Only now: what did not come about is tried again with the next answer. */
    shown = text;
  }
}

/* What the server said */

function told(found) {
  const section = byId("view-autopilot");
  const held = document.activeElement.closest("#view-autopilot .entry");
  const from = held && held.parentNode;
  const at = held && Array.from(from.children).indexOf(held);
  if (!parts) {
    made(section);
  }
  lines(parts.how, "p", "", found.how.map(function (one) { return [said(one.says, one.at)]; }));
  commanded(found.change);
  const before = entries;
  entries = new Map();
  LISTS.forEach(function (list) {
    const part = parts.lists[list.name];
    const all = found[list.name] || [];
    ordered(part.list, all.map(function (one) {
      const key = keyOf(list.name, one);
      const entry = before.get(key) || entryOf(list.name, one);
      entries.set(key, entry);
      filled(entry, one);
      return entry.item;
    }));
    part.block.hidden = !all.length && !(list.none && found.on);
    part.none.hidden = all.length > 0;
  });
  put(parts.took, found.took);
  parts.begins.hidden = !found.on || !page.changes() ||
    ["needs", "working", "waits", "later", "today"].some(function (name) {
      return (found[name] || []).length > 0;
    });
  /* An entry that has gone had the keyboard's place: the one that took its place gets it. */
  if (held && !held.isConnected) {
    const next = from.children[Math.min(at, from.children.length - 1)];
    const there = Array.from(entries.values()).filter(function (entry) {
      return entry.item === next;
    })[0];
    page.focus(there && there.link || byId("title"));
  }
}

/* The parts of the view that stay: how the autopilot stands, the commands that change it, and the
   lists under their headings. */
function made(section) {
  parts = { how: make("div", "how"), change: make("details", "commands"), commands: make("div"),
            changes: null, trouble: troubled(), begins: make("p", "hint"), took: make("p", "hint"),
            lists: {} };
  entries = new Map();
  parts.change.append(make("summary", "", "Commands that change this"), parts.commands);
  const tasks = make("a", "", "Tasks");
  tasks.href = page.link("tasks");
  parts.begins.append("To hand a task to your agent, open it under ", tasks,
    " and choose Have it worked.");
  section.append(parts.how, parts.change, parts.begins, parts.trouble);
  if (!page.changes()) {
    parts.how.after(make("p", "hint", SAYS.only_shows));
  }
  LISTS.forEach(function (list) {
    const part = { block: make("div", "part"), none: make("p", "hint", list.none),
                   list: make(list.name === "waits" ? "ol" : "ul", "entries " + list.name) };
    part.block.append(make("h2", "", list.says), part.none, part.list);
    parts.lists[list.name] = part;
    section.append(part.block);
  });
  parts.lists.today.list.before(parts.took);
  const denied = troubled();
  parts.lists.log.block.append(make("p", "hint", OLDER), commandOf("jobos server autopilot " +
    page.job().slug + " log --since 30d", denied), denied);
}

/* The commands that change how it stands, each with what it does. */
function commanded(all) {
  const text = JSON.stringify(all);
  if (parts.changes !== text) {
    parts.changes = text;
    const denied = troubled();
    parts.commands.replaceChildren(...all.flatMap(function (one) {
      return [make("p", "hint", one.does + ":"), commandOf(one.command, denied)];
    }), denied);
  }
}

/* A command with the button that copies it. */
function commandOf(says, denied) {
  const code = make("code", "", says);
  const button = make("button", "quiet", "Copy");
  button.type = "button";
  copier(button, code, denied, page.aloud);
  return joined(make("div", "command"), [code, button]);
}

/* The entries */

/* What makes an entry the same one with the next answer. The task is what waits, and has a turn
   only once it was handed over. Everywhere else the turn is what is shown: a task can have
   several. */
function keyOf(name, one) {
  return name + " " + (name === "waits" || name === "later" ? one.task
    : name === "workstreams" ? one.title : name === "log" ? one.id : one.turn);
}

function entryOf(name, one) {
  const entry = { name: name, item: make("li", "entry"), link: null, one: null, now: null,
                  says: make("div"), can: null, buttons: make("p", "controls"), made: {},
                  answer: null, rank: null, took: make("p", "hint"), denied: troubled(),
                  sent: null };
  if (name === "log" || name === "workstreams") {
    entry.item.append(entry.says);
    return entry;
  }
  entry.link = taskOf(one.task);
  const head = joined(make("h3"), [entry.link].concat(one.from || one.where ? [whoOf(one)] : []));
  entry.item.append(head, quoted("gist", line(one.asks) +
    (Array.from(one.asks).length < FIRST ? "" : " …")), entry.says, entry.took);
  return entry;
}

/* The way to a task in the view of the tasks. */
function taskOf(number) {
  const link = make("a", "", "Task " + number);
  link.href = page.link("tasks", { task: number });
  return link;
}

/* Who asked, and where. A chat of two has the name of the other one. */
function whoOf(one) {
  const who = line(one.from);
  const where = line(one.where);
  return worded("span", "whose", (who ? [{ quoted: who }] : []).concat(
    where && where !== who ? [who ? " in " : "", { quoted: where }] : []));
}

/* Write what the server said of an entry. What it says still is left alone, and with it what is
   selected in it. */
function filled(entry, one) {
  entry.one = one;
  entry.item.classList.remove("news");
  const text = JSON.stringify([one, dayOf()]);
  if (entry.now === text) {
    return;
  }
  entry.now = text;
  if (entry.name === "log") {
    entry.says.replaceChildren(lineOf(one));
  } else if (entry.name === "workstreams") {
    entry.says.replaceChildren(...streamOf(one));
  } else {
    const can = page.changes() ? one.can : [];
    entry.says.replaceChildren(...turnOf({ says: one.says, at: one.at, details: one.details || [],
                                           title: one.title }), ...placed(one, can));
    put(entry.took, one.took || "");
    offers(entry, can);
  }
}

/* A line of the log: when, about which task, and what was decided. Where that rests on a look, the
   words of the look stand behind it. */
function lineOf(one) {
  return joined(make("p"), [make("span", "at", said("{at}", one.at))].concat(
    one.task ? [taskOf(one.task)] : [], [quoted("", one.says)],
    one.agent_says ? [worded("span", "", ["Your agent says why: \"",
                                          { quoted: line(one.agent_says) }, "\""])] : []));
}

/* An open workstream: what it is called and what it covers, with the way to its newest tasks and
   to its chat. */
function streamOf(one) {
  const tasks = make("p", "hint");
  one.tasks.forEach(function (number, index) {
    tasks.append(index ? ", " : "", taskOf(number));
  });
  tasks.append(one.more ? " and " + one.more + " more" : "");
  const head = make("h3");
  head.append(quoted("", line(one.title)));
  return [head].concat(one.covers ? [quoted("gist", line(one.covers))] : [],
    one.tasks.length ? [tasks] : [], chatOf(one.chat));
}

/* What gives a task its place, as far as no control says it. */
function placed(one, can) {
  if (!one.urgency) {
    return [];
  }
  const parts = [
    can.indexOf("rank") < 0 && "Priority " + one.urgency + ", size " + one.size + ".",
    one.by && "To be done by " + nearDay(one.by) + ".", one.first && "You put it first."
  ].filter(Boolean);
  return parts.length ? [make("p", "hint", parts.join(" "))] : [];
}

/* What the person can do */

/* The buttons, each by its word: what stands on it, whether it is `sure` to ask once more, and what
   is said aloud once it is done.

   Why some ask: a turn that is stopped leaves its work half done, a task that is closed is off the
   list, and one that is handed over is worked with all of the agent's tools. */
const BUTTONS = {
  work: { says: "Have it worked again", sure: true, did: "Your agent has task {} now." },
  done: { says: "Done", sure: true, did: "Task {} is closed." },
  stop: { says: "Stop", sure: true, did: "Task {} is yours again." },
  first: { says: "First", did: "Task {} goes before the others." },
  keep: { says: "Not for the agent", did: "Task {} is yours." },
  open: { says: "Open again", did: "Task {} is open again, and it is yours." }
};

/* What a button asks the server for. */
function requested(word, one) {
  const job = { job: page.job().slug };
  const task = { job: job.job, task: one.task };
  switch (word) {
  case "work": return page.change("workTask", job, { task: one.task });
  case "done": return page.change("close", task, { why: "done" });
  case "stop": return page.change("stopTurn", job, { turn: one.turn });
  case "first": return page.change("firstTask", job, { task: one.task });
  case "keep": return page.change("keepTask", job, { task: one.task });
  default: return page.change("mine", task, {});
  }
}

/* The control for a word of `can`. A reply is changed and copied in the view of the tasks, so that
   one leads there. */
function controlOf(entry, word) {
  if (word === "reply") {
    const link = taskOf(entry.one.task);
    link.className = "quiet";
    link.textContent = "Change or copy it";
    return link;
  }
  const button = BUTTONS[word];
  function act() {
    return sends(entry, function () { return requested(word, entry.one); },
      button.did.split("{}").join(entry.one.task));
  }
  return button.sure ? sure(button.says, act, entry.denied, function () { return waits(entry); })
    : pressed(button.says, act);
}

/* Have the controls of an entry be those for the words in `can`. One that is there already stays,
   and keeps what was typed into it. */
function offers(entry, can) {
  const text = can.join();
  if (entry.can === text) {
    if (entry.rank) {
      ranked(entry);
    }
    return;
  }
  entry.can = text;
  const place = entry.item.contains(document.activeElement) ? document.activeElement : null;
  function has(word) {
    return can.indexOf(word) >= 0;
  }
  entry.answer = entry.answer || (has("answer") ? answerOf(entry) : null);
  entry.rank = entry.rank || (has("rank") ? rankOf(entry) : null);
  if (entry.answer) {
    entry.answer.hidden = !has("answer");
  }
  if (entry.rank) {
    entry.rank.block.hidden = !has("rank");
  }
  /* A newer server can say more than this page knows. */
  const buttons = can.filter(function (word) {
    return word === "reply" || BUTTONS[word];
  }).map(function (word) {
    entry.made[word] = entry.made[word] || controlOf(entry, word);
    return entry.made[word];
  });
  entry.buttons.replaceChildren();
  joined(entry.buttons, buttons);
  entry.buttons.hidden = !buttons.length;
  [entry.answer, entry.rank && entry.rank.block, entry.buttons, entry.denied].forEach(
    function (part) {
      if (part && part.parentNode !== entry.item) {
        entry.item.append(part);
      }
    });
  if (entry.rank) {
    ranked(entry);
  }
  if (place && !entry.item.contains(document.activeElement)) {
    page.focus(place.isConnected && place.getClientRects().length
      ? place : entry.link);
  }
}

/* Whether the answer to something that was pressed in an entry is on its way. */
function waits(entry) {
  return entry.sent === left;
}

/* Have the server change something of an entry (`request`), and show what came of it. After a
   trouble as well: the server can have made the change before its answer was lost. Where the entry
   has gone by then, what went wrong is said above the lists. -> whether it was done. */
async function sends(entry, request, did) {
  if (waits(entry)) {
    return false;
  }
  let trouble = null;
  entry.sent = left;
  entry.denied.textContent = parts.trouble.textContent = "";
  try {
    await request();
  } catch (found) {
    trouble = sentence(found);
  }
  entry.sent = null;
  await read(entry);
  if (trouble) {
    (entry.item.isConnected ? entry.denied : parts.trouble).textContent = trouble;
  } else {
    page.aloud(did);
  }
  return !trouble;
}

/* The field for the answer to a question, and beside that a yes and a no where the agent asks for
   one to a step. The yes asks once more, because the agent takes the step with it. What stands in
   the field goes with a no. A yes is that word alone, so it is not sent while something stands
   there: the agent would take the step without having read it. */
function answerOf(entry) {
  const form = make("form", "field");
  const [label, field] = typedIn("turn-answer-" + entry.one.turn, "Your answer", 1000);
  async function says(text) {
    if (await sends(entry, function () {
      return page.change("answerTurn", { job: page.job().slug },
        { turn: entry.one.turn, words: text });
    }, "Your answer goes to your agent.")) {
      field.value = "";
    }
  }
  form.append(label, field, joined(make("div", "notes"), [make("p", "hint", GOES_ON),
    make("p", "hint", NEWS)]), joined(make("p", "controls"), [make("button", "quiet", "Answer")]
    .concat(!entry.one.step ? [] : [
      sure("Yes, to this step", function () {
        if (!field.value.trim()) {
          return says("yes");
        }
        entry.denied.textContent = BESIDE;
        return null;
      }, entry.denied, function () { return waits(entry); }),
      pressed("No", function () { return says(refusing(field.value)); })])));
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    says(field.value);
  });
  return form;
}

/* How urgent and how large a task is, to choose from. What is chosen is set at once. */
function rankOf(entry) {
  const rank = { block: make("p", "rank"), fields: {} };
  RANKS.forEach(function (one) {
    const label = make("label", "", one.says);
    const field = make("select");
    label.htmlFor = field.id = "task-" + one.name + "-" + entry.one.task;
    one.words.forEach(function (word) {
      field.append(make("option", "", word));
    });
    field.addEventListener("change", function () {
      const word = field.value;
      sends(entry, function () {
        return page.change("rankTask", { job: page.job().slug },
          { task: entry.one.task, [one.name]: word });
      }, one.says + " of task " + entry.one.task + ": " + word + ".").then(function (done) {
        if (!done) {
          ranked(entry);
        }
      });
    });
    rank.fields[one.name] = field;
    rank.block.append(label, " ", field, " ");
  });
  return rank;
}

function ranked(entry) {
  Object.keys(entry.rank.fields).forEach(function (name) {
    entry.rank.fields[name].value = entry.one[name];
  });
}
