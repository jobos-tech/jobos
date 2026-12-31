/* The page's clock: no other file of its script reads one, and none writes a day or a time.

   It goes by the time zone of the job that was chosen, and by the clock of the computer on which
   the browser runs where none was, where the job has no zone, and where the browser does not know
   it. A day is written as the reader's language writes it. A time has the hours 0 to 23 in every
   language, as the agent's tools and the commands write it. The two fields for the ends of a
   stretch are drawn by the browser, which shows a time there in its own way.

   A moment is a number of seconds since 1970, and a day is a text such as 2026-03-14. An address
   has a moment as a text, and what writes a time or asks for the day of a moment takes that too.
   What the clock shows at a moment is reckoned as a number as well: the date and time, read as if
   it were UTC. The two are apart by the offset, and everything else follows from that. So each
   function that reckons takes a function from a moment to its offset as its last argument, and goes
   by the page's own (`offset`) where it gets none.

   Clocks are put forward and back. A day can have 23 or 25 hours then, so a day is always found by
   its date and never by adding 24 hours. A date and time can be no moment or two, and one that is
   two is written with its offset. */

const HOUR = 3600;

/* No clock is further from UTC than this many seconds, and none is changed twice within twice that
   time. So the offsets this long before and after a date and time, read as if it were UTC, are the
   only two by which the clock can show it. */
const FURTHEST = 15 * HOUR;

/* The forms in which the page writes a time and a day. An hour and a day alone are written from
   what the clock shows, which is reckoned as if it were UTC. */
const FORMS = {
  time: { hour: "2-digit", minute: "2-digit", second: "2-digit" },
  minute: { hour: "2-digit", minute: "2-digit" },
  when: { dateStyle: "medium", timeStyle: "short" },
  hour: { hour: "numeric", timeZone: "UTC" },
  day: { weekday: "long", year: "numeric", month: "long", day: "numeric", timeZone: "UTC" },
  date: { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" },
  span: { month: "long", day: "numeric", timeZone: "UTC" },
  near: { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" },
  weekday: { weekday: "short", timeZone: "UTC" },
  number: { day: "numeric", timeZone: "UTC" }
};

/* The form that the offset is read from. Nobody sees it, and it is the same in every language. */
const NUMBERS = {
  calendar: "gregory", numberingSystem: "latn", hourCycle: "h23", year: "numeric",
  month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric"
};

/* The job that was chosen, whether the browser knows its zone, and the formats by the clock that
   the page goes by. */
let whom = null;
let known = true;
let shows = formats();

/* The formats by a zone, and by the browser's own clock without one. Raises an error for a zone
   that the browser does not know. */
function formats(zone) {
  const made = {
    numbers: new Intl.DateTimeFormat("en", Object.assign({ timeZone: zone }, NUMBERS))
  };
  Object.keys(FORMS).forEach(function (name) {
    made[name] = new Intl.DateTimeFormat(undefined,
      Object.assign({ timeZone: zone, hourCycle: "h23" }, FORMS[name]));
  });
  return made;
}

/* Go by the clock of this job from now on, which has a `slug` and a `zone` as `page.job()` gives
   them. Whether the browser knows the zone is asked by making a format with it, because its own
   list of names can lack one that it knows. */
export function chosen(job) {
  const zone = job.zone || undefined;
  whom = job;
  try {
    shows = formats(zone);
    known = true;
  } catch (error) {
    shows = formats();
    known = false;
  }
}

/* Whose clock the times of the page go by. */
export function whose() {
  if (!whom) {
    return "Times are this browser's clock.";
  }
  if (!whom.zone) {
    return "Times are this browser's clock: " + whom.slug + " has no time zone yet.";
  }
  return known ? "Times are " + whom.slug + "'s clock (" + whom.zone + ")."
    : "Times are this browser's clock, because it does not know the time zone " + whom.zone + ".";
}

/* Whether the browser knows a time zone of this name. */
export function knows(zone) {
  try {
    formats(zone);
  } catch (error) {
    return false;
  }
  return true;
}

/* The names of the time zones that the browser lists, to choose from. It can know others too, and
   an older one lists none. */
export function zones() {
  return Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : [];
}

/* The name of the zone by which the browser's own clock goes. */
export function ownZone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/* Reckoning */

function two(number) {
  return (number < 10 ? "0" : "") + number;
}

/* An offset as it stands behind a time: hours and minutes with their sign. */
function signed(seconds) {
  const minutes = Math.floor(Math.abs(seconds) / 60);
  return (seconds < 0 ? "-" : "+") + two(Math.floor(minutes / 60)) + ":" + two(minutes % 60);
}

/* What the clock shows at a moment, as a `Date` that has it by UTC. */
function dateAt(moment, clock) {
  return new Date((Number(moment) + clock(moment)) * 1000);
}

/* The day of such a `Date`. */
function written(date) {
  return date.getUTCFullYear() + "-" + two(date.getUTCMonth() + 1) + "-" + two(date.getUTCDate());
}

/* The 0:00 of a day as such a `Date`. Null for a text that is no day of the calendar. */
function dateOf(day) {
  const found = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day || "");
  if (!found) {
    return null;
  }
  const date = new Date(Date.UTC(Number(found[1]), Number(found[2]) - 1, Number(found[3])));
  return written(date) === day ? date : null;
}

/* How many seconds the clock is ahead of UTC at a moment, and below 0 where it is behind: by so
   much what the browser shows of the moment, read as if it were UTC, is later than the moment. */
export function offset(moment) {
  const second = Math.floor(moment);
  const shown = {};
  shows.numbers.formatToParts(second * 1000).forEach(function (part) {
    shown[part.type] = Number(part.value);
  });
  return Date.UTC(shown.year, shown.month - 1, shown.day, shown.hour, shown.minute,
    shown.second) / 1000 - second;
}

/* The moments at which the clock shows a date and time, which is given in seconds as if it were
   UTC. That is one for most, none where the clock is put forward over it, and two in the order of
   time where it comes twice. */
export function moments(shown, clock = offset) {
  const before = clock(shown - FURTHEST);
  const after = clock(shown + FURTHEST);
  return (before === after ? [before] : [before, after]).filter(function (ahead) {
    return clock(shown - ahead) === ahead;
  }).map(function (ahead) {
    return shown - ahead;
  });
}

/* The first second after `first` that has another offset than `first`. `last` has another one. */
function changed(first, last, clock) {
  const before = clock(first);
  while (last - first > 1) {
    const middle = Math.floor((first + last) / 2);
    if (clock(middle) === before) {
      first = middle;
    } else {
      last = middle;
    }
  }
  return last;
}

/* The moments between `first` and `last` at which the clock is changed: each is the first second
   that has another offset than the second before it. */
export function turns(first, last, clock = offset) {
  const found = [];
  const end = Math.ceil(last) - 1;
  for (let from = Math.floor(first); from < end; from += 2 * FURTHEST) {
    const to = Math.min(from + 2 * FURTHEST, end);
    if (clock(from) !== clock(to)) {
      found.push(changed(from, to, clock));
    }
  }
  return found;
}

/* The day on which a moment lies, or today where none is given. */
export function dayOf(moment = Date.now() / 1000, clock = offset) {
  return written(dateAt(moment, clock));
}

/* Another day, `by` days later, or earlier where the number is below 0. */
export function moved(day, by) {
  const date = dateOf(day);
  date.setUTCDate(date.getUTCDate() + by);
  return written(date);
}

/* How many days a day is later than another one. */
export function daysBetween(first, last) {
  return (dateOf(last) - dateOf(first)) / 1000 / HOUR / 24;
}

/* The first second of a day, which is the first at which the clock shows its date. Null for a text
   that is no day. */
export function startOf(day, clock = offset) {
  const date = dateOf(day);
  if (!date) {
    return null;
  }
  const shown = date.getTime() / 1000;
  const found = moments(shown, clock);
  /* Where the clock is put forward over midnight, the day begins with that change. Midnight would
     lie before the change by the later offset, and not before it by the earlier one. */
  return found.length ? found[0]
    : changed(shown - clock(shown + FURTHEST), shown - clock(shown - FURTHEST), clock);
}

/* The hours of a day in the order of time, each as `{ start, name, label }`. */
export function hours(day, clock = offset) {
  return marks(startOf(day, clock), startOf(moved(day, 1), clock), clock);
}

/* The same for any other stretch. An hour begins with the stretch, where the clock shows a full
   hour, and where the clock is changed, and it ends where the next one begins. Its `name` is the
   hour that the clock shows then, `0` to `23`, and its `label` the same as the reader's language
   writes it, such as 09 or 9 Uhr. Where the clock shows that hour before a change and after it, the
   offset stands behind both, also when only one of the two lies in the stretch. */
export function marks(first, last, clock = offset) {
  const changes = turns(first - 2 * FURTHEST, last + 2 * FURTHEST, clock);
  const found = [];
  let start = first;
  while (start < last) {
    const ahead = clock(start);
    const full = Math.floor((start + ahead) / HOUR) * HOUR;
    const twice = changes.some(function (change) {
      return full < change + clock(change - 1) && change + clock(change) < full + HOUR;
    });
    const behind = twice ? " " + signed(ahead) : "";
    found.push({ start: start, name: new Date(full * 1000).getUTCHours() + behind,
                 label: hour(start, clock) + behind });
    start = Math.min.apply(null, changes.filter(function (change) {
      return change > start;
    }).concat(full + HOUR - ahead));
  }
  return found;
}

/* The last hours before a moment, or before now where none is given, as `{ start, end }`. They end
   with the hour that runs then (`marks`) and are thirteen hours long, so that the last twelve are
   in them whole. */
export function lastHours(moment = Date.now() / 1000, clock = offset) {
  const now = Math.floor(moment);
  const end = marks(now, now + HOUR + 1, clock)[1].start;
  return { start: end - 13 * HOUR, end: end };
}

/* How many seconds ago a moment was. */
export function ago(moment) {
  return Date.now() / 1000 - moment;
}

/* The moments of a time that a person typed for a day, 10:15 or 10:15:30, and none for any other
   text. A time that comes twice on the day has two, in the order of time. One that the day has not
   is read by the offset before the change, and `wall` gives another time for that moment. */
export function read(day, text, clock = offset) {
  const found = /^([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$/.exec(text);
  const date = dateOf(day);
  if (!found || !date) {
    return [];
  }
  const shown = date.getTime() / 1000 + Number(found[1]) * HOUR + Number(found[2]) * 60 +
    Number(found[3] || 0);
  const all = moments(shown, clock);
  return all.length ? all : [shown - clock(shown - FURTHEST)];
}

/* The same way back: the time that the clock shows at a moment, HH:MM:SS, for a field. */
export function wall(moment, clock = offset) {
  const date = dateAt(moment, clock);
  return [date.getUTCHours(), date.getUTCMinutes(), date.getUTCSeconds()].map(two).join(":");
}

/* Writing */

/* What stands behind a time that comes twice: its offset. Nothing stands behind another one, unless
   the offset is to stand there `always`. */
function behind(moment, always) {
  const ahead = offset(moment);
  return always || moments(Number(moment) + ahead).length > 1 ? " " + signed(ahead) : "";
}

function told(form, moment, always) {
  return shows[form].format(moment * 1000) + behind(moment, always);
}

/* Hours, minutes and seconds, those of now without a moment. */
export function time(moment = Date.now() / 1000) {
  return told("time", moment);
}

/* The same, always with its offset. */
export function timed(moment) {
  return told("time", moment, true);
}

/* Hours and minutes. */
export function minute(moment) {
  return told("minute", moment);
}

/* The nearest minute, by which every end is told that is told in minutes: a recording can end with
   the last second of its period. */
export function nearest(moment) {
  return Math.floor((moment + 30) / 60) * 60;
}

/* A day and a time. */
export function when(moment) {
  return told("when", moment);
}

/* A day and a time with its offset, 2026-03-14 08:00:00 +01:00, as a command of the server prints
   them. It is for a text that is read away from the page, where nothing says whose clock it is. */
export function exact(moment) {
  return dayOf(moment) + " " + wall(moment) + " " + signed(offset(moment));
}

/* From when to when something lasted. The reader's language writes once what both ends share, such
   as their day, and the page's word stands between them. It has no place for an offset. */
export function fromTo(from, to) {
  const ends = [when(from), when(to)];
  if (behind(from) || behind(to)) {
    return Array.from(new Set(ends)).join(" to ");
  }
  const parts = shows.when.formatRangeToParts(from * 1000, to * 1000);
  return parts.map(function (part, index) {
    const next = parts[index + 1];
    return next && next.source === "endRange" && part.source !== next.source ? " to " : part.value;
  }).join("");
}

/* The hour alone. It never has an offset: `marks` tells two apart. */
export function hour(moment, clock = offset) {
  return shows.hour.format(dateAt(moment, clock));
}

/* A day in words. It is written from its date and not from a moment of it, because a day that the
   clock passes over has none. */
export function longDay(day) {
  return shows.day.format(dateOf(day));
}

/* The same in short, without the year, as it stands under an hour. */
export function shortDay(day) {
  return shows.date.format(dateOf(day));
}

/* A day in words without its year, for one that is among others of the same weeks. */
export function nearDay(day) {
  return shows.near.format(dateOf(day));
}

/* A day as it stands under a bar, as in Mon 9: the shortest that tells it from the days beside it.
   Its two halves are written apart, because not every language that has the day of the week first
   in a longer form has it first here. */
export function barDay(day) {
  return shows.weekday.format(dateOf(day)) + " " + shows.number.format(dateOf(day));
}

/* The days from one to a later one, as in March 8 to 14. The month stands there once where it is
   that of both, and the years where the two days have not the same. Between the two the reader's
   language has a sign of its own, and here stands the word that the page has between two times. */
export function span(first, last) {
  const parts = shows.span.formatRangeToParts(dateOf(first), dateOf(last));
  return parts.map(function (part, index) {
    return index && parts[index - 1].source === "startRange" && part.source === "shared"
      ? " to " : part.value;
  }).join("");
}

/* The time of something that an agent has read, a line of the server (`jobos.server.reads`), as it
   stands in its sentence. A time of `day` is told without that day, which the person has before
   them. Whole days are told as days, and so is the time of a search. */
export function timeOfReading(one, day) {
  if (one.form === "moment" || one.form === "start") {
    return dayOf(one.first) === day ? minute(one.first) : when(one.first);
  }
  const ends = dayOf(one.last - 1);
  if (one.first === null) {
    return "every day up to " + spannedDays(ends, ends);
  }
  const begins = dayOf(one.first);
  if (one.form === "days" || wholeDays(one)) {
    return spannedDays(begins, ends);
  }
  if (begins !== day || dayOf(one.last) !== day) {
    return fromTo(one.first, one.last);
  }
  const both = [minute(one.first), minute(one.last)];
  return both[0] === both[1] ? both[0] : both.join(" to ");
}

/* The days from one to another. They have their year where it is not the one that runs. */
function spannedDays(first, last) {
  if (first.slice(0, 4) === dayOf().slice(0, 4)) {
    return span(first, last);
  }
  return first === last ? longDay(first) : longDay(first) + " to " + longDay(last);
}

/* Whether the time of such a line is made of whole days. */
export function wholeDays(one) {
  return one.first === startOf(dayOf(one.first)) &&
    one.last === startOf(moved(dayOf(one.last - 1), 1));
}
