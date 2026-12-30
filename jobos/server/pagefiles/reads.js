/* The view of what agents have read of a job: a line for each answer in which the server gave one
   of them something, the newest first, under the day on which it was. Each has the time, the agent
   by the name that it gives itself, and what it was given, with a link to that time in the film.

   The server keeps the lines and says each in a sentence (`jobos.server.reads`). It leaves the time
   out of the sentence, because a day and an hour are written by the job's clock in the reader's
   language. A line has nothing of what was read, and of a search only that there was one and over
   which days.

   The person asks one of two questions: what was read in a period, or what was read of a day, on
   whichever day that was. The view asks the server when it is opened and when something is chosen,
   and changes nothing by itself while somebody reads in it.

   `jobos server reads` prints the same lines. The sentences that both have stand here in the words
   of the command (`jobos.server.reads_cli`). */

import { byId, empty, joined, make, pressed, put, quoted, sentence } from "./common.js";
import { dayOf, fromTo, longDay, minute, moved, span, startOf, when } from "./clock.js";

/* The periods to choose from: how many days up to today each has, and what its button says. The
   last one is as long as a line is kept. The view opens on the one that has `USUAL` days. */
const PERIODS = [
  { days: 1, says: "Today" }, { days: 7, says: "7 days" }, { days: 30, says: "30 days" },
  { days: 366, says: "A year" }
];
const USUAL = 7;

/* What the list is not. This is the first sentence of the view. */
const NO_FENCE = "This is a record and no fence: an agent that can use a terminal can read the " +
  "files of JobOS itself, and that leaves no line.";

/* What the server calls a program that asks and does not say who it is, and what stands under a
   list that has one in it. */
const UNNAMED = "a program that gives no name";
const WHO = "After an update of JobOS, Hermes stands here by its own name from its next start " +
  "on; until then its readings are among those of a program that gives no name. A script of " +
  "yours gives no name either.";

/* What the person is asked before the list goes. */
const SURE = "Every line goes, also those of other days. Nothing else is deleted, and what " +
  "agents read from now on is listed again.";

/* What the entry module gives this view (`init`). */
let page = null;

/* How many days are shown, and the day of which it is asked what was read, or null. */
let days = USUAL;
let about = null;

/* The question that was asked last. The next one ends it. */
let question = new AbortController();

/* The elements of the view. Null while the view is empty. */
let parts = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
}

/* A word is a text where it was read from the address, and a number where this view wrote it. */
export function show(words) {
  const named = PERIODS.filter(function (one) {
    return String(one.days) === String(words.within);
  })[0];
  return load(named ? named.days : USUAL, words.about);
}

/* Nothing stays, whether the job and the sign-in go on or not. */
export function leave(over) {
  question.abort();
  parts = null;
  empty(byId("view-reads"));
}

/* What is asked for, as it stands in the address. */
function chosen() {
  return { within: days === USUAL ? null : days, about: about };
}

/* Asking */

/* Whether a text names a day of which something can have been read: one that is not still to come
   and that has hours, behind the first second of 1970. */
function past(day) {
  return startOf(day) > 0 && day <= dayOf() && startOf(day) < startOf(moved(day, 1));
}

/* The last days up to today, the oldest first. One that the clock passes over is none of them. */
function lastDays(number) {
  const today = dayOf();
  return Array.from({ length: number }, function (_, index) {
    return moved(today, index + 1 - number);
  }).filter(function (day) {
    return startOf(day) < startOf(moved(day, 1));
  });
}

/* Ask what was read in a period of so many days and show it, or what was read of `day` in the whole
   time that a line is kept. No period is pressed while a day is asked for, and a button leads back
   to the one before it. An answer that comes once something else was asked for shows nothing. */
async function load(number, day) {
  days = number;
  about = past(day) ? day : null;
  if (!parts) {
    made();
  }
  const periods = parts.periods;
  PERIODS.forEach(function (one, index) {
    periods[index].setAttribute("aria-pressed", String(!about && one.days === days));
  });
  if (!about && document.activeElement === parts.back) {
    periods[PERIODS.findIndex(function (one) { return one.days === days; })].focus();
  }
  parts.back.hidden = !about;
  parts.back.textContent = "Back to " + PERIODS.filter(function (one) {
    return one.days === days;
  })[0].says.toLowerCase();
  if (parts.day.value !== (about || "")) {
    parts.day.value = about || "";
  }
  parts.day.max = dayOf();
  page.note(chosen());
  const all = lastDays(about ? PERIODS[PERIODS.length - 1].days : days);
  const edges = all.map(function (one) { return startOf(one); }).concat(startOf(moved(dayOf(), 1)));
  const asked = { edges: edges.join(",") };
  if (about) {
    Object.assign(asked, { first: startOf(about), last: startOf(moved(about, 1)) });
  }
  question.abort();
  question = new AbortController();
  const signal = question.signal;
  let found;
  try {
    found = await (await page.ask("reads", { job: page.job().slug }, asked, signal)).json();
  } catch (trouble) {
    if (!signal.aborted) {
      parts.shown.hidden = true;
      page.say(sentence(trouble));
    }
    return;
  }
  if (!signal.aborted) {
    page.say("");
    told(found, all);
  }
}

/* Remove every line of the job. A reason that is there from the last try goes first, because a
   screen reader says the same words again only then. */
async function clear() {
  parts.trouble.textContent = "";
  try {
    await page.change("clear", { job: page.job().slug }, {});
  } catch (trouble) {
    parts.trouble.textContent = sentence(trouble);
    return;
  }
  page.aloud("The list is cleared.");
  await load(days, about);
}

/* What the view says */

/* The time of a line as it stands in its sentence. A time of `day` is told without that day, which
   the person has before them. Whole days are told as days, and so is the time of a search. */
function timeOf(one, day) {
  if (one.form === "moment" || one.form === "start") {
    return dayOf(one.first) === day ? minute(one.first) : when(one.first);
  }
  const ends = dayOf(one.last - 1);
  if (one.first === null) {
    return "every day up to " + spanned(ends, ends);
  }
  const begins = dayOf(one.first);
  if (one.form === "days" || whole(one)) {
    return spanned(begins, ends);
  }
  if (begins !== day || dayOf(one.last) !== day) {
    return fromTo(one.first, one.last);
  }
  const both = [minute(one.first), minute(one.last)];
  return both[0] === both[1] ? both[0] : both.join(" to ");
}

/* The days from one to another. They have their year where it is not the one that runs. */
function spanned(first, last) {
  if (first.slice(0, 4) === dayOf().slice(0, 4)) {
    return span(first, last);
  }
  return first === last ? longDay(first) : longDay(first) + " to " + longDay(last);
}

/* Whether the time of a line is made of whole days. */
function whole(one) {
  return one.first === startOf(dayOf(one.first)) &&
    one.last === startOf(moved(dayOf(one.last - 1), 1));
}

/* The address at which the timeline shows the film of a line: the moment, the stretch, or the day.
   Null for a line of several days, or of all days up to one. A stretch without a computer, as of
   pictures of two, has its first moment alone. What is chosen here stays in the address, as it does
   in the links of the row, for the way back. */
function filmed(one) {
  if (one.first === null) {
    return null;
  }
  const words = chosen();
  if (one.form === "days" || one.form === "span" && whole(one)) {
    const day = dayOf(one.first);
    return dayOf(one.last - 1) === day
      ? page.link("timeline", Object.assign(words, { day: day })) : null;
  }
  Object.assign(words, { client: one.client, at: one.first });
  if (one.form === "span" && one.client) {
    Object.assign(words, { from: Math.floor(one.first), to: Math.ceil(one.last),
                           clients: one.client });
  }
  return page.link("timeline", words);
}

/* A line: when it was, which agent, and what. */
function lineOf(one, day) {
  const [before, after] = one.said.split("{}");
  const said = make("span", "said-of");
  said.append(quoted("who", one.agent), ": " + before);
  if (after !== undefined) {
    const time = timeOf(one, day);
    const address = filmed(one);
    if (address) {
      const link = make("a", "", time);
      link.href = address;
      said.append(link, after);
    } else {
      said.append(time + after);
    }
  }
  return joined(make("li"), [make("span", "at", minute(one.at)), said]);
}

/* What each agent read in a day or in all of it, a line for each. */
function sums(agents) {
  const list = make("ul", "readers");
  agents.forEach(function (one) {
    const item = list.appendChild(make("li"));
    item.append(quoted("who", one.agent), ": " + one.said);
  });
  return list;
}

/* The lines of a day under its heading and its sums. */
function dayOfLines(one) {
  const day = dayOf(one.from);
  const item = make("li");
  item.append(make("h3", "", (about ? "Read on " : "") + longDay(day)), sums(one.agents));
  const list = item.appendChild(make("ol", "lines"));
  one.lines.forEach(function (each) {
    list.appendChild(lineOf(each, about || day));
  });
  if (one.left_out) {
    item.append(make("p", "hint", "and before them " +
      String(one.left_out).replace(/\B(?=(\d{3})+$)/g, ",") + " more, which are left out here"));
  }
  return item;
}

/* Show the answer. `all` are the days that were asked for. The view is written anew, because only
   a person who chose something has asked for it. */
function told(found, all) {
  const job = page.job().slug;
  const several = found.days.length > 1;
  put(parts.head, about ? "Read of " + longDay(about) : span(all[0], all[all.length - 1]));
  empty(parts.all);
  if (several) {
    parts.all.appendChild(sums(found.agents));
  }
  /* The list can have begun later or been cleared, so it does not say that nothing was read. */
  put(parts.none, found.days.length ? "" : "The list has nothing that an agent read of " +
    (about ? longDay(about) + " from " + job + "." : job + " in this time."));
  empty(parts.list);
  found.days.forEach(function (one) {
    parts.list.appendChild(dayOfLines(one));
  });
  put(parts.who, found.agents.some(function (one) { return one.agent === UNNAMED; }) ? WHO : "");
  put(parts.since, found.since === null
    ? "The list is empty: nothing was read since JobOS began to keep it, or it was cleared."
    : "The list begins on " + longDay(dayOf(found.since)) +
      ": what was read before that is not in it. A line goes from it after a year.");
  /* A page whose sign-in only reads has no such button at all, not even a hidden one. */
  if (page.changes() && found.since !== null) {
    parts.shown.appendChild(parts.clearing);
  } else {
    parts.clearing.remove();
  }
  settled(true);
  parts.shown.hidden = false;
}

/* Making the view */

/* Show the button that asks whether the list is to go, or without `done` the question. Why the list
   could not be cleared before is told no longer. */
function settled(done) {
  parts.asked.hidden = done;
  parts.clear.hidden = !done;
  parts.trouble.textContent = "";
}

function made() {
  const controls = make("p", "days");
  const day = make("input");
  const label = make("label", "", "What was read of");
  parts = {
    head: make("h2"), all: make("div"), none: make("p", "none"), list: make("ol", "readings"),
    who: make("p", "hint"), since: make("p", "hint"), shown: make("div"), day: day,
    clearing: make("div", "clearing"), asked: make("div", "asked"), trouble: make("p", "trouble"),
    back: make("button", "", "")
  };
  parts.periods = PERIODS.map(function (one) {
    const button = make("button", "", one.says);
    button.type = "button";
    button.addEventListener("click", function () { load(one.days, null); });
    return button;
  });
  day.type = "date";
  day.id = "read-of";
  label.htmlFor = day.id;
  /* A browser says that a date was changed while its year is still being typed, and a year such as
     202 is passed over. A field that was emptied leads back to the period. */
  day.addEventListener("change", function () {
    if (!day.value || past(day.value)) {
      load(days, day.value || null);
    } else if (day.value > dayOf()) {
      page.say(longDay(day.value) + " is still to come.");
    }
  });
  parts.back.type = "button";
  parts.back.addEventListener("click", function () { load(days, null); });
  joined(controls, parts.periods.concat(label, day, parts.back));
  parts.trouble.setAttribute("role", "alert");
  parts.clear = pressed("Clear the list", function () {
    settled(false);
    parts.keep.focus();
  });
  parts.keep = pressed("Keep it", function () {
    settled(true);
    parts.clear.focus();
  });
  /* Neither of the two is a dark button, because the one takes something away. */
  parts.asked.append(make("p", "", SURE), joined(make("p", "controls"), [
    pressed("Clear it", clear), parts.keep]));
  parts.clearing.append(parts.clear, parts.asked, parts.trouble);
  parts.shown.append(parts.head, parts.all, parts.none, parts.list, parts.who, parts.since);
  parts.shown.hidden = parts.back.hidden = true;
  byId("view-reads").append(make("p", "hint", NO_FENCE), controls, parts.shown);
}
