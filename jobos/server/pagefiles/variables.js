/* The view of a job's environment variables: a card for each environment, and in it a line for each
   of its variables.

   The page can stand on a screen that is recorded. So no value is on it, and the server's list,
   which this view asks for, has none. On a page that only reads the view has names and descriptions
   alone, and nothing in it can be pressed. */

import { byId, copier, empty, make, ordered, put, quoted, sentence } from "./common.js";
import { dayOf, longDay } from "./clock.js";

/* The environment that every job has, and what the page calls it. */
const DEFAULT = "default";

const HINT = "Passwords, keys, addresses and settings that the job's programs read. Each belongs " +
  "to an environment: Default, which every environment has, or one that you name, such as dev or " +
  "prod.";
const ONLY_READS = "This sign-in only reads, so no value is shown.";

/* Who can read a value, and what the line above it is for: the README's words, in short. */
const WHO = [
  "An agent can be told to use this line. The value is then in no command and in no request to " +
    "its AI provider, unless the program prints it.",
  "These can read a value: every program that runs under your account, and so an agent that has " +
    "a terminal or can read files; whoever holds the owner token of this server, which a pass of " +
    "a package that you installed is given; a program that you start with this line; and an " +
    "administrator of the computer. A backup of the records holds the values too, and so does a " +
    "recording of a screen on which a value was shown.",
  "JobOS gives the agent no tool that reads a value. That is a rule of its tools and no wall."
];

/* What `jobos server env list` says of the files of the records. */
const UNSETTLED = "A value that was replaced or removed can still be read in the files of the " +
  "records, because another program had them open. JobOS tries again at the next change of a " +
  "value, at the next deletion and when the server next starts.";

/* What the entry module gives this view (`init`). */
let page = null;

/* The environment that the address named, until the keyboard's place was brought to its card. */
let sought = null;

/* The elements that change after the view was made, its cards by the names of their environments,
   and its lines by the environment and the name of their variables (`keyOf`). Null while the view
   is empty. A card and a line are kept from one list to the next and changed in place, so that a
   list which comes again takes neither the keyboard's place nor what is selected. */
let parts = null;
let cards = null;
let lines = null;

/* How many questions for the list were asked, and the number of the one whose answer is shown. */
let asked = 0;
let shown = 0;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(heard, missed);
}

/* The list is not asked for here: the page asks the question of the minute for a view that comes
   into sight, and the list is asked for with each answer to that. */
export function show(words) {
  sought = words.environment;
  if (parts) {
    led();
  }
}

/* Nothing stays, whether the job and the sign-in go on or not. */
export function leave(over) {
  parts = null;
  cards = null;
  lines = null;
  empty(byId("view-variables"));
}

function heard() {
  return read();
}

function missed(trouble) {
  page.say(sentence(trouble));
}

/* Ask for the list, and show it unless that of a later question is shown already. */
async function read() {
  const mine = ++asked;
  let found;
  try {
    found = await (await page.ask("variables", { job: page.job().slug })).json();
  } catch (trouble) {
    missed(trouble);
    return;
  }
  page.say("");
  if (mine < shown) {
    return;
  }
  shown = mine;
  if (!parts) {
    made();
  }
  listed(found.environments);
  if (parts.unsettled) {
    put(parts.unsettled, found.unsettled ? UNSETTLED : "");
  }
}

/* The list */

function titled(environment) {
  return environment === DEFAULT ? "Default" : environment;
}

function keyOf(environment, name) {
  return JSON.stringify([environment, name]);
}

/* Bring the cards and their lines to what the server has. */
function listed(environments) {
  const before = { cards: cards, lines: lines };
  cards = new Map();
  lines = new Map();
  ordered(parts.cards, environments.map(function (one) {
    const card = before.cards.get(one.name) || cardOf(one.name);
    const count = one.variables.length;
    cards.set(one.name, card);
    put(card.head, titled(one.name) +
      (count ? ", " + count + (count === 1 ? " variable" : " variables") : ""));
    card.none.hidden = count > 0;
    ordered(card.list, one.variables.map(function (variable) {
      const key = keyOf(one.name, variable.name);
      const line = before.lines.get(key) || lineOf(variable.name);
      lines.set(key, line);
      told(line, variable);
      return line.item;
    }));
    return card.block;
  }));
  if (parts.command) {
    commanded(environments);
  }
  led();
}

/* The card of an environment: its head, which programs get its variables, and their lines. */
function cardOf(environment) {
  const card = { block: make("div", "environment"), head: make("h2"), list: make("ul"),
                 none: make("p", "", "No variables yet.") };
  card.head.tabIndex = -1;
  [card.head, make("p", "hint", environment === DEFAULT
    ? "A program that asks for no environment gets these."
    : "A program that asks for " + environment + " gets these and those of Default. Where both " +
      "have a name, the one here counts."), card.none, card.list].forEach(function (part) {
    card.block.appendChild(part);
  });
  return card;
}

/* The line of a variable, which `told` fills. The name and the description are what a person or a
   program wrote. */
function lineOf(name) {
  const line = { item: make("li", "variable"), empty: make("span", "empty", "empty"),
                 about: quoted("about"), day: make("span", "day") };
  line.item.appendChild(quoted("called", name));
  if (page.changes()) {
    line.item.appendChild(line.empty);
    line.item.appendChild(line.day);
  }
  line.item.appendChild(line.about);
  return line;
}

function told(line, variable) {
  line.empty.hidden = !variable.empty;
  put(line.about, variable.description);
  put(line.day, "changed on " + longDay(dayOf(variable.changed_at)));
}

/* Bring the keyboard's place to the environment that the address names. One that the job has not is
   passed over, and the address no longer names it. */
function led() {
  if (sought) {
    const card = cards.get(sought);
    if (card) {
      page.focus(card.head);
    } else {
      page.note({});
    }
    sought = null;
  }
}

/* The command that starts a program with the variables of the first environment that has a name,
   and what the program gets. */
function commanded(environments) {
  const other = environments.length > 1 ? environments[1].name : null;
  put(parts.gets, "A program that is started with this line finds the variables of " +
    (other ? other + " and those of Default" : "Default") + " in its environment. Put its name " +
    "and all that it is given in the place of PROGRAM.");
  put(parts.command, "jobos server env run " + page.job().slug + (other ? " --env " + other : "") +
    " -- PROGRAM");
}

/* Making the view */

/* Make what the view holds beside its cards. */
function made() {
  const section = byId("view-variables");
  cards = new Map();
  lines = new Map();
  parts = { cards: make("div") };
  section.appendChild(make("p", "hint", HINT));
  if (!page.changes()) {
    section.appendChild(make("p", "hint", ONLY_READS));
    section.appendChild(parts.cards);
    return;
  }
  section.appendChild(parts.cards);
  handed(part("How a program gets them"));
  parts.unsettled = section.appendChild(make("p", "trouble"));
  parts.unsettled.setAttribute("role", "status");
}

/* A part of the view under a heading of its own. */
function part(heading) {
  const holder = byId("view-variables").appendChild(make("div", "part"));
  holder.appendChild(make("h2", "", heading));
  return holder;
}

/* How a program gets the variables, and who can read them. */
function handed(holder) {
  const command = make("code");
  const button = make("button", "button", "Copy the command");
  const denied = make("p", "trouble");
  const row = make("p", "command");
  parts.gets = holder.appendChild(make("p", "hint"));
  parts.command = command;
  button.type = "button";
  denied.setAttribute("role", "alert");
  copier(button, command, denied, page.aloud);
  row.appendChild(command);
  row.appendChild(button);
  holder.appendChild(row);
  holder.appendChild(denied);
  WHO.forEach(function (words) {
    holder.appendChild(make("p", "hint", words));
  });
}
