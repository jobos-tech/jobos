/* The view of a job's memory: the statements of what was decided, promised and left open in the
   job, under the days and the sources that they are from, the newest first.

   Each rests on words that stand in the transcript of a meeting or in a document. The server has
   looked for them there and has checked nothing else (`jobos.server.statements`). So what an agent
   wrote is unread until the person has accepted it, and the view says of each who wrote it.

   The list is asked for when the view is opened, when something else is chosen and once somebody
   stops typing or presses Enter, and not once a minute. What is looked for stands on the page and
   nowhere else: a browser keeps addresses in its history, so it is in none. What stands here in the
   words of `jobos server statement` has these from the command. */

import { byId, copier, empty, joined, line, make, ordered, pressed, put, quoted,
         sentence } from "./common.js";
import { daily } from "./agent.js";
import { dayOf, daysBetween, longDay, minute, when } from "./clock.js";

/* The buttons over the list, one of which is chosen: the word of each in the address, what it says,
   and what a statement of that kind is called. The first one stands for all, and `UNREAD` for those
   of every kind that nobody has accepted. */
const UNREAD = "unread";
const BUTTONS = [
  { word: null, says: "All" },
  { word: UNREAD, says: "Unread" },
  { word: "decision", says: "Decisions", one: "Decision" },
  { word: "constraint", says: "Constraints", one: "Constraint" },
  { word: "commitment", says: "Commitments", one: "Commitment" },
  { word: "question", says: "Open questions", one: "Open question" },
  { word: "action", says: "Next actions", one: "Next action" },
  { word: "fact", says: "Facts", one: "Fact" }
];

/* How many statements are listed at first, how many more at each press, and how many the server
   gives at once. */
const FIRST = 20;
const MORE = 30;
const MOST = 100;

/* How many facts among the notes the server gives at the most. */
const FACTS = 20;

/* How many statements one text for a chat takes. */
const FOR_CHAT = 40;

/* How many milliseconds after the last key the words are asked for. */
const REST = 300;

/* From how many days on it is said how long after a meeting a statement was written down. */
const LATE = 7;

const CHECKED = "JobOS has checked that the quoted words stand in their source. It has not " +
  "checked that a statement follows from them, or whose it is: an unread one is an agent's, and " +
  "nobody has read it yet.";

/* Who wrote a statement, by the word of the server. Of what the person wrote nothing is said. */
const WROTE = {
  pass: "Written by the daily pass.", chat: "Written by the agent in a chat.",
  mcp: "Written by an agent over MCP."
};

/* What is said of a statement whose source is another one by now, by the kind of the source. */
const SINCE = {
  meeting: {
    changed: "The transcript of this meeting was made again since; the quote is of the earlier " +
      "one.",
    gone: "There is no meeting at that time any more; the quote is of the transcript that was " +
      "there."
  },
  document: {
    changed: "This document was changed since; the quote is of its earlier text.",
    gone: "This document was removed since; the quote is of its text."
  }
};

/* Where the words of a meeting were heard, by the side that the transcript has them on. */
const HEARD = {
  me: "From the computer's microphone", them: "From what the computer played"
};

/* What the entry module gives this view (`init`). */
let page = null;

/* The word of the button that is chosen, whether the withdrawn statements are listed as well, what
   stands in the field for words, and the timer that runs while somebody types there. */
let kind = null;
let also = false;
let typed = "";
let resting = null;

/* How many statements are listed, and the identifier of the one from which a link led away. The
   view shows as many when it comes into sight again, and brings the keyboard's place back to that
   one. */
let count = FIRST;
let place = null;

/* What is typed to correct a statement and not saved yet, by the identifier of the statement: its
   text and whose it is. It stays while another view is shown. */
let drafts = null;

/* The statements that are chosen for a chat, in the order in which they were: whether each is
   unread, by its identifier. They stay while another view is shown. */
let picked = null;

/* The question for the list that was asked last. The next one ends it. */
let question = new AbortController();

/* The question for the text for a chat, which another choice ends. */
let texting = new AbortController();

/* How many changes the server has made for this view. */
let done = 0;

/* The elements of the view that change after it was made. Null while the view is empty. */
let parts = null;

/* The statements that are listed, in the order in which the server gave them, and what the page has
   of each by its identifier (`madeItem`). */
let held = null;
let items = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  drafts = new Map();
  picked = new Map();
}

export function show(words) {
  const back = parts ? null : place;
  const number = parts ? FIRST : Math.max(FIRST, count);
  kind = BUTTONS.some(function (one) { return one.word === words.kind; }) ? words.kind : null;
  place = null;
  if (!parts) {
    made();
  }
  return load(number, back);
}

/* The view is made anew when it comes into sight again. With `over` nothing of the job stays. */
export function leave(over) {
  clearTimeout(resting);
  parts = held = items = null;
  empty(byId("view-memory"));
  if (over) {
    count = FIRST;
    place = null;
    also = false;
    typed = "";
    drafts.clear();
    picked.clear();
  }
}

/* Asking */

/* What is asked for, whatever part of the list is wanted. */
function sought() {
  const asked = {};
  if (line(typed)) {
    asked.words = line(typed);
  }
  if (kind) {
    asked[kind === UNREAD ? "standing" : "kind"] = kind;
  }
  if (also) {
    asked.withdrawn = 1;
  }
  return asked;
}

/* Whether the facts among the notes are asked for as well: where words are looked for, whatever the
   kind, and where the kind is that of a fact. No note is unread. */
function noted() {
  return kind === "fact" || kind === null && line(typed) !== "";
}

async function answer(more, signal) {
  return (await page.ask("statements", { job: page.job().slug }, Object.assign(sought(), more),
    signal)).json();
}

/* Ask for the first statements of what is chosen, as many as `number` says, and show them. The
   keyboard's place goes to the one that `back` names. Where no answer comes, none is shown, because
   what stood there was something else, and the buttons stay to be pressed again. With `stays` it is
   the same list that is asked for again, so what stands there stays then.

   The answer can be from before a change that was made in the meantime, and is asked for again. */
async function load(number, back, stays) {
  parts.buttons.forEach(function (button, index) {
    button.setAttribute("aria-pressed", String(BUTTONS[index].word === kind));
  });
  page.note({ kind: kind });
  clearTimeout(resting);
  question.abort();
  question = new AbortController();
  const signal = question.signal;
  const before = done;
  let found;
  try {
    found = await answer(Object.assign({ limit: Math.min(number, MOST) },
      noted() ? { facts: 1 } : {}), signal);
  } catch (trouble) {
    if (!signal.aborted && !stays) {
      parts.shown.hidden = true;
      page.say(sentence(trouble));
    }
    return;
  }
  if (done !== before) {
    await load(number, back, stays);
    return;
  }
  page.say("");
  parts.trouble.textContent = "";
  numbered(found);
  held = found.statements;
  listed(found.more);
  factual(found.facts || []);
  if (items.has(back)) {
    page.focus(items.get(back).at);
  }
}

/* Ask for those behind the last one that is listed. A second press while the first one waits asks
   for nothing. Where no answer comes, the view says so below the button, which can be pressed
   again. The button goes with the last statement, and the keyboard's place on to what came. */
async function further() {
  const signal = question.signal;
  const last = held[held.length - 1];
  if (!last || parts.asking === signal) {
    return;
  }
  parts.asking = signal;
  parts.trouble.textContent = "";
  let found;
  try {
    found = await answer({ limit: MORE, before: last.at + "," + last.id }, signal);
  } catch (trouble) {
    if (!signal.aborted) {
      parts.asking = null;
      parts.trouble.textContent = sentence(trouble);
    }
    return;
  }
  parts.asking = null;
  const within = document.activeElement === parts.more;
  held = held.concat(found.statements);
  listed(found.more);
  if (within && !found.more) {
    page.focus(items.get((found.statements[0] || last).id).block);
  }
}

/* Changing. A person does it with a button that a sign-in which only reads has not. */

/* What the server answers to a change that was sent (`page.change`). Where it refuses, or no answer
   comes, the view says so in `trouble` and asks for its list again: the change can have been made
   all the same, or something else before it. Gives null then. */
async function sent(change, trouble) {
  page.aloud("");
  trouble.textContent = "";
  let found;
  try {
    found = await change;
  } catch (refused) {
    const says = sentence(refused);
    trouble.textContent = says;
    await load(held.length, null, true);
    if (!trouble.isConnected) {
      page.say(says);
      page.focus(byId("title"));
    }
    return null;
  }
  done += 1;
  return found;
}

/* Show these statements as they are now, and ask for the numbers anew. The list stays as it is,
   also where one is not among what is chosen any more, so that nothing goes from under the hand. */
async function changed(statements) {
  const now = new Map(statements.map(function (one) { return [one.id, one]; }));
  if (statements.some(function (one) { return picked.has(one.id); })) {
    unprepared();
  }
  held = held.map(function (one) { return now.get(one.id) || one; });
  listed(!parts.more.hidden);
  const signal = question.signal;
  const mine = done;
  try {
    const found = await answer({ limit: 1 }, signal);
    if (mine === done) {
      numbered(found);
    }
  } catch (trouble) {
    if (!signal.aborted) {
      page.say(sentence(trouble));
    }
  }
}

/* Accept the statements with these identifiers. The button that was pressed goes with that, and the
   keyboard's place on to `next`. What the server passed over was accepted, withdrawn or removed by
   somebody else, so the list is asked for again. */
async function accept(identifiers, trouble, next) {
  const found = await sent(page.change("accept", { job: page.job().slug },
    { ids: identifiers }), trouble);
  if (!found) {
    return;
  }
  const many = found.accepted.length;
  const shown = changed(held.filter(function (one) {
    return found.accepted.indexOf(one.id) >= 0;
  }).map(function (one) { return Object.assign({}, one, { standing: "accepted" }); }));
  page.focus(next);
  page.aloud(!many ? "Nothing was left to accept." : many === 1 ? "The statement is accepted."
    : number(many) + " statements are accepted.");
  await (many < identifiers.length ? load(held.length, null, true) : shown);
}

/* Withdraw a statement, or bring it back. It stays in its place, and so does the button, which does
   the other of the two then. */
async function keep(item) {
  const back = item.one.withdrawn !== null;
  const asked = { job: page.job().slug, statement: item.one.id,
                  what: back ? "restore" : "withdraw" };
  const found = await sent(page.change("keep", asked, {}), item.trouble);
  if (found) {
    page.aloud(back ? "The statement is back." : "The statement is withdrawn.");
    await changed([found.statement]);
  }
}

/* Correct a statement, in two fields in the place of its text and of whose it is. */
function correct(item) {
  drafts.set(item.one.id, { text: item.one.text, whose: item.one.whose });
  filled(item, item.one);
  page.focus(item.field);
}

/* Leave the fields, whether what stood there was saved or not. */
function corrected(item) {
  drafts.delete(item.one.id);
  item.trouble.textContent = "";
  filled(item, item.one);
  page.focus(item.correct);
}

/* What was typed stays in the fields where the server refuses it. The earlier wordings are asked
   for when they are opened, so they are closed. */
async function save(item) {
  const asked = { job: page.job().slug, statement: item.one.id };
  const found = await sent(page.change("correct", asked, drafts.get(item.one.id)), item.trouble);
  if (found) {
    item.before.open = false;
    corrected(item);
    page.aloud("The statement is saved.");
    await changed([found.statement]);
  }
}

/* Choosing for a chat */

/* Put a statement on the list for the chat, or take it off, as its box says. */
function pick(item) {
  const on = item.box.input.checked;
  const full = on && picked.size === FOR_CHAT;
  if (on && !full) {
    picked.set(item.one.id, item.one.standing === UNREAD);
  } else {
    picked.delete(item.one.id);
  }
  boxed(item);
  unprepared();
  barred();
  parts.refused.textContent = full ? "A text for a chat takes " + FOR_CHAT +
    " statements at the most." : "";
}

/* The box of a statement. The text for a chat leaves out one that is withdrawn, so the box of such
   a one is there only for as long as it is chosen. */
function boxed(item) {
  const one = item.one;
  item.box.block.hidden = one.withdrawn !== null && !picked.has(one.id);
  item.box.input.checked = picked.has(one.id);
  put(item.box.label, "For the chat" + (one.standing === UNREAD ? ", unread" : ""));
}

/* Take all of them off. The keyboard's place goes from the bar to the last one in the list. */
function pickNone() {
  const last = Array.from(picked.keys()).filter(function (id) { return items.has(id); }).pop();
  picked.clear();
  listed(!parts.more.hidden);
  page.focus(last ? items.get(last).block : byId("title"));
}

/* Say in the bar at the lower edge what is chosen. Without a choice the bar is not there. */
function barred() {
  const unread = Array.from(picked.values()).filter(Boolean).length;
  parts.bar.hidden = !picked.size;
  put(parts.picked, counted(picked.size, "statement") + " for the chat" + (!unread ? ""
    : picked.size === 1 ? ", unread" : ", " + number(unread) + " of them unread"));
}

/* Take the text away: it is made of another choice, or of statements as they were. */
function unprepared() {
  texting.abort();
  parts.refused.textContent = parts.denied.textContent = "";
  parts.prepared.hidden = true;
}

/* Ask for the text of the statements that are chosen, in the order in which they were. The server
   makes it, as it does for the command `jobos server statement chat`, and takes an unread one only
   where the question says so. */
async function prepare() {
  const asked = { as: "chat", ids: Array.from(picked.keys()).join(",") };
  if (Array.from(picked.values()).some(Boolean)) {
    asked.unread = 1;
  }
  unprepared();
  texting = new AbortController();
  const signal = texting.signal;
  let found;
  try {
    found = await (await page.ask("statements", { job: page.job().slug }, asked, signal)).json();
  } catch (trouble) {
    if (!signal.aborted) {
      parts.refused.textContent = sentence(trouble);
    }
    return;
  }
  parts.text.textContent = found.text;
  parts.prepared.hidden = false;
  page.focus(parts.text);
}

/* What the view says */

function number(count) {
  return String(count).replace(/\B(?=(\d{3})+$)/g, ",");
}

function counted(count, noun) {
  return number(count) + " " + noun + (count === 1 ? "" : "s");
}

/* What the memory holds, in one line. */
function summed(of) {
  if (!of.statements) {
    return of.withdrawn === 1 ? "The only statement of this job was withdrawn."
      : "All " + number(of.withdrawn) + " statements of this job were withdrawn.";
  }
  const from = [["meetings", "meeting"], ["documents", "document"], ["days", "day"]].filter(
    function (one) { return of[one[0]]; }).map(function (one) {
    return counted(of[one[0]], one[1]);
  });
  const last = from.pop();
  return counted(of.statements, "statement") + " from " +
    (from.length ? from.join(", ") + " and " : "") + last + ". " +
    (of.unread ? number(of.unread) + (of.unread === 1 ? " is" : " are") : "None is") + " unread.";
}

/* The numbers of an answer: what the memory holds, and how many each button shows, the first one
   those of all kinds together. The sentences for a job without a memory stand in the place of the
   numbers, the buttons and the list. Where every statement was withdrawn, these stand there, so
   that one can be brought back. */
function numbered(found) {
  const some = found.of.statements + found.of.withdrawn > 0;
  parts.begin.hidden = some;
  parts.seek.hidden = parts.shown.hidden = parts.tally.hidden = parts.checked.hidden = !some;
  if (some) {
    put(parts.tally, summed(found.of));
  }
  const those = " this job's meetings for statements";
  parts.reads.replaceChildren(...found.reading
    ? daily(found.agent, "The daily pass", "reads" + those, "is to read" + those)
    : ["The daily pass does not read" + those + "."]);
  parts.reads.parentNode.hidden = false;
  parts.counts.forEach(function (element, index) {
    const word = BUTTONS[index].word;
    put(element, number(word ? found.counts[word] : Object.keys(found.counts).reduce(
      function (sum, name) { return name === UNREAD ? sum : sum + found.counts[name]; }, 0)));
  });
}

/* What a statement of a kind is called. A word that this page does not know stands for itself. */
function called(word) {
  const known = BUTTONS.filter(function (one) { return one.word === word; })[0];
  return known ? known.one : word;
}

/* The day of a statement: the one that it is for, and else that of its moment. */
function dayFor(one) {
  return one.day || dayOf(one.at);
}

/* What is said under a statement, one sentence after the other. */
function marks(one) {
  const said = [];
  const days = daysBetween(dayOf(one.at), dayOf(one.recorded));
  if (one.writer !== "person") {
    said.push(WROTE[one.writer] || "Written by " + one.writer + ".");
  }
  if (one.source === "meeting" && days >= LATE) {
    said.push("Written down " + number(days) + " days after it was said.");
  }
  if (one.source_now === "changed" || one.source_now === "gone") {
    said.push(SINCE[one.source][one.source_now]);
  }
  if (one.corrected) {
    said.push("Corrected on " + longDay(dayOf(one.corrected)) + ".");
  }
  if (one.withdrawn !== null) {
    said.push("Withdrawn on " + longDay(dayOf(one.withdrawn)) + ".");
  }
  return said.join(" ");
}

/* The list */

/* Bring the list to the statements that are held. A day, a source and a statement that stand there
   already stay the same elements, so that nobody loses the keyboard's place or what is selected. */
function listed(more) {
  const before = { items: items, blocks: parts.blocks };
  const days = new Map();
  items = new Map();
  parts.blocks = new Map();
  held.forEach(function (one) {
    const day = dayFor(one);
    const item = before.items.get(one.id) || madeItem(one.id);
    const sources = days.get(day) || new Map();
    const source = one.meeting || one.document || "";
    items.set(one.id, item);
    filled(item, one);
    days.set(day, sources.set(source, (sources.get(source) || []).concat(one)));
  });
  function block(key, fresh) {
    const found = before.blocks.get(key) || fresh();
    parts.blocks.set(key, found);
    return found;
  }
  ordered(parts.list, Array.from(days, function ([day, sources]) {
    const under = block(day, madeDay);
    put(under.head, longDay(day));
    offered(under, [].concat(...sources.values()));
    ordered(under.list, Array.from(sources, function ([source, statements]) {
      const own = block(day + " " + source, madeSource);
      headed(own, statements[0]);
      offered(own, statements);
      ordered(own.list, statements.map(function (one) { return items.get(one.id).block; }));
      return own.block;
    }));
    return under.block;
  }));
  count = held.length;
  parts.more.hidden = !more;
  barred();
}

/* The facts among the notes, below the statements, and what is said where there is neither. */
function factual(facts) {
  const job = page.job().slug;
  parts.facts.hidden = !facts.length;
  put(parts.newest, facts.length < FACTS ? "" : "The " + FACTS + " that were changed last.");
  parts.notes.replaceChildren(...facts.map(function (one) {
    const item = make("li");
    const length = Array.from(one.text).length;
    item.append(make("h3"), make("p"), make("p", "hint", "A note, not a statement." +
      (one.characters > length ? " These are the first " + number(length) + " of its " +
      number(one.characters) + " characters." : "")));
    item.children[0].appendChild(quoted("", line(one.title)));
    item.children[1].appendChild(quoted("text", one.text));
    return item;
  }));
  put(parts.none, held.length || facts.length ? "" : kind === null && noted()
    ? "Nothing in the memory of " + job + " holds these words." : job + " has no such statement.");
}

/* A heading over statements, a day or a source, with the button that accepts the unread ones below
   it. */
function madeGroup(className, tag) {
  const group = { block: make("li", className), head: make(tag), all: null, unread: [],
                  trouble: troubled(), list: make("ul") };
  const line = joined(make("div", "head"), [group.head]);
  group.head.tabIndex = -1;
  if (page.changes()) {
    group.all = pressed("", function () {
      return accept(group.unread, group.trouble, group.head);
    });
    joined(line, [group.all]);
  }
  group.block.append(line, group.trouble, group.list);
  return group;
}

function madeDay() {
  return madeGroup("", "h2");
}

function madeSource() {
  const source = Object.assign(madeGroup("source", "h3"), { link: make("a"), title: quoted("") });
  source.head.append(source.link, source.title);
  source.link.addEventListener("click", function () { place = source.first; });
  return source;
}

/* Where the view says what went wrong with something that was pressed there. */
function troubled() {
  const trouble = make("p", "trouble");
  trouble.setAttribute("role", "alert");
  return trouble;
}

/* Whether a statement can be accepted. The server passes over one that is withdrawn. */
function waits(one) {
  return one.standing === UNREAD && one.withdrawn === null;
}

/* Have the button of a heading accept what is unread below it, and say how many these are. One
   alone has a button of its own, and what was written down for a day has no line. */
function offered(group, statements) {
  group.unread = statements.filter(waits).map(function (one) { return one.id; });
  if (group.all) {
    put(group.all, "Accept all " + number(group.unread.length));
    group.all.hidden = group.unread.length < 2 || group.head.hidden;
  }
}

/* The line of a source: when a meeting began, as a link to its beginning, or the title of a
   document. A meeting that is not there any more has no beginning, and such a document no title. */
function headed(source, one) {
  const began = one.source === "meeting" && one.began !== null;
  source.first = one.id;
  source.head.hidden = one.source === "day";
  source.link.hidden = !began;
  source.title.hidden = began;
  if (began) {
    put(source.link, minute(one.began) + ", a meeting");
    source.link.href = watched(one.client, one.began);
  } else {
    put(source.title, one.title === null ? "a " + one.source : line(one.title));
  }
}

/* The address at which the timeline shows a computer at a moment. The button that is chosen here
   stays in it, as it does in the links of the row, for the way back. */
function watched(client, at) {
  return page.link("timeline", { client: client, at: at, kind: kind });
}

/* A statement: whether it is unread, its kind, whose it is and its moment, then its text, what is
   said of it, and what opens below it. To the right of all this stand its buttons. The names and
   the texts are what a person or a model wrote. `one` is the statement as the server gave it
   last. */
function madeItem(id) {
  const item = { block: make("li", "statement"), unread: make("strong", "unread", "Unread"),
                 kind: quoted("kind"), named: owner(""), at: make("a"), text: quoted("text"),
                 marks: make("p", "hint marks"), form: make("div"), trouble: troubled(),
                 field: null, controls: make("p", "controls"), one: null };
  const said = make("div");
  item.box = ticked("", "chat-" + id, function () { pick(item); });
  item.whose = item.named.lastChild;
  item.said = joined(make("p"), [item.text]);
  item.quote = opens("quote", "The quote", function (body) { return showWords(item, body); });
  item.before = opens("before", "The earlier wordings", function (body) {
    return showBefore(item, body);
  });
  item.block.tabIndex = -1;
  said.append(joined(make("p", "about"), [item.unread, item.kind, item.named, item.at]),
    item.said, item.form, item.trouble, item.marks, item.quote, item.before);
  item.block.append(said, item.controls);
  item.at.addEventListener("click", function () { place = id; });
  if (page.changes()) {
    item.accept = pressed("Accept", function () {
      return accept([id], item.trouble, item.block);
    });
    item.correct = pressed("Correct", function () { return correct(item); });
    item.keep = pressed("", function () { return keep(item); });
  }
  const buttons = [item.accept, item.correct, item.keep].filter(Boolean);
  joined(item.controls, [item.box.block].concat(buttons));
  /* A list of buttons that are named alike would not say whose each is. */
  item.text.id = "memory-said-" + id;
  buttons.concat(item.box.input).forEach(function (one) {
    one.setAttribute("aria-describedby", item.text.id);
  });
  return item;
}

/* Whose a statement is. */
function owner(whose) {
  const named = make("span", "whose", "whose: ");
  named.appendChild(quoted("", whose));
  return named;
}

function filled(item, one) {
  const draft = drafts.get(one.id);
  item.one = one;
  item.unread.hidden = one.standing !== UNREAD;
  put(item.kind, called(one.kind));
  item.named.hidden = !one.whose || Boolean(draft);
  put(item.whose, one.whose);
  item.at.hidden = one.source !== "meeting";
  if (one.source === "meeting") {
    put(item.at, minute(one.at));
    item.at.href = watched(one.client, one.at);
  }
  put(item.text, one.text);
  put(item.marks, marks(one));
  item.quote.hidden = one.quote === null;
  item.before.hidden = !one.corrected;
  if (picked.has(one.id)) {
    picked.set(one.id, one.standing === UNREAD);
  }
  boxed(item);
  if (page.changes()) {
    item.accept.hidden = !waits(one);
    put(item.keep, one.withdrawn === null ? "Withdraw" : "Bring back");
  }
  item.said.hidden = item.controls.hidden = Boolean(draft);
  if (!draft) {
    empty(item.form);
  } else if (!item.form.firstChild) {
    fields(item, draft);
  }
}

/* The two fields that a statement is corrected in, with what is typed there. */
function fields(item, draft) {
  const text = make("textarea");
  const whose = make("input");
  item.field = text;
  text.rows = 3;
  whose.type = "text";
  whose.autocomplete = text.autocomplete = "off";
  [["text", text], ["whose", whose]].forEach(function ([name, input]) {
    input.value = draft[name];
    input.addEventListener("input", function () { draft[name] = input.value; });
  });
  item.form.append(field("Text", text, "text-" + item.one.id),
    field("Whose it is", whose, "whose-" + item.one.id),
    joined(make("p", "controls"), [pressed("Save", function () { return save(item); }, "button"),
                                   pressed("Leave it", function () { corrected(item); })]));
}

/* What opens below a statement */

/* A line that opens what stands below it. `fill` writes that each time it is opened, and what goes
   wrong with its request stands there too. */
function opens(className, says, fill) {
  const block = make("details", className);
  const body = make("div");
  const trouble = troubled();
  block.append(make("summary", "", says), body, trouble);
  block.addEventListener("toggle", async function () {
    trouble.textContent = "";
    if (block.open) {
      try {
        await fill(body);
      } catch (found) {
        trouble.textContent = sentence(found);
      }
    }
  });
  return block;
}

/* The words that were checked. Around those of a document stands the passage that has them, where
   the document is still the one that they were found in. The page has none of its text, so the
   passage is asked for, and the words stand there alone until it comes. Its places count code
   points, of which a text of the script can have two units for one. */
async function showWords(item, body) {
  const one = item.one;
  const words = quoted("", one.quote);
  body.replaceChildren(make("p", "hint", HEARD[one.side] || "From the document"),
    joined(make("p", "words"), [words]));
  if (one.source !== "document") {
    return;
  }
  const asked = { job: page.job().slug, statement: one.id };
  const found = await (await page.ask("passage", asked)).json();
  one.source_now = found.source_now;
  put(item.marks, marks(one));
  if (found.text !== null) {
    const signs = Array.from(found.text);
    const mark = make("mark", "", signs.slice(found.first, found.last).join(""));
    words.replaceChildren(signs.slice(0, found.first).join(""), mark,
      signs.slice(found.last).join(""));
    mark.scrollIntoView({ block: "nearest" });
  }
}

/* What the statement was before each correction, the newest first. */
async function showBefore(item, body) {
  const asked = { job: page.job().slug, statement: item.one.id };
  const found = await (await page.ask("statement", asked)).json();
  body.replaceChildren(...found.statement.changes.filter(function (was) {
    return was.what === "corrected";
  }).reverse().map(function (was) {
    const about = [make("span", "", "Until " + when(was.at)), quoted("kind", called(was.kind))];
    const block = make("div", "was");
    block.append(joined(make("p", "about"), was.whose ? about.concat(owner(was.whose)) : about),
      joined(make("p", "words"), [quoted("", was.text)]));
    return block;
  }));
}

/* Making the view */

/* The buttons over the list, each with the element of its number. */
function chooser(one) {
  const button = make("button", "", one.says + " ");
  const number = button.appendChild(make("span", "number"));
  button.type = "button";
  button.addEventListener("click", function () {
    kind = one.word;
    return load(FIRST);
  });
  parts.counts.push(number);
  return button;
}

/* A field under its label. */
function field(words, input, name) {
  const label = make("label", "", words);
  input.id = label.htmlFor = "memory-" + name;
  return joined(make("div", "field"), [label, input]);
}

/* The field for words. It asks the browser neither to keep what is typed nor to check it. What an
   input method is still composing is no word yet. One browser says that this has ended and no more,
   and another one tells of a change behind that. */
function finder() {
  const input = make("input");
  input.type = "text";
  input.autocomplete = "off";
  input.setAttribute("spellcheck", "false");
  input.value = typed;
  function typing(event) {
    clearTimeout(resting);
    if (!event.isComposing) {
      typed = input.value;
      resting = setTimeout(function () { return load(FIRST); }, REST);
    }
  }
  input.addEventListener("input", typing);
  input.addEventListener("compositionend", typing);
  input.addEventListener("keydown", function (event) {
    /* With an input method Enter takes over the word that it proposes. */
    if (event.key === "Enter" && !event.isComposing) {
      load(FIRST);
    }
  });
  return field("Find words", input, "words");
}

/* A box with its label behind it. */
function ticked(words, name, changes) {
  const input = make("input");
  const label = make("label", "", words);
  input.type = "checkbox";
  input.id = label.htmlFor = "memory-" + name;
  input.addEventListener("change", changes);
  return { block: joined(make("span", "ticked"), [input, label]), input: input, label: label };
}

/* The bar at the lower edge, which is there while something is chosen for a chat, and over it the
   text once that was asked for. The text is as long as it is, so it scrolls within the bar, and
   takes the keyboard's place for that. */
function madeBar() {
  const button = make("button", "button", "Copy");
  const preparing = pressed("Prepare for chat", prepare);
  button.type = "button";
  parts.text.tabIndex = 0;
  copier(button, parts.text, parts.denied, page.aloud);
  parts.prepared.append(parts.text, joined(make("p", "controls"), [button,
    pressed("Close", function () {
      unprepared();
      page.focus(preparing);
    })]), parts.denied, make("p", "hint", "Nothing is sent. Paste it into a chat with the job's " +
      "agent."));
  parts.picked.setAttribute("role", "status");
  parts.bar.append(parts.prepared, joined(make("p", "controls"), [parts.picked, preparing,
    pressed("Choose none", pickNone)]), parts.refused);
  parts.bar.hidden = parts.prepared.hidden = true;
}

/* What stands there for a job without a memory. */
function begun() {
  const said = make("p", "begin", "Nothing is in the memory of this job yet. An agent writes " +
    "statements in a chat when you ask it to, and its daily pass does after a meeting once one " +
    "is set and you turn that on under Settings. You can write one yourself: ");
  said.appendChild(make("code", "", "jobos server statement add " + page.job().slug +
    " --kind fact TEXT"));
  return said;
}

function made() {
  const reads = make("p", "hint reads");
  const settings = make("a", "", "Settings");
  const buttons = make("p", "days kinds");
  held = [];
  items = new Map();
  parts = { tally: make("p", "said tally"), checked: make("p", "hint checked", CHECKED),
            reads: make("span"), begin: begun(), seek: make("div", "seek"), counts: [],
            shown: make("div", "shown"), none: make("p", "none"), list: make("ol", "remembered"),
            blocks: new Map(), asking: null, more: make("button", "quiet more", "More"),
            trouble: troubled(), facts: make("div", "facts"), newest: make("p", "hint"),
            notes: make("ul"), bar: make("div", "for-chat"), prepared: make("div", "prepared"),
            text: make("p", "words"), picked: make("span", "picked"), denied: troubled(),
            refused: troubled() };
  settings.href = page.link("settings");
  joined(reads, [parts.reads, settings]);
  parts.buttons = BUTTONS.map(chooser);
  parts.none.setAttribute("role", "status");
  parts.more.type = "button";
  parts.more.addEventListener("click", further);
  const withdrawn = ticked("Also withdrawn ones", "withdrawn", function () {
    also = withdrawn.input.checked;
    return load(FIRST);
  });
  withdrawn.input.checked = also;
  parts.seek.append(finder(), joined(buttons, parts.buttons), withdrawn.block);
  madeBar();
  parts.facts.append(make("h2", "", "Facts among the notes"), parts.newest, parts.notes);
  parts.shown.append(parts.none, parts.list, parts.more, parts.trouble, parts.facts);
  parts.checked.hidden = reads.hidden = parts.begin.hidden = parts.seek.hidden = true;
  parts.shown.hidden = true;
  byId("view-memory").append(parts.tally, parts.checked, reads, parts.begin, parts.seek,
    parts.shown, parts.bar);
}
