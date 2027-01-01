/* The view of what the models of the job's agent took: how many requests the agent made in a period
   and how many tokens these took, day by day or on one day hour by hour, what they were for, which
   models they went to, and why one of them got no answer.

   The server has a row for each request and sums the rows between the moments that it is asked for
   (`jobos.server.usage`). Which moments these are the page's clock says, because a day is one of
   the job's clock and can have 23 or 25 hours. The view asks when it is opened, when a period or a
   day is chosen, and a few times more while the server has not taken in every request yet. It does
   not ask once a minute.

   `jobos server usage` prints the same sums. What a part of the agent is called and what it is for,
   and why a request got no answer, the server says in its answer. The other sentences that the view
   and the command both have stand here in the words of the command and in its order
   (`jobos.server.usage_cli`), with their days as this page writes a day.

   These are tokens and no money. No provider tells JobOS what a request takes from a plan, so
   nothing here says it. */

import { commands } from "./agent.js";
import { byId, commanded, drawn, empty, joined, lines, make, ordered, put, quoted,
         sentence } from "./common.js";
import { barDay, dayOf, hour, hours, longDay, minute, moved, nearDay, span,
         startOf } from "./clock.js";

/* The periods to choose from: how many days up to today each has, and what its button says. The
   view opens on the one that has `USUAL` days, and the address names every other one. */
const PERIODS = [
  { days: 1, says: "Today" }, { days: 7, says: "7 days" }, { days: 30, says: "30 days" },
  { days: 90, says: "90 days" }
];
const USUAL = 7;

/* The words for what a request was for that have a fill of their own in the chart (`usage.css`).
   Every other word, which a later plugin can write, has an outline alone. */
const FILLED = ["chats", "daily_pass", "meetings", "replies", "scheduled", "sorting", "autopilot"];

/* How many of its parts a bar says, the largest ones. */
const SAID = 4;

/* How many of the tasks that the agent worked are named with what they took, the largest ones. */
const WORKED = 10;

/* What the line under the chart says while no bar has the pointer or the keyboard's place, and what
   it says besides where the bars are days. */
const HOW = "Point at a bar, or go to it with the keyboard, to read here what was taken then.";
const OPENS = " Press a day to see its hours.";

/* The keys that lead from a bar to the one behind it or before it, as they do on the timeline. */
const WAYS = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 };

/* How often the view asks again while requests wait, and how many milliseconds it lets pass before
   each time. */
const TIMES = 5;
const PAUSE = 2000;

const ALONE = "Press one to have it alone in the chart and in the table, and once more for all.";

/* The columns of the table of the models: what each is called and which sum it holds. */
const SUMS = [["Requests", "requests"], ["New input", "new"], ["Cached input", "cached"],
              ["Output", "output"]];

/* The first sentences of how this is counted. */
const TOKENS = "These are tokens, not money: a provider says to no one what a request takes from " +
  "a plan. Input that came from the provider's cache is counted apart. ";
const ELSEWHERE = "; an agent that reaches JobOS through jobos mcp asks its model by itself and " +
  "is not in here.";

/* What the entry module gives this view (`init`). */
let page = null;

/* How many days are shown, and the one day of which the hours are shown in their place, or null. */
let days = USUAL;
let on = null;

/* The word for what a request was for that is alone in the chart and in the table, or null for all.
   It stays with another period or day. Where nothing was asked for it then, all are shown. */
let what = null;

/* The answer that is shown, with what it was asked for (`daysOf`). */
let last = null;

/* The question that was asked last, with those that repeat it. The next one ends it. */
let question = new AbortController();

/* The elements of the view, which are filled with each answer. Null while the view is empty. */
let parts = null;

/* The bar under the pointer, and the one that has the keyboard's place. */
let pointed = null;
let focused = null;

/* What the line under the chart says without either, and the bar that the Tab key leads to. */
let how = HOW;
let stop = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
}

/* A word is a text where it was read from the address, and a number where this view wrote it. */
export function show(words) {
  const named = PERIODS.filter(function (one) {
    return String(one.days) === String(words.days);
  })[0];
  what = words.what;
  return load(named ? named.days : USUAL, words.on);
}

/* Nothing stays, whether the job and the sign-in go on or not. */
export function leave(over) {
  question.abort();
  parts = last = null;
  empty(byId("view-usage"));
}

/* Asking */

/* Whether a text names a day whose hours can be shown: one that is not still to come, that has
   hours, and that lies behind the first second of 1970, before which the server knows no
   moment. */
function past(day) {
  return startOf(day) > 0 && day <= dayOf() && startOf(day) < startOf(moved(day, 1));
}

/* What is asked for and shown: the bars in the order of time, each with its first moment, what it
   is called and what stands under it, the moment at which the last one ends, and how a sentence
   says when all of it was.

   For a period these are its days, of which today is the last. A day that the clock passes over
   has no moment and is none of them. Under seven bars there is room for each day, and under more
   for every seventh, counted from today. In a narrow window some of these give way (`gives`):
   every second one of 90 days, and the first, which has not the room of seven bars. */
function daysOf() {
  const today = dayOf();
  const all = Array.from({ length: days }, function (_, index) {
    return moved(today, index + 1 - days);
  }).filter(function (day) {
    return startOf(day) < startOf(moved(day, 1));
  });
  return {
    bars: all.map(function (day, index) {
      const before = all.length - 1 - index;
      return { day: day, start: startOf(day), called: nearDay(day),
               under: all.length > 7 && before % 7 ? "" : barDay(day),
               gives: all.length > 7 && (index < 6 || all.length > 30 && before % 14 > 0) };
    }),
    end: startOf(moved(today, 1)),
    when: ", " + span(all[0], today)
  };
}

/* For one day these are its hours, as many as the clock has on it and called as the clock calls
   them. Every third has its number under it, and one that comes twice has it once. */
function hoursOf(day) {
  return {
    bars: hours(day).map(function (one, index, all) {
      const number = parseInt(one.name, 10);
      const again = index && parseInt(all[index - 1].name, 10) === number;
      return { day: null, start: one.start, called: one.label,
               under: number % 3 || again ? "" : hour(one.start), gives: false };
    }),
    end: startOf(moved(day, 1)),
    when: " on " + longDay(day)
  };
}

/* Write into the address what is chosen. The usual period needs no word there. */
function noted() {
  page.note({ days: days === USUAL ? null : days, on: on, what: what });
}

/* The button of the period that is chosen. */
function period() {
  return parts.periods[PERIODS.findIndex(function (one) { return one.days === days; })];
}

/* The answer to what `shown` has. `signal` ends the question. */
async function answer(shown, signal) {
  const edges = shown.bars.map(function (bar) { return bar.start; }).concat(shown.end);
  return (await page.ask("usage", { job: page.job().slug }, { edges: edges.join(",") },
    signal)).json();
}

/* Ask for a period of so many days and show it, or for one day by its hours in its place. Where no
   answer comes, the view shows neither: what stood there was of another time. An answer that comes
   once something else was asked for shows nothing.

   No period is pressed while one day is shown, and a button leads back to the one that the day was
   opened from. The keyboard's place goes to it with the day. When the period comes back, the place
   goes on to the bar of that day, unless the person has gone elsewhere by then. */
async function load(chosen, day) {
  const before = on;
  days = chosen;
  on = past(day) && !(days === 1 && day === dayOf()) ? day : null;
  if (!parts) {
    made();
  }
  parts.periods.forEach(function (button, index) {
    button.setAttribute("aria-pressed", String(!on && PERIODS[index].days === days));
  });
  if (on) {
    parts.back.textContent = "Back to " + lowered(period().textContent);
    parts.back.hidden = false;
  }
  noted();
  const shown = on || days === 1 ? hoursOf(on || dayOf()) : daysOf();
  question.abort();
  question = new AbortController();
  const signal = question.signal;
  let found;
  try {
    found = await answer(shown, signal);
  } catch (trouble) {
    if (!signal.aborted) {
      parts.shown.hidden = true;
      put(parts.sums, "");
      page.say(sentence(trouble));
      returned(-1);
    }
    return;
  }
  if (signal.aborted) {
    return;
  }
  page.say("");
  told(found, shown);
  returned(parts.chart.hidden ? -1 : shown.bars.findIndex(function (bar) {
    return bar.day === before;
  }));
  again(shown, signal, TIMES);
}

/* Ask the same again after a pause, so many times at most, while the server has lines of requests
   that it has not taken in. Where no answer comes to that, what is shown stays, because it is of
   the same time. */
function again(shown, signal, times) {
  if (!last.found.waiting || !times) {
    return;
  }
  setTimeout(async function () {
    if (signal.aborted) {
      return;
    }
    const found = await answer(shown, signal).catch(function () { return null; });
    if (signal.aborted) {
      return;
    }
    if (found) {
      told(found, shown);
    }
    again(shown, signal, times - 1);
  }, PAUSE);
}

/* The button that leads back goes once a period is shown. Where it has the keyboard's place, that
   goes to the bar of this number, or to the button of the period where there is no such bar. */
function returned(index) {
  if (!on) {
    if (document.activeElement === parts.back) {
      (index >= 0 ? parts.bars.children[index].firstChild : period()).focus();
    }
    parts.back.hidden = true;
  }
}

/* Numbers and days */

/* A number with its thousands apart, and with a + behind it where it is too low. */
function number(count, low) {
  return String(count).replace(/\B(?=(\d{3})+$)/g, ",") + (low ? "+" : "");
}

function counted(count, noun) {
  return number(count) + " " + noun + (count === 1 ? "" : "s");
}

/* The new input and the output of some requests together, which is what the view compares, and
   whether one of the requests came back without its share of them. */
function amount(sums) {
  return sums.new + sums.output;
}

function lacks(sums) {
  return sums.missing.new + sums.missing.output > 0;
}

/* The same in words. */
function tokens(sums) {
  return number(amount(sums), lacks(sums)) +
    (amount(sums) === 1 && !lacks(sums) ? " token" : " tokens");
}

/* The day of a moment. It has its year, because a request is kept for more than one. */
function dated(moment) {
  return longDay(dayOf(moment));
}

function timed(moment) {
  return dated(moment) + " at " + minute(moment);
}

/* What the view says. A sentence is a list of texts, as `lines` takes it. */

/* The sums of the period in one line. `when` says what the period is. */
function summed(all, when) {
  const cached = all.cached || all.missing.cached
    ? " " + number(all.cached, all.missing.cached > 0) + (all.cached === 1 ? " more was" :
      " more were") + " read again from the provider's cache." : "";
  return tokens(all) + " of new input and output in " + counted(all.requests, "request") + when +
    "." + cached;
}

/* The name of a part as it stands within a sentence. */
function lowered(name) {
  return name.charAt(0).toLowerCase() + name.slice(1);
}

function within(entry) {
  return { quoted: lowered(entry.name) };
}

/* The requests that Hermes made beside those of a chat or of a run, by the names that it gives
   them. */
function beside(entry) {
  const tasks = Object.entries(entry.tasks);
  const count = tasks.reduce(function (sum, one) { return sum + one[1].requests; }, 0);
  return [number(count) + " of the requests of ", within(entry),
          (count === 1 ? " was a side request" : " were side requests") + " of Hermes: "].concat(
    tasks.flatMap(function (one, index) {
      return [index ? ", " : "", { quoted: one[0] }, " " + number(one[1].requests) +
              (one[1].failed ? " (" + number(one[1].failed) + " got no answer)" : "")];
    }), ".");
}

/* What the tasks took that the agent worked, by their numbers. */
function worked(found) {
  return ["What the autopilot took of new input and output: " +
    found.slice(0, WORKED).map(function (one) {
      return "task " + one.task + " " +
        number(one.new + one.output, one.missing.new + one.missing.output > 0);
    }).join(", ") +
    (found.length > WORKED ? ", and " + number(found.length - WORKED) + " more" : "") + "."];
}

/* The other requests that got no answer, and where the server knows it what changes that. `failed`
   counts the side requests as well, whose number stands in the sentence before. */
function unanswered(entry) {
  const count = entry.failure.number;
  return [(entry.failed > count ? "Of the other requests, " + number(count)
    : counted(count, "request")) + " got no answer. " + (count === 1 ? "It" : "The last") +
    " was in ", within(entry), " on " + timed(entry.failure.at) + ": " + entry.failure.said + "."
  ].concat(entry.failure.then ? commands(" " + entry.failure.then) : []);
}

/* What is said under the name of a part that has requests in the period. */
function about(entry) {
  return [[entry.does], ["Last used on " + timed(entry.last) + "."],
          Object.keys(entry.tasks).length ? beside(entry) : [],
          (entry.worked || []).length ? worked(entry.worked) : [],
          entry.failure ? unanswered(entry) : []].filter(function (one) { return one.length; });
}

/* The sentences that are of all jobs together: for the requests that could be told to no job and
   for those that were not counted, each only where there were such. */
function ofAllJobs(found) {
  const untold = found.unattributed;
  const dropped = found.dropped;
  const said = [];
  if (untold.number) {
    said.push([counted(untold.number, "request") + " of this computer's Hermes could not be told " +
      "to a job, and " + (untold.number === 1 ? "is in no job's sums. It was on " :
      "are in no job's sums. The last was on ") + dated(untold.last) + "."]);
  }
  if (dropped.number) {
    said.push(["At least " + counted(dropped.number, "request") + (dropped.number === 1 ?
      " was not counted, on " : " were not counted, the last on ") + dated(dropped.last) +
      ": the server was stopped and too many waited, or the disk took no more."]);
  }
  return said;
}

/* What the server has not taken in yet. It knows whose request a line is only once it has read the
   line, so this number is of all jobs. */
function waits(number) {
  return number ? counted(number, "more request") + ", of all jobs, " +
    (number === 1 ? "is" : "are") + " not in here yet." : "";
}

/* How this is counted. */
function counting(found) {
  const some = found.all.incomplete;
  return [[TOKENS + "Counted since " + dated(found.since) + ELSEWHERE]].concat(some ? [[
    (some === 1 ? "1 request came back without all of its counts. What it gave"
      : number(some) + " requests came back without all of their counts. What they gave") +
    " is in the sums, and a + marks each sum that is too low by the rest."]] : [],
    ofAllJobs(found));
}

/* Showing the answer */

/* The parts of the agent that asked for something. */
function busy(found) {
  return found.what.filter(function (entry) { return entry.requests; });
}

/* Whatever stands there already is left alone, and what is written anew stays the same element, so
   that an answer to the same question takes the keyboard's place from nobody. */
function told(found, shown) {
  const nothing = found.since === null;
  const used = busy(found);
  const idle = nothing ? [] : found.what.filter(function (entry) { return !entry.requests; });
  last = { found: found, shown: shown };
  put(parts.sums, used.length ? summed(found.all, shown.when) : "");
  /* No other agent than a Hermes agent leaves anything to count. */
  const has = Boolean(found.agent) && found.agent.has === "hermes";
  parts.begin.hidden = !nothing || has;
  commanded(parts.begin, parts.begin.hidden ? null : uncounted(found.agent), page.aloud);
  put(parts.unasked, nothing && has ? "Nothing was asked of a model through the agent of " +
    page.job().slug + " yet. JobOS counts what it asks, from the next start of Hermes after it " +
    "was given the job." : "");
  lines(parts.untold, "p", "hint", nothing ? ofAllJobs(found) : []);
  put(parts.still, nothing || used.length ? "" : "No request in this period. The last was on " +
    dated(Math.max(...idle.map(function (entry) { return entry.last; }))) + ".");
  put(parts.waits, waits(found.waiting));
  parts.chart.hidden = parts.models.hidden = parts.alone.hidden = !used.length;
  parts.what.hidden = parts.how.hidden = nothing;
  filled(parts.used, used, about);
  filled(parts.idle, idle, function (entry) {
    return [[entry.does], [entry.last === null ? "Not used yet."
      : "Last used on " + dated(entry.last) + "."]];
  });
  parts.unused.hidden = !idle.length;
  lines(parts.counting, "p", "hint", nothing ? [] : counting(found));
  narrowed();
  parts.shown.hidden = false;
}

/* Draw the chart and fill the table, for all parts of the agent or for the one that is chosen. */
function narrowed() {
  const found = last.found;
  const used = busy(found);
  const alone = used.filter(function (entry) { return entry.what === what; });
  const seen = alone.length ? alone : used;
  Array.from(parts.used.list.children).forEach(function (item, index) {
    item.firstChild.setAttribute("aria-pressed", String(used[index] === alone[0]));
  });
  drawBars(last.shown.bars, found.bars.map(function (bar) {
    return seen.filter(function (entry) { return bar.what[entry.what]; }).map(function (entry) {
      return Object.assign({ word: entry.what, name: entry.name }, bar.what[entry.what]);
    });
  }));
  tabled(alone.length ? alone[0].models : found.all.models);
}

/* The rows of the table. What a provider and a model are called Hermes says, or leaves out. */
function tabled(models) {
  empty(parts.rows);
  models.forEach(function (one) {
    const row = parts.rows.appendChild(make("tr"));
    const named = make("th");
    named.scope = "row";
    named.appendChild(quoted("", one.model || "not named"));
    row.appendChild(make("td")).appendChild(quoted("", one.provider || "not named"));
    row.appendChild(named);
    SUMS.forEach(function (column) {
      row.appendChild(make("td", "count", number(one[column[1]], one.missing[column[1]] > 0)));
    });
  });
}

/* The chart */

/* The requests of a bar together: their tokens, whether these are too low, and their number. */
function together(held) {
  return held.reduce(function (sum, part) {
    return { tokens: sum.tokens + amount(part), low: sum.low || lacks(part),
             requests: sum.requests + part.requests };
  }, { tokens: 0, low: false, requests: 0 });
}

function atLeast(count, low) {
  return (low ? "at least " : "") + number(count);
}

/* What a bar says: when it was, its tokens and its requests, and its largest parts by their
   names. */
function spoken(called, held) {
  const all = together(held);
  if (!all.requests) {
    return called + ": no request.";
  }
  const largest = held.slice().sort(function (one, other) {
    return amount(other) - amount(one);
  }).slice(0, SAID);
  return called + ": " + atLeast(all.tokens, all.low) + (all.tokens === 1 ? " token" : " tokens") +
    " in " + counted(all.requests, "request") + ". " + largest.map(function (part, index) {
      return (index ? lowered(part.name) : part.name) + " " + atLeast(amount(part), lacks(part));
    }).join(", ") + ".";
}

/* A drawing that is stretched to the room that it is given, and the fill of a part in one. */
function drawing(className) {
  return drawn("svg", className, { viewBox: "0 0 1 100", preserveAspectRatio: "none",
                                   "aria-hidden": "true", focusable: "false" });
}

function fill(word, y, height) {
  return drawn("rect", "fill" + (FILLED.indexOf(word) < 0 ? "" : " " + word),
    { x: 0, y: y, width: 1, height: height });
}

/* Draw the bars. `held` has the parts of each in the order of their amounts in the whole period, so
   the one that took most then stands at the bottom of every bar. The bar with the most tokens is as
   high as the chart, and its number stands over it. The drawing says nothing to a screen reader,
   which reads what the bar says. */
function drawBars(bars, held) {
  if (parts.drawn !== bars) {
    madeBars(bars);
  }
  const sums = held.map(together);
  const fullest = sums.reduce(function (most, one) {
    return one.tokens > most.tokens ? one : most;
  });
  put(parts.scale, number(fullest.tokens, fullest.low) + (fullest.tokens === 1 && !fullest.low
    ? " token" : " tokens"));
  Array.from(parts.bars.children).forEach(function (item, index) {
    const button = item.firstChild;
    const picture = drawing("held");
    let top = 100;
    held[index].forEach(function (part) {
      const height = 100 * amount(part) / (fullest.tokens || 1);
      top -= height;
      picture.appendChild(fill(part.word, top, height));
    });
    button.setAttribute("aria-label", spoken(bars[index].called, held[index]));
    empty(button);
    button.appendChild(picture);
  });
  under();
}

/* Make the buttons of the chart. They stay while the same bars are drawn with other sums. */
function madeBars(bars) {
  parts.drawn = bars;
  empty(parts.bars);
  parts.bars.classList.toggle("many", bars.length > 7);
  pointed = focused = null;
  /* The hours begin with their bars, and the days of a long period end with theirs. */
  parts.bars.classList.toggle("begins", !bars[0].day);
  how = bars[0].day ? HOW + OPENS : HOW;
  bars.forEach(function (bar, index) {
    const button = make("button");
    button.type = "button";
    button.addEventListener("pointerenter", function () { pointed = button; under(); });
    button.addEventListener("pointerleave", function () { pointed = null; under(); });
    button.addEventListener("focus", function () { focused = button; reached(button); under(); });
    button.addEventListener("blur", function () { focused = null; under(); });
    button.addEventListener("keydown", function (event) { stepped(event, index); });
    /* A press on an hour has the line below say what it took, also where a touch leaves no pointer
       on it and the browser gives a button that is pressed no focus. */
    button.addEventListener("click", function () {
      if (bar.day) {
        load(days, bar.day);
        parts.back.focus();
      } else {
        button.focus();
      }
    });
    button.tabIndex = -1;
    const item = parts.bars.appendChild(make("li"));
    item.append(button, make("span", bar.gives ? "date gives" : "date", bar.under));
  });
  reached(parts.bars.firstChild.firstChild);
}

/* The line under the chart says what the bar says that has the pointer, or else the keyboard's
   place. */
function under() {
  const one = pointed || focused;
  put(parts.under, one ? one.getAttribute("aria-label") : how);
}

/* The Tab key leads to one bar, the first of the chart or the one that the keyboard was on last. A
   person who goes past the chart passes one element then and not ninety. */
function reached(button) {
  if (stop) {
    stop.tabIndex = -1;
  }
  stop = button;
  stop.tabIndex = 0;
}

/* From there the arrow keys lead to the bars beside it, and Home and End to the first and the last.
   Enter and the space bar press a button by themselves. Every other key is the browser's, and so
   is one that is pressed with Alt, Ctrl or the command key. */
function stepped(event, index) {
  const all = parts.bars.children;
  const next = { Home: 0, End: all.length - 1 }[event.key];
  const to = WAYS[event.key] ? index + WAYS[event.key] : next;
  if (to === undefined || event.altKey || event.ctrlKey || event.metaKey) {
    return;
  }
  event.preventDefault();
  if (all[to]) {
    all[to].firstChild.focus();
  }
}

/* What stands there before the first request of a job that no Hermes agent has: the command that
   gives it to one, and before that the one that makes an agent for it, where it needs its own. */
function uncounted(agent) {
  const job = page.job().slug;
  const its = agent || { daily: { does: "jobos hermes install " + job } };
  return { says: "Nothing has been counted for " + job + " yet. JobOS counts what the job's " +
    "agent asks of a model in Hermes, from the next start of Hermes after:" +
    (its.makes ? " " + its.makes + ", and then" : ""), does: its.daily.does };
}

/* A list of parts of the agent, with the item that each word has in it. */
function madeUses(className) {
  return { list: make("ul", className), items: new Map() };
}

/* Fill a list with a line for each of these parts of the agent, and under it what `says` gives. */
function filled(uses, entries, says) {
  ordered(uses.list, entries.map(function (entry) {
    if (!uses.items.has(entry.what)) {
      uses.items.set(entry.what, entry.requests ? madeUsed(entry) : madeIdle(entry));
    }
    const one = uses.items.get(entry.what);
    if (one.took) {
      put(one.took, tokens(entry) + " in " + counted(entry.requests, "request"));
    }
    lines(one.about, "p", "hint", says(entry));
    return one.item;
  }));
}

/* The item of a part that is not in the chart, and of one that is. That one has its fill before its
   name, and its line is a button that narrows the chart and the table to it. */
function madeIdle(entry) {
  const one = { item: make("li", "use"), about: make("div") };
  one.item.append(joined(make("p", "sum"), [quoted("called", entry.name)]), one.about);
  return one;
}

function madeUsed(entry) {
  const one = { item: make("li", "use"), took: make("span", "took"), about: make("div") };
  const button = make("button", "sum");
  const name = quoted("called", entry.name);
  const swatch = drawing("swatch");
  swatch.appendChild(fill(entry.what, 0, 100));
  name.prepend(swatch);
  button.type = "button";
  button.addEventListener("click", function () {
    what = what === entry.what ? null : entry.what;
    noted();
    narrowed();
  });
  one.item.append(joined(button, [name, one.took]), one.about);
  return one;
}

/* Making the view */

function made() {
  const section = byId("view-usage");
  parts = { sums: make("p", "sums"), shown: make("div"), none: make("div", "none"),
            still: make("p", "still"), begin: make("div", "begin"), unasked: make("p", "still"),
            untold: make("div"),
            waits: make("p", "hint waits"), used: madeUses("uses used"), idle: madeUses("uses") };
  parts.periods = PERIODS.map(function (one) {
    const button = make("button", "", one.says);
    button.type = "button";
    button.addEventListener("click", function () {
      load(one.days, null);
    });
    return button;
  });
  parts.back = make("button");
  parts.back.type = "button";
  parts.back.hidden = true;
  parts.back.addEventListener("click", function () {
    load(days, null);
  });
  /* A screen reader reads the sums out when another period is chosen. The line stays in the page
     while it is empty, because what appears together with its words can go unread. */
  parts.sums.setAttribute("role", "status");
  section.append(joined(make("p", "days"), parts.periods.concat(parts.back)), parts.sums,
    parts.shown);
  parts.shown.hidden = true;
  parts.none.append(parts.still, parts.begin, parts.unasked, parts.untold);
  parts.shown.appendChild(parts.none);
  parts.chart = parts.shown.appendChild(make("div", "chart"));
  parts.scale = parts.chart.appendChild(make("p", "scale"));
  parts.bars = parts.chart.appendChild(make("ol", "columns"));
  parts.under = parts.chart.appendChild(make("p", "hint under"));
  parts.shown.appendChild(parts.waits);
  parts.what = part("What it was for");
  parts.alone = parts.what.appendChild(make("p", "hint", ALONE));
  parts.what.appendChild(parts.used.list);
  parts.unused = parts.what.appendChild(make("div", "unused"));
  parts.unused.appendChild(make("h3", "", "Not used in this period"));
  parts.unused.appendChild(parts.idle.list);
  madeTable();
  parts.how = part("How this is counted");
  parts.counting = parts.how.appendChild(make("div", "counting"));
}

/* The table of the models, which its heading opens. */
function madeTable() {
  const holder = parts.shown.appendChild(make("details", "part models"));
  const table = make("table");
  const heads = table.appendChild(make("thead")).appendChild(make("tr"));
  holder.appendChild(make("summary")).appendChild(make("h2", "", "Models and tokens"));
  holder.appendChild(make("div", "wide")).appendChild(table);
  ["Provider", "Model"].concat(SUMS.map(function (column) { return column[0]; })).forEach(
    function (name) {
      heads.appendChild(make("th", "", name)).scope = "col";
    });
  parts.models = holder;
  parts.rows = table.appendChild(make("tbody"));
}

/* A part of the view under a heading of its own. */
function part(heading) {
  const holder = parts.shown.appendChild(make("div", "part"));
  holder.appendChild(make("h2", "", heading));
  return holder;
}
