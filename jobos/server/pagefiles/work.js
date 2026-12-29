/* The view of what a day of a job went to: its pieces of work, each with its length, a sentence and
   its times, then the time that has no name, and what is not counted and why.

   The server cuts the day into stretches and counts the minutes (`jobos.server.work`), and an agent
   or the person gives the names. This file reckons no length of its own but that of the time that
   lies in places of less than five minutes. Each length stands above the times of which it is the
   sum, and each time opens its place in the Timeline, where a person can look at what was counted.

   The day is asked for when the view comes into sight and when another one is chosen, and once in a
   few minutes while it is today. What an agent wrote and what stood on a screen goes into the page
   as text.

   A person corrects all of it here, with a sign-in that may change something. Each change is made
   at once, the day is asked for again behind it, and one line says what was done and takes it
   back. */

import {
  byId, empty, joined, line, make, ordered, pressed, put, quoted, sentence, worded
} from "./common.js";
import { ago, dayOf, longDay, minute, moved, nearDay, startOf } from "./clock.js";

/* How many seconds old the list of today is when it is asked for again. That goes with the question
   of every minute, so it is every five minutes. */
const OLD = 270;

/* Whether the job's agent has the tools that name the work of a day. The view says that it does so
   once it has them. */
const AGENT = false;

/* Who gave a piece of work its title, by the word of the server. Nothing is said of a title that
   the person gave. */
const NAMED = {
  pass: "named by the daily pass", chat: "named by the agent in a chat",
  mcp: "named by an agent over MCP"
};

/* What stands for a stretch of which no words are known, by why that is so. */
const WORDLESS = {
  unread: "recorded, not read yet", failed: "could not be read", none: "no words on the screen"
};

/* Why time counts whole that may have been still: nobody can say of it whether nothing happened. */
const UNSURE = { failed: "were not read", in_part: "were read only in part" };

/* The refusals that the server words for a person, each a whole sentence. */
const REFUSED = ["bad_title", "title_known", "bad_sentence", "not_recorded"];

/* What the entry module gives this view (`init`). */
let page = null;

/* The day that the address names, or null for today. */
let date = null;

/* The answer that is shown, and the moment at which it came. */
let found = null;
let came = 0;

/* What the paired computers are called, by their pairings. */
let names = null;

/* The question that was asked last. The next one ends it. */
let question = new AbortController();

/* What the person has opened, by its identifier: what is typed there, by the names of the fields.
   It stays when the day or the view is left, until it is saved or the person leaves it himself. */
let drafts = null;

/* Whether a change was sent that has no answer yet. And how often a day was chosen: a change whose
   answer comes behind that has nothing more to do here. */
let sending = false;
let turn = 0;

/* The elements that change after the view was made. Null while the view is empty. */
let parts = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  names = new Map();
  drafts = new Map();
  page.minute(heard);
}

export function show(words) {
  return load(startOf(words.date) === null ? null : words.date);
}

/* The view is made anew when it comes into sight again, whether the job and the sign-in go on or
   not. What was typed goes with the job. */
export function leave(over) {
  parts = found = null;
  sending = false;
  if (over) {
    drafts.clear();
  }
  empty(byId("view-work"));
}

/* Asking */

/* Ask for a day, or for today where it is null, and show it. Where no answer comes, the view shows
   no list, because the one that stood there was that of another day. */
async function load(day) {
  date = day;
  turn += 1;
  if (!parts) {
    made();
  }
  empty(parts.done);
  page.note({ date: date });
  const trouble = await asked(date ? { day: date } : {});
  const shown = trouble ? date || dayOf() : found.day;
  if (trouble) {
    found = null;
    [parts.sum, parts.how, parts.unread].forEach(function (one) { put(one, ""); });
    parts.list.hidden = true;
  }
  page.title("Work on " + longDay(shown));
  parts.day.value = shown;
  parts.film.href = page.link("timeline", { day: shown, date: shown });
  page.say(trouble ? sentence(trouble) : "");
}

/* Ask for a day and show the answer. Gives the `Trouble` where none comes, and never ends where
   something else was asked for in the meantime.

   Where the day does not begin when the page's clock says so, the job has another clock by now. The
   page asks for that and shows the view anew then. */
async function asked(query) {
  question.abort();
  question = new AbortController();
  const signal = question.signal;
  try {
    const answer = await (await page.ask("work", { job: page.job().slug }, query, signal)).json();
    if (startOf(answer.day) !== answer.from) {
      await page.renew();
    }
    if (!signal.aborted) {
      found = answer;
      came = ago(0);
      told();
      return null;
    }
  } catch (trouble) {
    if (!signal.aborted) {
      return trouble;
    }
  }
  return new Promise(function () { });
}

/* The answer to the question of every minute has the names of the computers. While today is shown
   and its list has become old, that is asked for again, but not while the person marks something in
   it or has a field open. Where no answer comes to that, the list stays. */
function heard(news) {
  news.clients.forEach(function (one) {
    names.set(one.id, one.name);
  });
  if (!found) {
    return null;
  }
  told();
  return found.until < found.to && ago(came) >= OLD && !busy() ? asked({ day: found.day }) : null;
}

function busy() {
  const marked = window.getSelection();
  return !marked.isCollapsed && parts.list.contains(marked.anchorNode) ||
    Array.from(drafts.keys()).some(byId);
}

/* Changing. A sign-in that only reads has no button for any of it. */

/* Send changes, one after the other, then ask for the day again and say what was done. Each of
   `steps` has the function that does it (`act`) with the `body` of its request, the body that takes
   it `back`, and what it `says` (`worded`). `fields` is the identifier of the fields in which that
   was typed: they go once everything was done, unless they `stay`. The keyboard's place goes to the
   first element of `then` that is there, or of `undone` when it was taken back.

   What the server refuses stays typed, with its reason below it, and what was sent before that is
   done. The day is asked for again in that case too: the list was an old one, or the change was
   made and its answer was lost. */
async function change({ steps, fields, stay, then, undone }) {
  if (sending) {
    return;
  }
  const mine = turn;
  const done = [];
  let refused = null;
  sending = true;
  page.say("");
  while (done.length < steps.length && !refused) {
    try {
      await sent(steps[done.length]);
      done.push(steps[done.length]);
    } catch (trouble) {
      refused = trouble;
    }
  }
  sending = false;
  if (!refused && !stay) {
    drafts.delete(fields);
  }
  if (mine !== turn) {
    return;
  }
  const lost = await asked({ day: found.day });
  if (lost) {
    told();
  }
  if (done.length) {
    did(done, undone);
  }
  if (refused) {
    denied(fields, refusal(refused, steps[done.length].body));
  } else {
    page.say(lost ? sentence(lost) : "");
    page.focus(then.map(byId).find(Boolean) || byId("title"));
  }
}

/* Where a piece has gone in the meantime, a step can have another body `or` for that. */
async function sent(step) {
  try {
    await step.act(step.body);
  } catch (trouble) {
    if (trouble.error !== "no_piece" || !step.or) {
      throw trouble;
    }
    await step.act(step.or);
  }
}

/* The three changes: what is said of a piece, to which one it belongs, and where a time belongs. */
function setting(body) {
  return page.change("workSet", { job: page.job().slug }, body);
}

function joining(body) {
  return page.change("workJoin", { job: page.job().slug }, body);
}

function putting(body) {
  return page.change("workPut", { job: page.job().slug }, body);
}

/* Say what was done, with a button that takes it back, the last step first. The next change takes
   the place of this one, and one that takes another back has no button of its own. */
function did(steps, undone) {
  const back = steps.filter(function (one) { return one.back; }).reverse().map(function (one) {
    return { act: one.act, body: one.back, or: one.or };
  });
  empty(parts.done);
  parts.done.append(joined(make("span"), back.length ? steps.map(function (one) {
    return worded("span", "", one.says);
  }) : [make("span", "", "That is taken back.")]));
  page.aloud(parts.done.textContent);
  if (back.length) {
    parts.done.append(" ", pressed("Undo", function () {
      return change({ steps: back, then: undone });
    }));
  }
}

/* Say why something was not done: below its fields, or where these are gone, in the line of
   status. */
function denied(fields, says) {
  const trouble = byId(fields + "-trouble");
  if (trouble) {
    trouble.textContent = says;
    trouble.scrollIntoView({ block: "nearest" });
  } else {
    page.say(says);
  }
}

/* The day was asked for again by now, and shows which piece is gone. */
function refusal(trouble, body) {
  if (trouble.error === "no_piece") {
    const pieces = choices().map(function (one) { return one.id; });
    return "There is no piece of work " + (body.into && !pieces.includes(body.into) ? body.into
      : body.piece) + " any more.";
  }
  return REFUSED.includes(trouble.error) ? trouble.message : sentence(trouble);
}

/* The pieces to which something can be given: those of the last weeks, the one that was worked on
   last first, and behind them what this day has beside those. */
function choices() {
  const known = new Set(found.known.map(function (one) { return one.id; }));
  return found.known.concat(found.pieces.filter(function (one) { return !known.has(one.id); }));
}

/* The identifiers of the fields of a piece on this day, and of those of a time. */
function ofPiece(id) {
  return "work-" + found.day + "-" + id;
}

function ofTime(from) {
  return "work-time-" + from;
}

/* Leave the fields, whether something was typed or not. */
function close(id) {
  drafts.delete(id);
  told();
  page.focus(byId(id + "-open"));
}

/* Give a time to the piece that has the typed title, or else to a new one. The keyboard's place
   goes on to the next time that can be named. */
function give(id, one) {
  const title = line(drafts.get(id).title || "");
  const same = title.toLowerCase();
  const there = choices().find(function (each) {
    return [each.title].concat(each.joined || []).some(function (name) {
      return line(name).toLowerCase() === same;
    });
  });
  const all = nameable();
  return change({
    fields: id,
    steps: [{
      act: putting,
      body: Object.assign({ times: one.times }, there ? { piece: there.id } : { title: title }),
      back: Object.assign({ times: one.times }, one.back),
      says: [span(one.from, one.to) + " is in ", { quoted: there ? there.title : title }, " now."]
    }],
    then: all.slice(all.indexOf(one.from) + 1).map(function (from) {
      return ofTime(from) + "-open";
    }).concat("work-" + one.from),
    undone: [id + "-open"]
  });
}

/* Save what was typed of a piece. What is as it was is not sent. */
function save(id, one) {
  const typed = drafts.get(id);
  const steps = [];
  function step(name, was, body, says) {
    const now = line(name in typed ? typed[name] : was);
    if (now !== line(was)) {
      steps.push({ act: setting, body: body(now), back: body(was), says: says(now) });
    }
  }
  step("title", one.title, function (text) {
    return { piece: one.id, title: text };
  }, function (text) {
    return [{ quoted: one.title }, " is called ", { quoted: text }, " now."];
  });
  sentences(one).forEach(function (said) {
    step("said-" + said.piece, said.text, function (text) {
      return { piece: said.piece, day: found.day, sentence: text };
    }, function (text) {
      return ["The sentence is " + (text ? "saved." : "taken out.")];
    });
  });
  const place = [id + "-open"];
  return steps.length ? change({ fields: id, steps: steps, then: place, undone: place })
    : close(id);
}

/* Say that a piece is no work, or that it is, on every day. What was typed of it and not saved
   stays. */
function rate(id, one) {
  const place = [id + "-open", id + "-title"];
  return change({
    fields: id,
    stay: Object.keys(drafts.get(id)).some(function (name) { return name !== "into"; }),
    steps: [{
      act: setting,
      body: { piece: one.id, counts: !one.counts },
      back: { piece: one.id, counts: one.counts },
      says: [{ quoted: one.title }, one.counts ? " is no work now, on every day."
        : " is work now, on every day."]
    }],
    then: place, undone: place
  });
}

/* Join a piece to the one that is chosen, on every day. */
function join(id, one) {
  const into = choices().find(function (each) {
    return String(each.id) === drafts.get(id).into;
  });
  if (!into) {
    return denied(id, "No piece is chosen.");
  }
  return change({
    fields: id,
    steps: [{
      act: joining,
      body: { piece: one.id, into: into.id },
      back: { piece: one.id, into: null },
      says: [{ quoted: one.title }, " belongs to ", { quoted: into.title }, " now, on every day."]
    }],
    then: [ofPiece(into.id) + "-open"],
    undone: [id + "-open"]
  });
}

/* Take a stretch out of a piece. What lies in its gaps was not in the piece. A piece goes with its
   last time, so to take that back can need a new one with its title. */
function takeOut(id, one, each) {
  const times = parted(each);
  const place = "work-" + each.from;
  return change({
    fields: id,
    stay: true,
    steps: [{
      act: putting,
      body: { times: times, out: true },
      back: { times: times, piece: one.id },
      or: { times: times, title: one.title },
      says: [span(each.from, each.to) + " is in no piece now."]
    }],
    then: one.stretches.slice(one.stretches.indexOf(each) + 1).map(function (other) {
      return id + "-out-" + other.from;
    }).concat(id + "-title", place),
    undone: [id + "-open", id + "-title", place]
  });
}

/* What the view says */

/* A length in hours and minutes. */
function lasted(minutes) {
  const rest = minutes % 60;
  return minutes < 60 ? minutes + " min"
    : Math.floor(minutes / 60) + " h " + (rest < 10 ? "0" : "") + rest + " min";
}

function counted(count, noun) {
  return count + " " + noun + (count === 1 ? "" : "s");
}

/* From when to when something was. */
function span(from, to) {
  return minute(from) + " to " + minute(to);
}

/* The whole day in one line. The server gives the pieces in the order in which they began. */
function summed() {
  const work = found.pieces.filter(function (one) { return one.counts; });
  const times = work.flatMap(function (one) { return one.stretches; });
  if (times.length) {
    return lasted(found.sums.work) + " of work in " + counted(work.length, "piece") +
      ", between " + minute(times[0].from) +
      " and " + minute(Math.max(...times.map(function (one) { return one.to; })));
  }
  return found.sums.unnamed ? lasted(found.sums.unnamed) + " without a name."
    : "No work on this day.";
}

/* The parts of a stretch that count, as pairs of moments. What lies in its gaps does not. */
function parted(one) {
  const all = [];
  let from = one.from;
  one.gaps.forEach(function (gap) {
    all.push([from, gap[0]]);
    from = gap[1];
  });
  return all.concat([[from, one.to]]).filter(function (part) { return part[0] < part[1]; });
}

/* What is not counted for this reason: between the stretches, and inside of those of which the
   length says so. Each has its computer. */
function uncounted(why) {
  return found.aside.concat(lengths().flatMap(function (one) {
    return one.gaps.map(function (gap) { return gap.concat(one.clients[0]); });
  })).filter(function (one) {
    return one[2] === why;
  }).sort(function (one, other) { return one[0] - other[0]; });
}

/* When the times begin that can be given to a piece, in the order in which the list has them. */
function nameable() {
  return found.unnamed.concat(found.out).map(function (one) { return one.from; })
    .concat(uncounted("still").map(function (one) { return one[0]; }));
}

/* The sentences of a piece for the day, its own among them, and those of the pieces that were
   joined to it. */
function sentences(one) {
  return one.sentences.some(function (said) { return said.piece === one.id; }) ? one.sentences
    : [{ piece: one.id, text: "" }].concat(one.sentences);
}

/* The names of the computers that recorded these stretches, each once. One that is not known yet
   is left out. */
function called(stretches) {
  return Array.from(new Set(stretches.flatMap(function (one) {
    return one.clients;
  }).map(function (client) {
    return names.get(client);
  }))).filter(Boolean);
}

/* Everything of the day that has a length. */
function lengths() {
  return found.pieces.flatMap(function (one) { return one.stretches; })
    .concat(found.unnamed, found.out);
}

/* Showing the answer */

/* A time, as a link that opens the Timeline with it as the chosen stretch. The day of this view
   goes along in the address, for the way back. */
function film(from, to, clients) {
  const link = make("a", "", span(from, to));
  link.id = "work-" + from;
  link.href = page.link("timeline", { day: found.day, clients: clients.join(","), from: from,
                                      to: to, date: found.day });
  return link;
}

/* A stretch: its time, how long it was where that is not to be seen from the time, and on a day of
   several computers which one recorded it. The time of a meeting that has no transcript is about
   right. */
function stretch(one) {
  const about = one.meeting && one.words !== "read";
  const whole = one.minutes * 60 === one.to - one.from;
  const held = make("span", "time");
  held.append(film(one.from, one.to, one.clients), (whole && !about ? ""
    : " (" + (about ? "about " : "") + lasted(one.minutes) + ")"));
  if (called(lengths()).length > 1) {
    called([one]).forEach(function (name, index) {
      held.append(index ? " and " : " on ", quoted("", name));
    });
  }
  return held;
}

/* A heading, with what is said of it behind it, and with a length at the end of its line. */
function headed(name, minutes, about) {
  const heading = make("h2");
  const names = joined(make("div", "names"), about ? [heading, about] : [heading]);
  heading.append(name);
  return joined(make("div", "head"), minutes === null ? [names]
    : [names, make("span", "took", lasted(minutes))]);
}

/* What is open to change something: its fields, the buttons that save them or leave them, and below
   that why the server refused it. */
function opened(id, fields, act) {
  const block = make("div", "change");
  const trouble = make("p", "trouble");
  block.id = id;
  trouble.id = id + "-trouble";
  trouble.setAttribute("role", "alert");
  block.append(...fields, joined(make("p", "controls"), [
    button(id + "-save", "Save", act, "", "button"),
    button(id + "-close", "Leave it", function () { return close(id); })]), trouble);
  return block;
}

/* A button with an identifier, by which the keyboard's place comes back to it when the list is made
   anew. Where many are named alike, `about` is the identifier of what this one is for. */
function button(id, says, act, about, className) {
  const one = pressed(says, act, className);
  one.id = id;
  if (about) {
    one.setAttribute("aria-describedby", about);
  }
  return one;
}

/* The button that opens the fields of a piece or of a time. */
function opener(id, says, about) {
  return button(id + "-open", says, function () {
    drafts.set(id, {});
    told();
    page.focus(byId(id + "-title"));
  }, about);
}

/* A field under its label. What is typed there stays in the draft, and until then it says `value`.
   Enter does the same as Save, but for one that an input method takes and for one that was held
   down when the field was opened. */
function field(id, name, says, input, value, act) {
  const typed = drafts.get(id);
  const label = make("label", "", says);
  input.id = label.htmlFor = id + "-" + name;
  input.autocomplete = "off";
  input.value = name in typed ? typed[name] : value;
  input.addEventListener("input", function () { typed[name] = input.value; });
  input.addEventListener("keydown", function (event) {
    if (act && event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      if (!event.repeat) {
        act();
      }
    }
  });
  return joined(make("div", "field"), [label, input]);
}

function typing(tag) {
  const input = make(tag);
  if (tag === "input") {
    input.type = "text";
  } else {
    input.rows = 2;
  }
  return input;
}

/* Put behind a time the button that asks to which piece it belongs, or the field for that once it
   is open. The field proposes the pieces that there are. `one` has the `times` that are given to
   the piece, and `back` where they are now. */
function asking(row, says, one) {
  const id = ofTime(one.from);
  if (!drafts.has(id)) {
    return page.changes() ? joined(row, [opener(id, says, "work-" + one.from)]) : row;
  }
  const act = function () { return give(id, one); };
  const input = typing("input");
  const holder = field(id, "title", "Piece of work", input, "", act);
  const hint = make("p", "hint", "Choose one, or give a new one a title of two to eight words.");
  const list = make("datalist");
  hint.id = id + "-about";
  list.id = id + "-titles";
  input.setAttribute("aria-describedby", hint.id);
  input.setAttribute("list", list.id);
  choices().forEach(function (each) {
    list.appendChild(make("option")).value = each.title;
  });
  holder.append(hint, list);
  return joined(row, [opened(id, [holder], act)]);
}

/* Everything that can be changed of a piece: its title and its sentences for the day, then what is
   done with one press each. */
function fields(id, one) {
  const act = function () { return save(id, one); };
  const block = opened(id, [field(id, "title", "Title", typing("input"), one.title, act)].concat(
    sentences(one).map(function (said) {
      return field(id, "said-" + said.piece, said.piece === one.id
        ? "What was done on this day, in one sentence" : "What a piece that was joined says of it",
      typing("textarea"), said.text, act);
    })), act);
  const times = make("ul");
  const others = make("select");
  times.append(...one.stretches.map(function (each) {
    return joined(make("li", "loose"), [stretch(each), button(id + "-out-" + each.from, "Take out",
      function () { return takeOut(id, one, each); }, "work-" + each.from)]);
  }));
  [{ id: "", title: "Choose a piece" }].concat(choices()).forEach(function (each) {
    if (each.id !== one.id) {
      others.appendChild(make("option", "", each.title)).value = each.id;
    }
  });
  block.append(times, joined(field(id, "into", "Join to another piece", others, ""),
    [button(id + "-join", "Join", function () { return join(id, one); })]),
  joined(make("p", "controls"), [button(id + "-counts", one.counts ? "This was no work"
    : "This was work", function () { return rate(id, one); })]),
  make("p", "hint", "The sentence and the times are those of this day. The rest holds for every " +
    "day of the piece."));
  return block;
}

/* A piece of work: its title and its length on this day, since when it goes on and who named it,
   the sentences for the day, and its times. */
function piece(one) {
  const id = ofPiece(one.id);
  const name = quoted("", one.title);
  const block = make("li", one.counts ? "piece" : "piece aside");
  const about = make("p", "hint");
  const times = make("p", "times-of");
  name.id = id + "-name";
  about.append(one.before ? "goes on from " : "new");
  if (one.before) {
    const link = make("a", "", nearDay(one.before));
    link.href = page.link("work", { piece: one.id, date: found.day });
    about.append(link);
  }
  about.append(NAMED[one.writer] ? " · " + NAMED[one.writer] : "");
  block.append(headed(name, one.minutes, about));
  if (drafts.has(id)) {
    block.append(fields(id, one));
    return block;
  }
  one.stretches.forEach(function (each, index) {
    times.append(index ? " · " : "", stretch(each));
  });
  block.append(...one.sentences.map(function (said) {
    return joined(make("p", "told"), [quoted("", said.text)]);
  }), joined(make("div", "ended"), page.changes() ? [times, opener(id, "Change", name.id)]
    : [times]));
  return block;
}

/* What keeps the words of this day from being read, by the server's sentence. Words that were read
   before that came up are there. */
function unread() {
  return found.reading.sentence && found.reading.computers.some(function (one) {
    return one.unread.length || one.failed.length;
  }) ? "The words of the screens are not read: " + found.reading.sentence : "";
}

/* What stood on the screen in a stretch that is in no piece, or why that is not known. Where
   nothing reads the words, the view says so once and not here. */
function stood(one) {
  if (one.head) {
    return quoted("", one.head);
  }
  return make("span", "", one.meeting ? "a meeting"
    : one.words === "unread" && unread() ? "" : WORDLESS[one.words] || "");
}

/* A stretch that is in no piece, on a line of its own. */
function loose(one, times, back) {
  return asking(joined(make("li", "loose"), [stretch(one), stood(one)].concat(one.left
    ? make("span", "hint", "the daily pass did not say what this was") : [])), "Name it",
  { from: one.from, to: one.to, times: times, back: back });
}

/* The time that lies in places of less than five minutes. One line opens all of them, and it stays
   open when the list of the day is made anew. */
function crumbs(small) {
  const block = make("details", "crumbs");
  const id = "work-small-" + found.day;
  const times = make("p", "times-of");
  const minutes = small.reduce(function (sum, one) { return sum + (one[1] - one[0]) / 60; }, 0);
  small.forEach(function (one, index) {
    times.append(index ? " · " : "", film(one[0], one[1], [one[2]]));
  });
  block.append(make("summary", "", lasted(minutes) + " in " +
    counted(small.length, "place") + " of less than 5 minutes"), times);
  block.firstChild.id = id;
  block.open = Boolean(byId(id)) && byId(id).parentNode.open;
  return block;
}

/* Which of the stretches without a name count whole although nobody could see whether something
   happened, one sentence for each reason. What is not read yet may still be, and of a day that
   nothing reads the view says so once. */
function unsure() {
  return Object.keys(UNSURE).map(function (words) {
    const those = found.unnamed.filter(function (one) {
      return !one.meeting && one.words === words;
    });
    return those.length ? make("p", "hint", those.map(function (one) {
      return span(one.from, one.to);
    }).join(", ") + (those.length === 1 ? " counts whole, because its words "
      : " count whole, because their words ") + UNSURE[words] + ".") : null;
  }).filter(Boolean);
}

/* The time without a name. */
function nameless() {
  const block = make("li", "rest");
  const list = make("ul");
  list.append(...found.unnamed.map(function (one) {
    return loose(one, one.times.map(function (part) { return part.slice(1); }), { again: true });
  }));
  block.append(headed("Without a name", found.sums.unnamed), list, ...unsure());
  if (found.small.length) {
    block.append(crumbs(found.small));
  }
  if (!found.pieces.length) {
    block.append(make("p", "hint", "Nobody has named this day yet." + (!AGENT ? ""
      : " Your agent does when you ask it, and its daily pass " + (found.naming
        ? "does by itself." : "once you turn that on under Settings."))));
  }
  return block;
}

/* What the person took out of every piece. */
function taken() {
  const block = make("li", "rest aside");
  const list = make("ul");
  list.append(...found.out.map(function (one) {
    return loose(one, parted(one), { out: true });
  }));
  block.append(headed("In no piece", found.sums.out), list,
    make("p", "hint", "This was taken out by hand and is in no sum."));
  return block;
}

/* What is not counted, and why. The time in which nothing happened can be looked at, and can count
   all the same. Of the rest there is nothing to be seen. */
function aside() {
  const still = uncounted("still");
  const gone = [["Not recorded", "not_recorded"], ["Deleted", "deleted"]].map(function (one) {
    return [one[0], uncounted(one[1])];
  }).filter(function (one) { return one[1].length; });
  if (!still.length && !gone.length) {
    return null;
  }
  const block = make("li", "rest aside");
  const list = make("ul");
  list.append(...still.map(function ([from, to, , client]) {
    return asking(joined(make("li", "loose"), [film(from, to, [client]),
                                               make("span", "", "nothing changed on the screen")]),
      "Count it", { from: from, to: to, times: [[from, to]], back: { again: true } });
  }));
  block.append(headed("Not counted", null), list, ...gone.map(function (one) {
    return make("p", "", one[0] + ": " + one[1].map(function (gap) {
      return span(gap[0], gap[1]);
    }).join(", "));
  }));
  return block;
}

/* A day on which nothing was recorded, with the days beside it. None is behind today. */
function nothing() {
  const block = make("li", "none");
  const beside = [moved(found.day, -1)].concat(found.until < found.to ? [] : moved(found.day, 1));
  block.append(make("p", "", "Nothing was recorded on " + longDay(found.day) + "."),
    joined(make("p", "beside"), beside.map(function (day) {
      const link = make("a", "", nearDay(day));
      link.href = page.link("work", { date: day });
      return link;
    })));
  return block;
}

/* What fields are made of beside their own part of the list: which of these are open, and the
   pieces that they propose. */
function drafted(ids) {
  const open = ids.filter(function (id) { return drafts.has(id); });
  return open.length ? [open, choices()] : null;
}

/* What the list has, each block with a name and with what it is made of: the pieces that count, the
   one with the most time first, then those that are no work, and the rest. */
function blocks() {
  const pieces = found.pieces.slice().sort(function (one, other) {
    return Number(other.counts) - Number(one.counts) || other.minutes - one.minutes;
  });
  const computers = called(lengths());
  const list = pieces.map(function (one) {
    return ["piece " + one.id, [one, computers, drafted([ofPiece(one.id)])],
            function () { return piece(one); }];
  });
  if (found.pieces.some(function (one) { return !one.counts; })) {
    list.splice(pieces.findIndex(function (one) { return !one.counts; }), 0,
      ["no work", found.sums.no_work, function () {
        const block = make("li", "rest aside");
        block.append(headed("No work", found.sums.no_work));
        return block;
      }]);
  }
  if (found.sums.unnamed) {
    list.push(["unnamed", [found.unnamed, found.small, found.pieces.length, computers, unread(),
                           drafted(nameable().map(ofTime))], nameless]);
  }
  if (found.out.length) {
    list.push(["out", [found.out, computers, drafted(nameable().map(ofTime))], taken]);
  }
  list.push(["aside", [found.aside, lengths(), drafted(nameable().map(ofTime))], aside]);
  return list;
}

/* Show the answer. A block that is made of the same as before stays the same element, so that
   nobody loses the keyboard's place or what is marked. Where the one with the keyboard's place is
   made anew, that goes to the same time in the new one. */
function told() {
  const place = document.activeElement.id;
  const before = parts.blocks;
  const list = blocks();
  parts.blocks = new Map();
  const made = list.map(function ([name, of, fresh]) {
    const text = JSON.stringify([found.day, of]);
    const old = before.get(name);
    const one = old && old.text === text ? old : { text: text, element: fresh() };
    parts.blocks.set(name, one);
    return one.element;
  }).filter(Boolean);
  const some = made.length > 0;
  put(parts.sum, some ? summed() : "");
  put(parts.how, some ? "Each time opens its place in the Timeline." : "");
  put(parts.unread, some ? unread() : "");
  ordered(parts.list, some ? made : [nothing()]);
  parts.list.hidden = false;
  if (place && byId(place)) {
    byId(place).focus({ preventScroll: true });
  }
}

/* Making the view */

function arrow(sign, says, by) {
  const button = make("button", "", sign);
  button.type = "button";
  button.setAttribute("aria-label", says);
  button.addEventListener("click", function () {
    return load(moved(date || found && found.day || dayOf(), by));
  });
  return button;
}

function made() {
  const label = make("label", "visually-hidden", "Day");
  parts = { day: make("input"), film: make("a", "", "This day in the Timeline"),
            sum: make("p", "said"), how: make("p", "hint"), unread: make("p", "hint"),
            list: make("ol", "worked"), done: make("p"), blocks: new Map() };
  parts.day.type = "date";
  parts.day.required = true;
  parts.day.id = label.htmlFor = "work-day";
  parts.day.addEventListener("change", function () {
    return startOf(parts.day.value) === null ? null : load(parts.day.value);
  });
  parts.done.id = "work-done";
  /* A screen reader reads the line out when another day is chosen. */
  parts.sum.setAttribute("role", "status");
  byId("view-work").append(joined(make("p", "days"), [arrow("\u2190", "The day before", -1), label,
    parts.day, arrow("\u2192", "The day after", 1), parts.film]), parts.sum, parts.how,
    parts.unread, parts.list, parts.done);
}
