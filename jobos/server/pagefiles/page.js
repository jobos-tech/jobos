/* The JobOS page: one job and one day of what a JobOS server recorded, and the messages of
   the job's chats that await the person's reply, each with its draft.

   This is the entry module. It signs in, asks the server, writes the address and has the player.
   What the page shows of a job is in its views, each in a file of its own (`VIEWS`). A view gets
   all that it may call from the object `page` (`given`).

   The page is served by the server itself to a browser on the same computer, and it only
   reads. It signs in with the ticket that stands after the # of the address which
   `jobos server page` prints: the ticket is taken out of the address at once and
   exchanged for a key, which is kept in this tab alone and sent with every request. No other
   file of the script has the key, asks the server or holds an address of it.

   The job stands after the # of the address as well, and with it the words of the views: the day,
   the pairing that is asked, the moment and the task that is open. So a link to a moment or to a
   task can be kept. */

import { SAYS, Trouble, byId, empty, make, put, reveal, sentence } from "./common.js";

/* The views of the page, in their order. `words` are the words of the address that belong to the
   view, and to no other one. Its file does nothing when it is loaded and exports three functions:

   init(page)    once, before the first `show`: keep `page`, find the elements of its own section
                 and register every listener on them
   show(words)   the view comes into sight, or its words in the address have changed. `words` has
                 a text for each of its words, or null
   leave(over)   another view is chosen. With `over` the job or the sign-in has ended as well:
                 empty the section and forget everything */
const VIEWS = [
  { name: "timeline", label: "Timeline", file: "./timeline.js", words: ["day", "client", "at"] },
  { name: "tasks", label: "Tasks", file: "./tasks.js", words: ["task"] }
];

/* Every address this script asks the server for. A key reads these and nothing else,
   and the first is where a ticket is exchanged for one. */
const ADDRESSES = {
  session: "/v1/page/session",
  jobs: "/v1/owner/jobs",
  clients: "/v1/owner/clients",
  timeline: "/v1/owner/jobs/{job}/timeline",
  frame: "/v1/owner/jobs/{job}/frame",
  play: "/v1/owner/jobs/{job}/play",
  meetings: "/v1/owner/jobs/{job}/meetings",
  transcript: "/v1/owner/jobs/{job}/meetings/{meeting}",
  tasks: "/v1/owner/jobs/{job}/tasks",
  task: "/v1/owner/jobs/{job}/tasks/{task}",
  reader: "/v1/owner/jobs/{job}/reader"
};

/* The name under which the storage of this tab keeps the key. */
const KEPT = "jobos-page-key";

/* The open tasks and the computers are asked for again by themselves after this many
   milliseconds, while the page is in front. */
const AGAIN = 60000;

const state = {
  key: null,
  changes: false,       /* whether the key may change something */
  jobs: [],
  job: null,            /* the job that is shown, by its slug */
  words: {}             /* the words of the views, as they stand in the address */
};

/* The views with what this script keeps of each: its module, once it is loaded, and the functions
   that hear the answers to the question of every minute. */
const views = VIEWS.map(function (one) {
  return { words: one.words, loading: import(one.file), module: null, heard: null, missed: null };
});

/* The address after the # */

function wanted() {
  const hash = new URLSearchParams(location.hash.slice(1));
  const words = {};
  views.forEach(function (view) {
    view.words.forEach(function (word) {
      words[word] = hash.get(word);
    });
  });
  return { ticket: hash.get("ticket"), job: hash.get("job"), words: words };
}

/* Write a view's words into the address, and leave those of the other views as they stand. A word
   whose value is null or empty is left out. */
function note(view, words) {
  view.words.forEach(function (word) {
    state.words[word] = words[word];
  });
  const hash = new URLSearchParams();
  if (state.job) {
    hash.set("job", state.job);
  }
  views.forEach(function (one) {
    one.words.forEach(function (word) {
      if (state.words[word]) {
        hash.set(word, state.words[word]);
      }
    });
  });
  const text = "#" + hash.toString();
  if (location.hash !== text) {
    try {
      history.replaceState(null, "", location.pathname + location.search + text);
    } catch (error) {
      /* A browser allows only so many changes of the address in a while, and one that
         is refused is no reason to stop: the next one writes the moment again. */
    }
  }
}

/* Asking the server */

function address(name, parts, query) {
  let path = ADDRESSES[name];
  Object.keys(parts || {}).forEach(function (part) {
    path = path.replace("{" + part + "}", encodeURIComponent(parts[part]));
  });
  const asked = new URLSearchParams();
  Object.keys(query || {}).forEach(function (key) {
    asked.set(key, String(query[key]));
  });
  return asked.toString() ? path + "?" + asked.toString() : path;
}

async function refused(response) {
  let answer = {};
  try {
    answer = await response.json();
  } catch (error) {
    answer = {};
  }
  return new Trouble(answer.error || "server", answer.message || "status " + response.status,
    answer);
}

/* The response, where the server did what it was asked for. Otherwise what it refused is raised.
   A key that it does not know any more signs the page out. */
async function answered(response) {
  if (response.ok) {
    return response;
  }
  const found = await refused(response);
  if (response.status === 401) {
    signedOut();
  }
  throw found;
}

/* Read something. Gives the `Response`, or raises a `Trouble`. */
async function ask(name, parts, query, signal) {
  let response;
  try {
    response = await fetch(address(name, parts, query), {
      headers: { Authorization: "Bearer " + state.key },
      cache: "no-store",
      credentials: "omit",
      signal: signal
    });
  } catch (error) {
    throw new Trouble("unreachable");
  }
  return answered(response);
}

/* Change something. Gives the JSON of the answer, or raises a `Trouble` whose `answer` is the
   whole refusal. The request has no `mode`: with the default one a browser puts the page's own
   origin into it, which the server asks for. */
async function change(name, parts, body) {
  let response;
  try {
    response = await fetch(address(name, parts), {
      method: "POST",
      headers: { Authorization: "Bearer " + state.key, "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      credentials: "omit"
    });
  } catch (error) {
    throw new Trouble("unreachable");
  }
  return (await answered(response)).json();
}

/* Signing in */

/* A sign-in: its key, and whether that may change something. It is read out of what the server
   answered to a ticket and out of what this tab keeps, and is null where there is no key. A server
   that does not say whether a key may change something gave one that may not. */
function session(found) {
  return found && typeof found.key === "string"
    ? { key: found.key, changes: found.changes === true } : null;
}

/* The sign-in that this tab keeps. Null where it keeps none, or something else in its place. */
function kept() {
  try {
    return session(JSON.parse(sessionStorage.getItem(KEPT)));
  } catch (error) {
    return null;
  }
}

function keep(signed) {
  try {
    sessionStorage.setItem(KEPT, JSON.stringify(signed));
  } catch (error) {
    /* Without storage the key lasts until the page is loaded again. */
  }
}

function forget() {
  try {
    sessionStorage.removeItem(KEPT);
  } catch (error) {
    /* A browser that keeps nothing has nothing to forget. */
  }
}

function signedOut() {
  forget();
  state.key = null;
  state.changes = false;
  turn += 1;
  views.forEach(function (view) {
    if (view.module) {
      view.module.leave(true);
    }
  });
  /* No job is chosen any more, so that a browser which signs in again is shown its job
     anew, with the tasks of it. */
  state.job = null;
  byId("choose").hidden = true;
  byId("shown").hidden = true;
  byId("ready").hidden = true;
  byId("tasks").hidden = true;
  say(SAYS.unauthorized);
}

async function exchanged(ticket) {
  let response;
  try {
    response = await fetch(ADDRESSES.session, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticket: ticket }),
      cache: "no-store",
      credentials: "omit"
    });
  } catch (error) {
    throw new Trouble("unreachable");
  }
  if (!response.ok) {
    const found = await refused(response);
    throw new Trouble(found.error === "bad_ticket" ? "used" : found.error, found.message);
  }
  return session(await response.json());
}

async function begin() {
  const asked = wanted();
  let signed = kept();
  if (asked.ticket) {
    /* Out of the address before anything else happens, so that the ticket is in no
       history and in no link that is copied from here. */
    const rest = new URLSearchParams(location.hash.slice(1));
    rest.delete("ticket");
    history.replaceState(null, "", location.pathname + location.search +
      (rest.toString() ? "#" + rest.toString() : ""));
    try {
      signed = await exchanged(asked.ticket);
      keep(signed);
    } catch (found) {
      /* A ticket that was used already is no fault in a tab that is signed in. */
      if (!(signed && found instanceof Trouble && found.error === "used")) {
        say(sentence(found));
        return;
      }
    }
  }
  if (!signed) {
    say(SAYS.signin);
    return;
  }
  state.key = signed.key;
  state.changes = signed.changes;
  say("");
  try {
    await renew();
  } catch (found) {
    say(sentence(found));
    return;
  }
  if (!state.jobs.length) {
    say(SAYS.no_jobs);
    return;
  }
  byId("choose").hidden = false;
  await ready();
  follow();
}

/* The jobs and the views */

function named(slug) {
  return state.jobs.filter(function (job) {
    return job.slug === slug;
  })[0];
}

/* Ask for the jobs, and give the person those to choose from. */
async function renew() {
  state.jobs = (await (await ask("jobs")).json()).jobs;
  const select = byId("job");
  empty(select);
  state.jobs.forEach(function (job) {
    const option = make("option", "", job.name);
    option.value = job.slug;
    select.appendChild(option);
  });
  if (state.job) {
    select.value = state.job;
  }
  /* One job needs no list to choose from. */
  select.hidden = byId("job-label").hidden = state.jobs.length < 2;
}

/* Wait until every view is loaded, and give each its object `page` once. */
async function ready() {
  for (const view of views) {
    if (!view.module) {
      view.module = await view.loading;
      view.module.init(given(view));
    }
  }
}

/* What a view may call: the object `page` that its `init` gets. */
function given(view) {
  return {
    ask: ask,
    change: change,

    /* Whether this sign-in may change something. */
    changes: function () {
      return state.changes;
    },

    /* The job that is shown. */
    job: function () {
      const job = named(state.job);
      return { slug: job.slug, name: job.name, zone: job.zone || null };
    },

    renew: renew,

    /* Write this view's words into the address. */
    note: function (words) {
      note(view, words);
    },

    /* What stands behind the job's name in the head. */
    title: function (text) {
      byId("title").textContent = named(state.job).name + ", " + text;
    },

    say: say,

    /* What a screen reader alone reads out. */
    aloud: function (text) {
      byId("copied").textContent = text;
    },

    /* The keyboard's place, where a link led to this element. */
    focus: function (element) {
      element.focus();
    },

    /* Call `heard({ tasks, clients })` with every answer to the question of the minute: the open
       tasks of the job and the paired computers. Where no answer comes, `missed` is called with
       the `Trouble`, if it is given. Returns a function that asks the question at once. */
    minute: function (heard, missed) {
      view.heard = heard;
      view.missed = missed;
      return look;
    },

    player: player
  };
}

/* The line of status. An empty text takes it away. */
function say(text) {
  byId("said").textContent = text;
}

/* Show what the address asks for: after the sign-in, and whenever the person changes
   the address by hand or opens a link in this tab. */
function follow() {
  const asked = wanted();
  show((named(asked.job) || named(state.job) || state.jobs[0]).slug, asked.words);
}

/* Show a job, each view with its words. */
function show(job, words) {
  const other = job !== state.job;
  const before = turn;
  if (other && state.job) {
    views.forEach(function (view) {
      view.module.leave(true);
    });
  }
  state.job = job;
  state.words = words;
  byId("job").value = job;
  if (other) {
    byId("ready").hidden = true;
  }
  views.forEach(function (view) {
    const own = {};
    view.words.forEach(function (word) {
      own[word] = words[word] || null;
    });
    view.module.show(own);
  });
  /* A view that is shown may have asked by itself. */
  if (other && turn === before) {
    look();
  }
}

/* The question of every minute */

/* A question that is answered after a later one was asked is dropped. */
let turn = 0;

/* While the server takes no recordings for want of room, the page says so above the bars of
   the computers. It is no matter of the day that is shown, so it is asked for with the
   tasks, and the sentence goes by itself once there is room. */
const full = make("p", "trouble");
full.setAttribute("role", "status");
byId("bars").before(full);

function lacking(room) {
  return room ? "The server takes no recordings now: " + (room.free / 1e9).toFixed(1) +
    " GB are free on its disk, and it keeps " + room.reserve / 1e9 + " GB free. It goes on " +
    "by itself when there is more room." : "";
}

/* Ask for the open tasks of the job and for the paired computers: when a job is chosen, when a
   view asks for it, and by itself. The page says how many drafts are ready and whether the
   server has room, and each view hears the answer. */
async function look() {
  const mine = ++turn;
  let answers;
  try {
    answers = await Promise.all([
      ask("tasks", { job: state.job }, { state: "open" }),
      ask("clients")
    ]);
    answers = await Promise.all(answers.map(function (answer) {
      return answer.json();
    }));
  } catch (found) {
    if (mine === turn) {
      views.forEach(function (view) {
        if (view.missed) {
          view.missed(found);
        }
      });
    }
    return;
  }
  if (mine !== turn) {
    return;
  }
  const waiting = answers[0].tasks.filter(function (task) {
    return task.state === "ready";
  }).length;
  put(byId("ready-count"), waiting + (waiting === 1 ? " draft" : " drafts") + " ready to send");
  byId("ready").hidden = !waiting;
  put(full, lacking(answers[1].no_room));
  /* Both of these lines stand above the picture, which gives way to them. */
  fit();
  views.forEach(function (view) {
    if (view.heard) {
      view.heard({ tasks: answers[0].tasks, clients: answers[1].clients });
    }
  });
}

/* By itself the page asks while somebody can see it: a tab that is hidden asks for
   nothing. */
setInterval(function () {
  if (state.key && state.job && document.visibilityState === "visible") {
    look();
  }
}, AGAIN);

/* The player: the frame that has the picture of a moment or the recording played from there. It
   lies in the section of the timeline and belongs to this script, because its size depends on the
   lines above it, and because it has to be empty once the page is signed out. */

const frame = byId("screen");
const picture = byId("picture");
const video = byId("player");

/* How many times its height the recording is wide. */
let shape = null;

/* The recording in the player: what `play` was given of it, its file, and the second that `moved`
   was called with last. */
let playing = null;

const player = {
  /* Show a picture, with `words` for who does not see it, or empty the frame (null). A picture is
     shown once it is loaded, because only then is its size known. */
  still: function (blob, words) {
    const before = picture.getAttribute("src");
    if (blob) {
      picture.alt = words;
      picture.src = URL.createObjectURL(blob);
    } else {
      picture.removeAttribute("src");
      picture.hidden = true;
    }
    if (before) {
      URL.revokeObjectURL(before);
    }
  },

  /* Play a recording that began at the moment `start`, from its second `from` on. `end` is null:
     each is played to its own end. `moved(at)` is called with every second, `over(at)` at the end,
     and `failed()` where the browser cannot play it. */
  play: function (blob, recording) {
    player.stop();
    player.still(null);
    playing = Object.assign({ file: URL.createObjectURL(blob), told: null }, recording);
    video.hidden = false;
    video.src = playing.file;
  },

  /* Go to a moment of the recording that is played. False where it does not hold the moment. How
     long it is, is known once the browser has read its beginning. */
  seek: function (at) {
    if (!playing || at < playing.start || at >= playing.start + video.duration) {
      return false;
    }
    video.currentTime = at - playing.start;
    started(video.play());
    return true;
  },

  /* Empty the player, and give back the recording it held. */
  stop: function () {
    if (playing) {
      const file = playing.file;
      playing = null;
      video.pause();
      video.removeAttribute("src");
      video.load();
      URL.revokeObjectURL(file);
    }
    video.hidden = true;
  }
};

/* A browser may wait for a press of the person before it plays anything. The page says so where a
   view says why there is no picture. */
function started(begun) {
  if (begun && begun.catch) {
    begun.catch(function () {
      byId("trouble").textContent = SAYS.press;
    });
  }
}

/* Make the picture and the player as high as the window leaves room for with the page at
   its top, so that the bars, the picture and the controls below it are in sight together.
   Where that is less than the least height of their frame, which the style sheet says, it
   is what the window leaves for the section of the screen alone, and `reveal` moves the
   page there. The size is given to the two elements as their attributes `width` and
   `height`, in the proportions of the recording, because the page is allowed no style in
   its markup. The style sheet keeps them from being wider than their frame. */
function fit() {
  if (!shape) {
    return;
  }
  const box = frame.getBoundingClientRect();
  const head = byId("screen-head").getBoundingClientRect().top;
  const foot = byId("controls").getBoundingClientRect().bottom;
  /* What the section takes besides the picture, with the two edges of the frame. */
  const around = box.top - head + foot - box.bottom + 2 * frame.clientTop;
  const least = parseFloat(getComputedStyle(frame).minHeight);
  const view = document.documentElement.clientHeight;
  let height = view - window.scrollY - head - around;
  if (height < least) {
    height = Math.max(least, view - around);
  }
  const width = Math.floor(height * shape);
  [picture, video].forEach(function (element) {
    element.width = width;
    element.height = Math.round(width / shape);
  });
}

picture.addEventListener("load", function () {
  shape = picture.naturalWidth / picture.naturalHeight;
  picture.hidden = false;
  fit();
  reveal(byId("controls"));
});

window.addEventListener("resize", fit);

video.addEventListener("loadedmetadata", function () {
  if (playing) {
    shape = video.videoWidth / video.videoHeight;
    fit();
    video.currentTime = playing.from;
    started(video.play());
  }
});

video.addEventListener("timeupdate", function () {
  if (!playing || video.seeking) {
    return;
  }
  const at = Math.floor(playing.start + video.currentTime);
  if (at !== playing.told) {
    playing.told = at;
    playing.moved(at);
  }
});

video.addEventListener("ended", function () {
  if (playing) {
    playing.over(playing.start + video.currentTime);
  }
});

video.addEventListener("error", function () {
  if (playing) {
    playing.failed();
  }
});

/* The link at the top leads down to the tasks. What stands after the # of the address
   is the page's own, so the link does not go by the address: the tasks are brought into
   view, and the keyboard's place with them. */
byId("to-tasks").addEventListener("click", function (event) {
  event.preventDefault();
  byId("tasks").scrollIntoView({ block: "start" });
  byId("tasks-head").focus({ preventScroll: true });
});

byId("job").addEventListener("change", function () {
  show(byId("job").value, {});
});

/* The address was changed in this tab: by hand, or by a link that was opened in it. A
   new ticket signs the tab in, and anything else is a job, a day or a moment to show. */
window.addEventListener("hashchange", function () {
  if (wanted().ticket) {
    begin();
  } else if (state.key && state.job) {
    follow();
  }
});

begin();
