/* The view of a job's environment variables: a card for each environment, and in it a line for each
   of its variables.

   The page can stand on a screen that is recorded. So a value is on it only while the person has
   asked to see it. The server's list, which this view asks for, has none, and one is asked for at a
   press of Show or of Copy. What is copied goes from the server's answer to the clipboard and into
   no element. A new value is typed or pasted into a field that hides it. Only where a browser
   cannot hide several lines does the field for these show them, and it says so beforehand. With the
   view every value, every answer and all that was typed is forgotten. On a page that only reads the
   view has names and descriptions alone, and nothing in it can be pressed.

   No earlier value is kept anywhere. So the page asks before one takes the place of another and
   before one is removed, and a change names the revision of the variable that the person was shown.
   Where somebody else was faster, nothing is changed: the list is read again, the page says so, and
   the person decides anew.

   What a name, a value and a description may be is the server's to know
   (`jobos.server.variables`). So what was typed is sent as it was typed, and this file has no bound
   of its own. */

import { byId, copier, copy, empty, joined, make, ordered, put, quoted, sentence,
         teller } from "./common.js";
import { dayOf, longDay, minute } from "./clock.js";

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

/* What stands at the fields for a value. */
const STAYS = "The value stays unless you write another one.";
const EXACTLY = "Kept exactly as written, quotes and spaces included.";
const WITHOUT = "The value is kept without the line break at its end.";
const ANY_LINES = "One line or several, such as a key. Enter begins a new line. " + WITHOUT;
const ONE_LINE = "One line. For a value of several lines, such as a key, open the other field: " +
  "this one takes the line breaks out.";
const SEEN = "What you type or paste here can be seen, and is in the recording if this computer " +
  "is recorded. To add it without showing it: ";

/* What the commands `jobos server env` say of the files of the records. */
const NARROWED = "Other accounts of this computer could read the directory of the records. It is " +
  "closed to them now, because values lie in it.";
const UNSETTLED = "A value that was replaced or removed can still be read in the files of the " +
  "records, because another program had them open. JobOS tries again at the next change of a " +
  "value, at the next deletion and when the server next starts.";

/* What the entry module gives this view (`init`), and its function that asks the question of the
   minute at once. */
let page = null;
let again = null;

/* Whether the browser has the style that hides what stands in a field of several lines. */
let hides = null;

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

/* The words of the server for a variable that is not what the person was shown any more. */
const MEANWHILE = ["changed_since", "no_variable", "no_environment"];

/* For how many milliseconds after a press no button of this view takes another one. */
const PAUSE = 500;

/* Whether these are not over yet. */
let resting = false;

/* How often Copy was pressed, on any line. */
let copies = 0;

/* How many fields were made, which gives each a name of its own (`field`). */
let fields = 0;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  again = page.minute(heard, missed);
  hides = CSS.supports("-webkit-text-security", "disc");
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
      filled(line, variable);
      return line.item;
    }));
    return card.block;
  }));
  before.lines.forEach(function (line, key) {
    if (!lines.has(key) && [line.value, line.form, line.asking, line.denied].some(function (one) {
      return one.firstChild;
    })) {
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
  if (page.changes()) {
    commanded(environments);
    parts.offer(environments.map(function (one) {
      return one.name;
    }));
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

/* The line of a variable, which `filled` fills. The name and the description are what a person or a
   program wrote. Under its buttons stand its value while that is shown, the fields for a change
   while they are open (`form`), the question before a removal (`asking`), and what went wrong with
   a press (`denied`).

   `stands` is the variable as the list has it. `based` is the revision that a change goes by, which
   is that of the time at which the fields were opened, and `input` is the field for a new value
   among them. `open` is the revision of the value that is shown, and null while none is. `turn`
   counts how often that changed or was to, so that an answer which was overtaken opens nothing. */
function lineOf(environment, name) {
  const line = { environment: environment, name: name, item: make("li", "variable"),
                 empty: make("span", "empty", "empty"), about: quoted("about"),
                 day: make("span", "day"), value: make("div", "below"), form: make("div", "below"),
                 asking: asker(), denied: make("p", "trouble"), stands: null, based: 0, input: null,
                 open: null, turn: 0 };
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

function filled(line, variable) {
  line.stands = variable;
  line.empty.hidden = !variable.empty;
  put(line.about, variable.description);
  put(line.day, "changed on " + longDay(dayOf(variable.changed_at)));
  if (line.open !== null && line.open !== variable.revision) {
    hidden(line);
  }
}

/* What is pressed */

/* The buttons of a line and what stands under them. */
function pressable(line) {
  const copying = pressed("Copy", function () {
    return copied(line, told);
  });
  const told = teller(copying, "Copied", "The value is on the clipboard.", page.aloud);
  line.show = pressed("Show", function () {
    return showed(line);
  });
  line.change = pressed("Change", function () {
    line.denied.textContent = "";
    changing(line);
  });
  line.saved = teller(line.change, "Saved", "The variable is saved.", page.aloud);
  const remove = once(removal);
  const removing = pressed("Remove", function () {
    const asks = { environment: line.environment, name: line.name,
                   revision: line.stands.revision };
    line.denied.textContent = "";
    question(line.asking, "Remove " + line.name + " from " + titled(line.environment) + "? The " +
      "programs that read it no longer get it. This cannot be undone.", "Remove", function () {
      return remove(line, asks);
    }, removing);
  });
  line.denied.setAttribute("role", "alert");
  line.item.appendChild(joined(make("p", "controls"), [copying, line.show, line.change, removing]));
  [line.value, line.form, line.asking, line.denied].forEach(function (one) {
    line.item.appendChild(one);
  });
}

/* A button of the view. What is pressed can open or close something, so that another button comes
   to where it was, and Show and Hide are one button. The second half of a double click is meant for
   neither, so no button takes a press in the half second after another one. Enter clicks again and
   again while it is held down, and that is one press too. */
function pressed(says, act, className = "quiet") {
  const button = make("button", className, says);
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

/* A part in which the page asks whether something is meant. */
function asker() {
  const holder = make("div", "below question");
  holder.setAttribute("role", "alert");
  return holder;
}

/* Ask in `holder`. Whichever of the two buttons is pressed, the question goes. Like every button of
   the view they take no press in the half second after the one that led to them. Neither is the
   dark button of its block, because the one takes something away. */
function question(holder, words, does, act, back) {
  empty(holder);
  holder.appendChild(make("p", "", words));
  holder.appendChild(joined(make("p", "controls"), [pressed(does, function () {
    closed(holder, back);
    return act();
  }), pressed("Cancel", function () {
    closed(holder, back);
  })]));
}

/* Empty a part that a button opened. Where the keyboard's place is in it, it goes back to that
   button. */
function closed(holder, back) {
  const within = holder.contains(document.activeElement);
  empty(holder);
  if (within) {
    page.focus(back);
  }
}

/* What the server answers */

/* The answer to a request about one variable, which has just been `sent` with the body `asks`. Null
   where there is none: then `trouble` says why. A command, a program or another tab can have
   changed or removed the variable since the list came. Then the list is read again, so that the
   person sees what is there now, and the next change goes by that. What would be said in a line
   that is gone is said above the cards. */
async function answered(sent, asks, trouble) {
  let said;
  trouble.textContent = "";
  parts.gone.textContent = "";
  try {
    return await sent;
  } catch (refusal) {
    said = sentence(refusal);
    if (MEANWHILE.indexOf(refusal.error) >= 0) {
      await read();
      const line = lines.get(keyOf(asks.environment, asks.name));
      said = refusal.answer.revision ? since(asks, line) : removed(asks.environment, asks.name);
      if (asks.revision !== undefined) {
        said += " Nothing was changed now.";
      }
      if (line) {
        line.based = line.stands.revision;
      }
    }
  }
  (trouble.isConnected ? trouble : parts.gone).textContent = said;
  return null;
}

/* The sentence for a variable that has another revision than the one that was sent. Its line has
   the time of the change, unless the list could not be read again. */
function since(asks, line) {
  const at = line && line.stands.revision !== asks.revision ? line.stands.changed_at : null;
  return asks.name + " in " + titled(asks.environment) + " was changed since you looked at it" +
    (at === null ? "" : ", on " + longDay(dayOf(at)) + " at " + minute(at)) + ".";
}

/* Remove a variable, once the person has said that it is meant. It goes at this press, so nothing
   is said of what stood under its line. */
async function removal(line, asks) {
  const found = await answered(page.change("remove", { job: page.job().slug }, asks), asks,
    line.denied);
  if (found) {
    lines.delete(keyOf(line.environment, line.name));
    came(found);
  }
}

/* Add a variable or change one. Gives the server's answer, or null where it refused. */
async function set(asks, trouble) {
  const found = await answered(page.change("set", { job: page.job().slug }, asks), asks, trouble);
  if (found) {
    came(found);
  }
  return found;
}

/* The question before a value takes the place of another. One that is empty is none: nothing goes
   with it, and the sentence would be untrue. */
function replacing(environment, name) {
  return name + " in " + titled(environment) + " has a value already. Put the new one in its " +
    "place? The old one cannot be brought back.";
}

/* A value */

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

/* What is typed */

/* A field with its label over it. The sentences `above` stand between the two and those `below`
   under the field, and a screen reader reads both out with it. */
function field(words, input, above, below) {
  const holder = make("div", "field");
  const label = make("label", "", words);
  const about = above.concat(below);
  fields += 1;
  input.id = "variable-" + fields;
  input.autocomplete = "off";
  label.htmlFor = input.id;
  about.forEach(function (one, number) {
    one.id = input.id + "-" + number;
  });
  if (about.length) {
    input.setAttribute("aria-describedby", about.map(function (one) {
      return one.id;
    }).join(" "));
  }
  return joined(holder, [label].concat(above, input, below));
}

function typed(kind) {
  const input = make("input");
  input.type = kind;
  return input;
}

/* A field that takes one line or several and hides them by a style, typed or pasted. It is one row
   high until a line break stands in it.

   It is none for a password. Safari, Chrome and Firefox offer to keep what is typed into one of
   those, and Chrome has typed what it kept into the next one by itself. Safari takes a text field
   that this style hides for one as well. None of the three did so with a field of several lines.
   The price: Chrome hands a screen reader the text of this one, and dots of one for a password.

   macOS makes a period and a blank of two blanks that are typed quickly, and in a field that hides
   them nobody would see it. Chrome and Firefox announce this as one event with both characters. It
   is canceled, and the second blank goes to where the caret was at the key. The range that the
   browser has selected by then is not to be relied on: it can be that of an earlier pair. */
function masked() {
  const input = make("textarea", "masked");
  let caret = 0;

  function noted() {
    caret = input.selectionEnd;
    input.rows = input.value.indexOf("\n") < 0 ? 1 : 6;
  }

  input.rows = 1;
  input.setAttribute("autocapitalize", "off");
  input.setAttribute("autocorrect", "off");
  input.addEventListener("keydown", noted);
  input.addEventListener("input", noted);
  input.addEventListener("beforeinput", function (event) {
    if (event.inputType === "insertText" && event.data === ". " &&
        input.value[caret - 1] === " ") {
      event.preventDefault();
      input.setRangeText(" ", caret, caret, "end");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });
  return input;
}

/* The field for a value: one that hides every line. Where the browser cannot do that (`hides`), it
   is one for a password, which takes one line, and at a press one of several lines comes in its
   place. That one shows what is typed, and the sentence above it says so before the first key. What
   stood in the field that goes is forgotten: the one of several lines would show it, and the other
   one would take its line breaks out. `command` gives the command that takes the value from a file,
   which `named` writes anew. For a variable that is changed, `emptying` is the button that makes
   the value empty, because an empty field leaves it as it is. */
function valueField(command, emptying) {
  const instead = make("code");
  let input = null;
  let block = null;

  function opened(several) {
    const before = block;
    const exactly = make("p", "hint", EXACTLY);
    const seen = make("p", "warning", SEEN);
    input = hides ? masked() : several ? make("textarea") : typed("password");
    /* A browser can be set to send its maker what it checks for spelling. */
    input.spellcheck = false;
    if (several) {
      input.rows = 6;
      seen.appendChild(instead);
    }
    block = field("Value", input, several ? [seen] : [],
      (emptying ? [make("p", "hint", STAYS)] : []).concat(exactly,
        make("p", "hint", hides ? ANY_LINES : several ? WITHOUT : ONE_LINE)));
    joined(block, (hides ? [] : [pressed(several ? "One line" : "Several lines", function () {
      opened(!several);
      page.focus(input);
      /* What is typed is another one now, which the form is told as it is told of a key. */
      input.dispatchEvent(new Event("input", { bubbles: true }));
    })]).concat(emptying || []));
    if (before) {
      before.replaceWith(block);
    }
  }

  opened(false);
  return {
    block: block,
    named: function () {
      put(instead, command());
    },
    /* As `jobos server env set --file` takes it from a file. Whoever presses Enter after a
       password would not see in a hidden field that a line break is part of it. The browser makes
       this one sign of every kind of line break. */
    read: function () {
      return input.value.replace(/\n$/, "");
    },
    forget: function () {
      opened(false);
    },
    focus: function () {
      page.focus(input);
    }
  };
}

/* The command that sets a variable from a file. A word in capitals stands where nothing is typed
   yet. */
function fromFile(environment, name) {
  return "jobos server env set " + page.job().slug + " " + (name || "NAME") +
    (environment === DEFAULT ? "" : " --env " + (environment || "ENVIRONMENT")) + " --file FILE";
}

/* Gives a function that does one thing at a time: a call while the one before it is not done yet
   does nothing. */
function once(act) {
  let busy = false;
  return async function (...given) {
    if (!busy) {
      busy = true;
      try {
        await act(...given);
      } finally {
        busy = false;
      }
    }
  };
}

/* The part in which a variable is added. */
function adder(holder) {
  const where = make("select");
  const other = typed("text");
  const name = typed("text");
  const about = typed("text");
  const otherField = field("Name of the new environment", other, [], []);
  const value = valueField(function () {
    return fromFile(environment(), name.value);
  });
  const asking = asker();
  const trouble = make("p", "trouble");
  const button = pressed("Add", add, "button");
  const added = teller(button, "Added", "The variable is added.", page.aloud);
  const saved = teller(button, "Saved", "The variable is saved.", page.aloud);
  const send = once(sent);
  const all = holder.appendChild(make("div"));

  function environment() {
    return where.value || other.value;
  }

  function follow() {
    otherField.hidden = where.value !== "";
    value.named();
  }

  /* Have these environments to choose from, and behind them the way to a new one. The one that is
     chosen stays so, also where the job does not have it any more. What is added to it makes it
     anew, and with another one in its place a value would come to where nobody meant it to be. */
  function offer(names, chosen = where.options.length ? where.value : DEFAULT) {
    const before = Array.from(where.options).map(function (one) {
      return one.value;
    });
    const now = names.concat(!chosen || names.indexOf(chosen) >= 0 ? [] : chosen, "");
    if (JSON.stringify(now) !== JSON.stringify(before)) {
      empty(where);
      now.forEach(function (one) {
        where.appendChild(make("option", "", one ? titled(one) : "New environment…")).value = one;
      });
    }
    where.value = chosen;
    follow();
  }

  /* A variable that is there already is changed, and keeps its description where none is typed. */
  function add() {
    const asks = { environment: environment(), name: name.value, value: value.read(),
                   description: about.value, revision: 0 };
    const line = lines.get(keyOf(asks.environment, asks.name));
    trouble.textContent = "";
    added(false);
    saved(false);
    if (line) {
      asks.revision = line.stands.revision;
      asks.description = asks.description || undefined;
      if (!line.stands.empty) {
        question(asking, replacing(asks.environment, asks.name), "Replace", function () {
          return send(asks);
        }, button);
        return null;
      }
    }
    return send(asks);
  }

  async function sent(asks) {
    const found = await set(asks, trouble);
    if (found) {
      [other, name, about].forEach(function (input) {
        input.value = "";
      });
      value.forget();
      offer(Array.from(cards.keys()), asks.environment);
      (found.outcome === "added" ? added : saved)(true);
    }
  }

  name.spellcheck = false;
  trouble.setAttribute("role", "alert");
  /* A question is about what was typed when it was asked, and goes when that changes. */
  all.addEventListener("input", function () {
    follow();
    empty(asking);
  });
  [field("Environment", where, [], []), otherField, field("Name", name, [], []), value.block,
   field("Description", about, [], [])].forEach(function (one) {
    all.appendChild(one);
  });
  holder.appendChild(make("p", "controls")).appendChild(button);
  holder.appendChild(asking);
  holder.appendChild(trouble);
  parts.offer = offer;
}

/* Open the fields for a change under a line, or lead to them where they are open. The old value is
   on no screen then, unless the person presses Show again: one that is shown is hidden, and the
   field for the new one is empty. */
function changing(line) {
  if (line.form.firstChild) {
    line.input.focus();
    return;
  }
  const holder = make("div", "change");
  const head = "Change " + line.name + " in " + titled(line.environment);
  const about = typed("text");
  const asking = asker();
  const trouble = make("p", "trouble");
  const send = once(sent);
  const saving = pressed("Save", function () {
    return save(line.input.read() || null, saving);
  }, "button");
  const emptying = pressed("Make it empty", function () {
    return save("", emptying);
  });

  /* Save what is typed, with `text` for a value, or with null where that stays. `back` is the
     button that was pressed. */
  function save(text, back) {
    trouble.textContent = "";
    if (text === null || line.stands.empty) {
      return send(text);
    }
    question(asking, replacing(line.environment, line.name), "Replace", function () {
      return send(text);
    }, back);
    return null;
  }

  async function sent(text) {
    const asks = { environment: line.environment, name: line.name, description: about.value,
                   revision: line.based };
    if (text !== null) {
      asks.value = text;
    }
    if (await set(asks, trouble)) {
      closed(line.form, line.change);
      line.saved(true);
    }
  }

  hidden(line);
  line.based = line.stands.revision;
  line.input = valueField(function () {
    return fromFile(line.environment, line.name);
  }, emptying);
  line.input.named();
  about.value = line.stands.description;
  trouble.setAttribute("role", "alert");
  holder.setAttribute("role", "group");
  holder.setAttribute("aria-label", head);
  holder.addEventListener("input", function () {
    empty(asking);
  });
  [make("h3", "", head), line.input.block, field("Description", about, [], []),
   joined(make("p", "controls"), [saving, pressed("Cancel", function () {
     closed(line.form, line.change);
   })]), asking, trouble].forEach(function (one) {
    holder.appendChild(one);
  });
  line.form.appendChild(holder);
  line.input.focus();
}

/* A change was made, and the server's answer has the list as it is after it. The whole is asked for
   again as well, because the answer does not say whether a value that went can still be read. */
function came(found) {
  asked += 1;
  shown = asked;
  listed(found.environments);
  if (found.narrowed) {
    parts.narrowed.textContent = NARROWED;
  }
  again();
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
  adder(part("Add a variable"));
  handed(part("How a program gets them"));
  ["narrowed", "unsettled"].forEach(function (name) {
    parts[name] = section.appendChild(make("p", "trouble"));
    parts[name].setAttribute("role", "status");
  });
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
