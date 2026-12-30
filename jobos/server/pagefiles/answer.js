/* An answer of the person's agent as elements of the page.

   A model wrote it, out of what stood on a screen and in a chat, so it can hold whatever somebody
   wrote there. Of its Markdown the page shows paragraphs, lists, bold words and code. Everything
   else stands there as the signs that it is, an address among them, and leads nowhere. One form
   becomes a link: words with a day and a time behind them, as in [10:17](jobos:2026-03-14T10:17),
   which the agent is asked to use (`jobos.hermes_plugin.section`). The words are text and nothing
   else, and whatever they say, the link leads to that moment on the page's own timeline.

   Two kinds of moment are no link, and of these the words stand there as text. One is still to
   come, such as that of an appointment, so there is nothing to see at it. Of the other the words
   are a time and not the one behind them, so nobody can tell which of the two is meant. */

import { make } from "./common.js";
import { ago, read, when } from "./clock.js";

/* A line that begins an item of a list, with its number where it has one, and a line that begins or
   ends a block of code. */
const ITEM = /^(\s*)(?:[-*\u2022]|(\d{1,3})[.)])\s+(.*)$/;
const FENCE = /^\s*\x60{3}/;

/* What has a form of its own within a line: code between two backticks (60 in hexadecimal), bold
   words, and what may be a moment. Of a moment the words, the day and the time. */
const WITHIN = /(\x60[^\x60]+\x60|\*\*[^*]+\*\*|\[[^[\]]+\]\(jobos:[\dT:-]{16,19}\))/;
const MOMENT_OF = /^\[(?!\s*\])([^[\]]+)\]\(jobos:(\d{4}-\d\d-\d\d)T(\d\d:\d\d(?::\d\d)?)\)$/;

/* Words that are a time and nothing else, by a clock of 24 hours or of twice 12. */
const TIME = /^\s*(\d?\d)(:\d\d(?::\d\d)?)(?:\s?([ap])\.?m\.?)?\s*$/i;

/* The elements of an answer. Lines that follow one another are one paragraph, in which each stays a
   line, and items that do are one list. An item that stands further in is marked as one. `linked`
   gives the address of a moment on the timeline. */
export function blocks(text, linked) {
  const all = [];
  let block = null;
  let code = null;
  function begun(tag) {
    block = make(tag);
    block.dir = "auto";     /* its text can be written from the right to the left */
    all.push(block);
    return block;
  }
  text.split("\n").forEach(function (line) {
    const item = ITEM.exec(line);
    if (FENCE.test(line)) {
      code = code ? null : begun("pre").appendChild(make("code"));
      block = null;
    } else if (code) {
      code.append((code.firstChild ? "\n" : "") + line);
    } else if (!line.trim()) {
      block = null;
    } else if (item) {
      const tag = item[2] ? "ol" : "ul";
      if (!block || block.localName !== tag) {
        begun(tag);
        if (item[2]) {
          block.start = Number(item[2]);
        }
      }
      within(block.appendChild(make("li", item[1].length > 1 ? "deeper" : "")), item[3], linked);
    } else {
      if (!block || block.localName !== "p" && !/^\s/.test(line)) {
        begun("p");
      }
      const holder = block.localName === "p" ? block : block.lastChild;
      within(holder, (holder.firstChild ? "\n" : "") + line.trim(), linked);
    }
  });
  return all;
}

/* Put a line into an element, with its code, its bold words and its moments. A sign that begins one
   of these and ends none stands there as a sign. */
function within(element, line, linked) {
  line.split(WITHIN).forEach(function (piece, index) {
    if (index % 2 === 0) {
      element.append(piece);
    } else if (piece[0] === "`") {
      element.appendChild(make("code", "", piece.slice(1, -1)));
    } else if (piece[0] === "*") {
      within(element.appendChild(make("strong")), piece.slice(2, -2), linked);
    } else {
      element.append(moment(piece, linked));
    }
  });
}

/* The link to a moment by the clock of the job, or its words alone where it is to be none. Signs
   that name no time of a day stay signs. */
function moment(piece, linked) {
  const [, words, day, time] = MOMENT_OF.exec(piece) || [];
  if (!read(day, time).length) {
    return piece;
  }
  const says = told(words) || time;
  /* One of the two can have the second, which the other leaves out. */
  const [short, exact] = says.length < time.length ? [says, time] : [time, says];
  const at = exact.startsWith(short) ? read(day, exact)[0] : undefined;
  if (at === undefined || ago(at) < 0) {
    return words;
  }
  const link = make("a", "", words);
  link.href = linked(at);
  link.title = when(at);
  return link;
}

/* The time that words are, as the address of a moment has it, and null where they are something
   else or more than that. */
function told(words) {
  const [, hour, rest, half] = TIME.exec(words) || [];
  if (!hour) {
    return null;
  }
  const hours = half ? Number(hour) % 12 + (/p/i.test(half) ? 12 : 0) : hour;
  return String(hours).padStart(2, "0") + rest;
}
