/* The view of a job's settings: the time zone of its times, the job in one line, what the person is
   called there, how they write, and what the agents may do. Under them stands what was changed of
   the job.

   What a setting may be, what is said of a wrong one and which of them are switches is the server's
   to know (`jobos.server.job_settings`). So what was typed is sent as it was typed, and this file
   has no bound of its own. On a page that only reads the settings stand there as text behind a
   sentence that says so, and nothing in the view can be pressed. */

import { daily } from "./agent.js";
import { SAYS, byId, empty, joined, line, lines, make, sentence, teller } from "./common.js";
import { knows, ownZone, when, whose, zones } from "./clock.js";

/* How many lines of the record of changes are listed, the newest. */
const LINES = 20;

/* The settings that are texts, in the order of the page: the label of each and the sentence under
   it, which is the server's. */
const TEXTS = [
  { name: "zone", label: "Time zone",
    about: "Every time of this job is read and written by this clock: on this page, in the " +
      "commands and for the agent." },
  { name: "description", label: "Description",
    about: "The job in one line. The agent reads it when a chat begins." },
  { name: "person", label: "Your name",
    about: "The agent reads it when a chat begins, and takes any other name for another person." },
  { name: "others", label: "Other names that colleagues use",
    about: "What colleagues call you beside your name, so that the agent knows you by it." },
  { name: "style", label: "How you write",
    about: "In your words, on one line of 500 characters, such as: short, no greeting, English " +
      "also to Germans. Your agent goes by it before anything else." }
];

/* One more, which is there once an agent has asked for work: to anybody else it says nothing. */
const LOOKS = { name: "looks", label: "Looks a day",
  about: "How often in a day your agent looks at a conversation of your work chats by itself, to " +
    "draft a reply. Each look takes some of its model. With 0 it looks at none by itself. What " +
    "you ask for is looked at all the same." };

/* What was changed, in the words of `jobos server changes`, which has the name of the thing in the
   place of the braces. */
const CHANGED = {
  task_closed: "closed the task {}",
  task_taken: "took the task {}",
  task_waiting: "put the task {} to wait for somebody",
  task_joined: "joined the tasks {}",
  task_parted: "parted the task {} from another one",
  task_asked: "asked for a reply to the task {}",
  task_chat: "set what counts in the chat of the task {}",
  draft_wrong: "called the reply to the task {} wrong",
  task_handed: "handed the task {} to the agent",
  task_ranked: "set the priority or the size of the task {}",
  task_first: "put the task {} before the others for the agent",
  turn_answered: "answered the question of turn {}",
  turn_stopped: "took the task {} from the agent",
  task_moved: "moved the task {}",
  task_put_off: "put the task {} off to another time",
  task_now: "had the task {} not wait for its time",
  series_added: "had something repeated, as number {}",
  series_changed: "changed what is repeated as number {}",
  series_ended: "ended what was repeated as number {}",
  workstream_opened: "opened workstream {}",
  workstream_finished: "finished workstream {}",
  workstream_reopened: "opened workstream {} again",
  workstream_renamed: "gave workstream {} another title",
  drafts_forgotten: "forgot the words of {} replies",
  setting_set: "set {}",
  setting_cleared: "cleared {}",
  variable_added: "added the variable {}",
  variable_changed: "changed the variable {}",
  variable_removed: "removed the variable {}",
  statement_accepted: "accepted the statement {}",
  statements_accepted: "accepted {} statements",
  statement_corrected: "corrected the statement {}",
  statement_withdrawn: "withdrew the statement {}",
  statement_restored: "brought back the statement {}",
  download_asked: "asked for the download {}",
  download_ready: "built the download {}",
  download_canceled: "canceled the download {}",
  download_deleted: "deleted the download {}",
  work_named: "named the work of {}",
  work_renamed: "renamed the piece of work {}",
  work_told: "changed the sentence of the piece of work {}",
  work_joined: "joined the piece of work {}",
  work_parted: "parted the piece of work {}",
  work_put: "put time into the piece of work {}",
  work_taken: "took time out of the piece of work {}",
  work_left: "left time of {} in no piece of work",
  work_uncounted: "said that the piece of work {} is no work",
  work_counted: "said that the piece of work {} is work",
  said_forgotten: "forgot what was said of {} tasks",
  reads_cleared: "cleared the list of what agents have read, lines in it: {}",
  bot_connected: "connected the bot @{} in Telegram",
  bot_disconnected: "disconnected the bot @{} in Telegram",
  bot_tells: "switched a kind of message of the bot on: {}",
  bot_tells_not: "switched a kind of message of the bot off: {}",
  bot_role: "gave somebody a role on the bot, by their number in Telegram: {}",
  bot_person_removed: "took somebody off the bot, by their number in Telegram: {}"
};

/* What the entry module gives this view (`init`). */
let page = null;

/* Whose clock the times in the view go by. */
let clock = null;

/* The settings as the page read them last: under `values` each one as its field gives it, and their
   `revision`. Null until the server has answered. */
let had = null;

/* The field of each setting by the name of the setting: `read` gives what it says now, and `write`
   has it say something else. */
let fields = {};

/* The elements that change after the view was made: what holds the texts, the sentence about what
   the server lacks, the one that something is not saved, what went wrong with a save, and the list
   of what was changed. */
let parts = null;

/* The line under each switch by which the daily pass of the job's agent goes, by the name of the
   setting. It says what hinders the pass, while the switch is on and no pass comes. */
let passes = {};

/* How that agent stood when the page last asked (`jobos.server.agent_state`). */
let agent = null;

/* Whether an agent of the job has ever asked for work. */
let looks = false;

/* Whether a save was sent that is not answered yet. */
let saving = false;

/* What was asked for before a later question or a save is dropped when its answer comes. */
let turn = 0;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(heard);
}

/* No word of the address belongs to this view, so `words` has none. */
export function show(words) {
  if (clock !== whose()) {
    clock = whose();
    if (parts) {
      empty(parts.changed);
    }
  }
  return look();
}

/* What was typed stays in the fields while another view is shown. With `over` nothing of the job
   stays, so that nothing which was typed for it is saved for another one. */
export function leave(over) {
  saving = false;
  if (over) {
    had = null;
    agent = null;
    looks = false;
    fields = {};
    passes = {};
    parts = null;
    empty(byId("view-settings"));
  }
}

/* The entry module has asked for the open tasks, and the server says with them whether an agent has
   ever asked for work of the job. */
function heard(found) {
  looks = found.looks.asked_at !== null;
  looked();
}

/* Give the looks a day their field, under those of the other texts. */
function looked() {
  if (looks && parts && !fields.looks) {
    parts.texts.appendChild(page.changes() ? field(LOOKS)
      : text(LOOKS.name, LOOKS.label, LOOKS.about));
    fields.looks.write(had.values.looks);
  }
}

/* Ask for the settings and for what was changed. While something is typed that is not saved the
   settings stay as they were read before, because it began from those: the server tells by their
   revision whether they were changed since. */
async function look() {
  const mine = ++turn;
  const job = { job: page.job().slug };
  let answers;
  let none = null;
  try {
    answers = await Promise.all([
      page.ask("settings", job),
      page.ask("changes", job, { limit: LINES })
    ]);
    answers = await Promise.all(answers.map(function (answer) {
      return answer.json();
    }));
  } catch (trouble) {
    none = trouble;
  }
  if (mine !== turn) {
    return;
  }
  page.say(none ? sentence(none) : "");
  if (none) {
    return;
  }
  agent = answers[0].agent || null;
  if (!had) {
    made(answers[0].switches);
    took(answers[0], {});
    looked();
  } else if (!Object.keys(typed(had.values)).length) {
    took(answers[0], {});
  } else {
    marked();
  }
  listed(answers[1].changes);
}

/* The settings */

/* What the fields say now, by the name of each setting that is not as in `values`. */
function typed(values) {
  const found = {};
  Object.keys(fields).forEach(function (name) {
    const now = fields[name].read();
    if (JSON.stringify(now) !== JSON.stringify(values[name])) {
      found[name] = now;
    }
  });
  return found;
}

/* Say beside the button whether something that was typed is not saved, and under a switch that is
   on, saved or not, what hinders the daily pass that goes by it. */
function marked() {
  if (parts.unsaved) {
    parts.unsaved.textContent = Object.keys(typed(had.values)).length
      ? "What you changed is not saved yet." : "";
  }
  Object.keys(passes).forEach(function (name) {
    const hindered = agent && agent.daily.stands !== "comes" && fields[name].read();
    passes[name].replaceChildren(
      ...hindered ? daily(agent, "The daily pass", "", "is to do that") : []);
  });
}

/* The server has these settings now. The fields say so, but for those of `kept`, by their names.
   The one that is a number is typed as a text, and the server takes it as one. */
function took(found, kept) {
  const values = Object.assign({}, found.settings, {
    zone: found.settings.zone || "", looks: String(found.settings.looks)
  });
  found.switches.forEach(function (one) {
    values[one.name] = one.on;
  });
  had = { values: values, revision: found.revision };
  Object.keys(fields).forEach(function (name) {
    if (!(name in kept)) {
      fields[name].write(values[name]);
    }
  });
  if ("lacking" in found) {
    parts.lacks.textContent = found.lacking || "";
  }
  marked();
}

/* Save what is typed. Where the settings were changed since the page read them, nothing is saved:
   the fields in which nothing was typed take what is there, and the next save goes on from that.
   In both cases the job can have another zone by then, and the page goes by it. */
async function save(told) {
  if (saving) {
    return;
  }
  const asked = typed(had.values);
  const before = Object.assign({}, had.values, asked);
  const zone = (asked.zone || "").trim();
  told(false);
  parts.trouble.textContent = "";
  if (zone && !knows(zone)) {
    parts.trouble.textContent = "This browser knows no time zone " + zone +
      ". Names look like UTC or Region/City.";
    return;
  }
  saving = true;
  turn += 1;
  try {
    const found = await page.change("save", { job: page.job().slug },
      { revision: had.revision, settings: asked });
    saving = false;
    took(found, typed(before));
    told(true);
  } catch (trouble) {
    saving = false;
    if (trouble.error !== "changed_since") {
      parts.trouble.textContent = sentence(trouble);
      return;
    }
    took(trouble.answer, typed(had.values));
    parts.trouble.textContent = "The settings were changed since this page read them. " +
      "Look at them, and press Save again.";
  }
  try {
    await page.renew();
  } catch (trouble) {
    page.say(sentence(trouble));
    return;
  }
  await look();
}

/* What was changed: when, by which way, and what. A word that this page does not know stands there
   itself. */
function listed(changes) {
  lines(parts.changed, "li", "", changes.length ? changes.map(function (one) {
    const [before, after] = (CHANGED[one.what] || one.what + " {}").split("{}");
    return [when(one.at) + ", " + one.way + ": " + before, { quoted: line(one.name) }, after];
  }) : [["Nothing was changed for " + page.job().slug + " yet."]]);
}

/* Making the view */

/* Make what the view holds, once the server has named the switches that it has. What can be changed
   is a form, so Enter in a field of one line saves as the button does. */
function made(switches) {
  const changes = page.changes();
  const section = byId("view-settings");
  if (!changes) {
    section.appendChild(make("p", "hint", SAYS.only_shows));
  }
  const holder = changes ? section.appendChild(make("form", "settings")) : section;
  const kind = changes ? "div" : "dl";
  parts = { lacks: make(changes ? "p" : "dd", "trouble"), changed: make("ul", "events") };
  const texts = parts.texts = holder.appendChild(make(kind));
  TEXTS.forEach(function (one) {
    texts.appendChild(changes ? field(one) : text(one.name, one.label, one.about));
  });
  texts.firstChild.appendChild(parts.lacks);
  if (switches.length) {
    const boxes = part("What your agents may do", holder).appendChild(make(kind));
    switches.forEach(function (one) {
      const its = boxes.appendChild(
        changes ? box(one) : text(one.name, capital(one.words), one.about));
      if (one.daily) {
        passes[one.name] = its.appendChild(make(changes ? "p" : "dd", "hint"));
        passes[one.name].setAttribute("aria-live", "polite");
      }
    });
  }
  if (changes) {
    saves(holder);
  }
  const record = part("What was changed", section);
  record.appendChild(parts.changed);
  record.appendChild(make("p", "hint", "All of them: ")).appendChild(
    make("code", "", "jobos server changes " + page.job().slug));
}

/* The end of the form: the button that saves it, whether something is not saved yet, and why it was
   not. This row stays in sight while a field above it is typed in. */
function saves(form) {
  const row = form.appendChild(make("div", "saves"));
  const button = make("button", "button", "Save");
  const told = teller(button, "Saved", "The settings are saved.", page.aloud);
  parts.unsaved = make("span");
  parts.unsaved.setAttribute("role", "status");
  joined(row.appendChild(make("p", "controls")), [button, parts.unsaved]);
  parts.trouble = row.appendChild(make("p", "trouble"));
  parts.trouble.setAttribute("role", "alert");
  form.addEventListener("input", marked);
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    save(told);
  });
}

/* A part of the view under a heading of its own. */
function part(heading, within) {
  const holder = within.appendChild(make("div", "part"));
  holder.appendChild(make("h2", "", heading));
  return holder;
}

/* A setting as it is changed: its field with a label, and the sentence under it. */
function labeled(name, words, about, input) {
  const holder = make("div", "field");
  const label = make("label", "", words);
  const hint = make("p", "hint", about);
  input.id = "setting-" + name;
  input.autocomplete = "off";
  label.htmlFor = input.id;
  hint.id = input.id + "-about";
  input.setAttribute("aria-describedby", hint.id);
  joined(holder, input.type === "checkbox" ? [input, label] : [label, input]);
  holder.appendChild(hint);
  return holder;
}

function field(one) {
  if (one.name === "others") {
    return names(one);
  }
  const input = make("input");
  input.type = "text";
  const holder = labeled(one.name, one.label, one.about, input);
  fields[one.name] = {
    read: function () { return input.value; },
    write: function (value) { input.value = value; }
  };
  if (one.name === "zone") {
    zoned(holder, input);
  }
  return holder;
}

/* A field of several names, one on each line. An empty line is none. */
function names(one) {
  const input = make("textarea");
  input.rows = 5;
  fields[one.name] = {
    read: function () {
      return input.value.split("\n").filter(function (name) { return name.trim(); });
    },
    write: function (value) { input.value = value.join("\n"); }
  };
  return labeled(one.name, one.label, one.about + " Each name stands on a line of its own.", input);
}

/* The field of the time zone has the names that the browser lists to choose from. While it is empty
   a button offers the browser's own zone, and writes it there. It saves nothing. Once it was there
   it leaves its room empty when it goes, or the fields below would move away from the pointer. */
function zoned(holder, input) {
  const list = holder.appendChild(make("datalist"));
  const own = ownZone();
  const offer = holder.appendChild(make("button", "quiet", "Use this browser's zone, " + own));
  const write = fields.zone.write;
  function offered() {
    const goes = input.value !== "";
    offer.hidden = offer.hidden && goes;
    offer.classList.toggle("gone", goes);
  }
  list.id = input.id + "-names";
  input.setAttribute("list", list.id);
  zones().forEach(function (name) {
    list.appendChild(make("option")).value = name;
  });
  offer.type = "button";
  offer.hidden = true;
  offer.addEventListener("click", function () {
    fields.zone.write(own);
    marked();
    page.focus(input);
  });
  input.addEventListener("input", offered);
  fields.zone.write = function (value) {
    write(value);
    offered();
  };
}

function box(one) {
  const input = make("input");
  input.type = "checkbox";
  fields[one.name] = {
    read: function () { return input.checked; },
    write: function (on) { input.checked = on; }
  };
  return labeled(one.name, capital(one.words), one.about, input);
}

/* The words of the server for a switch, which stand within a sentence there, as a label. */
function capital(words) {
  return words[0].toUpperCase() + words.slice(1);
}

/* A setting on a page that only reads. */
function text(name, words, about) {
  const holder = make("div", "field");
  const value = make("dd", "value");
  let now = null;
  holder.appendChild(make("dt", "", words));
  holder.appendChild(value);
  holder.appendChild(make("dd", "hint", about));
  fields[name] = {
    read: function () { return now; },
    write: function (given) {
      now = given;
      value.textContent = typeof given === "boolean" ? (given ? "on" : "off")
        : [].concat(given).join("\n") || "not set";
    }
  };
  return holder;
}
