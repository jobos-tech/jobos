/* The view of a job's environment variables: a card for each environment, and in it a line for each
   of its variables.

   The page can stand on a screen that is recorded. So a value is on it only while the person has
   asked to see it. The server's list, which this view asks for, has none, and one is asked for at a
   press of Show or of Copy. What is copied goes from the server's answer to the clipboard and into
   no element. With the view every value and every answer is forgotten. On a page that only reads
   the view has names and descriptions alone, and nothing in it can be pressed. */

import { byId, copier, copy, empty, joined, make, ordered, put, quoted, sentence,
         teller } from "./common.js";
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

/* What stands under a value that is shown, and what a line says where the browser does not copy. */
const RECORDED = "The recorder records this screen, so what you see here is in the recording, if " +
  "this computer is one that JobOS records.";
const BY_ACCIDENT = ["Shown by accident? Change the value where it is used. ",
  "jobos server delete",
  " removes it only from the recording of this job and of the time that you name."];
const NOT_COPIED = "This browser did not let the page copy it. Show it to copy it yourself.";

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

/* For how many milliseconds after a press no button of this view takes another one. */
const PAUSE = 500;

/* Whether these are not over yet. */
let resting = false;

/* How often Copy was pressed, on any line. */
let copies = 0;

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

/* The sentence for a variable that is not there any more. */
function removed(environment, name) {
  return name + " in " + titled(environment) + " was removed since you looked at it.";
}

/* Bring the cards and their lines to what the server has. Where the keyboard's place is in a line
   that goes, it goes to the next one of the card, or to the one before, and else to a heading.
   Where something stood under a line that goes, the view says why that is gone. */
function listed(environments) {
  const before = { cards: cards, lines: lines };
  const item = document.activeElement.closest(".variable");
  const near = item && [item.nextSibling, item.previousSibling,
                        item.closest(".environment").firstChild, byId("title")];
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
      const line = before.lines.get(key) || lineOf(one.name, variable.name);
      lines.set(key, line);
      told(line, variable);
      return line.item;
    }));
    return card.block;
  }));
  before.lines.forEach(function (line, key) {
    if (!lines.has(key) && (line.open !== null || line.denied.textContent)) {
      parts.gone.textContent = removed(line.environment, line.name);
    }
  });
  if (item && !item.isConnected) {
    const next = near.filter(function (one) {
      return one && one.isConnected;
    })[0];
    next.tabIndex = -1;
    page.focus(next);
  }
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
   program wrote. Under its buttons stands its value while that is shown, and under that what went
   wrong with a press (`denied`). `open` is the revision of the value that is shown, and null while
   none is. `turn` counts how often that changed or was to, so that an answer which was overtaken
   opens nothing. */
function lineOf(environment, name) {
  const line = { environment: environment, name: name, item: make("li", "variable"),
                 empty: make("span", "empty", "empty"), about: quoted("about"),
                 day: make("span", "day"), value: make("div", "below"),
                 denied: make("p", "trouble"), open: null, turn: 0 };
  line.item.appendChild(quoted("called", name));
  if (page.changes()) {
    line.item.appendChild(line.empty);
    line.item.appendChild(line.day);
  }
  line.item.appendChild(line.about);
  if (page.changes()) {
    pressable(line);
  }
  return line;
}

function told(line, variable) {
  line.empty.hidden = !variable.empty;
  put(line.about, variable.description);
  put(line.day, "changed on " + longDay(dayOf(variable.changed_at)));
  if (line.open !== null && line.open !== variable.revision) {
    hidden(line);
  }
}

/* A value */

/* The buttons of a line and what stands under them. */
function pressable(line) {
  const copying = pressed("Copy", function () {
    return copied(line, told);
  });
  const told = teller(copying, "Copied", "The value is on the clipboard.", page.aloud);
  line.show = pressed("Show", function () {
    return showed(line);
  });
  line.denied.setAttribute("role", "alert");
  line.item.appendChild(joined(make("p", "controls"), [copying, line.show]));
  line.item.appendChild(line.value);
  line.item.appendChild(line.denied);
}

/* A button of the view. What is pressed can open or close something, so that another button comes
   to where it was, and Show and Hide are one button. The second half of a double click is meant for
   neither, so no button takes a press in the half second after another one. Enter clicks again and
   again while it is held down, and that is one press too. */
function pressed(says, act) {
  const button = make("button", "quiet", says);
  button.type = "button";
  button.addEventListener("keydown", function (event) {
    if (event.repeat && event.key === "Enter") {
      event.preventDefault();
    }
  });
  button.addEventListener("click", function () {
    if (resting) {
      return null;
    }
    resting = true;
    setTimeout(function () {
      resting = false;
    }, PAUSE);
    return act();
  });
  return button;
}

/* The answer to a request about one variable, which has just been `sent` with the body `asks`. Null
   where there is none: then `trouble` says why. A command, a program or another tab can have
   removed the variable since the list came. Then the list is read again, and what would be said in
   a line that is gone is said above the cards. */
async function answered(sent, asks, trouble) {
  let said;
  trouble.textContent = "";
  parts.gone.textContent = "";
  try {
    return await sent;
  } catch (refusal) {
    said = sentence(refusal);
    if (refusal.error === "no_variable" || refusal.error === "no_environment") {
      await read();
      if (!lines.has(keyOf(asks.environment, asks.name))) {
        said = removed(asks.environment, asks.name);
      }
    }
  }
  (trouble.isConnected ? trouble : parts.gone).textContent = said;
  return null;
}

/* Ask for the value of a variable. It is given to who asked for it and kept nowhere. */
function valueOf(line) {
  const asks = { environment: line.environment, name: line.name };
  return answered(page.change("value", { job: page.job().slug }, asks), asks, line.denied);
}

function hidden(line) {
  line.turn += 1;
  line.open = null;
  line.show.textContent = "Show";
  empty(line.value);
}

/* Show the value of a variable below its line, or hide it again. */
async function showed(line) {
  if (line.open !== null) {
    hidden(line);
    return;
  }
  const mine = ++line.turn;
  const found = await valueOf(line);
  if (found && mine === line.turn) {
    line.open = found.revision;
    line.show.textContent = "Hide";
    line.value.appendChild(valued(found.value));
  }
}

/* A value as it stands there, with its line breaks, and what to know of one that is shown. */
function valued(value) {
  const block = make("div", "value");
  const accident = make("p", "hint", BY_ACCIDENT[0]);
  accident.appendChild(make("code", "", BY_ACCIDENT[1]));
  accident.append(BY_ACCIDENT[2]);
  [make("pre", "", value), make("p", "hint", RECORDED), accident].forEach(function (one) {
    block.appendChild(one);
  });
  return block;
}

/* Copy the value of a variable, from the server's answer and into no element, also where the
   browser refuses. Of two presses the later one counts, whichever is answered first. */
async function copied(line, told) {
  const mine = ++copies;
  told(false);
  const found = await valueOf(line);
  if (!found || mine !== copies) {
    return;
  }
  try {
    await copy(found.value);
    told(true);
  } catch (error) {
    line.denied.textContent = NOT_COPIED;
  }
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
  parts.gone = section.appendChild(make("p", "trouble"));
  parts.gone.setAttribute("role", "alert");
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
