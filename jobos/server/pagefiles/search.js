/* The view that finds words: the places at which they stood on the job's screens, and those at
   which they were said in its meetings, the newest first. Each of the two lists asks for itself.

   What a person looks for is on the page and nowhere else. It is not in the address, because a
   browser keeps that in its history, and the field asks the browser neither to complete nor to
   check what is typed. The question and its places stay while another view is shown, so that the
   way back from the timeline leads to them, and are forgotten with the job or the sign-in. The
   address has the stretch of time that is searched, where that is not everything: from its second
   `since` on, up to `until`, and `of` which pairings, or of all without that. One day is a stretch
   as well. And it has the `app`, the application whose windows alone are searched, where one is
   chosen.

   What is found is the server's to say. The page marks the words in the lines that it is given, by
   the rule by which the server compares them (`letters`). A line in which it finds nothing to mark
   stands there all the same.

   What stood on a screen or was said can be anything, so it is put into the page as text.

   Of a day and of any other stretch the page has one text as well, which says what stood on the
   screens then. A person can read it, or copy it and hand it to an assistant.

   The server cuts each picture out of its recording when it is asked for it. So the page asks for
   one only when its place is in sight, and for one after the other. */

import {
  Trouble, byId, commanded, copier, drawn, empty, joined, line, lines, make, pressed, put, quoted,
  sentence
} from "./common.js";
import { dayOf, exact, fromTo, minute, moved, nearest, offset, startOf, turns } from "./clock.js";

const HINT = "All of the words have to have stood on one screen at the same time, or to have " +
  "been said within a minute of each other. A word is also found inside of a longer one, " +
  "whatever its case.";

const THEN = "What stood on the screens then";

const ANSWERS = "Search finds words, not answers.";

/* The two lists. Each has its head, the words of the sentence on the number of its places, for none
   and for some, and what asks for them. `yet` is there for none, where a question was asked and
   recordings wait to be read. `place` makes a place, and `far` the sentences on what was not
   searched. The answer that has the places says that as well, or `measure` asks for it. The other
   sentences are those of the command `jobos server search` (`jobos.server.text_cli`). `apart` says
   why a list is not searched while an application is chosen. */
const SCREENS = {
  head: "On the screens", none: "No screen showed ",
  yet: "No screen that was read so far showed ", some: " stood on the screen",
  ask: askScreens, measure: askFar, place: onScreen, far: howFar, apart: null
};
const MEETINGS = {
  head: "Said in meetings", none: "No transcript has ", yet: "No transcript has ",
  some: " came up in meetings",
  ask: askMeetings, measure: null, place: inMeeting, far: unheard,
  apart: "An application is about the screens. With “Any application” the meetings are searched " +
    "as well."
};

/* One letter of a text with the accents that follow it, or with the other parts of its syllable in
   the Korean script. A keyboard writes such a letter as one character, and a program can write it
   as several. */
const LETTER = /[^][\p{M}\u1160-\u11ff]*/gu;

/* How many letters of a line or of a turn are shown at the most: about what somebody says in half a
   minute, and more than a line of a screen has. A recognizer of the person's own can give a whole
   meeting as one turn. */
const PART = 500;

/* How wide a picture is asked for, in pixels. It is shown smaller than that, and a display that
   has two pixels for each one of the page shows all of them. */
const WIDTH = 640;

/* What the entry module gives this view (`init`). */
let page = null;

/* Whether the view is out of sight. */
let away = true;

/* The field and the two lists. Null while the view is empty. */
let parts = null;

/* The words that are looked for, each as it was typed and as it is compared, or null. */
let question = null;

/* The stretch that is searched, as `{ since, until, of }`, or null for all that was recorded, and
   the last one that the address named and that is not a day. */
let stretch = null;
let linked = null;

/* The application whose windows alone are searched, or an empty text for every one. */
let app = "";

/* The link of the place that was opened last. */
let opened = null;

/* The pairings of the job, as the question of the minute has them. */
let people = [];

/* The places that have a picture, and what watches which of them are in sight. `waiting` are those
   that are in sight without it, in the order in which they came there, and `asked` has the one
   whose picture is asked for now, with what ends its request. */
let sight = null;
let pictured = [];
let waiting = [];
let asked = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(heard);
  page.keys(keyed);
  sight = new IntersectionObserver(sighted);
}

/* The places of before are there again, with their times by the clock that the job has now. The
   keyboard's place goes to the one that was opened, and to the field where there is none. What was
   asked for when the view was left never came, so it is asked for again. Where the address names
   another stretch than before, the question is asked anew for that one. */
export function show(words) {
  const comes = away;
  const other = stretchOf(words);
  const chosen = words.app || "";
  let answers = null;
  away = false;
  if (!parts) {
    made();
  }
  if (JSON.stringify(other) !== JSON.stringify(stretch) || chosen !== app) {
    stretch = other;
    app = chosen;
    answers = question && asks();
  }
  const text = dated();
  parts.lists.forEach(told);
  if (!comes) {
    return Promise.all([text, answers]);
  }
  if (opened) {
    page.focus(opened);
  } else if (!parts.lists.some(function (list) { return list.found.length; })) {
    page.focus(parts.field);
  }
  return Promise.all([text].concat(answers ||
    parts.lists.map(resumed).concat(pictures(), leads())));
}

export function leave(over) {
  away = true;
  /* The request ends with the view, so its place waits again. */
  if (asked) {
    waiting.unshift(asked.place);
    asked = null;
  }
  if (over) {
    unpictured();
    parts = null;
    question = null;
    linked = null;
    opened = null;
    people = [];
    empty(byId("view-search"));
  }
}

/* The computers of the job have come, and with them their names. While recordings wait, a question
   that was looked for in vain is looked for again with every such answer. */
function heard(found) {
  people = found.clients.filter(function (one) {
    return one.job === page.job().slug;
  });
  spelled();
  parts.lists.forEach(told);
  return isQuestion() && inVain() && unread() ? again(parts.lists[0]) : null;
}

/* The key that leads to this view gives its field the keyboard's place, with what stands there
   chosen, so that it is typed over. */
function keyed(event) {
  if (event.key === "/") {
    event.preventDefault();
    page.focus(parts.field);
    parts.field.select();
  }
}

/* Making the view */

function made() {
  const hint = make("p", "hint", HINT);
  const label = make("label", "visually-hidden", "Words to look for");
  const field = make("input");
  const button = make("button", "button", "Search");
  const row = make("div", "field asks");
  const narrower = make("div", "narrower");
  const both = make("div", "both");
  field.type = "text";
  field.id = label.htmlFor = "looked-for";
  hint.id = "how";
  field.setAttribute("aria-describedby", hint.id);
  field.setAttribute("autocomplete", "off");
  field.setAttribute("autocapitalize", "none");
  field.setAttribute("spellcheck", "false");
  field.addEventListener("keydown", function (event) {
    /* With an input method Enter takes over the word that it proposes. */
    if (event.key === "Enter" && !event.isComposing) {
      asks();
    }
  });
  button.type = "button";
  button.addEventListener("click", asks);
  row.setAttribute("role", "search");
  parts = { field: field, when: chooser(), applications: applicationsOf(), digest: digestOf(),
            lists: [SCREENS, MEETINGS].map(listOf), further: make("div", "further") };
  parts.further.setAttribute("role", "status");
  narrower.append(parts.when.block, parts.applications.block);
  both.append(...parts.lists.map(function (list) { return list.block; }));
  byId("view-search").append(joined(row, [label, field, button]), hint, narrower,
    parts.digest.block, both, parts.further);
}

/* When: everything, one day, or the stretch that the address named. What is chosen is searched at
   once. */
function chooser() {
  const when = { block: make("fieldset", "period"), day: make("input"), says: make("span") };
  const one = make("span", "one-day");
  /* The day in the field, where it is one of those that can be searched. While a year is typed, its
     first digits are a year as well. */
  function typed() {
    return when.day.checkValidity() ? when.day.value : "";
  }
  when.block.appendChild(make("legend", "visually-hidden", "When"));
  [["all", make("span", "", "All that was recorded")], ["one", make("span", "", "One day")],
   ["linked", when.says]].forEach(function (choice) {
    const button = when[choice[0]] = make("input");
    const label = make("label");
    button.type = "radio";
    button.name = "when";
    button.addEventListener("change", function () {
      return within(choice[0] === "all" ? null : choice[0] === "linked" ? linked
        : dayLong(typed() || dayOf()));
    });
    when.block.appendChild(joined(label, [button, choice[1]]));
  });
  when.day.type = "date";
  /* The server takes a moment from 1970 on and before the year 3000, and these days lie within that
     by every clock. */
  when.day.min = "1970-01-02";
  when.day.max = "2999-12-30";
  when.day.setAttribute("aria-label", "The day");
  when.day.addEventListener("change", function () {
    return typed() ? within(dayLong(typed())) : null;
  });
  when.one.parentNode.replaceWith(one);
  joined(one, [when.one.parentNode, when.day]);
  return when;
}

/* In which application: any, or one of those that the log of the windows has for the time that is
   searched. `names` are these, and null while none is known or where no computer of the job has a
   log. What is chosen is searched at once. `turn` counts the questions for the names. */
function applicationsOf() {
  const all = { block: make("div", "application"), list: make("select"), names: null, turn: 0 };
  const label = make("label", "", "Application");
  all.list.id = label.htmlFor = "in-application";
  all.list.addEventListener("change", function () {
    app = all.list.value;
    page.note(wordsOf());
    offered();
    return Promise.all([digested(), asks()]);
  });
  joined(all.block, [label, all.list]);
  return all;
}

/* A list of places of one kind. `found` are the places with their elements, `next` is the word with
   which the server goes on after the last of them, and `far` what it says of what it has not
   searched. `turn` counts the questions, so that an answer which a later one has overtaken is
   dropped, and `waits` says what is asked for while no answer has come: the newest places, older
   ones, or how far the server has read. `noted` is what the answer says of the computers, where an
   application is chosen (`withoutLog`). */
function listOf(kind) {
  const list = { kind: kind, block: make("div", "found"), count: make("div", "count"),
                 trouble: make("p", "trouble"), places: make("ol", "places"),
                 older: make("button", "quiet older", "Older ones"), read: make("div", "read"),
                 found: [], next: null, far: null, noted: [], turn: 0, waits: null };
  list.count.setAttribute("role", "status");
  list.trouble.setAttribute("role", "alert");
  list.older.type = "button";
  list.older.addEventListener("click", function () {
    return list.next ? look(list, "older") : null;
  });
  list.block.append(make("h2", "", kind.head), list.count, list.places, list.older, list.trouble,
    list.read);
  fresh(list);
  return list;
}

/* Take away what a list has of the question before. It is out of sight while there is none. */
function fresh(list) {
  Object.assign(list, { found: [], next: null, far: null, noted: [], waits: null });
  list.turn += 1;
  list.block.hidden = !question;
  list.older.hidden = true;
  list.trouble.textContent = "";
  [list.count, list.places, list.read].forEach(empty);
}

/* When */

/* The stretch that these words of the address name, or null. */
function stretchOf(words) {
  const seconds = [words.since, words.until].map(function (text) {
    return /^\d{1,11}$/.test(text || "") ? Number(text) : null;
  });
  return seconds[0] !== null && seconds[0] < seconds[1]
    ? { since: seconds[0], until: seconds[1], of: (words.of || "").split(",").filter(Boolean) }
    : null;
}

/* The words of the address for the stretch that is searched and for the application. */
function wordsOf() {
  return Object.assign(stretch ? { since: stretch.since, until: stretch.until,
                                   of: stretch.of.join(",") } : {}, { app: app });
}

/* A day as a stretch: from its first second to the first of the next day. */
function dayLong(day) {
  return { since: startOf(day), until: startOf(moved(day, 1)), of: [] };
}

/* Search this stretch from now on. */
function within(other) {
  stretch = other;
  page.note(wordsOf());
  return Promise.all([dated(), asks()]);
}

/* Show which stretch is searched, and have its applications and its text there. One that is a day
   by the clock of the job counts as that day. */
function dated() {
  const when = parts.when;
  const day = stretch && dayOf(stretch.since);
  const whole = Boolean(stretch) && JSON.stringify(dayLong(day)) === JSON.stringify(stretch);
  if (whole) {
    when.day.value = day;
  } else if (stretch) {
    linked = stretch;
  }
  when.all.checked = !stretch;
  when.one.checked = whole;
  when.linked.checked = Boolean(stretch) && !whole;
  parts.digest.block.hidden = !stretch;
  spelled();
  return Promise.all([digested(), applications()]);
}

/* Write from when to when the stretch of a link is, and of which computers. */
function spelled() {
  parts.when.linked.parentNode.hidden = !linked;
  if (linked) {
    const names = Array.from(new Set(linked.of.map(nameOf)));
    parts.when.says.replaceChildren(fromTo(linked.since, linked.until),
      ...names.flatMap(function (name) { return [", ", quoted("", name)]; }));
  }
}

/* What a request has to say of the stretch. */
function bounds() {
  return stretch ? { start: stretch.since, end: stretch.until, client: stretch.of } : {};
}

/* What it has to say of the application that is chosen. */
function inOne() {
  return app ? { app: app } : {};
}

/* What a sentence says of it. */
function thatTime() {
  return stretch ? " in that time" : "";
}

/* In which application */

/* Ask which applications there are in the stretch. Where no answer comes, the choice stays as it
   was, and what is searched says itself what the server lacks. */
async function applications() {
  const all = parts.applications;
  const turn = ++all.turn;
  let names = all.names;
  offered();
  try {
    names = (await content(await page.ask("front", { job: page.job().slug },
      Object.assign({ applications: 1 }, bounds())))).applications;
  } catch (found) {
    /* As above. */
  }
  if (turn === all.turn) {
    all.names = names;
    offered();
  }
}

/* Write the choice. It has the application that is chosen also where the log has none of that name
   for this time, because that one is searched all the same. */
function offered() {
  const all = parts.applications;
  const names = [""].concat(all.names || []);
  if (!names.includes(app)) {
    names.push(app);
  }
  if (JSON.stringify(names) !== JSON.stringify(Array.from(all.list.options, function (option) {
    return option.value;
  }))) {
    all.list.replaceChildren(...names.map(function (name) {
      const option = make("option", "", name || "Any application");
      option.value = name;
      return option;
    }));
  }
  all.list.value = app;
  all.block.hidden = !all.names && !app;
}

/* What stood on the screens then */

/* The section with the text of the stretch, which the server makes of the words that it has read
   (`jobos.server.digest`). It is asked for when the person opens the section, and again whenever he
   does. `of` has what the text that stands there was asked for with, and `turn` counts the
   questions. */
function digestOf() {
  const digest = { block: make("details", "then"), says: make("div"), trouble: make("p", "trouble"),
                   given: make("div"), text: make("pre"), of: "[]", turn: 0 };
  const button = make("button", "button", "Copy");
  const denied = make("p", "trouble");
  digest.says.setAttribute("role", "status");
  [digest.trouble, denied].forEach(function (one) { one.setAttribute("role", "alert"); });
  /* It scrolls, which has to be possible with the keyboard as well. */
  digest.text.tabIndex = 0;
  digest.text.setAttribute("role", "region");
  digest.text.setAttribute("aria-label", THEN);
  button.type = "button";
  copier(button, digest.text, denied, page.aloud);
  digest.given.append(digest.text, joined(make("div", "controls"), [
    button, make("p", "hint", "Copy it to ask an assistant what you did then.")
  ]), denied);
  digest.block.append(make("summary", "", THEN), digest.says, digest.trouble, digest.given);
  digest.block.addEventListener("toggle", digested);
  return digest;
}

/* The questions for the text. The server writes all times of one text by one offset from UTC, so a
   stretch in which the clock is changed is asked for in two, up to the change and from it on. */
function pieces() {
  const starts = [stretch.since].concat(turns(stretch.since, stretch.until));
  return starts.map(function (start, number) {
    return Object.assign({ start: start, end: starts[number + 1] || stretch.until,
                           offset: Math.floor(offset(start) / 60), client: stretch.of },
                         inOne());
  });
}

/* Have the text of the stretch there while the section is open, and none while it is closed. */
function digested() {
  const asked = stretch && parts.digest.block.open ? pieces() : [];
  return JSON.stringify(asked) === parts.digest.of ? null : tells(parts.digest, asked);
}

/* Ask for the text. Above each piece stands from when to when it goes, and that it is about one
   application, because the text itself names neither its day nor its clock, and is copied away from
   the page. A stretch that is not over goes up to now. */
async function tells(digest, asked) {
  const turn = ++digest.turn;
  let answers;
  digest.of = null;
  digest.given.hidden = true;
  digest.trouble.textContent = "";
  lines(digest.says, "p", "hint", [["Looking."]]);
  try {
    answers = await Promise.all(asked.map(async function (piece) {
      return content(await page.ask("activity", { job: page.job().slug }, piece));
    }));
  } catch (found) {
    if (turn === digest.turn) {
      empty(digest.says);
      digest.trouble.textContent = sentence(found);
    }
    return;
  }
  if (turn === digest.turn) {
    const text = answers.map(function (answer, number) {
      const last = Math.min(asked[number].end, answer.now) - 1;
      return holds(answer) && answer.text
        ? exact(asked[number].start) + " to " + exact(last) +
          (asked[number].app ? ", with “" + asked[number].app + "” in front" : "") + ":\n" +
          answer.text : "";
    }).filter(Boolean).join("\n");
    digest.of = JSON.stringify(asked);
    digest.text.textContent = text;
    digest.given.hidden = !text;
    lines(digest.says, "p", "hint", asked.length ? untold(answers, text) : []);
  }
}

/* Whether there is anything to tell of a time: a recording, one that was deleted, or a meeting. The
   server's text has the names of several computers also where they have nothing below them. */
function holds(answer) {
  return answer.meetings.length || answer.reading.computers.some(function (one) {
    return one.recorded.length || one.deleted.length;
  });
}

/* Whether a computer records now what of that time has not arrived. */
function comes(answer) {
  return answer.reading.computers.some(function (one) { return one.coming; });
}

/* Why there is no text, where the log of the windows does not reach in one about an application,
   and what the server lacks to read the screens. */
function untold(answers, text) {
  const lacks = answers[0].reading.sentence;
  const without = answers.flatMap(function (answer) {
    return withoutLog(answer.reading.computers);
  });
  return (text || without.length ? without : [[
    !answers[0].reading.computers.length ? nobody()
      : answers.some(holds) ? "What was recorded in that time is not read yet."
        : answers.some(comes) ? "What is recorded now shows here within about ten minutes."
          : "Nothing was recorded in that time."
  ]]).concat(lacks ? [[lacks]] : []);
}

/* Asking */

function askScreens(query) {
  return page.ask("search", { job: page.job().slug }, query);
}

function askMeetings(query) {
  return page.ask("said", { job: page.job().slug }, query);
}

/* How far the screens are read. */
function askFar(query) {
  return page.ask("text", { job: page.job().slug }, query);
}

/* The question that stands in the field. An empty field asks for nothing. */
function asks() {
  const typed = line(parts.field.value).split(" ").filter(Boolean);
  question = typed.length ? typed.map(function (word) {
    return { typed: word, compared: letters(word).join("") };
  }) : null;
  opened = null;
  unpictured();
  parts.lists.forEach(fresh);
  empty(parts.further);
  return question ? Promise.all(parts.lists.map(function (list) {
    return look(list, "newest");
  })) : null;
}

/* Ask for the places of a list, the `newest` ones or the `older` ones behind the last that is
   there. How far the server has read is asked for behind the newest ones, which do not wait for
   it. */
async function look(list, which) {
  if (app && list.kind.apart) {
    told(list);
    return;
  }
  const turn = ++list.turn;
  const older = which === "older";
  const asked = wordsAsked();
  if (older) {
    asked.next = list.next;
  }
  list.waits = which;
  list.trouble.textContent = "";
  if (!older) {
    lines(list.count, "p", "hint", [["Looking."]]);
  }
  let answer;
  try {
    answer = await content(await list.kind.ask(asked));
  } catch (found) {
    if (turn === list.turn) {
      list.waits = null;
      list.trouble.textContent = sentence(found);
      if (!older) {
        empty(list.count);
      }
    }
    return;
  }
  if (turn !== list.turn) {
    return;
  }
  list.waits = null;
  list.far = answer.missing || list.far;
  taken(list, answer);
  if (!older && list.kind.measure) {
    await measured(list, turn);
  }
  await leads();
}

/* What a list was asked for when the view was left. */
function resumed(list) {
  return list.waits === "far" ? measured(list, list.turn).then(leads)
    : list.waits ? look(list, list.waits) : null;
}

/* What a list is asked for its places with. */
function wordsAsked() {
  return Object.assign({ words: sought() }, bounds(), inOne());
}

/* Take over an answer with places, and what it says of the computers where an application is
   chosen. */
function taken(list, answer) {
  list.next = answer.next;
  list.noted = answer.reading ? answer.reading.computers : [];
  added(list, answer.places);
}

/* How far the server has read the screens. Without a beginning it would answer for the last days
   alone, and a search without a stretch is about everything. */
async function reach(list) {
  return content(await list.kind.measure(Object.assign({ start: 0 }, bounds())));
}

/* Ask for that, and say it under a list. */
async function measured(list, turn) {
  let far;
  list.waits = "far";
  try {
    far = await reach(list);
  } catch (found) {
    far = sentence(found);
  }
  if (turn === list.turn) {
    list.waits = null;
    list.far = far;
    told(list);
  }
}

/* The content of an answer. One that breaks off says no more than none. */
function content(answer) {
  return answer.json().catch(function () {
    throw new Trouble("unreachable");
  });
}

/* Who can answer */

/* The words that are looked for, as one text. */
function sought() {
  return question.map(function (word) { return word.typed; }).join(" ");
}

/* Whether they read like a question. Chinese and Japanese put no blanks between words, so there
   the mark at the end alone tells. */
function isQuestion() {
  return Boolean(question) && (question.length > 2 || /[?？؟]$/.test(sought()));
}

/* Whether both lists have their answers, and no place but those that show this page. The words
   stand in its field, so whoever asks the same again finds himself asking. */
function inVain() {
  return parts.lists.every(function (list) {
    return !list.waits && !list.trouble.textContent &&
      list.found.every(function (one) { return one.place.own; });
  });
}

/* Whether a recording of the screens waits of which no picture is read, as far as the server said.
   Where something keeps it from reading, it says that as well, and nothing is waited for. */
function unread() {
  const far = parts.lists[0].far;
  return Boolean(far && far.reading) && !far.reading.sentence && far.computers.some(function (one) {
    return one.waiting;
  });
}

/* Look how far the screens are read by now, and where that is not as far as before, look for the
   words once more, because they can stand in what was read since. On a slow computer some
   recordings wait on every day, so this does not wait for the last of them. All that stands there
   stays until the answer has come, and the line under the lists as long as no place but this page
   itself is found: somebody can be reading it or be on its button. */
async function again(list) {
  const turn = list.turn;
  let far;
  let answer = null;
  try {
    far = await reach(list);
    if (JSON.stringify(far) !== JSON.stringify(list.far)) {
      answer = await content(await list.kind.ask(wordsAsked()));
    }
  } catch (found) {
    /* The next minute asks for both again. */
  }
  if (!answer || turn !== list.turn) {
    return;
  }
  const keyboard = document.activeElement;
  const other = JSON.stringify(answer.places) !== JSON.stringify(list.found.map(function (one) {
    return one.place;
  }));
  if (other) {
    unpictured();
    fresh(list);
  }
  list.far = far;
  taken(list, other ? answer : Object.assign({}, answer, { places: [] }));
  if (!inVain()) {
    empty(parts.further);
  }
  if (!keyboard.isConnected) {
    page.focus(list.found.length ? list.found[0].link : parts.field);
  }
}

/* Where a question was looked for in vain, the line under the lists leads on: to the agent that has
   the job, or else to what was done on a day. It does not wait for recordings that are still to be
   read: the agent has more than the words of the screens, and the day is there in any case. The
   server is asked for the agent only then, and again when the view comes back, because one can have
   come or gone meanwhile. */
async function leads() {
  if (!isQuestion() || !inVain()) {
    return;
  }
  const mine = question;
  let hindered = {};
  if (page.changes()) {
    try {
      hindered = (await content(await page.ask("questions", { job: page.job().slug }))).hindered;
    } catch (found) {
      /* The day is there all the same. */
    }
  }
  /* By now another question can stand there, or a place that was found since (`again`). */
  if (mine === question && inVain()) {
    parts.further.replaceChildren(...(hindered ? toTheDay(hindered) : toTheAgent()));
  }
}

/* The agent is not asked from here, because that takes from the person's plan. */
function toTheAgent() {
  return [make("p", "", ANSWERS), pressed("Ask your agent", function () {
    page.open("ask", wordsOf(), sought());
  })];
}

/* The view of the work, on the day that is searched where one is, and why no agent can be asked,
   where the server says that, with the command that changes it. */
function toTheDay(hindered) {
  const says = make("p", "", ANSWERS + " What was done on a day stands in ");
  const work = make("a", "", "Work");
  const agent = make("div");
  work.href = page.link("work",
    Object.assign(wordsOf(), stretch ? { date: dayOf(stretch.since) } : {}));
  says.append(work, ".");
  commanded(agent, hindered.says ? hindered : null, page.aloud);
  return [says, agent];
}

/* The places */

/* Put further places behind those of a list. The keyboard's place goes to the first of them where
   it was on the button that asked for them, because the button is behind them now. */
function added(list, places) {
  const first = list.found.length;
  const pressed = document.activeElement === list.older;
  places.forEach(function (place) {
    const one = list.kind.place(place);
    list.found.push(one);
    list.places.appendChild(make("li")).appendChild(one.link);
  });
  list.older.hidden = list.next === null;
  told(list);
  if (pressed && list.found.length > first) {
    page.focus(list.found[first].link);
  }
}

/* A place, which is a link to the moment `at` on the timeline. The address keeps the stretch that
   is searched, so that the link of this view leads back to it. `holds` are the elements of what
   stood there or was said, and `more` says how many others there are, each of them a `thing`. */
function placeOf(place, at, holds, more, thing) {
  const one = { place: place, link: make("a", "place"), when: make("span", "when"),
                computer: quoted("computer") };
  one.link.href = page.link("timeline", Object.assign(wordsOf(), { client: place.client, at: at }));
  one.link.addEventListener("click", function () {
    opened = one.link;
  });
  one.link.appendChild(joined(make("div", "words"), [
    joined(make("p", "about"), [one.when, one.computer]), ...holds,
    make("p", "more", more ? more + " more " + thing + (more === 1 ? "" : "s") : "")
  ]));
  return one;
}

/* The lines of a place: `shown` makes each of them out of what the server gave of it. */
function linesOf(all, shown) {
  const list = make("ul", "lines");
  list.append(...all.map(shown));
  return list;
}

/* A place in a meeting, with who said it as the transcript on the timeline names the two sides. The
   link leads to the second in which the first of these turns began, as a press on it does there. */
function inMeeting(place) {
  return placeOf(place, Math.floor(place.at), [linesOf(place.turns, function (said) {
    const who = said.side === "me" ? "me" : "them";
    return joined(make("li", who), [make("span", "who", who), marked(said.text)]);
  })], place.more_turns, "turn");
}

/* A place on a screen, with its picture. The moment is a text that the server wrote: with its
   fraction the timeline shows the picture that was read, and not another one of the same second. */
function onScreen(place) {
  const title = make("p", "title");
  title.appendChild(marked(place.title));
  if (place.own) {
    /* Why it comes last although it can be the newest: it is this page. */
    title.append(" ", make("span", "own", "itself"));
  }
  const one = placeOf(place, place.moment, [title, linesOf(place.lines, function (shown) {
    const item = make("li");
    item.appendChild(marked(shown.text));
    return item;
  })], place.more_lines, "line");
  one.shot = make("span", "shot");
  one.image = make("img");
  /* Whoever does not see the picture has its words beside it. */
  one.image.alt = "";
  one.image.addEventListener("load", function () {
    URL.revokeObjectURL(one.image.src);
  });
  one.image.addEventListener("error", function () {
    URL.revokeObjectURL(one.image.src);
    one.image.removeAttribute("src");
    one.shot.hidden = true;
  });
  one.shot.append(one.image, framed(place));
  one.link.prepend(one.shot);
  pictured.push(one);
  sight.observe(one.link);
  return one;
}

/* The pictures */

/* Frames around the lines of a place: a drawing over the picture, in the measures that the picture
   had when it was recorded. A line is a few pixels high here, so its frame keeps a distance from it
   that does not hide it. It is drawn twice, so that it stands out from any screen. */
function framed(place) {
  const drawing = drawn("svg", "frames", { viewBox: "0 0 " + place.size.join(" "),
                                           "aria-hidden": "true" });
  const around = place.size[0] / 80;
  place.lines.forEach(function (shown) {
    const box = shown.box;
    ["under", "over"].forEach(function (name) {
      drawing.appendChild(drawn("rect", name, {
        x: box[0] - around, y: box[1] - around,
        width: box[2] + 2 * around, height: box[3] + 2 * around
      }));
    });
  });
  return drawing;
}

/* Places have come into sight, or have gone out of it before their pictures were asked for. */
function sighted(seen) {
  seen.forEach(function (entry) {
    waiting = waiting.filter(function (one) { return one.link !== entry.target; });
    waiting.push(...pictured.filter(function (one) {
      return one.link === entry.target && entry.isIntersecting && !one.image.src &&
        !(asked && asked.place === one);
    }));
  });
  return pictures();
}

/* Ask for the picture of the place that has waited the longest, and go on until none waits. Where a
   picture does not come, the words of its place are all that there is of it. */
async function pictures() {
  if (asked || !waiting.length) {
    return;
  }
  const mine = { place: waiting.shift(), ends: new AbortController() };
  const place = mine.place.place;
  let blob = null;
  asked = mine;
  try {
    blob = await (await page.ask("frame", { job: page.job().slug },
      { client: place.client, at: place.moment, width: WIDTH }, mine.ends.signal)).blob();
  } catch (found) {
    /* The next one can come all the same. */
  }
  if (mine === asked) {
    asked = null;
    mine.place.shot.hidden = !blob;
    if (blob) {
      mine.place.image.src = URL.createObjectURL(blob);
    }
    await pictures();
  }
}

/* The places are gone, and nobody waits for their pictures. */
function unpictured() {
  sight.disconnect();
  pictured = [];
  waiting = [];
  if (asked) {
    asked.ends.abort();
    asked = null;
  }
}

/* Write what depends on the clock of the job and on the names of its computers, and the number of
   the places. */
function told(list) {
  list.found.forEach(function (one) {
    put(one.when, fromTo(one.place.from, one.place.to));
    put(one.computer, several() ? nameOf(one.place.client) : "");
  });
  if (question && list.waits !== "newest" && !list.trouble.textContent) {
    lines(list.count, "p", "hint", [app && list.kind.apart ? [list.kind.apart] : counted(list)]);
  }
  lines(list.read, "p", "hint",
    (list.far ? list.kind.far(list.far) : []).concat(withoutLog(list.noted)));
}

/* Whether the job has more than one computer. One that was paired anew has several pairings, and
   the server says which of them stands for all. */
function several() {
  return new Set(people.map(function (one) { return one.computer; })).size > 1;
}

/* What the computer of a pairing is called: by its name, with the identifier where two computers
   share it. */
function nameOf(client) {
  const own = people.filter(function (one) { return one.id === client; })[0];
  if (!own) {
    return client;
  }
  return own.name + (people.some(function (one) {
    return one.name === own.name && one.computer !== own.computer;
  }) ? " (" + client + ")" : "");
}

/* The words */

/* The letters of a text as the server compares them (`jobos.server.notes.compared`): without their
   case, and with an accent and its letter as the one character that stands for both. Every letter
   is made small, great and small again, which brings together what is one letter in two cases, `ß`
   and `SS` among them. The one letter for which that is too much is the `ı` without a dot, which
   would become an `i`. */
function letters(text) {
  return (text.match(LETTER) || []).map(function (letter) {
    return Array.from(letter).map(function (one) {
      return one === "ı" ? one : Array.from(one.toLowerCase().toUpperCase()).map(function (great) {
        return great.toLowerCase();
      }).join("");
    }).join("").normalize("NFC");
  });
}

/* A text that somebody else wrote, with the words marked in it that are looked for. Of a long one
   the part around the first of them is shown, or its beginning where none is marked. */
function marked(text) {
  const holder = quoted("");
  const written = text.match(LETTER) || [];
  const compared = letters(text);
  const whole = compared.join("");
  const within = new Array(written.length).fill(false);
  /* For each character of `whole` the letter that it is of. */
  const its = compared.flatMap(function (letter, number) {
    return new Array(letter.length).fill(number);
  });
  question.forEach(function (word) {
    let at = whole.indexOf(word.compared);
    while (at >= 0) {
      its.slice(at, at + word.compared.length).forEach(function (number) {
        within[number] = true;
      });
      at = whole.indexOf(word.compared, at + 1);
    }
  });
  const first = Math.max(0, Math.min(within.indexOf(true) - PART / 4, written.length - PART));
  written.slice(first, first + PART).forEach(function (letter, number) {
    const at = first + number;
    if (!number || within[at] !== within[at - 1]) {
      holder.appendChild(within[at] ? make("mark", "", "") : document.createTextNode(""));
    }
    holder.lastChild.textContent += letter;
  });
  holder.prepend(first ? "…" : "");
  holder.append(first + PART < written.length ? "…" : "");
  return holder;
}

/* The words of the question in quotation marks, as parts of a sentence (`lines`). */
function named() {
  return question.flatMap(function (word, number, all) {
    const before = !number ? "“" : number + 1 < all.length ? "”, “" : "” and “";
    return [before, { quoted: word.typed }];
  }).concat("”");
}

/* The sentences */

/* How often the words were found, as far as the server was asked. That a question was found nowhere
   is said once it is known whether recordings wait, or the sentence would be another one a moment
   later. */
function counted(list) {
  const number = list.found.length;
  const together = question.length > 1 ? " together" : "";
  const there = (app ? [" with “", { quoted: app }, "” in front"] : []).concat(thatTime());
  if (!number && isQuestion() && !list.far) {
    return ["Looking."];
  }
  if (!number) {
    return [isQuestion() && unread() ? list.kind.yet : list.kind.none, ...named(), together,
      ...there, "."];
  }
  /* The places that show this page stand behind the others, however new they are. */
  const own = list.found.filter(function (one) { return one.place.own; }).length;
  const last = own && own < number ? ", this page last" : "";
  return [...named(), list.kind.some + together + (list.next !== null
    ? " more than " + number + " times" : number === 1 ? " once" : " " + number + " times"),
  ...there, list.next !== null ? ". These are the newest " + number + last + "."
    : number === 1 ? "." : ", the newest first" + last + "."];
}

/* How many meetings have no transcript, and what the server lacks to make one. Those `in_part` are
   among them in the answer: they are searched as far as they are heard, and more of their words are
   to come. A meeting that may still be going on (`far.open`) is searched in the same way, up to its
   moment in `far.open_until`, and has none there while it has no words. A person reads that in the
   middle of a call, and also a minute after it has ended. */
function unheard(far) {
  const job = page.job().slug;
  const said = far.sentence ? [[far.sentence]] : [];
  const part = far.in_part || 0;
  const none = far.without - part;
  if (none) {
    said.push([none + " of " + far.meetings +
      (far.meetings === 1 ? " meeting" : " meetings") + thatTime() +
      (none === 1 ? " has" : " have") + " no transcript. Why: jobos server meetings " + job]);
  }
  if (part) {
    said.push(["Some words of " + part + (part === 1 ? " meeting" : " meetings") + thatTime() +
      " are not there yet, and are searched once they are. What they wait for: " +
      "jobos server meetings " + job]);
  }
  const until = far.open_until || [];
  const silent = far.open - until.length;
  function goOn(count) {
    return (count === 1 ? "A meeting" : count + " meetings") + " of " + job + thatTime() +
      " may still be going on, and ";
  }
  if (until.length) {
    const one = until.length === 1;
    said.push([goOn(until.length) + (one ? "is" : "are") + " searched up to " +
      minute(nearest(until[0])) + (one ? "" : " at least") +
      ". Later words are searched once they are there."]);
  }
  if (silent) {
    said.push([goOn(silent) + "none of " + (silent === 1 ? "its" : "their") +
      " words are there yet. They are searched once they are. What they wait for: " +
      "jobos server meetings " + job]);
  }
  if (!far.open && !far.without) {
    said.push([far.meetings ? "Every meeting" + thatTime() + " has a transcript."
      : "No meetings are found for " + job + (thatTime() || " yet") + "."]);
  }
  return said;
}

/* How far the screens are read, or why nobody can say. */
function howFar(far) {
  if (typeof far === "string") {
    return [[far]];
  }
  const computers = far.computers.map(function (numbers, place) {
    return { name: nameOf(numbers.client), numbers: numbers, its: far.reading.computers[place],
             missing: missing(numbers) };
  }).sort(function (one, other) {
    return one.name.localeCompare(other.name);
  });
  const lacks = far.reading.sentence ? [[far.reading.sentence]] : [];
  if (!computers.length) {
    return lacks.concat([[nobody()]]);
  }
  return lacks.concat(computers.every(function (one) {
    return one.numbers.recordings && !one.missing.length;
  }) ? [["All that was recorded of the screens" + thatTime() + " is read."]]
    : computers.map(farOf));
}

/* Where the log of the windows does not reach over what was recorded, by what the server says of
   the computers where an application is asked for: of each the longest such time, and how many
   others there are. */
function withoutLog(computers) {
  return computers.filter(function (its) {
    return its.unnoted && its.unnoted.length;
  }).map(function (its) {
    const longest = its.unnoted.reduce(function (one, other) {
      return other[1] - other[0] > one[1] - one[0] ? other : one;
    });
    const others = its.unnoted.length - 1;
    return ["Nothing is noted of the windows of ", { quoted: nameOf(its.client) },
            " from " + fromTo(longest[0], longest[1]) + (others ? " and for " + others +
              (others === 1 ? " other time" : " other times") : "") +
            ", so a search in an application finds nothing there."];
  });
}

/* Why there is no computer whose screens could be read. A link can name one of another job. */
function nobody() {
  const job = page.job().slug;
  return stretch && stretch.of.length ? "The link names no computer of " + job + "."
    : "No computer is paired for " + job + " yet. Make a pairing code with: jobos server invite " +
      job;
}

/* What of the recordings of a computer is not read, each kind with its number. */
function missing(numbers) {
  const kinds = [["waiting", "that waits", "that wait"],
                 ["in_part", "that is read in part", "that are read in part"],
                 ["failed", "that could not be read", "that could not be read"],
                 ["passed_over", "that will not be read", "that will not be read"]];
  return kinds.filter(function (kind) {
    return numbers[kind[0]];
  }).map(function (kind, place) {
    const number = numbers[kind[0]];
    return number + (place ? " " : number === 1 ? " recording " : " recordings ") +
      kind[number === 1 ? 1 : 2];
  });
}

function farOf(computer) {
  const name = { quoted: computer.name };
  const its = computer.its;
  const all = computer.missing;
  const said = all.slice(0, -1).join(", ") + (all.length > 1 ? " and " : "") + all.slice(-1);
  if (!computer.numbers.recordings) {
    return its.coming ? ["What ", name, " records now shows here within about ten minutes."]
      : stretch ? ["Nothing was recorded of ", name, thatTime() + "."]
      : ["Nothing is recorded of ", name, " yet."];
  }
  if (its.read_from === null) {
    return ["The screen of ", name, " is not read: " + (its.skipped
      ? "the server's settings leave it out (screen_text.skip_jobs or screen_text.skip_computers)."
      : "there " + (all[0].startsWith("1 ") ? "is " : "are ") + said + ".")];
  }
  return ["The screen of ", name, " is read from " + fromTo(its.read_from, its.read_to) +
    (said ? ", but for " + said : "") + "."];
}
