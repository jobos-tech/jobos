/* The view of what the models of the job's agent took: how many requests the agent made in a period
   and how many tokens these took, day by day and by what they were for, and why one of them got no
   answer.

   The server has a row for each request and sums the rows between the moments that it is asked for
   (`jobos.server.usage`). Which moments these are the page's clock says, because a day is one of
   the job's clock and can have 23 or 25 hours. The view asks when it is opened and when a period
   is chosen, and not once a minute.

   `jobos server usage` prints the same sums. What a part of the agent is called and what it is for,
   and why a request got no answer, the server says in its answer. The other sentences that the view
   and the command both have stand here in the words of the command and in its order
   (`jobos.server.usage_cli`), with their days as this page writes a day.

   These are tokens and no money. No provider tells JobOS what a request takes from a plan, so
   nothing here says it. */

import { byId, copier, drawn, empty, joined, lines, make, put, quoted,
         sentence } from "./common.js";
import { barDay, dayOf, longDay, minute, moved, nearDay, span, startOf } from "./clock.js";

/* The periods to choose from: how many days up to today each has, and what its button says. The
   view opens on the one that has `USUAL` days, and the address names every other one. */
const PERIODS = [
  { days: 1, says: "Today" }, { days: 7, says: "7 days" }, { days: 30, says: "30 days" },
  { days: 90, says: "90 days" }
];
const USUAL = 7;

/* The words for what a request was for that have a fill of their own in the chart (`usage.css`).
   Every other word, which a later plugin can write, has an outline alone. */
const FILLED = ["chats", "daily_pass", "scheduled"];

/* How many of its parts a bar says, the largest ones. */
const SAID = 4;

/* What the line under the chart says while no bar has the pointer or the keyboard's place. */
const HOW = "Point at a bar, or go to it with the keyboard, to read here what was taken then.";

/* The first sentences of how this is counted. */
const TOKENS = "These are tokens, not money: a provider says to no one what a request takes from " +
  "a plan. Input that came from the provider's cache is counted apart. ";
const ELSEWHERE = "; an agent that reaches JobOS through jobos mcp asks its model by itself and " +
  "is not in here.";

/* What the entry module gives this view (`init`). */
let page = null;

/* How many days are shown. */
let days = USUAL;

/* The elements of the view, which are filled with each answer. Null while the view is empty. */
let parts = null;

/* What the bar under the pointer says, and the one that has the keyboard's place. */
let pointed = null;
let focused = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
}

/* A word is a text where it was read from the address, and a number where this view wrote it. */
export function show(words) {
  const named = PERIODS.filter(function (one) {
    return String(one.days) === String(words.days);
  })[0];
  return load(named ? named.days : USUAL);
}

/* Nothing stays, whether the job and the sign-in go on or not. */
export function leave(over) {
  parts = null;
  empty(byId("view-usage"));
}

/* Asking */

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
      return { start: startOf(day), called: nearDay(day),
               under: all.length > 7 && before % 7 ? "" : barDay(day),
               gives: all.length > 7 && (index < 6 || all.length > 30 && before % 14 > 0) };
    }),
    end: startOf(moved(today, 1)),
    when: all.length > 1 ? ", " + span(all[0], today) : " on " + longDay(today)
  };
}

/* Ask for a period of so many days, and show it. Where no answer comes, the view shows none: what
   stood there was another period's. */
async function load(chosen) {
  days = chosen;
  if (!parts) {
    made();
  }
  parts.periods.forEach(function (button, index) {
    button.setAttribute("aria-pressed", String(PERIODS[index].days === days));
  });
  page.note({ days: days === USUAL ? null : days });
  const shown = daysOf();
  const edges = shown.bars.map(function (bar) { return bar.start; }).concat(shown.end);
  let found;
  try {
    found = await (await page.ask("usage", { job: page.job().slug },
      { edges: edges.join(",") })).json();
  } catch (trouble) {
    parts.shown.hidden = true;
    put(parts.sums, "");
    page.say(sentence(trouble));
    return;
  }
  page.say("");
  told(found, shown);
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

/* The other requests that got no answer. `failed` counts the side requests as well, whose number
   stands in the sentence before. */
function unanswered(entry) {
  const count = entry.failure.number;
  return [(entry.failed > count ? "Of the other requests, " + number(count)
    : counted(count, "request")) + " got no answer. " + (count === 1 ? "It" : "The last") +
    " was in ", within(entry), " on " + timed(entry.failure.at) + ": " + entry.failure.said + "."];
}

/* What is said under the name of a part that has requests in the period. */
function about(entry) {
  return [[entry.does], ["Last used on " + timed(entry.last) + "."],
          Object.keys(entry.tasks).length ? beside(entry) : [],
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

function told(found, shown) {
  const nothing = found.since === null;
  const used = found.what.filter(function (entry) { return entry.requests; });
  const idle = nothing ? [] : found.what.filter(function (entry) { return !entry.requests; });
  put(parts.sums, used.length ? summed(found.all, shown.when) : "");
  empty(parts.none);
  if (nothing) {
    uncounted(found);
  } else if (!used.length) {
    const last = Math.max(...idle.map(function (entry) { return entry.last; }));
    parts.none.appendChild(make("p", "", "No request in this period. The last was on " +
      dated(last) + "."));
  }
  parts.chart.hidden = !used.length;
  drawBars(shown.bars, found.bars.map(function (bar) {
    return used.filter(function (entry) { return bar.what[entry.what]; }).map(function (entry) {
      return Object.assign({ word: entry.what, name: entry.name }, bar.what[entry.what]);
    });
  }));
  parts.what.hidden = parts.how.hidden = nothing;
  filled(parts.used, used, about);
  filled(parts.idle, idle, function (entry) {
    return [[entry.does], [entry.last === null ? "Not used yet."
      : "Last used on " + dated(entry.last) + "."]];
  });
  parts.unused.hidden = !idle.length;
  lines(parts.counting, "p", "hint", nothing ? [] : counting(found));
  parts.shown.hidden = false;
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
  const sums = held.map(together);
  const fullest = sums.reduce(function (most, one) {
    return one.tokens > most.tokens ? one : most;
  });
  put(parts.scale, number(fullest.tokens, fullest.low) + (fullest.tokens === 1 && !fullest.low
    ? " token" : " tokens"));
  empty(parts.bars);
  parts.bars.classList.toggle("many", bars.length > 7);
  pointed = focused = null;
  bars.forEach(function (bar, index) {
    const says = spoken(bar.called, held[index]);
    const button = make("button");
    const picture = drawing("held");
    let top = 100;
    held[index].forEach(function (part) {
      const height = 100 * amount(part) / (fullest.tokens || 1);
      top -= height;
      picture.appendChild(fill(part.word, top, height));
    });
    button.type = "button";
    button.setAttribute("aria-label", says);
    button.appendChild(picture);
    button.addEventListener("pointerenter", function () { pointed = says; under(); });
    button.addEventListener("pointerleave", function () { pointed = null; under(); });
    button.addEventListener("focus", function () { focused = says; under(); });
    button.addEventListener("blur", function () { focused = null; under(); });
    const item = parts.bars.appendChild(make("li"));
    item.append(button, make("span", bar.gives ? "date gives" : "date", bar.under));
  });
  under();
}

/* The line under the chart says what the bar says that has the pointer, or else the keyboard's
   place. */
function under() {
  put(parts.under, pointed || focused || HOW);
}

/* What stands there before the first request of the job was counted. */
function uncounted(found) {
  const job = page.job().slug;
  const command = make("code", "", "jobos hermes install " + job);
  const button = make("button", "button", "Copy the command");
  const denied = make("p", "trouble");
  button.type = "button";
  denied.setAttribute("role", "alert");
  copier(button, command, denied, page.aloud);
  parts.none.append(make("p", "", "Nothing has been counted for " + job + " yet. JobOS counts " +
    "what the job's agent asks of a model in Hermes, from the next start of Hermes after:"),
    joined(make("p", "command"), [command, button]), denied,
    lined(ofAllJobs(found)));
}

function lined(all) {
  const holder = make("div");
  lines(holder, "p", "hint", all);
  return holder;
}

/* Fill a list with a line for each of these parts of the agent, and under it what `says` gives. One
   that is in the chart has its fill before its name. */
function filled(list, entries, says) {
  empty(list);
  entries.forEach(function (entry) {
    const took = entry.requests
      ? [make("span", "took", tokens(entry) + " in " + counted(entry.requests, "request"))] : [];
    const item = list.appendChild(make("li", "use"));
    const name = quoted("called", entry.name);
    if (entry.requests) {
      const swatch = drawing("swatch");
      swatch.appendChild(fill(entry.what, 0, 100));
      name.prepend(swatch);
    }
    item.append(joined(make("p", "sum"), [name].concat(took)), lined(says(entry)));
  });
}

/* Making the view */

function made() {
  const section = byId("view-usage");
  parts = { sums: make("p", "sums"), shown: make("div"), none: make("div", "none") };
  parts.periods = PERIODS.map(function (one) {
    const button = make("button", "", one.says);
    button.type = "button";
    button.addEventListener("click", function () {
      load(one.days);
    });
    return button;
  });
  /* A screen reader reads the sums out when another period is chosen. */
  parts.sums.setAttribute("role", "status");
  section.append(joined(make("p", "days"), parts.periods), parts.sums, parts.shown);
  parts.shown.hidden = true;
  parts.shown.appendChild(parts.none);
  parts.chart = parts.shown.appendChild(make("div", "chart"));
  parts.scale = parts.chart.appendChild(make("p", "scale"));
  parts.bars = parts.chart.appendChild(make("ol", "columns"));
  parts.under = parts.chart.appendChild(make("p", "hint under"));
  parts.what = part("What it was for");
  parts.used = parts.what.appendChild(make("ul", "uses used"));
  parts.unused = parts.what.appendChild(make("div", "unused"));
  parts.unused.appendChild(make("h3", "", "Not used in this period"));
  parts.idle = parts.unused.appendChild(make("ul", "uses"));
  parts.how = part("How this is counted");
  parts.counting = parts.how.appendChild(make("div", "counting"));
}

/* A part of the view under a heading of its own. */
function part(heading) {
  const holder = parts.shown.appendChild(make("div", "part"));
  holder.appendChild(make("h2", "", heading));
  return holder;
}
