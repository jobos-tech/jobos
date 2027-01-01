/* What every file of the page's script uses: functions that make, fill and order elements, that
   make buttons and fields, have a button copy a text or say what it did, and that word what the
   server refused. They ask the server for nothing and know nothing of a view.

   Whatever came from a recording, a computer, a transcript or a chat is put into the page as
   text, through textContent, and never as markup. */

/* For how many milliseconds a button says that it did what it is for. */
const MOMENT = 2000;

/* For how many milliseconds after a press no button of `presses` takes another one, and whether
   these are not over yet. */
const PAUSE = 500;
let resting = false;

/* The sentences of the page. Those that go by a word of the server are what `sentence` says of a
   refusal with that word. */
export const SAYS = {
  signin: "This page shows what a JobOS server has recorded. To open it on this computer, " +
    "choose \"Open the page of today\" in the menu of JobOS's icon, if there is one, or run " +
    "jobos server page and use the address that it prints.",
  used: "This address was used already, or is older than two minutes. Choose \"Open the page " +
    "of today\" in the menu of JobOS's icon, if there is one, or run jobos server page again " +
    "and use the address that it prints.",
  unauthorized: "This browser is no longer signed in. A sign-in lasts twelve hours and ends " +
    "when the server starts again. Choose \"Open the page of today\" in the menu of JobOS's " +
    "icon, if there is one, or run jobos server page and use the address that it prints.",
  unloaded: "This view could not be loaded. Load the page again, and if that does not help, " +
    "start the server again: jobos server run",
  unreachable: "The JobOS server does not answer. Start it with jobos server run, then choose " +
    "\"Open the page of today\" in the menu of JobOS's icon, if there is one, or run jobos " +
    "server page and use the address that it prints.",
  page_is_local: "The server shows this page to a browser on its own computer only, " +
    "under the address that jobos server page prints.",
  no_jobs: "This server has no job yet. Add one with jobos server job add NAME, and " +
    "pair a computer with jobos server invite NAME.",
  nothing: "Nothing was recorded for this job on this day.",
  nothing_lately: "Nothing was recorded for this job in the last 12 hours.",
  no_picture: "Nothing was recorded at this moment.",
  coming: "The picture of this moment is on its way to the server. Choose the moment again in a " +
    "minute or two.",
  held: "The picture of this moment is still on the computer that recorded it. It comes once " +
    "that computer is on again and reaches the server.",
  no_ffmpeg: "The server found no ffmpeg, which it needs to show a picture and to " +
    "play a recording.",
  timeout: "The server took too long over this. Try it once more.",
  ends: "The recording ends here.",
  press: "The browser did not start the recording by itself. Press play in the player.",
  unplayable: "The browser cannot play this recording.",
  choose: "No moment is chosen.",
  how: "To see the screen, click a bar or use the arrow keys on it. Drag over it for a stretch.",
  heard: "A moment within a meeting shows here what was said in it.",
  unsaid: "Nothing was said in this meeting that the recognizer made out.",
  nothing_read: "Nothing is read for this job yet: no reader has delivered its chats. To switch " +
    "one on, run jobos client reader on --name NAME on the computer that is recorded, with the " +
    "name that your chats show for you, and --name again with the one that colleagues call you by.",
  nothing_open: "Nothing waits for you.",
  copied: "The text is on the clipboard.",
  not_copied: "The browser did not let this page copy. The text is selected: copy it " +
    "yourself.",
  only_reads: "This page only reads. To dismiss this task, run the command below on " +
    "the server's computer.",
  only_reads_again: "This page only reads. To open this task again, run the command below on " +
    "the server's computer.",
  only_shows: "This page only reads. To change something here, run jobos server page --open on " +
    "the server's computer."
};

/* Have the sentences that name the command which starts the server name the one of its entry, for a
   server that starts at login. The other command fills a terminal, and the server ends with its
   window. The page is told which it is when it signs in: a server that does not answer cannot be
   asked. */
export function startedAtLogin() {
  ["unloaded", "unreachable"].forEach(function (name) {
    SAYS[name] = SAYS[name].replace("jobos server run", "jobos server autostart on");
  });
}

/* What `lines` wrote last into each element, so that it writes anew only what has changed. */
const written = new WeakMap();

export function byId(name) {
  return document.getElementById(name);
}

/* Elements */

export function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) {
    element.className = className;
  }
  if (text !== undefined) {
    element.textContent = text;
  }
  return element;
}

/* An element of a drawing. The name of its kind of markup is read from the mark beside the page's
   name, because no file of the page holds an address of another host, and that name is one. */
export function drawn(tag, className, attributes) {
  const element = document.createElementNS(byId("mark").namespaceURI, tag);
  element.setAttribute("class", className);
  Object.keys(attributes).forEach(function (name) {
    element.setAttribute(name, String(attributes[name]));
  });
  return element;
}

export function empty(element) {
  while (element.firstChild) {
    element.removeChild(element.firstChild);
  }
  written.delete(element);
}

/* Write words into an element that does not hold them yet. What stands there already is
   left alone, and with it what is selected of it. */
export function put(element, words) {
  if (element.textContent !== words) {
    element.textContent = words;
  }
}

/* A text that somebody else wrote, as it stands within one line: every run of white
   space, line breaks among it, is one space. */
export function line(text) {
  return text.split(/\s+/).filter(Boolean).join(" ");
}

/* An element for what somebody else wrote, a person or a model, within a line of the
   page. It stands in an isolation of its own, so that a name which turns the direction
   of writing does not reorder the page's own words around it. */
export function quoted(className, text) {
  return make("bdi", className, text);
}

/* A text that somebody else wrote, whole and with its line breaks, in a direction of
   its own. */
export function passage(className, text) {
  const element = make("p", className, text);
  element.dir = "auto";
  return element;
}

/* Put parts into an element with a space between them, so that their words stay apart
   wherever the page is read as text. */
export function joined(holder, parts) {
  parts.forEach(function (part, index) {
    if (index) {
      holder.appendChild(document.createTextNode(" "));
    }
    holder.appendChild(part);
  });
  return holder;
}

/* An element of the page's own words with what is quoted among them: a word of the page
   is given as text, what a computer or a person wrote as `{ quoted: text }`, and a command as
   `{ command: text }`. */
export function worded(tag, className, parts) {
  const element = make(tag, className);
  parts.forEach(function (part) {
    element.appendChild(typeof part === "string" ? document.createTextNode(part)
      : part.command ? make("code", "", part.command) : quoted("", part.quoted));
  });
  return element;
}

/* Write the lines of `holder` anew if they are not the ones that stand in it. */
export function lines(holder, tag, className, all) {
  const now = JSON.stringify(all);
  if (written.get(holder) !== now) {
    empty(holder);
    written.set(holder, now);
    all.forEach(function (parts) {
      holder.appendChild(worded(tag, className, parts));
    });
  }
}

/* Bring the items of a list into the order `wanted`, and take out what is not among
   them. The item that holds the keyboard's place, or else the one in which something is
   selected, is never taken out of the page: the others are moved around it, because an
   element that is moved loses both. */
export function ordered(list, wanted) {
  Array.from(list.children).forEach(function (item) {
    if (wanted.indexOf(item) < 0) {
      list.removeChild(item);
    }
  });
  if (!wanted.length) {
    return;
  }
  function holding(node) {
    return wanted.findIndex(function (item) {
      return item.contains(node);
    });
  }
  let still = holding(document.activeElement);
  if (still < 0) {
    still = holding(window.getSelection().anchorNode);
  }
  if (still < 0) {
    still = Math.max(0, wanted.findIndex(function (item) {
      return item.parentNode === list;
    }));
  }
  if (wanted[still].parentNode !== list) {
    list.appendChild(wanted[still]);
  }
  for (let before = still - 1; before >= 0; before -= 1) {
    if (wanted[before + 1].previousSibling !== wanted[before]) {
      list.insertBefore(wanted[before], wanted[before + 1]);
    }
  }
  for (let after = still + 1; after < wanted.length; after += 1) {
    if (wanted[after - 1].nextSibling !== wanted[after]) {
      list.insertBefore(wanted[after], wanted[after - 1].nextSibling);
    }
  }
}

/* Have the section of the screen in sight, from its heading to `last`: its controls, or the
   sentence that says why there is no picture. The page moves as little as it has to, and not at
   all where they are in sight. */
export function reveal(last) {
  byId("screen-head").scrollIntoView({ block: "nearest" });
  last.scrollIntoView({ block: "nearest" });
}

/* Say in `place`, beside the button that asked for a recording, that it is on its way, where that
   takes longer than a moment: on a slow computer it took half a minute, and the button was taken
   for broken. Returns what takes the words away again. */
export function fetching(place) {
  const timer = setTimeout(function () {
    place.textContent = "Getting the recording ...";
  }, 1500);
  return function () {
    clearTimeout(timer);
    place.textContent = "";
  };
}

/* Buttons */

/* A button that changes something, or that opens or closes a part of the page. Another button can
   come to where it was then, or it does the opposite itself, as Show and Hide do. The second half
   of a double click is meant for neither, so none of these buttons takes a press in the half second
   after another one. Enter clicks again and again while it is held down, and that is one press
   too. */
export function pressed(says, act, className = "quiet") {
  const button = make("button", className, says);
  button.type = "button";
  presses(button, function () {
    return act();
  });
  return button;
}

/* Have a button that is on the page already take its presses in the same way. `act` gets the
   event. */
export function presses(button, act) {
  button.addEventListener("keydown", function (event) {
    if (event.repeat && event.key === "Enter") {
      event.preventDefault();
    }
  });
  button.addEventListener("click", function (event) {
    if (resting) {
      return null;
    }
    resting = true;
    setTimeout(function () {
      resting = false;
    }, PAUSE);
    return act(event);
  });
}

/* For how many milliseconds a button of `sure` asks whether it is meant. */
const ASKS = 3000;

/* A button for something that nobody is to do by mistake (`act`). A click makes it ask, and a
   second one while it asks does it. The second half of a double click comes too early to be meant,
   and does nothing. Neither does a click while `busy()` says that the answer to another one is on
   its way. What went wrong before is taken out of `denied` with the first click. */
export function sure(says, act, denied, busy) {
  const button = make("button", "quiet");
  let asking = null;
  let early = false;

  function rest() {
    clearTimeout(asking);
    asking = null;
    button.textContent = says;
  }

  rest();
  button.type = "button";
  /* Enter clicks again and again while it is held down, and that is one click all the same. */
  button.addEventListener("keydown", function (event) {
    if (event.repeat && event.key === "Enter") {
      event.preventDefault();
    }
  });
  button.addEventListener("click", async function () {
    if (early || busy()) {
      return;
    }
    denied.textContent = "";
    if (asking === null) {
      button.textContent = says + "?";
      asking = setTimeout(rest, ASKS);
      early = true;
      setTimeout(function () {
        early = false;
      }, PAUSE);
      return;
    }
    await act();
    rest();
  });
  return button;
}

/* Fields */

/* A field for one line with its label. What is typed there is neither kept nor checked by the
   browser, because some have that done elsewhere. */
export function typedIn(id, says, most) {
  const label = make("label", "", says);
  const field = make("input");
  field.type = "text";
  field.maxLength = most;
  field.autocomplete = "off";
  field.dir = "auto";
  field.setAttribute("spellcheck", "false");
  label.htmlFor = field.id = id;
  return [label, field];
}

/* Where the page says what went wrong with something that was pressed there. */
export function troubled() {
  const trouble = make("p", "trouble");
  trouble.setAttribute("role", "alert");
  return trouble;
}

/* Buttons that say what they did */

/* Gives a function that has a button say for a moment that it `did` what it is for, and with false
   takes that back at once. `aloud` gets `words` for a screen reader meanwhile (`page.aloud`). */
export function teller(button, did, words, aloud) {
  const label = button.textContent;
  let resting = null;
  function rest() {
    clearTimeout(resting);
    button.textContent = label;
    aloud("");
  }
  return function (done) {
    rest();
    if (done) {
      button.textContent = did;
      aloud(words);
      resting = setTimeout(rest, MOMENT);
    }
  };
}

/* Write a text to the clipboard, from which nothing in the page's script reads. */
export function copy(text) {
  try {
    return navigator.clipboard.writeText(text);
  } catch (error) {
    /* A browser that gives a page no clipboard has no such function. */
    return Promise.reject(error);
  }
}

function selected(element) {
  const range = document.createRange();
  const selection = window.getSelection();
  range.selectNodeContents(element);
  selection.removeAllRanges();
  selection.addRange(range);
}

/* Have a button copy the text of `source`, and say so. Where the browser does not let the page
   copy, the page says that in `denied` and selects the text, for the person to copy it. */
export function copier(button, source, denied, aloud) {
  const told = teller(button, "Copied", SAYS.copied, aloud);
  button.addEventListener("click", function () {
    told(false);
    denied.textContent = "";
    copy(source.textContent).then(function () {
      told(true);
    }, function () {
      denied.textContent = SAYS.not_copied;
      selected(source);
    });
  });
}

/* Write a sentence into a block, and under it the command that it leads to, with a button that
   copies it. What stands there already is left alone. */
export function commanded(block, what, aloud) {
  const words = what ? what.says + " " + what.does : "";
  if (block.dataset.words === words) {
    return;
  }
  block.dataset.words = words;
  empty(block);
  if (!what) {
    return;
  }
  block.appendChild(make("p", "", what.says));
  if (what.does) {
    const command = make("code", "", what.does);
    const button = make("button", "quiet", "Copy the command");
    const denied = make("p", "trouble");
    button.type = "button";
    denied.setAttribute("role", "alert");
    copier(button, command, denied, aloud);
    block.append(joined(make("p", "command"), [command, button]), denied);
  }
}

/* What went wrong with a request */

/* A request that got no answer or was refused: the word for it, what the server said of it in
   words, and the whole of what it answered, where it answered. */
export function Trouble(error, message, answer) {
  this.error = error;
  this.message = message;
  this.answer = answer;
}

/* What the page says of it. An error of the script itself is no trouble with a request, and is
   thrown on. */
export function sentence(found) {
  if (!(found instanceof Trouble)) {
    throw found;
  }
  const answer = found.answer || {};
  const word = answer.held ? "held" : answer.coming ? "coming" : found.error;
  if (SAYS[word]) {
    return SAYS[word];
  }
  const says = found.message || found.error;
  return "The server answered: " + says + (says.endsWith(".") ? "" : ".");
}
