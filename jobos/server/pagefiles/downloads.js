/* The downloads of a job: files that the server builds of a stretch. This file is the timeline's
   own, as `stretch.js` is. It has the question that the page puts before a file is built, in the
   panel of the chosen stretch.

   What a file would hold and which one cannot be is the server's to know. So the page asks it for
   both, and says of a stretch that is too long or too short what the server says. */

import { byId, empty, joined, make, pressed, sentence } from "./common.js";
import { time, timed, whose } from "./clock.js";

/* Why something is not in a file, by the server's word for it: what stands behind the two ends of
   that time. */
const WHY = {
  nothing: "where there is no recording",
  sound: "where there is sound and no picture",
  not_kept: "whose picture is no longer kept",
  deleted: "whose recording was deleted by a person"
};

/* What the timeline gives this file (`init`): the object `page` of the entry module. */
let view = null;

/* What stands in the panel, or null: the `stretch` that it is about, the digits by which the server
   knows a `request` that it was sent before, the button to which the keyboard's place goes `back`,
   what has the stretch `begin` at another moment and asks again, and whether it is a question that
   `waits` for the person. */
let question = null;

export function init(given) {
  view = given;
}

/* The question */

/* Say what a file of this stretch would hold, and ask whether it is to be built. The question names
   times, so the page asks first which time zone the job has. Where that is another one by now the
   view was left and shown anew. That took the question away with the stretch, and the stretch comes
   back, so the question does too. */
export async function ask(stretch, back, begin) {
  const mine = { stretch: stretch, request: digits(), back: back, begin: begin, waits: true };
  const clock = whose();
  looks(mine);
  let plan;
  try {
    await view.page.renew();
    if (whose() !== clock) {
      looks(mine);
    }
    if (question !== mine) {
      return;
    }
    plan = (await sent(mine, { dry: true })).plan;
  } catch (found) {
    if (question === mine) {
      mine.waits = false;
      told(make("p", "trouble", refusal(found)), ...beginnings(mine, found.answer || {}));
    }
    return;
  }
  if (question === mine) {
    puts(mine, plan);
  }
}

function looks(mine) {
  question = mine;
  told(make("p", "hint", "Looking."));
}

/* 32 hexadecimal digits that nobody has had before. */
function digits() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (byte) {
    return byte.toString(16).padStart(2, "0");
  }).join("");
}

/* Ask the server for a file of the stretch, or with `dry` what it would hold. */
function sent(mine, more) {
  const { clients, from, to } = mine.stretch;
  return view.page.change("build", { job: view.page.job().slug },
    Object.assign({ from: from, to: to, clients: clients }, more));
}

/* What the server refused, in its own words. A server that does not answer has none. */
function refusal(found) {
  return found.answer && found.answer.message
    ? "The server answered: " + found.answer.message + "." : sentence(found);
}

/* Where the picture cannot be cut near the beginning of the stretch, the server says at which
   moments before and after it one can be. The stretch begins at one of them once the person has
   pressed its button. At the later one it can have ended already. */
function beginnings(mine, { before, after }) {
  const moments = [before, after].filter(function (moment) {
    return moment && moment < mine.stretch.to;
  });
  return moments.length ? [joined(make("p", "controls"), moments.map(function (moment) {
    return pressed("Begin at " + time(moment), function () {
      mine.back.focus({ preventScroll: true });
      return mine.begin(moment);
    });
  }))] : [];
}

/* Have these elements in the place of the question. */
function told(...parts) {
  byId("question").replaceChildren(...parts);
  grown();
}

/* What stands in the panel has another height. It comes into sight whole, and the picture under the
   panel gives way to it. */
function grown() {
  view.page.player.fit();
  byId("question").scrollIntoView({ block: "nearest" });
}

function puts(mine, plan) {
  const trouble = make("p", "trouble");
  told(make("p", "", holds(plan)), ...plan.gaps.map(function (gap) {
    return make("p", "", "Not in it: " + time(gap.from) + " to " + time(gap.to) + ", " +
      WHY[gap.why] + ".");
  }), joined(make("p", "controls"), [pressed("Build it", function () {
    return build(mine, trouble);
  }, "button"), pressed("Cancel", dropped)]), trouble);
}

/* From when to when the file goes, each end with its offset, and how much it takes. */
function holds(plan) {
  const before = plan.from - Math.floor(plan.begins);
  return "The file begins at " + timed(plan.begins) + (before > 0
    ? ", " + before + (before === 1 ? " second" : " seconds") + " before the stretch, because " +
      "the picture can be cut there," : "") +
    " and ends at " + timed(plan.ends) + ". It takes up to about " + about(plan.size) + ".";
}

function about(bytes) {
  return bytes < 1e9 ? Math.max(1, Math.round(bytes / 1e6)) + " MB"
    : (bytes / 1e9).toFixed(1) + " GB";
}

/* Have the file built. Where no answer comes, the server can have got the request all the same. So
   the question stays, and another press sends the same digits, by which the server tells that it is
   one file. */
async function build(mine, trouble) {
  trouble.textContent = "";
  try {
    await sent(mine, { request: mine.request });
  } catch (found) {
    if (question === mine) {
      trouble.textContent = refusal(found);
      grown();
    }
    return;
  }
  if (question === mine) {
    mine.waits = false;
    returned(function () {
      told(make("p", "", "The file is asked for."));
    });
  }
}

/* Take the question back. False where none waits for the person. */
export function dropped() {
  if (!question || !question.waits) {
    return false;
  }
  returned(gone);
  return true;
}

function gone() {
  question = null;
  empty(byId("question"));
  view.page.player.fit();
}

/* Change what stands in the panel. Where the keyboard's place is in there, it goes back to the
   button that led to the question. */
function returned(act) {
  const back = question.back;
  const within = byId("question").contains(document.activeElement);
  act();
  if (within) {
    back.focus({ preventScroll: true });
  }
}

/* Another stretch is chosen, or none. What stands there about the one before goes with it. */
export function chosen(stretch) {
  if (question && JSON.stringify(stretch) !== JSON.stringify(question.stretch)) {
    gone();
  }
}
