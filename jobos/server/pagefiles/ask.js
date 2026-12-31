/* The view in which the person asks their own agent about the job.

   The server hands a question to the Hermes agent that has the job, and has it in memory with its
   answer (`jobos.server.asking`). This view asks the server for them when it is shown, every second
   while the agent is at a question, and else with the question of the minute, because one can have
   been asked in another tab. The newest question stands first, under the field. What an answer may
   put into the page is for `answer.js` to say. */

import { blocks } from "./answer.js";
import {
  byId, commanded, empty, make, pressed, put, quoted, sentence, worded
} from "./common.js";
import { dayOf, minute, timeOfReading, when } from "./clock.js";

/* How many milliseconds after an answer of the server it is asked again while the agent is at a
   question. */
const EACH = 1000;

/* How many of the things that the agent has read for a question stand there: the last ones. */
const LAST = 4;

/* What stands there to press before the first question. The last one can be answered only where the
   chats of the job are read. */
const FIRST = ["What did I do in the last hour?", "What was said in my last call?"];
const FIRST_OF_CHATS = "Who waits for an answer of mine?";

const WHO = "Your own agent answers from what was recorded of this job, with the tools of JobOS " +
  "and no others. JobOS has the questions and the answers in memory alone, for a day at most. " +
  "Hermes keeps the chat as it keeps every other one. What an answer takes from your plan stands " +
  "under ";
const ONLY_READS = "This sign-in only reads, and a question takes from the plan of your agent. " +
  "To ask here, use an address that this command prints:";
const SIGN_IN = "jobos server page";
const BUSY = "Your agent is at the question before this one. Wait for its answer, or stop it.";
const DELETES = "This deletes the chat in Hermes:";

/* What the entry module gives this view (`init`). */
let page = null;

/* The elements of the view, null while it is empty, and the part of each question by its number. */
let parts = null;
let asked = {};

/* The question to the server that was sent last, and what sends the next one. */
let question = new AbortController();
let next = null;

/* The question that is on its way to the server, and the one that was when the view was left: what
   the server says next tells whether it has that one. Null where there is none. */
let sent = null;
let unsure = null;

/* Whether another view has just handed words over, so that the field is to have the keyboard's
   place as soon as it takes one. */
let handed = false;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(function () {
    if (!waits()) {
      load();
    }
  });
}

/* The questions are written anew, because their times can have been written by another clock. What
   stands in the field stays, but for a question that was on its way when the view was left: the
   answer to that does not come any more, and the server can have taken it. */
export async function show(words) {
  if (sent !== null) {
    unsure = sent;
    sent = null;
  }
  if (!parts) {
    made();
  }
  if (words.handed) {
    handed = true;
    puts(words.handed);
  }
  asked = {};
  empty(parts.list);
  await load();
}

/* What the person typed stays while another view is shown, and with `over` nothing does. */
export function leave(over) {
  clearTimeout(next);
  question.abort();
  handed = false;
  if (over) {
    parts = sent = unsure = null;
    asked = {};
    empty(byId("view-ask"));
  }
}

/* Asking */

/* Whether the agent is at a question, as far as the page knows. */
function waits() {
  return Object.values(asked).some(function (part) { return !part.over; });
}

/* Ask the server how the questions stand. An answer that comes once it was asked again is passed
   over. While it does not answer, the page goes on asking for a question that is under way. */
async function load() {
  clearTimeout(next);
  question.abort();
  question = new AbortController();
  const signal = question.signal;
  let found;
  try {
    found = await (await page.ask("questions", { job: page.job().slug }, {}, signal)).json();
  } catch (trouble) {
    if (!signal.aborted) {
      page.say(sentence(trouble));
      again();
    }
    return;
  }
  if (!signal.aborted) {
    page.say("");
    told(found);
  }
}

function again() {
  clearTimeout(next);
  if (waits()) {
    next = setTimeout(load, EACH);
  }
}

/* Have the agent asked. The words stay in the field until the server has taken them. */
async function asks(text) {
  parts.trouble.textContent = "";
  if (sent !== null || !text.trim()) {
    return;
  }
  if (waits()) {
    parts.trouble.textContent = BUSY;
    return;
  }
  sent = text;
  question.abort();     /* an answer that is on its way knows nothing of this question */
  let found;
  try {
    found = await page.change("question", { job: page.job().slug }, { question: text });
  } catch (trouble) {
    sent = null;
    parts.trouble.textContent = trouble.error === "asking" ? BUSY : sentence(trouble);
    await load();       /* another tab can have asked, or the agent is gone by now */
    return;
  }
  sent = null;
  if (parts.first.contains(document.activeElement)) {
    page.focus(parts.field);
  }
  page.aloud("Your agent is looking.");
  told(found);
  taken(text);
}

/* The field lets go of a question that the server has, and so does the line under it. */
function taken(text) {
  if (text === null || !Object.values(asked).some(function (part) {
    return part.question === text.trim();
  })) {
    return;
  }
  if (parts.field.value === text) {
    parts.field.value = "";
  }
  if (parts.before === text) {
    stood(null);
  }
}

/* Put words into the field, where the person asks them or not. Those that they typed there before
   make way, because these are what they want to ask now. */
function puts(text) {
  const before = parts.field.value;
  parts.field.value = text;
  if (before.trim() && before !== text) {
    stood(before);
  }
}

/* Say under the field what stood in it, with a button that puts it back. With null nothing stands
   there any more. */
function stood(text) {
  parts.before = text;
  parts.stood.replaceChildren(...(text === null ? [] : [
    worded("p", "hint", ["In the field stood “", { quoted: text }, "”."]),
    pressed("Put it back", function () {
      stood(null);
      puts(text);
      page.focus(parts.field);
    })
  ]));
}

async function stops(number) {
  parts.trouble.textContent = "";
  try {
    told(await page.change("stop", { job: page.job().slug }, { number: number }));
  } catch (trouble) {
    parts.trouble.textContent = sentence(trouble);
  }
}

/* What the view says */

/* Show what the server said. A question that is over is written once and then left alone, and so is
   what somebody has selected in it. */
function told(found) {
  const may = page.changes();
  const free = may && !found.hindered;
  const held = found.questions.map(function (one) { return one.number; });
  Object.keys(asked).forEach(function (number) {
    if (held.indexOf(Number(number)) < 0) {
      asked[number].item.remove();
      delete asked[number];
    }
  });
  found.questions.forEach(function (one) {
    if (!asked[one.number]) {
      asked[one.number] = partOf(one);
      parts.list.insertBefore(asked[one.number].item, parts.list.firstChild);
    }
    goesOn(asked[one.number], one);
  });
  parts.field.disabled = parts.send.disabled = !free;
  if (handed) {
    handed = false;
    page.focus(parts.field);
  }
  commanded(parts.hindered, may ? found.hindered : { says: ONLY_READS, does: SIGN_IN },
    page.aloud);
  parts.first.hidden = !free || held.length > 0;
  if (parts.chats) {
    parts.chats.hidden = !found.chats;
  }
  commanded(parts.keeps, found.forget ? { says: DELETES, does: found.forget } : null, page.aloud);
  taken(unsure);
  unsure = null;
  again();
}

/* The part of a question: its words, when it was asked, and room for what comes of it. */
function partOf(one) {
  const item = make("li");
  const day = dayOf(one.at);
  const part = { item: item, question: one.question, over: false, seen: false, stop: null,
                 comes: make("div", "comes"), says: make("p"), read: make("p", "hint") };
  const head = item.appendChild(make("h2"));
  head.appendChild(quoted("", one.question));
  part.comes.append(part.says);
  if (page.changes()) {
    part.stop = pressed("Stop", function () { return stops(one.number); });
    part.comes.appendChild(make("p", "controls")).appendChild(part.stop);
  }
  /* This line comes after a while and grows. Above the button it would move that under a click. */
  part.comes.append(part.read);
  item.append(make("p", "hint", "Asked at " +
    (day === dayOf() ? minute(one.at) : when(one.at))), part.comes);
  return part;
}

/* Bring the part of a question to where the question is. The keyboard's place goes to the field
   with the button on which it was. */
function goesOn(part, one) {
  if (part.over) {
    return;
  }
  const had = part.stop !== null && part.stop === document.activeElement;
  if (one.state === "looking" || one.state === "stopping") {
    put(part.says, one.state === "looking" ? "Your agent is looking ..." : "Your agent stops ...");
    put(part.read, one.read.length ? "Read so far: " + one.read.slice(-LAST).map(function (each) {
      return each.said.replace("{}", timeOfReading(each, dayOf()));
    }).join("; ") + "." : one.says);
    part.seen = true;
    if (part.stop) {
      part.stop.hidden = one.state !== "looking";
    }
    if (had && part.stop.hidden) {
      page.focus(parts.field);
    }
    return;
  }
  part.over = true;
  empty(part.comes);
  if (one.state === "answered") {
    part.comes.className = "answer";
    part.comes.append(...blocks(one.answer, function (at) {
      return page.link("timeline", { at: at });
    }));
  } else {
    commanded(part.comes, one, page.aloud);
  }
  if (had) {
    page.focus(parts.field);
  }
  /* A question that was over when the view came is not news. */
  if (part.seen) {
    page.aloud(one.state === "answered" ? "Your agent has answered." : one.says);
  }
}

/* Making the view */

function made() {
  const row = make("div", "field asks");
  const label = make("label", "", "Ask about ");
  const field = make("input");
  const send = make("button", "button", "Ask");
  const who = make("p", "hint", WHO);
  const usage = make("a", "", "AI usage");
  label.appendChild(quoted("", page.job().name));
  who.id = "who-answers";
  usage.href = page.link("usage");
  who.append(usage, ".");
  field.type = "text";
  field.id = label.htmlFor = "asked-about";
  field.disabled = send.disabled = true;
  field.setAttribute("aria-describedby", who.id);
  field.setAttribute("autocomplete", "off");
  field.setAttribute("enterkeyhint", "send");
  field.addEventListener("keydown", function (event) {
    /* With an input method Enter takes over the word that it proposes. */
    if (event.key === "Enter" && !event.isComposing) {
      asks(field.value);
    }
  });
  send.type = "button";
  send.addEventListener("click", function () { asks(field.value); });
  parts = {
    field: field, send: send, stood: make("div", "stood"), before: null,
    trouble: make("p", "trouble"), hindered: make("div", "hindered"), first: make("div", "first"),
    chats: null, list: make("ol", "asked"), keeps: make("div", "keeps")
  };
  parts.stood.setAttribute("role", "status");
  parts.trouble.setAttribute("role", "alert");
  /* A page whose sign-in only reads has none of these at all, not even hidden ones. */
  if (page.changes()) {
    parts.first.append(...FIRST.concat(FIRST_OF_CHATS).map(function (text) {
      return pressed(text, function () { return asks(text); });
    }));
    parts.chats = parts.first.lastChild;
  }
  parts.first.hidden = true;
  row.append(field, send);
  byId("view-ask").append(label, row, parts.stood, parts.trouble, parts.hindered, parts.first,
    who, parts.list, parts.keeps);
}
