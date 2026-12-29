/* The view of what the models of the job's agent took: how many requests the agent made in a period
   and how many tokens these took, what they were for, and why one of them got no answer.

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

import { byId, copier, empty, joined, lines, make, put, quoted, sentence } from "./common.js";
import { dayOf, longDay, minute, moved, span, startOf } from "./clock.js";

/* The periods to choose from: how many days up to today each has, and what its button says. The
   view opens on the one that has `USUAL` days, and the address names every other one. */
const PERIODS = [
  { days: 1, says: "Today" }, { days: 7, says: "7 days" }, { days: 30, says: "30 days" },
  { days: 90, says: "90 days" }
];
const USUAL = 7;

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

/* The days of the period, the last of them today. A day that the clock passes over has no moment
   and is none of them. */
function daysOf() {
  const today = dayOf();
  return Array.from({ length: days }, function (_, index) {
    return moved(today, index + 1 - days);
  }).filter(function (day) {
    return startOf(day) < startOf(moved(day, 1));
  });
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
  const edges = shown.concat(moved(shown[shown.length - 1], 1)).map(function (day) {
    return startOf(day);
  });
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

/* The sums of the period in one line, which says what the period is. */
function summed(all, shown) {
  const first = shown[0];
  const last = shown[shown.length - 1];
  const cached = all.cached || all.missing.cached
    ? " " + number(all.cached, all.missing.cached > 0) + (all.cached === 1 ? " more was" :
      " more were") + " read again from the provider's cache." : "";
  return tokens(all) + " of new input and output in " + counted(all.requests, "request") +
    (first === last ? " on " + longDay(first) : ", " + span(first, last)) + "." + cached;
}

/* The name of a part as it stands within a sentence. */
function within(entry) {
  return { quoted: entry.name.charAt(0).toLowerCase() + entry.name.slice(1) };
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
  put(parts.sums, used.length ? summed(found.all, shown) : "");
  empty(parts.none);
  if (nothing) {
    uncounted(found);
  } else if (!used.length) {
    const last = Math.max(...idle.map(function (entry) { return entry.last; }));
    parts.none.appendChild(make("p", "", "No request in this period. The last was on " +
      dated(last) + "."));
  }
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

/* Fill a list with a line for each of these parts of the agent, and under it what `says` gives. */
function filled(list, entries, says) {
  empty(list);
  entries.forEach(function (entry) {
    const took = entry.requests
      ? [make("span", "took", tokens(entry) + " in " + counted(entry.requests, "request"))] : [];
    const item = list.appendChild(make("li", "use"));
    item.append(joined(make("p", "sum"), [quoted("called", entry.name)].concat(took)),
      lined(says(entry)));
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
