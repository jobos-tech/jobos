/* The record that an agent wrote: of a meeting, over its words in the Timeline, and of a day, over
   what that went to in Work. Each of the two views has a place for one (`room`) and says which it
   shows.

   The text is made out of what was said and of what stood on screens, so it can hold whatever
   somebody said or wrote there. `answer.js` says what of it is more than text on the page. Nobody
   changes a record here, and nothing is kept of one: where the server has it no more, because it
   was removed or a deletion took it along, it is gone from the page with the next answer. */

import { failed, gives } from "./agent.js";
import { blocks } from "./answer.js";
import { byId, empty, make, pressed, put, quoted, sentence } from "./common.js";
import { ago, dayOf, daysBetween, minute, when } from "./clock.js";

/* So many lines, and so many characters, can a record have that is shown whole. Of a longer one the
   first ones stand there until the person asks for all: up to so many of both. */
const WHOLE = [12, 900];
const FIRST = [8, 600];

/* What is to be done is among those to its end where it has no more lines than that. */
const TASKS = 14;

/* A line with fewer characters over it, such as those of a heading, is begun without room too. */
const FEW = 100;

/* A text is cut at a blank where one is among so many characters before the place. A line that has
   room for fewer and has no blank there is not begun. */
const WORD = 40;

/* Who wrote it, by the word of the server. */
const BY = { agent: "Your agent wrote this" };

/* What has an agent write the record of a meeting by itself, by how it stands with that. The
   command comes behind. */
const HAS = {
  none: " This has it write one by itself after each meeting in which you spoke: ",
  no_gateway: " By itself it writes none, because no gateway of Hermes runs. This has one start " +
    "by itself: "
};

/* How it stands with what comes by itself. After a run that failed there is a next one. */
const COMES = ["comes", "failed"];

/* A daily pass takes the meetings of fourteen days by the clock of the job, its own day among them.
   The page can go by another clock, by which a day more can lie between: with fewer than so many
   between them the pass takes a meeting by either. */
const PASS_DAYS = 13;

/* Room for a record in the element `holder`. It has two functions: `show` a record, and ask for it
   `again`. What `linked` gives is the address of a moment on the timeline. The title stands over
   the text where the place is `headed`: over the words of a meeting the view has it already. What
   `missing` gives is a line for the place of a record that the server has not, as its parts. */
export function room(page, holder, linked, headed = false, missing = null) {
  const line = make("p", "hint");
  const text = make("div", "answer");
  const more = pressed("", function () {
    all = !all;
    written();
    if (!all) {
      holder.scrollIntoView({ block: "nearest" });
    }
  });
  const instead = make("p", "hint");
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
    const { lines, over } = headings(record ? record.text : "");
    text.append(...blocks(lines.join("\n"), linked));
    const rest = later(text, over && blocks(over.join("\n"), linked).length);
    if (rest && !all) {
      cut(rest);
    }
    more.hidden = !rest;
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

  /* Say this in the place of the record, given as the parts of a line, or nothing. */
  function lacks(parts) {
    const says = make("p");
    says.append(...parts);
    if (instead.textContent !== says.textContent) {
      instead.replaceChildren(...says.childNodes);
    }
    if (!instead.isConnected) {
      holder.after(instead);
    }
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
      if (mine === turn && !record && !instead.textContent) {
        put(line, sentence(trouble));
        holder.hidden = false;
      }
      return false;
    }
    if (mine !== turn) {
      return false;
    }
    if (missing) {
      lacks(found.record ? [] : missing());
    }
    return told(found.record);
  }

  /* Show the record of this meeting or of this day, or none (null). That of another one goes at
     once. */
  function show(next) {
    if (JSON.stringify(next) !== JSON.stringify(which)) {
      which = next;
      all = false;
      told(null);
      if (missing) {
        lacks([]);
      }
    }
    return ask();
  }

  return {
    show: show,
    again: ask,
    /* Show the record of a meeting by the server's answer with its transcript, or none (null).
       Where there is none, a line says how one comes to it: once every word is there, since
       nobody writes one before. The person can go and do that, so the record is asked for as long
       as the line stands. A server that does not say how the agent stands has no line. */
    of: function (answer) {
      const { agent, meeting = {}, turns = [] } = answer || {};
      const none = agent && turns.length && !meeting.note && !meeting.so_far &&
        meeting.transcript === "ready";
      lacks(none ? unwritten(agent, meeting) : []);
      return show(meeting.note || none ? { meeting: meeting.id } : null);
    }
  };
}

/* How one comes to the record of a meeting that has none, as the parts of a line. `agent` is how
   the agent of the job stands, by the word of the server. By itself it takes the meetings in which
   the person spoke, and a daily pass takes the others as well. Where the last run of that failed,
   this is said too. One that the person removed comes only when they ask for it. */
function unwritten(agent, meeting) {
  const { stands, does } = agent.meetings;
  if (meeting.record === "removed") {
    return ["You removed the record of this meeting." +
      (agent.has ? " Your agent writes one again when you ask it to." : "")];
  }
  if (!agent.has) {
    return ["This meeting has no record. An agent writes it, and none has this job. "].concat(
      gives(agent, does, "This gives the job to your Hermes agent: "));
  }
  const away = [agent.meetings, agent.daily].find(function (its) {
    return its.stands === "no_account";
  });
  if (away) {
    return ["This meeting has no record yet, because no account is signed in for your agent. " +
      "This signs one in: ", make("code", "", away.does)];
  }
  const { at } = agent.daily;
  const daily = COMES.includes(agent.daily.stands) &&
    daysBetween(dayOf(meeting.start), at ? dayOf(at) : dayOf()) < PASS_DAYS;
  const itself = COMES.includes(stands);
  const lost = agent.meetings.failed;
  const asked = (daily ? "in its daily pass" + (at ? ", next on " + when(at) + "," : "") + " or "
    : "") + "when you ask it to.";
  return ["This meeting has no record" + (itself && becomes(meeting.handed, lost, asked) ||
    " yet. Your agent writes one " + (itself
      ? "by itself a few minutes after a meeting in which you spoke, and of any other " : "") +
    asked)].concat(
    lost ? failed(" The last run for a record", lost)
      : daily && agent.daily.failed ? failed(" The last daily pass", agent.daily.failed) : [],
    agent.has === "hermes" && HAS[stands] ? [HAS[stands], make("code", "", does)] : []);
}

/* What becomes of a meeting that the agent was `handed`, behind the words that it has no record.
   `lost` is the last run for a record where that failed. Empty where this meeting is as every other
   one: it was not handed out, or nothing has failed and the agent is still to bring its record. */
function becomes(handed, lost, asked) {
  const { began, again } = handed || {};
  if (!handed || !lost && (began || again)) {
    return "";
  }
  if (began && began > lost.at) {
    return " yet. Your agent has been at work on it since " + minute(began) + ".";
  }
  return !again ? ", and no other try follows. Your agent writes one " + asked
    : ago(again) < 0 ? " yet, and the next try comes at about " + minute(again) + "."
    : " yet, and another try follows.";
}

/* The lines of a record, each heading as one in bold, and those `over` its first heading, or null
   where it has none. `blocks` would show the signs of a heading, and take it into the paragraph
   beside it where no empty line is between them. In a block of code nothing is one. */
function headings(text) {
  let code = false;
  let over = null;
  const lines = text.split("\n").flatMap(function (line, index, all) {
    code = code !== line.trimStart().startsWith("\x60\x60\x60");
    const sign = code ? null : /^ {0,3}#{1,6} +(?=\S)/.exec(line);
    over = over || (sign ? all.slice(0, index) : null);
    const words = sign ? line.slice(sign[0].length).trimEnd().replaceAll("**", "") : line;
    /* What can have a form of its own in it keeps that, and the line is plain. */
    const shown = sign && !/[*[\x60]/.test(words) ? "**" + words + "**" : words;
    return sign ? ["", shown, ""] : shown;
  });
  return { lines: lines, over: over };
}

/* What of a record stands there only once the person asks for all, or null where nothing does. Its
   first heading comes behind so many blocks, `over`, which is null where it has none. What is to be
   done is the first list under a heading, in whatever language: an agent is told to begin so. */
function later(holder, over) {
  const long = behind(holder, ...WHOLE);
  if (!long || over === null) {
    return long && behind(holder, ...FIRST);
  }
  const rest = behind(holder, ...FIRST, true);
  let last = Array.from(holder.children).slice(over).find(listed);
  /* One that begins far below is not among the first lines. */
  if (last && long.comparePoint(last, 0) < 0) {
    const tasks = document.createRange();
    tasks.setStartBefore(last);
    while (listed(last.nextElementSibling)) {       /* an empty line between two items */
      last = last.nextElementSibling;
    }
    tasks.setEndAfter(last);
    if (!behind(tasks.cloneContents(), TASKS, Infinity) &&
        rest.comparePoint(last, last.childNodes.length) >= 0) {
      rest.setStartAfter(last);
    }
  }
  return rest.collapsed ? null : rest;
}

function listed(block) {
  return block !== null && block.matches("ul, ol");
}

/* Where these blocks have had so many lines or so many characters: from there to their end. Null
   where they end before that. With `whole` that is where a line begins, or the heading over it: one
   with nothing under it would say that there was nothing. A line with few characters over it can
   then have as many as a whole record, and is cut within behind these. */
function behind(holder, lines, signs, whole = false) {
  const texts = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
  const rest = document.createRange();
  let block = null;
  let line = 0;
  let sign = 0;
  let within = true;      /* whether it can end within this line */
  rest.selectNodeContents(holder);
  while (texts.nextNode()) {
    const text = texts.currentNode;
    const own = text.parentNode.closest("p, li, pre");
    if (own !== block || text.data[0] === "\n") {
      line += 1;
      within = !whole || sign < FEW;
      if (own === block) {
        rest.setStart(text, 0);
      } else if (within || !bold(block)) {
        rest.setStartBefore(own);
      }
    }
    const most = (whole && within ? WHOLE[1] : signs) - sign;
    if (line > lines || text.length > most) {
      if (line <= lines && within) {
        const blank = text.data.lastIndexOf(" ", most);
        if (blank > 0 || most >= WORD) {
          rest.setStart(text, blank > most - WORD ? blank : most);
        }
      }
      return rest;
    }
    block = own;
    sign += text.length;
  }
  return null;
}

/* Whether a paragraph is bold words and nothing else, as a heading is. */
function bold(block) {
  const words = block.localName === "p" && block.firstElementChild;
  return words && words.localName === "strong" && words.textContent === block.textContent;
}

/* Take away what comes from there on, and say so where that is in the middle of a line. */
function cut(rest) {
  const within = rest.startContainer.nodeType === Node.TEXT_NODE && rest.startOffset > 0;
  rest.deleteContents();
  if (within) {
    rest.insertNode(document.createTextNode(" \u2026"));
  }
}
