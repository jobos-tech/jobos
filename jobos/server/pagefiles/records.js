/* The record that an agent wrote: of a meeting, over its words in the Timeline, and of a day, over
   what that went to in Work. Each of the two views has a place for one (`room`) and says which it
   shows.

   The text is made out of what was said and of what stood on screens, so it can hold whatever
   somebody said or wrote there. `answer.js` says what of it is more than text on the page. Nobody
   changes a record here, and nothing is kept of one: where the server has it no more, because it
   was removed or a deletion took it along, it is gone from the page with the next answer. */

import { blocks } from "./answer.js";
import { byId, empty, make, pressed, put, quoted, sentence } from "./common.js";
import { dayOf, minute, when } from "./clock.js";

/* So many lines, and so many characters, can a record have that is shown whole. Of a longer one the
   first ones stand there until the person asks for all: up to so many of both. */
const WHOLE = [12, 900];
const FIRST = [8, 600];

/* A text is cut at a blank where one is among so many characters before the place. */
const WORD = 40;

/* Who wrote it, by the word of the server. */
const BY = { agent: "Your agent wrote this" };

/* Room for a record in the element `holder`. It has two functions: `show` a record, and ask for it
   `again`. What `linked` gives is the address of a moment on the timeline. The title stands over
   the text where the place is `headed`: over the words of a meeting the view has it already. */
export function room(page, holder, linked, headed = false) {
  const line = make("p", "hint");
  const text = make("div", "answer");
  const more = pressed("", function () {
    all = !all;
    written();
    if (!all) {
      holder.scrollIntoView({ block: "nearest" });
    }
  });
  let head = null;
  let which = null;       /* what it is the record of, `{ meeting }` or `{ day }`, and the record */
  let record = null;
  let all = false;        /* whether the person has asked for all of a long one */
  let turn = 0;

  holder.append(line, text, more);

  /* Write the title and the text, or the first lines of a long one. */
  function written() {
    if (head) {
      head.remove();
    }
    head = headed && record ? holder.insertBefore(make("h2"), line) : null;
    if (head) {
      head.append(quoted("titled", record.title));
    }
    empty(text);
    text.append(...blocks(record ? record.text : "", linked));
    const long = behind(text, ...WHOLE) !== null;
    if (long && !all) {
      cut(behind(text, ...FIRST));
    }
    more.hidden = !long;
    put(more, all ? "Show less" : "Show all");
    more.setAttribute("aria-expanded", String(all));
  }

  /* Show the answer of the server. What is there already stays as it is, with the keyboard's place
     and what is marked in it. -> whether it is another record than before, or none any more. */
  function told(found) {
    const other = JSON.stringify(found) !== JSON.stringify(record);
    const held = holder.contains(document.activeElement);
    record = found;
    put(line, found ? BY[found.by] + (dayOf(found.changed) === dayOf()
      ? " at " + minute(found.changed) : " on " + when(found.changed)) + "." +
      (found.older ? " More of the meeting's words have come since." : "") : "");
    if (other) {
      written();
    }
    holder.hidden = !found;
    if (held && !holder.contains(document.activeElement)) {
      page.focus(byId("title"));
    }
    return other;
  }

  async function ask() {
    const mine = ++turn;
    if (!which) {
      return false;
    }
    let found;
    try {
      found = await (await page.ask("record", { job: page.job().slug }, which)).json();
    } catch (trouble) {
      if (mine === turn && !record) {
        put(line, sentence(trouble));
        holder.hidden = false;
      }
      return false;
    }
    return mine === turn && told(found.record);
  }

  return {
    /* Show the record of this meeting or of this day, or none (null). That of another one goes at
       once. */
    show: function (next) {
      if (JSON.stringify(next) !== JSON.stringify(which)) {
        which = next;
        all = false;
        told(null);
      }
      return ask();
    },
    again: ask
  };
}

/* Where these blocks have had so many lines or so many characters: from there to their end. Null
   where they end before that. */
function behind(holder, lines, signs) {
  const texts = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
  const rest = document.createRange();
  let block = null;
  let line = 0;
  let sign = 0;
  rest.selectNodeContents(holder);
  while (texts.nextNode()) {
    const text = texts.currentNode;
    const own = text.parentNode.closest("p, li, pre");
    line += own !== block || text.data[0] === "\n" ? 1 : 0;
    if (line > lines) {
      if (own === block) {
        rest.setStart(text, 0);
      } else {
        rest.setStartBefore(own);
      }
      return rest;
    }
    if (sign + text.length > signs) {
      const blank = text.data.lastIndexOf(" ", signs - sign);
      rest.setStart(text, blank > signs - sign - WORD ? blank : signs - sign);
      return rest;
    }
    block = own;
    sign += text.length;
  }
  return null;
}

/* Take away what comes from there on, and say so where that is in the middle of a line. */
function cut(rest) {
  const within = rest.startContainer.nodeType === Node.TEXT_NODE && rest.startOffset > 0;
  rest.deleteContents();
  if (within) {
    rest.insertNode(document.createTextNode(" \u2026"));
  }
}
