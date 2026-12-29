/* The view of what a day of a job went to: its pieces of work, each with its length, a sentence and
   its times, then the time that has no name, and what is not counted and why.

   The server cuts the day into stretches and counts the minutes (`jobos.server.work`), and an agent
   or the person gives the names. This file reckons no length of its own but that of the time that
   lies in places of less than five minutes. Each length stands above the times of which it is the
   sum, and each time opens its place in the Timeline, where a person can look at what was counted.

   The day is asked for when the view comes into sight and when another one is chosen, and once in a
   few minutes while it is today. What an agent wrote and what stood on a screen goes into the page
   as text. */

import { byId, empty, joined, make, ordered, put, quoted, sentence } from "./common.js";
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

/* The elements that change after the view was made. Null while the view is empty. */
let parts = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  names = new Map();
  page.minute(heard);
}

export function show(words) {
  return load(startOf(words.date) === null ? null : words.date);
}

/* The view is made anew when it comes into sight again, whether the job and the sign-in go on or
   not. */
export function leave(over) {
  parts = found = null;
  empty(byId("view-work"));
}

/* Asking */

/* Ask for a day, or for today where it is null, and show it. Where no answer comes, the view shows
   no list, because the one that stood there was that of another day. */
async function load(day) {
  date = day;
  if (!parts) {
    made();
  }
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
   it. Where no answer comes to that, the list stays. */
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
  return !marked.isCollapsed && parts.list.contains(marked.anchorNode);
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

/* A piece of work: its title and its length on this day, since when it goes on and who named it,
   the sentences for the day, and its times. */
function piece(one) {
  const block = make("li", one.counts ? "piece" : "piece aside");
  const about = make("p", "hint");
  const times = make("p", "times-of");
  about.append(one.before ? "goes on from " : "new");
  if (one.before) {
    const link = make("a", "", nearDay(one.before));
    link.href = page.link("work", { piece: one.id, date: found.day });
    about.append(link);
  }
  about.append(NAMED[one.writer] ? " · " + NAMED[one.writer] : "");
  one.stretches.forEach(function (each, index) {
    times.append(index ? " · " : "", stretch(each));
  });
  block.append(headed(quoted("", one.title), one.minutes, about),
    ...one.sentences.map(function (said) {
      return joined(make("p", "told"), [quoted("", said.text)]);
    }), times);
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
function loose(one) {
  const line = make("li", "loose");
  joined(line, [stretch(one), stood(one)]);
  if (one.left) {
    joined(line, [make("span", "hint", "the daily pass did not say what this was")]);
  }
  return line;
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
  list.append(...found.unnamed.map(loose));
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
  list.append(...found.out.map(loose));
  block.append(headed("In no piece", found.sums.out), list,
    make("p", "hint", "This was taken out by hand and is in no sum."));
  return block;
}

/* What is not counted: between the stretches, and inside of those of which the length says so. The
   time in which nothing happened can be looked at, and of the rest there is nothing to be seen. */
function uncounted() {
  const all = found.aside.concat(lengths().flatMap(function (one) {
    return one.gaps.map(function (gap) { return gap.concat(one.clients[0]); });
  })).sort(function (one, other) { return one[0] - other[0]; });
  function those(why) {
    return all.filter(function (one) { return one[2] === why; });
  }
  if (!all.length) {
    return null;
  }
  const block = make("li", "rest aside");
  const list = make("ul");
  list.append(...those("still").map(function (one) {
    return joined(make("li", "loose"), [film(one[0], one[1], [one[3]]),
                                        make("span", "", "nothing changed on the screen")]);
  }));
  block.append(headed("Not counted", null), list,
    ...[["Not recorded", "not_recorded"], ["Deleted", "deleted"]].filter(function (one) {
      return those(one[1]).length;
    }).map(function (one) {
      return make("p", "", one[0] + ": " + those(one[1]).map(function (gap) {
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

/* What the list has, each block with a name and with what it is made of: the pieces that count, the
   one with the most time first, then those that are no work, and the rest. */
function blocks() {
  const pieces = found.pieces.slice().sort(function (one, other) {
    return Number(other.counts) - Number(one.counts) || other.minutes - one.minutes;
  });
  const computers = called(lengths());
  const list = pieces.map(function (one) {
    return ["piece " + one.id, [one, computers], function () { return piece(one); }];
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
    list.push(["unnamed", [found.unnamed, found.small, found.pieces.length, computers,
                           unread()], nameless]);
  }
  if (found.out.length) {
    list.push(["out", [found.out, computers], taken]);
  }
  list.push(["aside", [found.aside, lengths()], uncounted]);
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
            list: make("ol", "worked"), blocks: new Map() };
  parts.day.type = "date";
  parts.day.required = true;
  parts.day.id = label.htmlFor = "work-day";
  parts.day.addEventListener("change", function () {
    return startOf(parts.day.value) === null ? null : load(parts.day.value);
  });
  /* A screen reader reads the line out when another day is chosen. */
  parts.sum.setAttribute("role", "status");
  byId("view-work").append(joined(make("p", "days"), [arrow("\u2190", "The day before", -1), label,
    parts.day, arrow("\u2192", "The day after", 1), parts.film]), parts.sum, parts.how,
    parts.unread, parts.list);
}
