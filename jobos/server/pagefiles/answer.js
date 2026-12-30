/* An answer of the person's agent as elements of the page.

   A model wrote it, out of what stood on a screen and in a chat, so it can hold whatever somebody
   wrote there. Of its Markdown the page shows paragraphs, lists, bold words and code. Everything
   else stands there as the signs that it is, an address among them, and leads nowhere. One form
   becomes a link: that of a time to the same time of a day, as in [10:17](jobos:2026-03-14T10:17),
   which the agent is asked to use (`jobos.hermes_plugin.section`). An agent that was asked for the
   very moment writes its seconds into the brackets, so these may stand there too. */

import { make } from "./common.js";
import { read, when } from "./clock.js";

/* A line that begins an item of a list, with its number where it has one, and a line that begins or
   ends a block of code. */
const ITEM = /^(\s*)(?:[-*\u2022]|(\d{1,3})[.)])\s+(.*)$/;
const FENCE = /^\s*\x60{3}/;

/* What has a form of its own within a line: code between two backticks (60 in hexadecimal), bold
   words, and what may be a moment. */
const WITHIN = /(\x60[^\x60]+\x60|\*\*[^*]+\*\*|\[[\d:]{5,8}\]\(jobos:[\dT:-]{16,19}\))/;
const MOMENT_OF = /^\[(\d\d:\d\d)(:\d\d)?\]\(jobos:(\d{4}-\d\d-\d\d)T\1(?:\2)?\)$/;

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

/* The link to a moment by the clock of the job. Signs that name no time of a day stay signs. */
function moment(piece, linked) {
  const found = MOMENT_OF.exec(piece);
  const says = found ? found[1] + (found[2] || "") : "";
  const at = found ? read(found[3], says)[0] : undefined;
  if (at === undefined) {
    return piece;
  }
  const link = make("a", "", says);
  link.href = linked(at);
  link.title = when(at);
  return link;
}
