/* The view of the job's bot in Telegram: how one is made and connected, and once there is one how
   it stands, who may use it and as what, and who has written to it.

   The page can stand on a screen that is recorded. So the token of a bot is typed or pasted into a
   field that hides it. It goes to the server with one press, no answer of the server has it, and
   nothing on the page shows it.

   A bot has no owner until somebody says "that is me", and whoever writes to it calls themselves
   what they like. So while one is being connected the view asks every few seconds who has pressed
   Start, and the person says which of them they are, as with `jobos server bot connect`. The server
   waits for a quarter of an hour, also where this view is left and comes again.

   Who sits at this page has the records, and may do what the owner of the bot may. Handing the bot
   over is not among it: the bot asks twice before that, and its command once. On a page that only
   reads the view has no field, and the one button in it copies a command. */

import { byId, copier, empty, joined, lines, make, ordered, pressed, put, sentence,
         worded } from "./common.js";
import { dayOf, minute, when } from "./clock.js";

/* How many milliseconds after an answer the server is asked again who has pressed Start. It holds
   each of these questions for some seconds itself. */
const EACH = 1000;

const WHAT = "With a bot of your own in Telegram you see on your phone whether the computers of " +
  "this job record, and it tells you when nothing is recorded. Others can use it too, each with " +
  "a role that you give them.";

/* The words of the command, but for its last step. */
const THROUGH = "What this bot shows and what you write to it goes through Telegram, and " +
  "Telegram can read it. If your work must not go there, do not connect one: JobOS works the " +
  "same without it.";
const STEPS = [
  "In Telegram, open the chat with @BotFather and send it /newbot.",
  "Answer its two questions: any name, and a second one that ends in \"bot\".",
  "Copy the token that it gives you, a number, a colon and about 35 letters and digits, and " +
    "paste it here."
];
const ALONE = "The bot has to be for JobOS alone. One that another program reads does not work " +
  "here.";

const KEPT = "Your server keeps the token in a file for your account alone, and no page shows it.";
const NO_BOT = "This job has no bot in Telegram, and this sign-in only reads. One is connected " +
  "with this command on the server's computer:";
const NOBODY = "Nobody has said that it is them, so no bot was connected. Begin again with its " +
  "token.";
const NO_ANSWER = "They have no role and got no answer. This list has the last seven days.";
/* The same words as in the bot and in the command (`jobos.server.bot.live.NAMELESS`). */
const NAMELESS = "JobOS does not know your name yet, so nobody can be told that it was said. " +
  "Set it under ";
const LEAVES = "The job has no bot then, and its token is deleted on the server's computer. What " +
  "the bot has sent stays in the chats.";

/* What the entry module gives this view (`init`). */
let page = null;

/* Which of its three faces the view has: "none" where the job has no bot, "begun" while one is
   being connected, and "has". Null while the view is empty. */
let face = null;

/* The elements of that face which change, and the lines of its people by the list and the number of
   each. A line is kept from one answer to the next, so that what is open under it stays open. */
let parts = null;
let people = null;

/* Whom the person said not to be, by their numbers. */
let others = [];

/* What asks next who has pressed Start. */
let next = null;

/* A question that is answered after a later one was asked is passed over. */
let turn = 0;

/* Whether a change is on its way to the server. */
let busy = false;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(read, missed);
}

/* How the bot stands is not asked for here: the page asks the question of the minute for a view
   that comes into sight, and this one asks with each answer to that. A change that was on its way
   when the view was left is never answered. */
export function show(words) {
  busy = false;
}

/* Nothing stays, whether the job and the sign-in go on or not. */
export function leave(over) {
  clearTimeout(next);
  turn += 1;
  face = parts = people = null;
  others = [];
  empty(byId("view-telegram"));
}

function missed(trouble) {
  page.say(sentence(trouble));
}

/* Asking the server */

async function read() {
  try {
    await asked(page.ask("bot", { job: page.job().slug }).then(function (answer) {
      return answer.json();
    }));
    page.say("");
  } catch (trouble) {
    missed(trouble);
  }
  again();
}

/* Show what the answer to a question says, which every one of them ends with: how the bot stands.
   `given` says that the person has just given up the bot that was being connected. */
async function asked(question, given) {
  const mine = ++turn;
  const found = await question;
  if (mine === turn) {
    told(found, given);
  }
}

/* Have the server change something, one thing at a time: `sends` sends the request. What the server
   refuses is said in `trouble`, and the list is read again, because somebody else can have changed
   it. */
async function changed(sends, trouble, given) {
  if (busy) {
    return;
  }
  busy = true;
  clearTimeout(next);
  trouble.textContent = parts.trouble.textContent = "";
  try {
    await asked(sends({ job: page.job().slug }), given);
  } catch (refusal) {
    const said = sentence(refusal);
    await read();
    (trouble.isConnected ? trouble : parts.trouble).textContent = said;
  } finally {
    busy = false;
    again();
  }
}

/* Ask who has pressed Start by now. While Telegram is not to be reached the view says so and goes
   on asking. Where another program reads the bot, asking again does not help. */
async function awaits() {
  try {
    await asked(page.change("botWrote", { job: page.job().slug }, {}));
    if (face === "begun") {
      parts.trouble.textContent = "";
    }
  } catch (trouble) {
    parts.trouble.textContent = sentence(trouble);
    if (trouble.error === "read_by_another") {
      return;
    }
  }
  again();
}

function again() {
  clearTimeout(next);
  if (face === "begun" && !busy) {
    next = setTimeout(awaits, EACH);
  }
}

/* What the view says */

function told(found, given) {
  const before = face;
  const section = byId("view-telegram");
  const making = { has: has, begun: begun, none: none };
  face = found.bot ? "has" : found.connecting && page.changes() ? "begun" : "none";
  if (face !== before) {
    const within = section.contains(document.activeElement);
    empty(section);
    others = [];
    people = new Map();
    parts = { trouble: section.appendChild(make("p", "trouble")) };
    parts.trouble.setAttribute("role", "alert");
    making[face](section);
    if (before === "begun" && face === "none" && !given) {
      parts.trouble.textContent = NOBODY;
    }
    if (within) {
      page.focus(byId("title"));
    }
  }
  if (face === "has") {
    stands(found);
  } else if (face === "begun") {
    waits(found.connecting);
  }
}

/* A moment of today by its time, and any other with its day. */
function at(moment) {
  return dayOf(moment) === dayOf() ? minute(moment) : when(moment);
}

/* Somebody by the name that they gave themselves, and by the one that is theirs alone, as `worded`
   takes it. */
function named(one) {
  return [{ quoted: one.name || "Somebody without a name" }, one.at ? " (@" + one.at + ")" : ""];
}

/* Have a link lead to the bot and say its address. */
function leads(link, address) {
  link.href = address;
  put(link, address);
}

function linked() {
  const link = make("a");
  link.rel = "noopener";
  link.target = "_blank";
  return link;
}

/* A part of the view under a heading of its own. */
function part(section, heading) {
  const holder = section.appendChild(make("div", "part"));
  holder.appendChild(make("h2", "", heading));
  return holder;
}

function troubled(holder) {
  const trouble = holder.appendChild(make("p", "trouble"));
  trouble.setAttribute("role", "alert");
  return trouble;
}

/* Open a block under a button: what stands in it, a button that does it and one that does not.
   Whichever is pressed the block goes, and the keyboard's place goes back to the button that opened
   it, where that is still there. */
function opened(holder, content, does, act, back) {
  function closed() {
    empty(holder);
    if (back.isConnected) {
      page.focus(back);
    }
  }
  empty(holder);
  holder.append(...content, joined(make("p", "controls"), [pressed(does, function () {
    closed();
    return act();
  }), pressed("Cancel", closed)]));
}

/* No bot */

function none(section) {
  section.append(make("p", "hint", WHAT));
  if (!page.changes()) {
    commanded(section);
    return;
  }
  const steps = make("ol", "steps");
  const field = make("div", "field");
  const label = make("label", "", "Token");
  const kept = make("p", "hint", KEPT);
  const token = secret();
  const status = make("p", "hint");
  const connect = pressed("Connect", connects, "button");

  async function connects() {
    put(status, "Asking Telegram ...");
    await changed(function (job) {
      return page.change("botConnect", job, { token: token.value });
    }, trouble);
    put(status, "");
  }

  STEPS.forEach(function (step) {
    steps.appendChild(make("li", "", step));
  });
  token.id = label.htmlFor = "bot-token";
  kept.id = "bot-token-kept";
  token.setAttribute("aria-describedby", kept.id);
  token.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
      event.preventDefault();
      connect.click();
    }
  });
  status.setAttribute("role", "status");
  section.append(make("p", "warning", THROUGH), steps, joined(field, [label, token, kept]),
    joined(make("p", "controls"), [connect]), status);
  const trouble = troubled(section);
  section.append(make("p", "hint", ALONE));
}

/* A field that hides what stands in it. It is none for a password where the browser can hide
   another one, because browsers offer to keep what is typed into those. What each of them does
   stands in `variables.js`. */
function secret() {
  const hides = CSS.supports("-webkit-text-security", "disc");
  const input = make(hides ? "textarea" : "input", hides ? "masked" : "");
  if (hides) {
    input.rows = 1;
  } else {
    input.type = "password";
  }
  input.autocomplete = "off";
  input.spellcheck = false;
  input.setAttribute("autocapitalize", "off");
  input.setAttribute("autocorrect", "off");
  return input;
}

/* The command that connects one, on a page that only reads. */
function commanded(section) {
  const command = make("code", "", "jobos server bot connect " + page.job().slug);
  const button = make("button", "quiet", "Copy the command");
  button.type = "button";
  section.append(make("p", "", NO_BOT), joined(make("p", "command"), [command, button]));
  const denied = troubled(section);
  copier(button, command, denied, page.aloud);
}

/* One that is being connected */

function begun(section) {
  const says = section.appendChild(make("p"));
  parts.link = linked();
  says.append("Open ", parts.link, " and press Start there.");
  parts.until = section.appendChild(make("p", "hint"));
  parts.list = section.appendChild(make("ul", "people"));
  section.appendChild(make("p", "controls")).appendChild(pressed("Stop waiting", function () {
    return changed(function (job) {
      return page.change("botCancel", job, {});
    }, parts.trouble, true);
  }));
}

function waits(bot) {
  leads(parts.link, bot.link);
  put(parts.until, "This waits for you until " + at(bot.until) + ".");
  ordered(parts.list, bot.wrote.filter(function (one) {
    return others.indexOf(one.number) < 0;
  }).map(function (one) {
    if (!people.has(one.number)) {
      people.set(one.number, asks(one));
      page.aloud(one.name + " wrote to the bot. Is that you?");
    }
    return people.get(one.number);
  }));
}

/* The question whether the person at this page is this one. */
function asks(one) {
  const item = make("li", "person");
  const trouble = make("p", "trouble");
  trouble.setAttribute("role", "alert");
  item.append(worded("p", "", named(one).concat(" wrote to the bot. Is that you?")),
    joined(make("p", "controls"), [pressed("Yes, that is me", function () {
      return changed(function (job) {
        return page.change("botOwner", job, { number: one.number });
      }, trouble);
    }, "button"), pressed("No", function () {
      others.push(one.number);
      item.remove();
      page.focus(byId("title"));
    })]), trouble);
  return item;
}

/* The bot of the job */

function has(section) {
  const says = section.appendChild(make("p"));
  const inviting = make("p", "hint");
  parts.link = linked();
  parts.since = make("span");
  says.append(parts.link, parts.since);
  parts.works = section.appendChild(make("p"));
  parts.model = section.appendChild(make("p", "hint"));
  const settings = make("a", "", "Settings");
  settings.href = page.link("settings");
  parts.nameless = section.appendChild(make("p", "hint", NAMELESS));
  parts.nameless.append(settings, ".");
  const those = part(section, "People");
  parts.people = those.appendChild(make("ul", "people"));
  parts.invites = linked();
  inviting.append("To let somebody in, have them open ", parts.invites, " and press Start. The " +
    "owner and the admins are asked on their phones what that person may be, and here they are " +
    "listed. The owner hands the bot over in the bot itself.");
  those.appendChild(inviting);
  parts.wrote = part(section, "Who wrote to it");
  parts.wrote.appendChild(make("p", "hint", NO_ANSWER));
  parts.strangers = parts.wrote.appendChild(make("ul", "people"));
  if (page.changes()) {
    leaving(part(section, "Disconnect"));
  }
}

/* A question, which a screen reader reads out when it comes. */
function question(words) {
  const asks = make("p", "", words);
  asks.setAttribute("role", "alert");
  return asks;
}

function leaving(holder) {
  const below = make("div", "question");
  const button = pressed("Disconnect", function () {
    opened(below, [question("Take this bot away from the job? Nobody can use it any more then, " +
      "and connecting it again begins with an empty list of people.")], "Disconnect", function () {
      return changed(function (job) {
        return page.change("botDisconnect", job, {});
      }, trouble);
    }, button);
  });
  holder.append(make("p", "hint", LEAVES), joined(make("p", "controls"), [button]), below);
  const trouble = troubled(holder);
}

function stands(found) {
  const bot = found.bot;
  const wrong = !bot.token || bot.failed_at !== null;
  parts.link.href = bot.link;
  put(parts.link, "@" + bot.name);
  put(parts.since, " is the bot of this job since " + at(bot.connected_at) + ".");
  put(parts.works, works(bot));
  parts.works.className = wrong ? "trouble" : "";
  put(parts.model, found.model);
  parts.nameless.hidden = !found.nameless;
  leads(parts.invites, bot.link);
  parts.wrote.hidden = !found.wrote.length;
  listed(parts.people, found.people, found.roles);
  listed(parts.strangers, found.wrote, found.roles);
}

function works(bot) {
  if (!bot.token) {
    return "It does not work: its token is gone. Disconnect it, and connect it again.";
  }
  if (bot.failed_at !== null) {
    return "It does not work since " + at(bot.failed_at) + ": " + bot.failure + ".";
  }
  return bot.well_at === null ? "The server has not asked Telegram for its messages yet."
    : "It works. Telegram last answered at " + at(bot.well_at) + ".";
}

/* Bring a list of people to what the server has. Whoever got a role goes from one list to the
   other, with a line of its own there. */
function listed(list, those, roles) {
  const kind = list === parts.people ? "role" : "none";
  ordered(list, those.map(function (one) {
    const key = kind + one.number;
    if (!people.has(key)) {
      people.set(key, lineOf(one.number, kind === "none"));
    }
    filled(people.get(key), one, roles);
    return people.get(key).item;
  }));
}

/* The line of somebody. `strange` says that they have no role, and `role` is the one that they
   have now. */
function lineOf(number, strange) {
  const line = { number: number, item: make("li", "person"), name: make("p", "called"),
                 is: make("p", "is"), controls: make("p", "controls"),
                 below: make("div", "question"), role: null, roles: [] };
  line.item.append(line.name, line.is);
  if (page.changes()) {
    const gives = pressed(strange ? "Let in" : "Change role", function () {
      giving(line, strange ? "Let in" : "Save", gives);
    });
    line.controls.append(gives);
    if (!strange) {
      line.controls.append(" ", taking(line));
    }
    line.item.append(line.controls, line.below);
    line.trouble = troubled(line.item);
  }
  return line;
}

function filled(line, one, roles) {
  const role = one.role ? titled(roles, one.role) : null;
  lines(line.name, "span", "", [named(one)]);
  put(line.is, role ? role.title + (one.blocked ? ", has blocked the bot" : "")
    : "last wrote at " + at(one.last_at));
  line.role = one.role || null;
  line.roles = roles;
  line.controls.hidden = one.role === "owner";
}

function titled(roles, name) {
  return roles.filter(function (role) {
    return role.role === name;
  })[0];
}

/* Have the person choose a role for somebody, with what each means. */
function giving(line, does, back) {
  const field = make("div", "field");
  const label = make("label", "", "Role");
  const select = make("select");
  const sees = make("p", "hint");

  function follow() {
    const role = titled(line.roles, select.value);
    put(sees, role.title + ": " + role.sees + ".");
  }

  line.roles.forEach(function (role) {
    if (role.role !== "owner") {
      select.appendChild(make("option", "", role.title)).value = role.role;
    }
  });
  select.value = line.role || "subscriber";
  select.id = label.htmlFor = "bot-role-" + line.number;
  sees.id = select.id + "-sees";
  select.setAttribute("aria-describedby", sees.id);
  select.addEventListener("change", follow);
  follow();
  opened(line.below, [joined(field, [label, select, sees])], does, function () {
    return becomes(line, select.value);
  }, back);
  page.focus(select);
}

/* Give somebody a role, or with null take them off. */
function becomes(line, role) {
  return changed(function (job) {
    return page.change("botRole", job, { number: line.number, role: role });
  }, line.trouble);
}

/* The button that takes somebody off the bot, after a question. */
function taking(line) {
  const button = pressed("Take off", function () {
    opened(line.below, [question("Take them off this bot? It shows and tells them nothing any " +
      "more.")], "Take off", function () {
      return becomes(line, null);
    }, button);
  });
  return button;
}
