/* The page's clock: no other file of its script reads one, and none writes a day or a time.

   A moment is a number of seconds since 1970, and a day is a text such as 2026-03-14. Both go by
   the clock and the calendar of the computer on which the browser runs, and a time is written as
   the reader's language writes it.

   A day is from one midnight of that calendar to the next, which is 23 or 25 hours on the two
   days of a year on which the clocks are changed. So a day is always found by its date and never
   by adding 24 hours. */

const seconds = new Intl.DateTimeFormat(undefined,
  { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const minutes = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
const hours = new Intl.DateTimeFormat(undefined, { hour: "numeric" });
const days = new Intl.DateTimeFormat(undefined,
  { weekday: "long", year: "numeric", month: "long", day: "numeric" });
const dated = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function dateAt(moment) {
  return new Date(moment * 1000);
}

function two(number) {
  return (number < 10 ? "0" : "") + number;
}

function written(date) {
  return date.getFullYear() + "-" + two(date.getMonth() + 1) + "-" + two(date.getDate());
}

/* The midnight at which a day begins. Null for a text that is no day of the calendar. */
function dateOf(day) {
  const found = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day || "");
  if (!found) {
    return null;
  }
  const date = new Date(Number(found[1]), Number(found[2]) - 1, Number(found[3]));
  return written(date) === day ? date : null;
}

/* Whose clock the times of the page go by. */
export function whose() {
  return "Times are this browser's clock.";
}

/* How many seconds the clock is ahead of UTC at a moment, and below 0 where it is behind. */
export function offset(moment) {
  return -60 * dateAt(moment).getTimezoneOffset();
}

/* Hours, minutes and seconds. */
export function time(moment) {
  return seconds.format(dateAt(moment));
}

/* Hours and minutes. */
export function minute(moment) {
  return minutes.format(dateAt(moment));
}

/* A day and a time. */
export function when(moment) {
  return dated.format(dateAt(moment));
}

/* The hour alone, as it stands under a bar. */
export function hour(moment) {
  return hours.format(dateAt(moment));
}

/* A day in words. */
export function longDay(day) {
  return days.format(dateOf(day));
}

/* The day on which a moment lies, or today where none is given. */
export function dayOf(moment) {
  return written(moment === undefined ? new Date() : dateAt(moment));
}

/* The first second of a day. Null for a text that is no day. */
export function startOf(day) {
  const date = dateOf(day);
  return date && Math.floor(date.getTime() / 1000);
}

/* Another day, `by` days later, or earlier where the number is below 0. */
export function moved(day, by) {
  const date = dateOf(day);
  return written(new Date(date.getFullYear(), date.getMonth(), date.getDate() + by));
}

/* The moments between `first` and `last` at which the clock is changed: each is the first second
   that has another offset than the second before it. No clock is changed twice within an hour, so
   one second of every hour is looked at, and the change is then found between two of them. */
export function turns(first, last) {
  const found = [];
  const end = Math.ceil(last) - 1;
  for (let from = Math.floor(first); from < end; from += 3600) {
    let before = from;
    let after = Math.min(from + 3600, end);
    if (offset(before) !== offset(after)) {
      while (after - before > 1) {
        const middle = Math.floor((before + after) / 2);
        if (offset(middle) === offset(from)) {
          before = middle;
        } else {
          after = middle;
        }
      }
      found.push(after);
    }
  }
  return found;
}
