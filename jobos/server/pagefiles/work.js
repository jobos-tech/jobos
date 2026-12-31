/* The view of what a day of a job went to: its pieces of work, each with its length, a sentence and
   its times, then the time that has no name, and what is not counted and why.

   The server cuts the day into stretches and counts the minutes (`jobos.server.work`), and an agent
   or the person gives the names. This file reckons no length of its own but that of the time that
   lies in places of less than five minutes. Each length stands above the times of which it is the
   sum, and each time opens its place in the Timeline, where a person can look at what was counted.

   The day is asked for when the view comes into sight and when another one is chosen, and once in a
   few minutes while it is today. What an agent wrote and what stood on a screen goes into the page
   as text.

   Over it stands what an agent wrote of the day, where it did (`records.js`).

   A person corrects all of it here, with a sign-in that may change something. Each change is made
   at once, the day is asked for again behind it, and one line says what was done and takes it
   back. */

import {
  byId, copier, empty, joined, line, lines, make, ordered, pressed, put, quoted, sentence, worded
} from "./common.js";
import { daily } from "./agent.js";
import {
  ago, barDay, dayOf, daysBetween, longDay, minute, moved, nearDay, span, startOf
} from "./clock.js";
import * as records from "./records.js";

/* How many seconds old the list of today is when it is asked for again. That goes with the question
   of every minute, so it is every five minutes. */
const OLD = 270;

/* Who gave a piece of work its title, by the word of the server. Nothing is said of a title that
   the person gave. */
const NAMED = {
  pass: "named by the daily pass", chat: "named by the agent in a chat",
  mcp: "named by an agent over MCP"
};

/* What stands for a stretch of which no words are known, by why that is so, and for one in which
   the recorder left something out at the person's word. */
const WORDLESS = {
  unread: "recorded, not read yet", failed: "could not be read", none: "no words on the screen"
};
const LEFT_OUT = "something that is not recorded could be seen";

/* Why time counts whole that may have been still: nobody can say of it whether nothing happened. */
const UNSURE = { failed: "were not read", in_part: "were read only in part" };

/* The refusals that the server words for a person, each a whole sentence. */
const REFUSED = ["bad_title", "title_known", "bad_sentence", "not_recorded"];

/* Why recorded time does not count. */
const QUIET = {
  untouched: "nobody touched the computer",
  still: "nothing changed on the screen",
};

/* What several days are asked for at once as, and any Monday. */
const RANGES = ["week", "month"];
const MONDAY = "2024-01-01";

/* What the buttons over the list say, and what the arrows and the field are for, by what is
   shown. */
const STEERS = {
  day: ["Day", "The day before", "The day after", "Day"],
  week: ["Week", "The week before", "The week after", "A day of the week"],
  month: ["Month", "The month before", "The month after", "A day of the month"]
};

/* As many days of a piece as the server gives at the most, the newest. */
const MOST = 31;

/* So many of the pieces that lost time by a change are named. Of the others it is said how many
   there are. */
const LOST = 3;

/* How wide the picture of where a piece stopped is asked for, in pixels. */
const WIDTH = 640;

/* What the entry module gives this view (`init`). */
let page = null;

/* What is shown: a day, the week or the month in which a day lies, or a piece of work (`kind`). The
   `day` is null for today until the server has said which one that is. A piece has its number, and
   the words of the address that lead `back` to where it was opened. */
let shown = null;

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

/* The elements that change after the view was made, and the place of the record. Null while the
   view is empty. */
let parts = null;
let record = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  names = new Map();
  drafts = new Map();
  page.minute(heard);
}

export function show(words) {
  const word = ["date", "week", "month"].find(function (name) {
    return startOf(words[name]) !== null;
  });
  const day = word ? words[word] : null;
  return load(/^[1-9][0-9]*$/.test(words.piece)
    ? { kind: "piece", piece: Number(words.piece), back: word ? { [word]: day } : {} }
    : { kind: RANGES.includes(word) ? word : "day", day: day });
}

/* The view is made anew when it comes into sight again, whether the job and the sign-in go on or
   not. What was typed goes with the job. */
export function leave(over) {
  parts = record = found = null;
  sending = false;
  if (over) {
    drafts.clear();
  }
  empty(byId("view-work"));
}

/* Asking */

/* Ask for something and show it. From one day to another what stood there stays until the answer
   comes. All else is of another kind, or can take the server some seconds. Where no answer comes,
   the view shows no list, because that was a list of something else. */
async function load(next) {
  const stays = next.kind === "day" && (!shown || shown.kind === "day");
  shown = next;
  turn += 1;
  if (!parts) {
    made();
  }
  empty(parts.done);
  page.note(here());
  if (!stays) {
    cleared("The hours are being worked out. That can take some seconds.");
    steered();
  }
  const trouble = await asked();
  if (trouble) {
    cleared("");
  }
  steered();
  page.say(trouble ? refusal(trouble, shown) : "");
}

/* The words of the address that lead to what is shown, or to something else of its kind. */
function here(one = shown) {
  return one.kind === "piece" ? Object.assign({ piece: one.piece }, one.back)
    : { [one.kind === "day" ? "date" : one.kind]: one.day };
}

/* Take the answer away, with everything that was made of it, and say something in its place. */
function cleared(says) {
  if (parts.list.contains(document.activeElement)) {
    page.focus(byId("title"));
  }
  found = null;
  record.show(null);
  put(parts.sum, says);
  put(parts.unread, "");
  lines(parts.how, "span", "", []);
  parts.list.hidden = true;
}

/* The first and the last day of a week, which begins on Monday, or of a month. */
function range({ kind, day }) {
  if (kind === "week") {
    const monday = moved(day, -weekday(day));
    return [monday, moved(monday, 6)];
  }
  const first = day.slice(0, 8) + "01";
  return [first, moved(moved(first, 31).slice(0, 8) + "01", -1)];
}

/* The day, the week or the month beside the one that is shown. */
function beside(by) {
  const day = shown.day || dayOf();
  return { kind: shown.kind, day: shown.kind === "day" ? moved(day, by)
    : shown.kind === "week" ? moved(day, 7 * by) : moved(range(shown)[by < 0 ? 0 : 1], by) };
}

/* How many days a day is behind a Monday. */
function weekday(day) {
  return (daysBetween(MONDAY, day) % 7 + 7) % 7;
}

/* Ask for what is shown, and show the answer. Gives the `Trouble` where none comes, and never ends
   where something else was asked for in the meantime.

   Where a day does not begin when the page's clock says so, the job has another clock by now. The
   page asks for that and shows the view anew then. */
async function asked() {
  question.abort();
  question = new AbortController();
  const signal = question.signal;
  try {
    const answer = await (await request(signal)).json();
    if (shown.kind === "day" && startOf(answer.day) !== answer.from) {
      await page.renew();
    }
    if (!signal.aborted) {
      found = answer;
      came = ago(0);
      /* The day of today, and the piece to which one that was joined counts. */
      if (shown.kind === "day") {
        shown.day = found.day;
      } else if (shown.kind === "piece" && found.piece.id !== shown.piece) {
        shown.piece = found.piece.id;
        page.note(here());
      }
      told();
      record.show(shown.kind === "day" ? { day: found.day } : null);
      return null;
    }
  } catch (trouble) {
    if (!signal.aborted) {
      return trouble;
    }
  }
  return new Promise(function () { });
}

function request(signal) {
  const job = { job: page.job().slug };
  if (shown.kind === "day") {
    return page.ask("work", job, shown.day ? { day: shown.day } : {}, signal);
  }
  if (shown.kind === "piece") {
    return page.ask("workPiece", job, { of: shown.piece }, signal);
  }
  const [first, last] = range(shown);
  return page.ask("workHours", job, { from: first, to: last }, signal);
}

/* The answer to the question of every minute has the names of the computers. While today is shown
   and its list has become old, that is asked for again, but not while the person marks something in
   it or has a field open. Where no answer comes to that, the list stays, and so it does while
   another day is asked for. Only the answer for a day says until when that goes. */
function heard(news) {
  news.clients.forEach(function (one) {
    names.set(one.id, one.name);
  });
  record.again();
  if (!found || shown.kind === "day" && shown.day !== found.day) {
    return null;
  }
  told();
  return found.until < found.to && ago(came) >= OLD && !busy() ? asked() : null;
}

function busy() {
  const marked = window.getSelection();
  return !marked.isCollapsed && parts.list.contains(marked.anchorNode) ||
    Array.from(drafts.keys()).some(byId);
}

/* Changing. A sign-in that only reads has no button for any of it. */

/* Send changes, one after the other, then ask for the day again and say what was done. Each of
   `steps` has the function that does it (`act`) with the `body` of its request, the body that takes
   it `back`, or a function that gives what does so as the list is then, and what it `says`
   (`worded`), or a function that says it of the piece in the answer. `of` is the piece out of which
   the person himself takes time. What any other one loses is said behind that.
   `fields` is the identifier of the fields in which that was typed: they go once everything was
   done, unless they `stay`. The keyboard's place goes to the first element of `then` that is there,
   or of `undone` when it was taken back.

   What the server refuses stays typed, with its reason below it, and what was sent before that is
   done. The day is asked for again in that case too: the list was an old one, or the change was
   made and its answer was lost. Where a typed title is that of another piece, a button behind the
   reason has the words of `offer` and does with that piece what `offer` does. */
async function change({ steps, fields, stay, then, undone, offer }) {
  if (sending) {
    return;
  }
  const mine = turn;
  const done = [];
  let refused = null;
  sending = true;
  page.say("");
  while (done.length < steps.length && !refused) {
    const step = steps[done.length];
    try {
      const { piece, took = [] } = await sent(step);
      done.push(Object.assign({}, step, {
        says: typeof step.says === "function" ? step.says(piece) : step.says,
        put: piece && piece.id,
        lost: took.filter(function (one) { return one.counts_to !== step.of; })
      }));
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
  const lost = await asked();
  if (lost) {
    told();
  }
  if (done.length) {
    did(done, undone);
  }
  if (refused) {
    const reason = denied(fields, refusal(refused, steps[done.length].body));
    const { error, piece } = refused.answer || {};
    if (reason && offer && error === "title_known" && piece) {
      reason.append(" ", pressed(offer.says, function () { return offer.act(piece); }));
    }
  } else {
    page.say(lost ? sentence(lost) : "");
    page.focus(then.map(byId).find(Boolean) || byId("title"));
  }
}

/* Where a piece has gone in the meantime, a step can have another body `or` for that, which begins
   it anew, and the steps `anew` that make of the new one what the old one was. */
async function sent(step) {
  try {
    return await step.act(step.body);
  } catch (trouble) {
    if (trouble.error !== "no_piece" || !step.or) {
      throw trouble;
    }
    const answer = await step.act(step.or);
    for (const one of step.anew(answer.piece.id)) {
      await one.act(one.body);
    }
    return answer;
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
  const back = steps.filter(function (one) { return one.back; }).reverse();
  const says = back.length ? steps.map(function (one) { return worded("span", "", one.says); })
    : [make("span", "", "That is taken back.")];
  empty(parts.done);
  parts.done.append(joined(make("span"), says.concat(steps.flatMap(losses))));
  page.aloud(parts.done.textContent);
  if (back.length) {
    parts.done.append(" ", pressed("Undo", function () {
      return change({ steps: back.map(function (one) {
        return Object.assign({ act: one.act, of: one.put },
          typeof one.back === "function" ? one.back() : { body: one.back });
      }), then: undone });
    }));
  }
  /* The one before can have been read to its end. */
  parts.done.scrollTop = 0;
}

/* What other pieces `lost` by a step, a sentence for each. Somebody else can have named a part of
   the time since the list was made. */
function losses({ lost }) {
  const rest = lost.length - LOST;
  return lost.slice(0, LOST).map(function (one, index) {
    return worded("span", "", ["It took " + lasted(one.minutes) + " out of \"",
      { quoted: one.title }, "\"" + (one.ended ? ", of which nothing is left" : "") +
      (rest > 0 && index === LOST - 1 ? ", and " + counted(rest, "more piece") + " lost time" : "")
      + "."]);
  });
}

/* Say why something was not done: below its fields, or where these are gone, in the line of
   status. Gives the element below the fields. */
function denied(fields, says) {
  const trouble = byId(fields + "-trouble");
  if (trouble) {
    trouble.textContent = says;
    trouble.scrollIntoView({ block: "nearest" });
  } else {
    page.say(says);
  }
  return trouble;
}

/* Of two pieces that were to be joined the day shows which one is gone, because it was asked for
   again by now. */
function refusal(trouble, body) {
  if (trouble.error === "no_piece") {
    return "There is no piece of work " + (body.into && shown.kind === "day" &&
      !choices().some(function (one) { return one.id === body.into; }) ? body.into
      : body.piece) + " any more.";
  }
  return REFUSED.includes(trouble.error) ? trouble.message : sentence(trouble);
}

/* The pieces of a day to which something can be given: those of the last weeks, the one that was
   worked on last first, and behind them what this day has beside those. */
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

/* Give a time to a piece, or without one to that which has the typed title, or else to a new one.
   The keyboard's place goes on to the next time that can be named. */
function give(id, one, piece) {
  const title = line(drafts.get(id).title || "");
  const same = title.toLowerCase();
  const there = piece ? { id: piece } : choices().find(function (each) {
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
      says: function (its) {
        return [between(one.from, one.to) + " is in ", { quoted: its.title }, " now."];
      }
    }],
    then: all.slice(all.indexOf(one.from) + 1).map(function (from) {
      return ofTime(from) + "-open";
    }).concat("work-" + one.from),
    undone: [id + "-open"],
    offer: { says: "Put it there", act: function (its) { return give(id, one, its); } }
  });
}

/* The step that saves what was typed under a name, and none where it is as it was. */
function saving(id, name, was, body, says) {
  const typed = drafts.get(id);
  const now = line(name in typed ? typed[name] : was);
  return now === line(was) ? []
    : [{ act: setting, body: body(now), back: body(was), says: says(now) }];
}

/* The steps that save the sentences that were typed of a piece. */
function sayings(id, one) {
  return sentences(one).flatMap(function (said) {
    return saving(id, "said-" + said.piece, said.text, function (text) {
      return { piece: said.piece, day: found.day, sentence: text };
    }, function (text) {
      return ["The sentence is " + (text ? "saved." : "taken out.")];
    });
  });
}

/* Save what was typed of a piece. */
function save(id, one) {
  const steps = saving(id, "title", one.title, function (text) {
    return { piece: one.id, title: text };
  }, function (text) {
    return [{ quoted: one.title }, " is called ", { quoted: text }, " now."];
  }).concat(sayings(id, one));
  const place = [id + "-open"];
  return !steps.length ? close(id) : change({
    fields: id, steps: steps, then: place, undone: place,
    offer: { says: "Join the two", act: function (its) { return join(id, one, its); } }
  });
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

/* Join a piece to another one, on every day. The sentences that were typed of it are saved before
   that. A title that was typed is not: from then on that of the other piece is shown. */
function join(id, one, into) {
  return !into ? denied(id, "No piece is chosen.") : change({
    fields: id,
    steps: sayings(id, one).concat({
      act: joining,
      body: { piece: one.id, into: into },
      back: { piece: one.id, into: null },
      says: function (its) {
        return [{ quoted: one.title }, " belongs to ", { quoted: its.title },
                " now, on every day."];
      }
    }),
    then: [ofPiece(into) + "-open"],
    undone: [id + "-open"]
  });
}

/* Take a stretch out of a piece. What lies in its gaps was not in the piece. */
function takeOut(id, one, each) {
  const times = parted(each);
  const place = "work-" + each.from;
  const known = found.known.find(function (its) { return its.id === one.id; });
  return change({
    fields: id,
    stay: true,
    steps: [{
      act: putting,
      of: one.id,
      body: { times: times, out: true },
      back: function () { return returned(one, times, known ? known.joined : []); },
      says: [between(each.from, each.to) + " is in no piece now."]
    }],
    then: one.stretches.slice(one.stretches.indexOf(each) + 1).map(function (other) {
      return id + "-out-" + other.from;
    }).concat(id + "-title", place),
    undone: [id + "-open", id + "-title", place]
  });
}

/* What puts times back into a piece that was `one`. A sentence goes with the last time that its
   piece has on the day, and a piece with its last time of all. What was joined to it, `titles`,
   stands alone then. So the piece is begun anew, as no work where it was none, and these are joined
   to it again. */
function returned(one, times, titles) {
  const there = found.pieces.flatMap(function (each) { return each.sentences; });
  const lost = one.sentences.filter(function (said) {
    return one.stretches.length === 1 || !there.some(function (its) {
      return its.piece === said.piece;
    });
  });
  const said = lost.find(function (its) { return its.piece === one.id; }) || lost[0];
  const again = said ? { sentence: said.text } : {};
  const apart = choices().filter(function (each) { return titles.includes(each.title); });
  return {
    body: Object.assign({ times: times, piece: one.id }, again),
    or: Object.assign({ times: times, title: one.title }, again),
    anew: function (piece) {
      return (one.counts ? [] : [{ act: setting, body: { piece: piece, counts: false } }])
        .concat(apart.map(function (each) {
          return { act: joining, body: { piece: each.id, into: piece } };
        }));
    }
  };
}

/* What the view says */

/* A length in hours and minutes. */
function lasted(minutes) {
  const rest = minutes % 60;
  return minutes < 60 ? minutes + " min"
    : Math.floor(minutes / 60) + " h " + (rest < 10 ? "0" : "") + rest + " min";
}

function total(minutes) {
  return minutes.reduce(function (sum, one) { return sum + one; }, 0);
}

function counted(count, noun) {
  return count + " " + noun + (count === 1 ? "" : "s");
}

/* From when to when something was. */
function between(from, to) {
  return minute(from) + " to " + minute(to);
}

/* What is shown, in one line. */
function summed() {
  if (shown.kind === "piece") {
    const days = found.piece.days.length;
    return lasted(found.piece.minutes) + (days < MOST ? " on " + counted(days, "day") + "."
      : " in all. Below are its newest " + days + " days.");
  }
  const day = shown.kind === "day";
  const work = found.pieces.filter(function (one) { return one.counts; });
  const sums = day ? found.sums : { work: total(found.work), unnamed: total(found.unnamed) };
  if (!work.length) {
    return sums.unnamed ? lasted(sums.unnamed) + " without a name."
      : "No work on " + (day ? "this day." : "these days.");
  }
  const says = lasted(sums.work) + " of work in " + counted(work.length, "piece");
  if (!day) {
    return says + ".";
  }
  /* The server gives the pieces of a day in the order in which they began. */
  const times = work.flatMap(function (one) { return one.stretches; });
  return says + ", between " + minute(times[0].from) + " and " +
    minute(Math.max(...times.map(function (one) { return one.to; })));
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

/* What does not count by a list of a stretch or of the day, with its reason. Of the time in which
   nothing happened the server says beside that list where nobody touched the computer. */
function reasons(holder, name) {
  const untouched = (holder.untouched || []).map(String);
  return holder[name].map(function ([from, to, why, ...more]) {
    return [from, to, untouched.includes(String([from, to])) ? "untouched" : why, ...more];
  });
}

/* What is not counted for one of these reasons: between the stretches, and inside of those of which
   the length says so. Each has its computer. */
function uncounted(...these) {
  return reasons(found, "aside").concat(lengths().flatMap(function (one) {
    return reasons(one, "gaps").map(function (gap) { return gap.concat(one.clients[0]); });
  })).filter(function (one) {
    return these.includes(one[2]);
  }).sort(function (one, other) { return one[0] - other[0]; });
}

/* When the times begin that can be given to a piece, in the order in which the list has them. */
function nameable() {
  return found.unnamed.concat(found.out).map(function (one) { return one.from; })
    .concat(uncounted(...Object.keys(QUIET)).map(function (one) { return one[0]; }));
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

/* Every stretch of the day or of the piece that is shown. */
function lengths() {
  function stretches(those) {
    return those.flatMap(function (one) { return one.stretches; });
  }
  return shown.kind === "piece" ? stretches(found.piece.days)
    : stretches(found.pieces).concat(found.unnamed, found.out);
}

/* Showing the answer */

/* A time, as a link that opens the Timeline with it as the chosen stretch. What is shown here goes
   along in the address, for the way back. */
function film(from, to, clients) {
  const link = make("a", "", between(from, to));
  link.id = "work-" + from;
  link.href = page.link("timeline", Object.assign({ day: dayOf(from), clients: clients.join(","),
                                                    from: from, to: to }, here()));
  return link;
}

/* A stretch: its time, how long it was where that is not to be seen from the time, and on a day of
   several computers which one recorded it. The time of a meeting is about right where nobody knows
   when it began or ended. */
function stretch(one) {
  const about = one.about;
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
    [button(id + "-join", "Join", function () {
      return join(id, one, Number(drafts.get(id).into));
    })]),
  joined(make("p", "controls"), [button(id + "-counts", one.counts ? "This was no work"
    : "This was work", function () { return rate(id, one); })]),
  make("p", "hint", "The sentence and the times are those of this day. The rest holds for every " +
    "day of the piece."));
  return block;
}

/* The sentences of a piece for a day, and its times. */
function written(one) {
  return one.sentences.map(function (said) {
    return joined(make("p", "told"), [quoted("", said.text)]);
  });
}

function timed(one) {
  const times = make("p", "times-of");
  one.stretches.forEach(function (each, index) {
    times.append(index ? " · " : "", stretch(each));
  });
  return times;
}

/* A piece of work: its title and its length on this day, since when it goes on and who named it,
   the sentences for the day, and its times. */
function piece(one) {
  const id = ofPiece(one.id);
  const name = quoted("", one.title);
  const block = make("li", one.counts ? "piece" : "piece aside");
  const about = make("p", "hint");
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
  block.append(...written(one), joined(make("div", "ended"), page.changes()
    ? [timed(one), opener(id, "Change", name.id)] : [timed(one)]));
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
  return make("span", "", one.meeting ? "a meeting" : one.left_out ? LEFT_OUT
    : one.words === "unread" && unread() ? "" : WORDLESS[one.words] || WORDLESS.none);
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
   happened, one sentence for each reason. Of one that is `checked` the log of the windows shows it.
   What is not read yet may still be, and of a day that nothing reads the view says so once. */
function unsure() {
  return Object.keys(UNSURE).map(function (words) {
    const those = found.unnamed.filter(function (one) {
      return !one.meeting && one.words === words && !one.checked;
    });
    return those.length ? make("p", "hint", those.map(function (one) {
      return between(one.from, one.to);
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
  if (found.windows) {        /* a sentence of the server's: their names come with the next login */
    block.append(make("p", "hint", found.windows));
  }
  if (found.small.length) {
    block.append(crumbs(found.small));
  }
  if (!found.pieces.length) {
    const once = "once you turn that on under Settings";
    const hint = block.appendChild(make("p", "hint"));
    hint.append(...daily(found.agent, "Nobody has named this day yet. " +
      (found.agent && !found.agent.has ? "An" : "Your") + " agent does when you ask it, and its " +
      "daily pass", found.naming ? "does by itself" : once,
      found.naming ? "would by itself" : once));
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

/* What is not counted, and why. The time in which nothing happened or nobody was there can be
   looked at, and can count all the same. Of the rest there is nothing to be seen. */
function aside() {
  const quiet = uncounted(...Object.keys(QUIET));
  const gone = [["Not recorded", "not_recorded"], ["Deleted", "deleted"]].map(function (one) {
    return [one[0], uncounted(one[1])];
  }).filter(function (one) { return one[1].length; });
  if (!quiet.length && !gone.length) {
    return null;
  }
  const block = make("li", "rest aside");
  const list = make("ul");
  list.append(...quiet.map(function ([from, to, why, client]) {
    return asking(joined(make("li", "loose"), [film(from, to, [client]),
                                               make("span", "", QUIET[why])]),
      "Count it", { from: from, to: to, times: [[from, to]], back: { again: true } });
  }));
  block.append(headed("Not counted", null), list, ...gone.map(function (one) {
    return make("p", "", one[0] + ": " + one[1].map(function (gap) {
      return between(gap[0], gap[1]);
    }).join(", "));
  }));
  return block;
}

/* Time in which nothing was recorded or of which nothing has arrived yet, with what lies beside it.
   No day is behind today. */
function nothing() {
  const block = make("li", "nothing");
  const day = shown.kind === "day";
  const coming = day ? found.reading.computers.some(function (one) { return one.coming; })
    : found.coming;
  const when = day ? longDay(shown.day) : "from " + span(...range(shown));
  block.append(make("p", "", coming ? "Nothing " + (day ? "of " : "") + when + " is here yet. " +
      "What is recorded now shows here within about ten minutes."
    : "Nothing was recorded " + (day ? "on " : "") + when + "."),
  joined(make("p", "beside"), (day && found.until < found.to ? [-1] : [-1, 1]).map(function (by) {
    const one = beside(by);
    const link = make("a", "", day ? nearDay(one.day) : span(...range(one)));
    link.href = page.link("work", here(one));
    return link;
  })));
  return block;
}

/* Several days */

/* The rows of the table: the pieces of work, then the sums of what the days have. Each has the
   minutes of every day. */
function rows() {
  return found.pieces.filter(function (one) { return one.counts; }).map(function (one) {
    return { piece: one.id, name: one.title, minutes: one.minutes, sum: one.sum };
  }).concat([["Work", found.work], ["No work", found.no_work], ["Without a name", found.unnamed]]
    .map(function ([name, minutes]) {
      return { name: name, minutes: minutes, sum: total(minutes) };
    }).filter(function (one, index) { return !index || one.sum; }));
}

/* The places of the days that have a column. A Saturday and a Sunday without time have none. */
function columns() {
  return found.days.map(function (day, index) { return index; }).filter(function (index) {
    return weekday(found.days[index]) < 5 || rows().some(function (one) {
      return one.minutes[index];
    });
  });
}

/* A length as the table has it, 2:50, and nothing where there is none. */
function clocked(minutes) {
  const rest = minutes % 60;
  return minutes ? Math.floor(minutes / 60) + ":" + (rest < 10 ? "0" : "") + rest : "";
}

/* The table: a row for each piece and a column for each day. A number leads to its day, and a title
   to its piece. It can be wider than the window, and is moved to the side within its own room. */
function table() {
  const days = columns();
  const block = make("li", "table");
  const all = block.appendChild(make("table"));
  function cell(row, tag, className, inside) {
    const one = make(tag, className);
    one.append(inside);
    return row.appendChild(one);
  }
  function toDay(index, says) {
    const link = make("a", "", says);
    link.href = page.link("work", { date: found.days[index] });
    return link;
  }
  const head = all.appendChild(make("thead")).appendChild(make("tr"));
  cell(head, "th", "name", "Piece of work").scope = "col";
  days.forEach(function (index) {
    cell(head, "th", "", toDay(index, barDay(found.days[index]))).scope = "col";
  });
  cell(head, "th", "sum", "Sum").scope = "col";
  const body = all.appendChild(make("tbody"));
  const foot = all.appendChild(make("tfoot"));
  rows().forEach(function (one) {
    const row = one.piece ? body.appendChild(make("tr"))
      : foot.appendChild(make("tr", one.name === "Work" ? "" : "aside"));
    const name = one.piece ? make("a") : make("span", "", one.name);
    if (one.piece) {
      name.append(quoted("", one.name));
      name.href = page.link("work", Object.assign({ piece: one.piece }, here()));
    }
    cell(row, "th", "name", name).scope = "row";
    days.forEach(function (index) {
      cell(row, "td", "", one.minutes[index] ? toDay(index, clocked(one.minutes[index])) : "–");
    });
    cell(row, "td", "sum", clocked(one.sum) || "–");
  });
  /* A browser takes a number for visible that lies behind the sums. It is brought out for the
     keyboard alone: under a pointer that is pressed there the table must not move. */
  block.addEventListener("focusin", function (event) {
    if (event.target.matches(":focus-visible")) {
      event.target.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  });
  return block;
}

/* Move a table that is wider than its room until the day of today is in sight, beside the sums. A
   month begins with its first day, and late in it whatever was done last would lie outside. */
function toToday(block) {
  const today = dayOf();
  if (found.days.includes(today)) {
    const { cells } = block.firstChild.rows[0];
    const last = columns().filter(function (index) { return found.days[index] <= today; }).length;
    block.scrollLeft = cells[last].getBoundingClientRect().right -
      cells[cells.length - 1].getBoundingClientRect().left;
  }
}

/* The table as text, with a tab between two cells, so that a program for tables takes it as cells.
   Such a program would work out a title that begins like a formula. An agent wrote the title from
   what stood on a screen, so an apostrophe goes in front of it. */
function tabbed() {
  const days = columns();
  return [["Piece of work"].concat(days.map(function (index) { return found.days[index]; }), "Sum")]
    .concat(rows().map(function (one) {
      const name = line(one.name);
      return [(/^[=+\-@]/.test(name) ? "'" : "") + name].concat(days.map(function (index) {
        return clocked(one.minutes[index]);
      }), clocked(one.sum));
    })).map(function (cells) { return cells.join("\t"); }).join("\n");
}

/* A line for each day and piece of work, with what was done, for a report. */
function reported() {
  return found.days.flatMap(function (day, index) {
    return found.pieces.filter(function (one) {
      return one.counts && one.minutes[index];
    }).map(function (one) {
      return [longDay(day) + ": " + line(one.title) + ", " + lasted(one.minutes[index]) + "."]
        .concat(one.sentences[index].map(function (said) { return line(said.text); })).join(" ");
    });
  }).join("\n");
}

/* The two buttons under the table. Where the browser does not let the page copy, the text is shown
   for the person to copy it. */
function copies() {
  const block = make("li", "copies");
  [["Copy the table", tabbed()],
   ["Copy with sentences", reported()]].forEach(function ([says, text]) {
    const button = make("button", "quiet", says);
    const denied = make("p", "trouble");
    const source = make("pre", "", text);
    button.type = "button";
    denied.setAttribute("role", "alert");
    copier(button, source, denied, page.aloud);
    block.append(joined(make("p", "controls"), [button]), denied, source);
  });
  return block;
}

/* One piece */

/* Where a piece stopped: the picture of its last minute, which leads to that moment, when that was,
   and what is known of it. */
function stopped() {
  const one = found.stopped;
  const block = make("li", "rest");
  const facts = make("div", "then");
  const place = make("div", "shot");
  facts.append(joined(make("p"), [make("span", "", longDay(dayOf(one.at)) + ", "),
                                  film(one.from, one.to, [one.client]),
                                  make("span", "", "(" + lasted(one.minutes) + ")")]));
  if (one.sentence) {
    facts.append(joined(make("p", "told"), [quoted("", one.sentence)]));
  }
  if (one.head) {
    facts.append(worded("p", "told", ["On the screen then: ", { quoted: line(one.head) }]));
  }
  if (one.film === "kept") {
    pictured(place, one);
  } else {
    place.append(make("p", "hint", "The picture of that moment is no longer kept."));
  }
  block.append(headed("Where it stopped", null), joined(make("div", "stopped"), [place, facts]));
  return block;
}

/* Ask for the picture of a moment. Where none comes, the page says why in its place. */
async function pictured(place, one) {
  const link = make("a");
  const image = link.appendChild(make("img"));
  link.href = page.link("timeline", Object.assign({ day: dayOf(one.at), client: one.client,
                                                    at: one.at }, here()));
  image.alt = "The screen at " + minute(one.at);
  image.addEventListener("load", function () { URL.revokeObjectURL(image.src); });
  try {
    image.src = URL.createObjectURL(await (await page.ask("frame", { job: page.job().slug },
      { client: one.client, at: one.at, width: WIDTH })).blob());
    place.append(link);
  } catch (trouble) {
    place.append(make("p", "hint", sentence(trouble)));
  }
}

/* A day of a piece. */
function dayOfPiece(one) {
  const block = make("li", "piece");
  const link = make("a", "", longDay(one.day));
  link.href = page.link("work", { date: one.day });
  block.append(headed(link, one.minutes), ...written(one), timed(one));
  return block;
}

/* What was joined to a piece, and is taken apart again with one press. */
function joinedTo() {
  const block = make("li", "rest");
  const list = make("ul");
  const all = found.piece.joined.map(function (one) { return "work-apart-" + one.id; });
  list.append(...found.piece.joined.map(function (one, index) {
    const name = quoted("", one.title);
    name.id = "work-joined-" + one.id;
    return joined(make("li", "loose"), page.changes() ? [name, button(all[index], "Take apart",
      function () {
        return change({
          steps: [{
            act: joining,
            body: { piece: one.id, into: null },
            back: { piece: one.id, into: found.piece.id },
            says: [{ quoted: one.title }, " is a piece of its own again, on every day."]
          }],
          then: all.slice(index + 1),
          undone: [all[index]]
        });
      }, name.id)] : [name]);
  }));
  block.append(headed("Joined to it", null), list);
  return block;
}

/* What fields are made of beside their own part of the list: which of these are open, and the
   pieces that they propose. */
function drafted(ids) {
  const open = ids.filter(function (id) { return drafts.has(id); });
  return open.length ? [open, choices()] : null;
}

/* What is said below the line of the sum. */
function explained() {
  if (shown.kind === "day") {
    return ["Each time opens its place in the Timeline."];
  }
  if (shown.kind !== "piece") {
    return ["A number opens its day, and a title its piece of work."];
  }
  const { writer, was, counts } = found.piece;
  return [NAMED[writer] ? [NAMED[writer]] : [], was ? ["an agent called it ", { quoted: was }] : [],
          counts ? [] : ["no work, and in no sum"]].filter(function (one) {
    return one.length;
  }).flatMap(function (one, index) { return index ? [" · "].concat(one) : one; });
}

/* What the list has, each block with a name, with what it is made of, and with the function that
   makes it. */
function blocks() {
  if (shown.kind === "day") {
    return ofDay();
  }
  if (shown.kind !== "piece") {
    return [found.work, found.no_work, found.unnamed, found.out].some(function (minutes) {
      return minutes.some(Boolean);
    }) ? [["table", found, table], ["copies", found, copies]] : [];
  }
  const computers = called(lengths());
  return [["stopped", found.stopped, stopped]].concat(found.piece.days.map(function (one) {
    return [one.day, [one, computers], function () { return dayOfPiece(one); }];
  }), found.piece.joined.length ? [["joined", found.piece.joined, joinedTo]] : []);
}

/* Of a day: the pieces that count, the one with the most time first, then those that are no work,
   and the rest. */
function ofDay() {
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
                           found.windows || "",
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
   made anew, that goes to the same time in the new one, or else to the heading of the view. */
function told() {
  const place = document.activeElement.id;
  const within = parts.list.contains(document.activeElement);
  const before = parts.blocks;
  const list = blocks();
  parts.blocks = new Map();
  const made = list.map(function ([name, of, fresh]) {
    const text = JSON.stringify([here(), of]);
    const old = before.get(name);
    const one = old && old.text === text ? old : { text: text, element: fresh() };
    parts.blocks.set(name, one);
    return one.element;
  }).filter(Boolean);
  const some = made.length > 0;
  put(parts.sum, some ? summed() : "");
  lines(parts.how, "span", "", some ? [explained()] : []);
  put(parts.unread, some && shown.kind === "day" ? unread() : "");
  ordered(parts.list, some ? made : [nothing()]);
  parts.list.hidden = false;
  const several = parts.blocks.get("table");
  if (several && several !== before.get("table")) {
    toToday(several.element);
  }
  if (place && byId(place)) {
    byId(place).focus({ preventScroll: true });
  } else if (within && document.activeElement === document.body) {
    page.focus(byId("title"));
  }
}

/* Making the view */

function steer(says, act) {
  const button = make("button", "", says);
  button.type = "button";
  button.addEventListener("click", function () { return load(act()); });
  return button;
}

/* Bring the heading, and what stands over the list to lead elsewhere, in line with what is
   shown. */
function steered() {
  const kind = shown.kind;
  const day = shown.day || dayOf();
  parts.moves.hidden = kind === "piece";
  parts.film.hidden = kind !== "day";
  parts.back.hidden = kind !== "piece";
  if (kind === "piece") {
    const { date, week } = shown.back;
    page.title(found ? line(found.piece.title) : "Work");
    parts.back.textContent = "Back to " + (date ? nearDay(date) : week ? "the week"
      : shown.back.month ? "the month" : "the work of today");
    parts.back.href = page.link("work", shown.back);
    return;
  }
  page.title("Work " + (kind === "day" ? "on " + longDay(day)
    : "from " + span(...range({ kind: kind, day: day }))));
  parts.kinds.forEach(function (one) {
    one.button.setAttribute("aria-pressed", String(one.kind === kind));
  });
  parts.arrows.forEach(function (one, index) {
    one.setAttribute("aria-label", STEERS[kind][index + 1]);
  });
  put(parts.label, STEERS[kind][3]);
  parts.day.value = day;
  parts.film.href = page.link("timeline", { day: day, date: day });
}

function made() {
  parts = {
    day: make("input"), label: make("label", "visually-hidden"), moves: make("span", "moves"),
    film: make("a", "", "This day in the Timeline"), back: make("a"),
    kinds: Object.keys(STEERS).map(function (kind) {
      return { kind: kind, button: steer(STEERS[kind][0], function () {
        return { kind: kind, day: shown.day || dayOf() };
      }) };
    }),
    arrows: ["\u2190", "\u2192"].map(function (sign, index) {
      return steer(sign, function () { return beside(index ? 1 : -1); });
    }),
    sum: make("p", "said"), how: make("p", "hint"), unread: make("p", "hint"),
    list: make("ol", "worked"), done: make("p"), blocks: new Map()
  };
  parts.day.type = "date";
  parts.day.required = true;
  parts.day.id = parts.label.htmlFor = "work-day";
  parts.day.addEventListener("change", function () {
    return startOf(parts.day.value) === null ? null
      : load({ kind: shown.kind, day: parts.day.value });
  });
  parts.done.id = "work-done";
  /* A screen reader reads the line out when something else is chosen. */
  parts.sum.setAttribute("role", "status");
  joined(parts.moves, parts.kinds.map(function (one) { return one.button; }).concat(
    parts.arrows[0], parts.label, parts.day, parts.arrows[1]));
  const place = make("section", "record");
  place.hidden = true;
  record = records.room(page, place, function (at) {
    return page.link("timeline", Object.assign({ day: dayOf(at), at: at }, here()));
  }, true);
  byId("view-work").append(joined(make("p", "days"), [parts.moves, parts.film, parts.back]),
    place, parts.sum, parts.how, parts.unread, parts.list, parts.done);
}
