/* The view that finds words: the places at which they stood on the job's screens, the newest first.

   What a person looks for is on the page and nowhere else. It is not in the address, because a
   browser keeps that in its history, and the field asks the browser neither to complete nor to
   check what is typed. The question and its places stay while another view is shown, so that the
   way back from the timeline leads to them, and are forgotten with the job or the sign-in.

   What is found is the server's to say (`jobos.server.text_search`). The page marks the words in
   the lines that it is given, by the rule by which the server compares them (`letters`). A line in
   which it finds nothing to mark stands there all the same.

   What stood on a screen can be anything, so it is put into the page as text.

   The server cuts each picture out of its recording when it is asked for it. So the page asks for
   one only when its place is in sight, and for one after the other. */

import {
  Trouble, byId, drawn, empty, joined, line, lines, make, put, quoted, sentence
} from "./common.js";
import { fromTo } from "./clock.js";

const HINT = "All of the words have to have stood on one screen at the same time. A word is also " +
  "found inside of a longer one, whatever its case.";

/* One letter of a text with the accents that follow it, or with the other parts of its syllable in
   the Korean script. A keyboard writes such a letter as one character, and a program can write it
   as several. */
const LETTER = /[^][\p{M}\u1160-\u11ff]*/gu;

/* How wide a picture is asked for, in pixels. It is shown smaller than that, and a display that
   has two pixels for each one of the page shows all of them. */
const WIDTH = 640;

/* What the entry module gives this view (`init`). */
let page = null;

/* Whether the view is out of sight. */
let away = true;

/* The elements that the view has whatever is asked: the field, what holds the lists and the list of
   the screens. Null while the view is empty. */
let parts = null;

/* The words that are looked for, each as it was typed and as it is compared, or null. */
let question = null;

/* The link of the place that was opened last. */
let opened = null;

/* The pairings of the job, as the question of the minute has them. */
let people = [];

/* The places that have a picture, and what watches which of them are in sight. `waiting` are those
   that are in sight without it, in the order in which they came there, and `asked` has the one
   whose picture is asked for now, with what ends its request. */
let sight = null;
let pictured = [];
let waiting = [];
let asked = null;

/* The view, as the entry module calls it */

export function init(given) {
  page = given;
  page.minute(heard);
  sight = new IntersectionObserver(moved);
}

/* The places of before are there again, with their times by the clock that the job has now. The
   keyboard's place goes to the one that was opened, and to the field where there is none. What was
   asked for when the view was left never came, so it is asked for again. */
export function show(words) {
  const comes = away;
  away = false;
  if (!parts) {
    made();
  }
  told(parts.screens);
  if (!comes) {
    return null;
  }
  if (opened) {
    page.focus(opened);
  } else if (!parts.screens.found.length) {
    page.focus(parts.field);
  }
  return Promise.all([resumed(parts.screens), pictures()]);
}

export function leave(over) {
  away = true;
  /* The request ends with the view, so its place waits again. */
  if (asked) {
    waiting.unshift(asked.place);
    asked = null;
  }
  if (over) {
    unpictured();
    parts = null;
    question = null;
    opened = null;
    people = [];
    empty(byId("view-search"));
  }
}

/* The computers of the job have come, and with them their names. */
function heard(found) {
  people = found.clients.filter(function (one) {
    return one.job === page.job().slug;
  });
  told(parts.screens);
}

/* Making the view */

function made() {
  const hint = make("p", "hint", HINT);
  const label = make("label", "visually-hidden", "Words to look for");
  const field = make("input");
  const button = make("button", "button", "Search");
  const row = make("div", "field asks");
  field.type = "text";
  field.id = label.htmlFor = "looked-for";
  hint.id = "how";
  field.setAttribute("aria-describedby", hint.id);
  field.setAttribute("autocomplete", "off");
  field.setAttribute("autocapitalize", "none");
  field.setAttribute("spellcheck", "false");
  field.addEventListener("keydown", function (event) {
    /* With an input method Enter takes over the word that it proposes. */
    if (event.key === "Enter" && !event.isComposing) {
      asks();
    }
  });
  button.type = "button";
  button.addEventListener("click", asks);
  row.setAttribute("role", "search");
  parts = { field: field, screens: listOf("On the screens") };
  byId("view-search").append(joined(row, [label, field, button]), hint, parts.screens.block);
}

/* A list of places. `found` are the places with their elements, `next` is the word with which the
   server goes on after the last of them, and `far` what it says of how far it has read. `turn`
   counts the questions, so that an answer which a later one has overtaken is dropped, and `waits`
   says what is asked for while no answer has come: the newest places or older ones. */
function listOf(head) {
  const list = { block: make("div", "found"), count: make("div", "count"),
                 trouble: make("p", "trouble"), places: make("ol", "places"),
                 older: make("button", "quiet older", "Older ones"), read: make("div", "read"),
                 found: [], next: null, far: null, turn: 0, waits: null };
  list.count.setAttribute("role", "status");
  list.trouble.setAttribute("role", "alert");
  list.older.type = "button";
  list.older.addEventListener("click", function () {
    return list.next ? look(list, "older") : null;
  });
  list.block.append(make("h2", "", head), list.count, list.places, list.older, list.trouble,
    list.read);
  fresh(list);
  return list;
}

/* Take away what a list has of the question before. It is out of sight while there is none. */
function fresh(list) {
  Object.assign(list, { found: [], next: null, far: null, waits: null });
  list.turn += 1;
  list.block.hidden = !question;
  list.older.hidden = true;
  list.trouble.textContent = "";
  [list.count, list.places, list.read].forEach(empty);
}

/* Asking */

/* The question that stands in the field. An empty field asks for nothing. */
function asks() {
  const typed = line(parts.field.value).split(" ").filter(Boolean);
  question = typed.length ? typed.map(function (word) {
    return { typed: word, compared: letters(word).join("") };
  }) : null;
  opened = null;
  unpictured();
  fresh(parts.screens);
  return question ? look(parts.screens, "newest") : null;
}

/* Ask for the places of a list, the `newest` ones or the `older` ones behind the last that is
   there. How far the server has read is asked for behind the newest ones, which do not wait for
   it. */
async function look(list, which) {
  const turn = ++list.turn;
  const older = which === "older";
  const asked = { words: question.map(function (word) { return word.typed; }).join(" ") };
  if (older) {
    asked.next = list.next;
  }
  list.waits = which;
  list.trouble.textContent = "";
  if (!older) {
    lines(list.count, "p", "hint", [["Looking."]]);
  }
  let answer;
  try {
    answer = await content(await page.ask("search", { job: page.job().slug }, asked));
  } catch (found) {
    if (turn === list.turn) {
      list.waits = null;
      list.trouble.textContent = sentence(found);
      if (!older) {
        empty(list.count);
      }
    }
    return;
  }
  if (turn !== list.turn) {
    return;
  }
  list.waits = null;
  list.next = answer.next;
  added(list, answer.places);
  if (!older) {
    await measured(list, turn);
  }
}

/* What a list was asked for when the view was left. */
function resumed(list) {
  return list.waits === "far" ? measured(list, list.turn) : list.waits ? look(list, list.waits)
    : null;
}

/* Ask how far the server has read the screens. Without a beginning it would answer for the last
   days alone, and the search is about everything. */
async function measured(list, turn) {
  let far;
  list.waits = "far";
  try {
    far = await content(await page.ask("text", { job: page.job().slug }, { start: 0 }));
  } catch (found) {
    far = sentence(found);
  }
  if (turn === list.turn) {
    list.waits = null;
    list.far = far;
    told(list);
  }
}

/* The content of an answer. One that breaks off says no more than none. */
function content(answer) {
  return answer.json().catch(function () {
    throw new Trouble("unreachable");
  });
}

/* The places */

/* Put further places behind those of a list. The keyboard's place goes to the first of them where
   it was on the button that asked for them, because the button is behind them now. */
function added(list, places) {
  const first = list.found.length;
  const pressed = document.activeElement === list.older;
  places.forEach(function (place) {
    const one = placeOf(place);
    list.found.push(one);
    list.places.appendChild(make("li")).appendChild(one.link);
    pictured.push(one);
    sight.observe(one.link);
  });
  list.older.hidden = list.next === null;
  told(list);
  if (pressed && list.found.length > first) {
    page.focus(list.found[first].link);
  }
}

/* A place on a screen, which is a link to the moment of its picture. The moment is a text that the
   server wrote: with its fraction the timeline shows the picture that was read, and not another one
   of the same second. */
function placeOf(place) {
  const one = { place: place, link: make("a", "place"), when: make("span", "when"),
                computer: quoted("computer"), shot: make("span", "shot"), image: make("img") };
  const words = make("div", "words");
  const title = make("p", "title");
  const found = make("ul", "lines");
  const more = place.more_lines;
  title.appendChild(marked(place.title));
  place.lines.forEach(function (shown) {
    found.appendChild(make("li")).appendChild(marked(shown.text));
  });
  one.link.href = page.link("timeline", { client: place.client, at: place.moment });
  one.link.addEventListener("click", function () {
    opened = one.link;
  });
  joined(words, [
    joined(make("p", "about"), [one.when, one.computer]), title, found,
    make("p", "more", more ? more + (more === 1 ? " more line" : " more lines") : "")
  ]);
  /* Whoever does not see the picture has its words beside it. */
  one.image.alt = "";
  one.image.addEventListener("load", function () {
    URL.revokeObjectURL(one.image.src);
  });
  one.image.addEventListener("error", function () {
    URL.revokeObjectURL(one.image.src);
    one.image.removeAttribute("src");
    one.shot.hidden = true;
  });
  one.shot.append(one.image, framed(place));
  one.link.append(one.shot, words);
  return one;
}

/* The pictures */

/* Frames around the lines of a place: a drawing over the picture, in the measures that the picture
   had when it was recorded. A line is a few pixels high here, so its frame keeps a distance from it
   that does not hide it. It is drawn twice, so that it stands out from any screen. */
function framed(place) {
  const drawing = drawn("svg", "frames", { viewBox: "0 0 " + place.size.join(" "),
                                           "aria-hidden": "true" });
  const around = place.size[0] / 80;
  place.lines.forEach(function (shown) {
    const box = shown.box;
    ["under", "over"].forEach(function (name) {
      drawing.appendChild(drawn("rect", name, {
        x: box[0] - around, y: box[1] - around,
        width: box[2] + 2 * around, height: box[3] + 2 * around
      }));
    });
  });
  return drawing;
}

/* Places have come into sight, or have gone out of it before their pictures were asked for. */
function moved(seen) {
  seen.forEach(function (entry) {
    waiting = waiting.filter(function (one) { return one.link !== entry.target; });
    waiting.push(...pictured.filter(function (one) {
      return one.link === entry.target && entry.isIntersecting && !one.image.src &&
        !(asked && asked.place === one);
    }));
  });
  return pictures();
}

/* Ask for the picture of the place that has waited the longest, and go on until none waits. Where a
   picture does not come, the words of its place are all that there is of it. */
async function pictures() {
  if (asked || !waiting.length) {
    return;
  }
  const mine = { place: waiting.shift(), ends: new AbortController() };
  const place = mine.place.place;
  let blob = null;
  asked = mine;
  try {
    blob = await (await page.ask("frame", { job: page.job().slug },
      { client: place.client, at: place.moment, width: WIDTH }, mine.ends.signal)).blob();
  } catch (found) {
    /* The next one can come all the same. */
  }
  if (mine === asked) {
    asked = null;
    mine.place.shot.hidden = !blob;
    if (blob) {
      mine.place.image.src = URL.createObjectURL(blob);
    }
    await pictures();
  }
}

/* The places are gone, and nobody waits for their pictures. */
function unpictured() {
  sight.disconnect();
  pictured = [];
  waiting = [];
  if (asked) {
    asked.ends.abort();
    asked = null;
  }
}

/* Write what depends on the clock of the job and on the names of its computers, and the number of
   the places. */
function told(list) {
  list.found.forEach(function (one) {
    put(one.when, fromTo(one.place.from, one.place.to));
    put(one.computer, several() ? nameOf(one.place.client) : "");
  });
  if (question && list.waits !== "newest" && !list.trouble.textContent) {
    lines(list.count, "p", "hint", [counted(list.found.length, list.next !== null)]);
  }
  lines(list.read, "p", "hint", list.far ? howFar(list.far) : []);
}

/* Whether the job has more than one computer. One that was paired anew has several pairings, and
   the server says which of them stands for all. */
function several() {
  return new Set(people.map(function (one) { return one.computer; })).size > 1;
}

/* What the computer of a pairing is called: by its name, with the identifier where two computers
   share it. */
function nameOf(client) {
  const own = people.filter(function (one) { return one.id === client; })[0];
  if (!own) {
    return client;
  }
  return own.name + (people.some(function (one) {
    return one.name === own.name && one.computer !== own.computer;
  }) ? " (" + client + ")" : "");
}

/* The words */

/* The letters of a text as the server compares them (`jobos.server.notes.compared`): without their
   case, and with an accent and its letter as the one character that stands for both. Every letter
   is made small, great and small again, which brings together what is one letter in two cases, `ß`
   and `SS` among them. The one letter for which that is too much is the `ı` without a dot, which
   would become an `i`. */
function letters(text) {
  return (text.match(LETTER) || []).map(function (letter) {
    return Array.from(letter).map(function (one) {
      return one === "ı" ? one : Array.from(one.toLowerCase().toUpperCase()).map(function (great) {
        return great.toLowerCase();
      }).join("");
    }).join("").normalize("NFC");
  });
}

/* A text that somebody else wrote, with the words marked in it that are looked for. */
function marked(text) {
  const holder = quoted("");
  const written = text.match(LETTER) || [];
  const compared = letters(text);
  const whole = compared.join("");
  const within = new Array(written.length).fill(false);
  /* For each character of `whole` the letter that it is of. */
  const its = compared.flatMap(function (letter, number) {
    return new Array(letter.length).fill(number);
  });
  question.forEach(function (word) {
    let at = whole.indexOf(word.compared);
    while (at >= 0) {
      its.slice(at, at + word.compared.length).forEach(function (number) {
        within[number] = true;
      });
      at = whole.indexOf(word.compared, at + 1);
    }
  });
  written.forEach(function (letter, number) {
    if (!number || within[number] !== within[number - 1]) {
      holder.appendChild(within[number] ? make("mark", "", "") : document.createTextNode(""));
    }
    holder.lastChild.textContent += letter;
  });
  return holder;
}

/* The words of the question in quotation marks, as parts of a sentence (`lines`). */
function named() {
  return question.flatMap(function (word, number, all) {
    const before = !number ? "“" : number + 1 < all.length ? "”, “" : "” and “";
    return [before, { quoted: word.typed }];
  }).concat("”");
}

/* How often the words stood on a screen, and how far that is known: the sentences of the command
   `jobos server search` (`jobos.server.text_cli`). */

function counted(number, more) {
  const together = question.length > 1 ? " together" : "";
  if (!number) {
    return ["No screen showed ", ...named(), together + "."];
  }
  return [...named(), " stood on the screen" + together +
    (more ? " more than " + number + " times. These are the newest " + number + "."
      : number === 1 ? " once." : " " + number + " times, the newest first.")];
}

function howFar(far) {
  if (typeof far === "string") {
    return [[far]];
  }
  const computers = far.computers.map(function (numbers, place) {
    return { name: nameOf(numbers.client), numbers: numbers, its: far.reading.computers[place],
             missing: missing(numbers) };
  }).sort(function (one, other) {
    return one.name.localeCompare(other.name);
  });
  const lacks = far.reading.sentence ? [[far.reading.sentence]] : [];
  if (!computers.length) {
    return lacks.concat([["No computer is paired for " + page.job().slug + " yet. Make a pairing " +
      "code with: jobos server invite " + page.job().slug]]);
  }
  return lacks.concat(computers.every(function (one) {
    return one.numbers.recordings && !one.missing.length;
  }) ? [["All that was recorded of the screens is read."]] : computers.map(farOf));
}

/* What of the recordings of a computer is not read, each kind with its number. */
function missing(numbers) {
  const kinds = [["waiting", "that waits", "that wait"],
                 ["in_part", "that is read in part", "that are read in part"],
                 ["failed", "that could not be read", "that could not be read"],
                 ["passed_over", "that will not be read", "that will not be read"]];
  return kinds.filter(function (kind) {
    return numbers[kind[0]];
  }).map(function (kind, place) {
    const number = numbers[kind[0]];
    return number + (place ? " " : number === 1 ? " recording " : " recordings ") +
      kind[number === 1 ? 1 : 2];
  });
}

function farOf(computer) {
  const name = { quoted: computer.name };
  const its = computer.its;
  const all = computer.missing;
  const said = all.slice(0, -1).join(", ") + (all.length > 1 ? " and " : "") + all.slice(-1);
  if (!computer.numbers.recordings) {
    return ["Nothing is recorded of ", name, " yet."];
  }
  if (its.read_from === null) {
    return ["The screen of ", name, " is not read: " + (its.skipped
      ? "the server's settings leave it out (screen_text.skip_jobs or screen_text.skip_computers)."
      : "there " + (all[0].startsWith("1 ") ? "is " : "are ") + said + ".")];
  }
  return ["The screen of ", name, " is read from " + fromTo(its.read_from, its.read_to) +
    (said ? ", but for " + said : "") + "."];
}
