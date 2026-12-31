/* The JobOS page: what a JobOS server recorded of a job, in the last hours or on one day, and the
   messages of the job's chats that await the person, with the reply where an agent has written one.

   This is the entry module. It signs in, asks the server, writes the address and has the player.
   What the page shows of a job is in its views, each in a file of its own (`VIEWS`). A view gets
   all that it may call from the object `page` (`given`).

   The page is served by the server itself to a browser on the same computer. It signs in with
   the ticket that stands after the # of the address which `jobos server page` prints: the ticket
   is taken out of the address at once and exchanged for a key, which is kept in this tab alone
   and sent with every request. The key to which `jobos server page --read-only` leads changes
   nothing, and the page then has no control that would. No other file of the script has the key,
   asks the server or holds an address of it. A ticket that is opened in a tab in which the page
   is open already begins a clean page, with nothing on it of the sign-in before.

   The job and the view stand after the # of the address as well, and with them the words of the
   views: the day, the pairing that is asked, the moment, the stretch and the task that is open. So
   a view, a moment, a stretch and a task each have an address that can be kept. */

import { SAYS, Trouble, byId, empty, joined, make, put, reveal, sentence, startedAtLogin }
  from "./common.js";
import { chosen, whose } from "./clock.js";

/* The views of the page, in the order of the row of links. The section of the view NAME is the
   element `view-NAME`. `words` are the words of the address that belong to the view, and to no
   other one. `lasting` are those of them that stay when the person chooses another job, because
   they name nothing of a job, as a day does not. The file of a view does nothing when it is
   loaded and exports three functions:

   init(page)    once, before the first `show`: keep `page`, find the elements of its own section
                 and register every listener on them
   show(words)   the view comes into sight, or its words in the address have changed. `words` has
                 a text for each of its words, or null. As `handed` it has what another view hands
                 this one (`open`) and no address may have, and else null
   leave(over)   another view is chosen. With `over` the job or the sign-in has ended as well:
                 empty the section and forget everything. The one exception is what the person
                 typed into a reply, which stands nowhere else: the view of the tasks keeps it for
                 as long as the page is in the tab. A view that was left before is told this too,
                 because its section still holds what it showed

   Every time in a view is by the clock of the job. When the job gets another one, the view that is
   shown is left and shown anew, and any other one finds it so when it comes into sight again. So
   `show` leaves no time standing that was written by another clock. `whose` tells them apart. */
const VIEWS = [
  { name: "timeline", label: "Timeline", file: "./timeline.js",
    words: ["day", "client", "at", "from", "to", "clients"], lasting: ["day"] },
  { name: "work", label: "Work", file: "./work.js", words: ["date", "week", "month", "piece"],
    lasting: [] },
  { name: "search", label: "Search", file: "./search.js", words: ["since", "until", "of", "app"],
    lasting: [] },
  { name: "ask", label: "Ask", file: "./ask.js", words: [], lasting: [] },
  { name: "tasks", label: "Tasks", file: "./tasks.js", words: ["task"], lasting: [] },
  { name: "autopilot", label: "Autopilot", file: "./autopilot.js", words: [], lasting: [] },
  { name: "memory", label: "Memory", file: "./memory.js", words: ["kind"], lasting: [] },
  { name: "variables", label: "Environment variables", file: "./variables.js",
    words: ["environment"], lasting: [] },
  { name: "usage", label: "AI usage", file: "./usage.js", words: ["days", "on", "what"],
    lasting: ["days", "on"] },
  { name: "reads", label: "Read by agents", file: "./reads.js", words: ["within", "about"],
    lasting: ["within", "about"] },
  { name: "computers", label: "Computers", file: "./computers.js", words: [], lasting: [] },
  { name: "telegram", label: "Telegram", file: "./telegram.js", words: [], lasting: [] },
  { name: "settings", label: "Settings", file: "./settings.js", words: [], lasting: [] }
];

/* Every address this script asks the server for, and the one of a file, which the browser asks for
   by a link (`file`). At the first a ticket is exchanged for a key. At
   `close` a key that may change something closes a task, at `mine` it makes one the person's, at
   `wait` it says for whom they wait in one, at `chat` what counts in the chat of one, at `wrong`
   that its reply was wrong, and at `forget` that the words of its replies go. At `save` it saves
   settings of a job.
   At `set` it adds or changes a variable, at `remove` it removes one, and at `value` it is given
   the value of one. At `build` it is told what a file of a stretch would hold, or has it built, at
   `cancel` it takes a download back, at `delete` it deletes one, and at `pass` it gets what opens
   the address of a file once. At `clear` it removes the list of what agents have read. At
   `question` it has the job's agent asked, and at `stop` it ends that. At `botConnect` it gives the
   token of a bot, at `botWrote` it asks who has pressed Start there, at `botOwner` it says which of
   them the person is, at `botCancel` it waits no more, at `botRole` it gives a role, and at
   `botDisconnect` it takes the bot away. At `workTask` it hands a task to the job's agent, at
   `answerTurn` it answers what the agent asked, and at `stopTurn` it stops it. At `firstTask` it
   puts a task that waits for the agent before the others, at `rankTask` it says how urgent and how
   large one is, and at `keepTask` that it is not for the agent. A key reads all the others. */
const ADDRESSES = {
  session: "/v1/page/session",
  jobs: "/v1/owner/jobs",
  clients: "/v1/owner/clients",
  timeline: "/v1/owner/jobs/{job}/timeline",
  frame: "/v1/owner/jobs/{job}/frame",
  play: "/v1/owner/jobs/{job}/play",
  pieces: "/v1/owner/jobs/{job}/pieces",
  meetings: "/v1/owner/jobs/{job}/meetings",
  transcript: "/v1/owner/jobs/{job}/meetings/{meeting}",
  record: "/v1/owner/jobs/{job}/record",
  search: "/v1/owner/jobs/{job}/search",
  said: "/v1/owner/jobs/{job}/said",
  activity: "/v1/owner/jobs/{job}/activity",
  text: "/v1/owner/jobs/{job}/text",
  tasks: "/v1/owner/jobs/{job}/tasks",
  task: "/v1/owner/jobs/{job}/tasks/{task}",
  reader: "/v1/owner/jobs/{job}/reader",
  close: "/v1/owner/jobs/{job}/tasks/{task}/close",
  mine: "/v1/owner/jobs/{job}/tasks/{task}/mine",
  wait: "/v1/owner/jobs/{job}/tasks/{task}/wait",
  same: "/v1/owner/jobs/{job}/tasks/{task}/same",
  wrong: "/v1/owner/jobs/{job}/tasks/{task}/wrong",
  ask: "/v1/owner/jobs/{job}/tasks/{task}/ask",
  forget: "/v1/owner/jobs/{job}/drafts/forget",
  workstreams: "/v1/owner/jobs/{job}/autopilot/workstreams",
  move: "/v1/owner/jobs/{job}/autopilot/workstreams/move",
  title: "/v1/owner/jobs/{job}/autopilot/workstreams/title",
  chat: "/v1/owner/jobs/{job}/tasks/{task}/chat",
  settings: "/v1/owner/jobs/{job}/settings",
  save: "/v1/owner/jobs/{job}/settings",
  changes: "/v1/owner/jobs/{job}/changes",
  variables: "/v1/owner/jobs/{job}/variables",
  value: "/v1/owner/jobs/{job}/variables/value",
  set: "/v1/owner/jobs/{job}/variables",
  remove: "/v1/owner/jobs/{job}/variables/remove",
  usage: "/v1/owner/jobs/{job}/usage",
  reads: "/v1/owner/jobs/{job}/reads",
  clear: "/v1/owner/jobs/{job}/reads/clear",
  questions: "/v1/owner/jobs/{job}/questions",
  question: "/v1/owner/jobs/{job}/questions",
  stop: "/v1/owner/jobs/{job}/questions/stop",
  bot: "/v1/owner/jobs/{job}/bot",
  botConnect: "/v1/owner/jobs/{job}/bot/connect",
  botWrote: "/v1/owner/jobs/{job}/bot/wrote",
  botOwner: "/v1/owner/jobs/{job}/bot/owner",
  botCancel: "/v1/owner/jobs/{job}/bot/cancel",
  botRole: "/v1/owner/jobs/{job}/bot/role",
  botDisconnect: "/v1/owner/jobs/{job}/bot/disconnect",
  workTask: "/v1/owner/jobs/{job}/autopilot/work",
  answerTurn: "/v1/owner/jobs/{job}/autopilot/answer",
  stopTurn: "/v1/owner/jobs/{job}/autopilot/stop",
  autopilot: "/v1/owner/jobs/{job}/autopilot/view",
  firstTask: "/v1/owner/jobs/{job}/autopilot/first",
  rankTask: "/v1/owner/jobs/{job}/autopilot/rank",
  keepTask: "/v1/owner/jobs/{job}/autopilot/keep",
  front: "/v1/owner/jobs/{job}/front",
  statements: "/v1/owner/jobs/{job}/statements",
  statement: "/v1/owner/jobs/{job}/statements/{statement}",
  passage: "/v1/owner/jobs/{job}/statements/{statement}/source",
  accept: "/v1/owner/jobs/{job}/statements/accept",
  correct: "/v1/owner/jobs/{job}/statements/{statement}/correct",
  keep: "/v1/owner/jobs/{job}/statements/{statement}/{what}",
  downloads: "/v1/owner/jobs/{job}/downloads",
  build: "/v1/owner/jobs/{job}/downloads",
  cancel: "/v1/owner/jobs/{job}/downloads/{download}/cancel",
  delete: "/v1/owner/jobs/{job}/downloads/{download}/delete",
  pass: "/v1/owner/jobs/{job}/downloads/{download}/pass",
  file: "/v1/page/download/{pass}",
  work: "/v1/owner/jobs/{job}/work",
  workSet: "/v1/owner/jobs/{job}/work/set",
  workJoin: "/v1/owner/jobs/{job}/work/join",
  workPut: "/v1/owner/jobs/{job}/work/put",
  workHours: "/v1/owner/jobs/{job}/work/hours",
  workPiece: "/v1/owner/jobs/{job}/work/piece"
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
  view: null,           /* the view that is shown, one of `views` */
  words: {}             /* the words of all views, as they stand in the address */
};

/* The views with what this script keeps of each: its section and its link, its module once that is
   loaded, what ends its requests when it is left (`stay`, null until `init` was called), and the
   functions that hear the answers to the question of every minute and the keys. */
const views = VIEWS.map(function (one) {
  const view = {
    name: one.name, label: one.label, words: one.words, lasting: one.lasting,
    section: byId("view-" + one.name), link: make("a", "", one.label), module: null, stay: null,
    heard: null, missed: null, pressed: null, typed: false
  };
  view.section.addEventListener("input", function () {
    view.typed = true;
  });
  view.loading = loaded(view, import(one.file));
  return view;
});

function viewOf(name) {
  return views.filter(function (view) {
    return view.name === name;
  })[0];
}

/* The address after the #

   `job` and `view` belong to the page and every other word to one view. The address keeps the
   words of all views, also while another one is shown: a view writes its own and leaves the others
   as they stand. So each finds its words again when it is chosen. */

/* What the address asks for. One without a view was kept before the page had several: it leads to
   the task that it names, and else to the timeline. A word that no view has is passed over. */
function wanted() {
  const hash = new URLSearchParams(location.hash.slice(1));
  const words = {};
  views.forEach(function (view) {
    view.words.forEach(function (word) {
      words[word] = hash.get(word);
    });
  });
  return { ticket: hash.get("ticket"), job: hash.get("job"), words: words,
           view: viewOf(hash.get("view") || (words.task ? "tasks" : "timeline")) || views[0] };
}

/* The address of a view with these words. One that is missing, null or empty is left out. */
function written(job, view, words) {
  const hash = new URLSearchParams({ job: job, view: view.name });
  views.forEach(function (one) {
    one.words.forEach(function (word) {
      const text = String(words[word] === undefined || words[word] === null ? "" : words[word]);
      if (text) {
        hash.set(word, text);
      }
    });
  });
  return "#" + hash.toString();
}

/* The address as this script read or wrote it last. */
let known = null;

/* Write what is shown into the address and into the links of the row. Where the address is not the
   one that this script knows, the person has just gone elsewhere, and the browser says so in a
   moment (`hashchange`). What is written then would take them back, so it is not. */
function noted() {
  views.forEach(function (one) {
    one.link.href = written(state.job, one, state.words);
  });
  setting.href = viewOf("settings").link.href;
  const text = written(state.job, state.view, state.words);
  if (location.hash === known && known !== text) {
    try {
      history.replaceState(null, "", location.pathname + location.search + text);
    } catch (error) {
      /* A browser allows only so many changes of the address in a while, and one that
         is refused is no reason to stop: the next one writes the moment again. */
    }
    known = location.hash;
  }
}

/* A view's words are these from now on. */
function note(view, words) {
  view.words.forEach(function (word) {
    state.words[word] = words[word];
  });
  noted();
}

/* Asking the server */

/* The address of a request. What `query` has a list for is asked with each of its values. */
function address(name, parts, query) {
  let path = ADDRESSES[name];
  Object.keys(parts || {}).forEach(function (part) {
    path = path.replace("{" + part + "}", encodeURIComponent(parts[part]));
  });
  const asked = new URLSearchParams();
  Object.keys(query || {}).forEach(function (key) {
    [].concat(query[key]).forEach(function (value) {
      asked.append(key, String(value));
    });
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

/* A sign-in: its key, whether that may change something, and whether the server starts at login. It
   is read out of what the server answered to a ticket and out of what this tab keeps, and is null
   where there is no key. A server that does not say whether a key may change something gave one
   that may not. */
function session(found) {
  return found && typeof found.key === "string"
    ? { key: found.key, changes: found.changes === true, at_login: found.at_login === true }
    : null;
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
  ended();
  views.forEach(function (view) {
    view.section.hidden = true;
  });
  byId("choose").hidden = true;
  byId("reads").hidden = true;
  row.hidden = true;
  put(byId("clock"), "");
  byId("clock").removeAttribute("title");
  put(byId("full"), "");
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
       history and in no link that is copied from here. The key that the tab still keeps is
       forgotten before the exchange: it can allow more than the new one, and a ticket that is
       refused does not bring it back. */
    const rest = new URLSearchParams(location.hash.slice(1));
    rest.delete("ticket");
    history.replaceState(null, "", location.pathname + location.search +
      (rest.toString() ? "#" + rest.toString() : ""));
    forget();
    try {
      signed = await exchanged(asked.ticket);
    } catch (found) {
      say(sentence(found));
      return;
    }
    keep(signed);
  }
  if (!signed) {
    say(SAYS.signin);
    return;
  }
  state.key = signed.key;
  state.changes = signed.changes;
  if (signed.at_login) {
    startedAtLogin();
  }
  byId("reads").hidden = signed.changes;
  say("");
  try {
    taken(await listed());
  } catch (found) {
    say(sentence(found));
    return;
  }
  if (!state.jobs.length) {
    say(SAYS.no_jobs);
    return;
  }
  for (const view of views) {
    await view.loading;
  }
  byId("choose").hidden = false;
  row.hidden = false;
  follow();
}

/* The jobs and the views */

function named(slug) {
  return state.jobs.filter(function (job) {
    return job.slug === slug;
  })[0];
}

/* The link to the settings in the line that says that a job has no time zone (`noted`). */
const setting = make("a", "", "Set it");

/* Go by the clock of the job that is shown, and say under the title whose clock that is. Where the
   job has no time zone, and this sign-in may give it one, the line leads to where that is done.
   The sentence is an element of its own, so that a window which shows less than all of it cuts
   nothing of the link. For such a window the line has the sentence as its title too. */
function clocked() {
  const job = named(state.job);
  const line = byId("clock");
  chosen(job);
  line.replaceChildren(make("span", "", whose()));
  line.title = whose();
  if (!job.zone && state.changes) {
    line.append(" ", setting);
  }
}

/* Ask for the jobs. */
async function listed() {
  return (await (await ask("jobs")).json()).jobs;
}

/* These are the jobs from now on, and the person gets them to choose from. Where the one that is
   shown has another time zone by now, the page goes by it, and the view is left and shown anew. */
function taken(jobs) {
  const before = state.job && named(state.job).zone;
  state.jobs = jobs;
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
  if (state.job && named(state.job).zone !== before) {
    left(state.view, false);
    clocked();
    show(state.job, state.view, state.words);
  }
}

/* A view whose file is missing or damaged, or whose functions raise an error, says so in the place
   of all that its section held. The other views and the sign-in do without it. Its functions are
   those that its file exports, and those that it gives to `page` to be called later. One that
   begins something behind an `await` returns the promise of it, or nobody learns of an error in
   there. */

/* Keep the module of a view once its file is loaded and has all three functions. */
async function loaded(view, loading) {
  try {
    const module = await loading;
    ["init", "show", "leave"].forEach(function (name) {
      if (typeof module[name] !== "function") {
        throw new TypeError("the view " + view.name + " exports no function " + name);
      }
    });
    view.module = module;
  } catch (error) {
    broken(view, error);
  }
}

/* What this script calls in the place of a function of a view. An error in that function, at once
   or when it ends later, breaks the view, and no function of a broken view is called any more. A
   function that the view did not give is passed over. */
function guarded(view, call) {
  return function (argument) {
    if (view.module && call) {
      try {
        Promise.resolve(call(argument)).catch(function (error) {
          broken(view, error);
        });
      } catch (error) {
        broken(view, error);
      }
    }
  };
}

/* Call a function that the file of a view exports. */
function called(view, name, argument) {
  guarded(view, view.module && view.module[name])(argument);
}

/* The requests of the view end too, so nothing that it still waits for has an effect. */
function broken(view, error) {
  console.error(error);
  view.module = null;
  if (view.stay) {
    view.stay.abort();
  }
  if (view.section.contains(frame)) {
    /* The frame of the player goes with the section, so nothing has to fit into the window. */
    player.stop();
    player.still(null);
    shape = null;
  }
  empty(view.section);
  view.section.appendChild(make("p", "trouble", SAYS.unloaded)).setAttribute("role", "alert");
}

/* What a request of a view comes to, while the view is shown, which the signal `stay` says. Once
   the view was left the promise stays open: no line behind its `await` runs any more, not even in
   a view that forgets to look whether it is still shown. */
function during(stay, request) {
  return new Promise(function (answer, refuse) {
    request.then(function (found) {
      if (!stay.aborted) {
        answer(found);
      }
    }, function (trouble) {
      if (!stay.aborted) {
        refuse(trouble);
      }
    });
  });
}

/* A signal that ends a request as soon as one of these two does. `AbortSignal.any` is the same,
   but a browser from before 2024 can lack it. */
function either(one, other) {
  const both = new AbortController();
  [one, other].forEach(function (signal) {
    if (signal.aborted) {
      both.abort();
    }
    signal.addEventListener("abort", function () {
      both.abort();
    });
  });
  return both.signal;
}

/* What a view may call: the object `page` that its `init` gets. */
function given(view) {
  return {
    /* Read something. Gives the `Response`, whose content is awaited in the same way, or raises a
       `Trouble`. The request ends when the view is left, and with `signal` when that says so. */
    ask: function (name, parts, query, signal) {
      const stay = view.stay.signal;
      const ends = signal ? either(stay, signal) : stay;
      return during(stay, ask(name, parts, query, ends).then(function (response) {
        ["json", "text", "blob", "arrayBuffer"].forEach(function (kind) {
          const read = response[kind];
          response[kind] = function () {
            return during(stay, read.call(response));
          };
        });
        return response;
      }));
    },

    /* Change something. Gives the JSON of the answer, or raises a `Trouble` whose `answer` is the
       whole refusal. The request goes on when the view is left, because the server may have made
       the change by then. */
    change: function (name, parts, body) {
      return during(view.stay.signal, change(name, parts, body));
    },

    /* Whether this sign-in may change something. */
    changes: function () {
      return state.changes;
    },

    /* The job that is shown. Its `zone` is null where it has none. */
    job: function () {
      const job = named(state.job);
      return { slug: job.slug, name: job.name, zone: job.zone };
    },

    /* Ask for the jobs again, and go by the time zone that this job has by then. The page takes the
       answer also where the view was left before it came. A view that was not left goes on behind
       its `await` once the page has done so, even where it was shown anew for that: `during` hears
       of the answer before `taken` does. */
    renew: function () {
      const jobs = listed();
      const heard = during(view.stay.signal, jobs);
      jobs.then(taken, function () { });
      return heard.then(function () { });
    },

    /* Write this view's words into the address: all of them, because one that is missing, null or
       empty is taken out. */
    note: function (words) {
      note(view, words);
    },

    /* The address of a view, for an `href`: with these words, and for the job that is shown where
       none is named. Null for a view that this page does not have. */
    link: function (name, words, job) {
      const other = viewOf(name);
      return other ? written(job || state.job, other, words || {}) : null;
    },

    /* Go to another view, as a press on its link does, and hand it a text that may stand in no
       address. The `show` that this leads to has it as `handed`, and nothing keeps it. */
    open: function (name, words, handed) {
      location.hash = written(state.job, viewOf(name), words);
      follow(handed);
    },

    /* The address of a file of a download, for the `href` of a link. It is good once, as the pass
       is that stands in it. */
    file: function (pass) {
      return address("file", { pass: pass });
    },

    title: title,
    say: say,

    /* What a screen reader alone reads out. */
    aloud: function (text) {
      byId("copied").textContent = text;
    },

    /* The keyboard's place, where a link led to this element. */
    focus: function (element) {
      element.focus();
    },

    /* Call `heard({ tasks, clients })` with every answer to the question of the minute while this
       view is shown: the open tasks of the job, with what else the server says beside them, and the
       paired computers. Where no answer comes, `missed` is called with the `Trouble`, if it is
       given. Returns a function that asks the question at once. */
    minute: function (heard, missed) {
      view.heard = guarded(view, heard);
      view.missed = guarded(view, missed);
      return function () {
        look();
      };
    },

    /* Whether the person is typing something for a task. What comes by itself is not shown then, so
       that nothing moves under their hands. */
    typing: typing,

    /* Call `pressed(event)` with every key that is pressed while this view is shown and no field
       has the keyboard's place. One that the view takes it keeps from the browser. */
    keys: function (pressed) {
      view.pressed = guarded(view, pressed);
    },

    /* The player. What a view gives `play` to be told of its recording is called like every other
       function of the view. */
    player: Object.assign({}, player, {
      play: function (blob, recording) {
        const own = Object.assign({}, recording);
        ["moved", "over", "failed"].forEach(function (name) {
          own[name] = guarded(view, recording[name]);
        });
        player.play(blob, own);
      }
    })
  };
}

/* What stands behind the job's name in the head, and in the name of the tab. */
function title(text) {
  const name = named(state.job).name + ", " + text;
  byId("title").textContent = name;
  document.title = "JobOS: " + name;
}

/* The line of status: texts, and elements such as a link among them. An empty text takes it away.
   The keyboard's place goes to the heading where it was on a link in the line that goes. */
function say(...parts) {
  const line = byId("said");
  if (line.contains(document.activeElement)) {
    byId("title").focus();
  }
  line.replaceChildren(...parts);
}

/* Under the head a link leads to each view. They are ordinary links to the addresses of the views
   (`noted`), so the browser's way back leads to the view before. The one to the tasks says how
   many drafts are ready, and the one to the autopilot what else of its work needs the person. That
   one is there while the job has the autopilot switched on. */
const row = byId("views");
joined(row, views.map(function (view) {
  return view.link;
}));
counted(0, null);

/* `pilot` is what the server says of an autopilot that is on, and null where none is. */
function counted(ready, pilot) {
  const tasks = viewOf("tasks");
  const autopilot = viewOf("autopilot");
  const needs = pilot ? pilot.needs : 0;
  put(tasks.link, tasks.label + (ready ? " · " + ready + " ready" : ""));
  put(autopilot.link, autopilot.label +
    (needs ? " · " + needs + (needs === 1 ? " needs you" : " need you") : ""));
  autopilot.link.hidden = !pilot;
}

/* Show what the address asks for: after the sign-in, and whenever the person changes the address
   by hand, opens a link in this tab, or goes back. `handed` is for the view alone (`open`). */
function follow(handed) {
  const asked = wanted();
  known = location.hash;
  show((named(asked.job) || named(state.job) || state.jobs[0]).slug, asked.view, asked.words,
    handed);
}

/* A view goes out of sight, and its requests end. */
function left(view, over) {
  view.typed = false;
  view.stay.abort();
  called(view, "leave", over);
}

/* The job or the sign-in has ended: no view keeps anything of it, but for what `leave` excepts. */
function ended() {
  turn += 1;
  views.forEach(function (view) {
    if (view.stay) {
      left(view, true);
    }
  });
  player.stop();
  player.still(null);
  counted(0, null);
}

/* Show a job in a view. `words` are those of all views, and `handed` is for this one. */
function show(job, view, words, handed) {
  const before = state.view;
  if (job !== state.job) {
    ended();
    state.job = job;
    clocked();
  } else if (view !== before) {
    left(before, false);
  }
  state.view = view;
  state.words = words;
  byId("job").value = job;
  const asked = turn;
  const first = !view.stay;
  /* The view was not in sight, or it was left to be shown anew. */
  const comes = first || view.stay.signal.aborted;
  if (comes) {
    views.forEach(function (one) {
      one.section.hidden = one !== view;
      if (one === view) {
        one.link.setAttribute("aria-current", "page");
      } else {
        one.link.removeAttribute("aria-current");
      }
    });
    title(view.label);
    say("");
  }
  noted();
  /* The keyboard's place goes with the view, to its heading. A view that opens what the address
     names takes it from there (`focus`). */
  if (before && view !== before) {
    byId("title").focus();
  }
  if (comes) {
    view.stay = new AbortController();
  }
  if (first) {
    called(view, "init", given(view));
  }
  const own = { handed: handed || null };
  view.words.forEach(function (word) {
    own[word] = words[word] || null;
  });
  called(view, "show", own);
  /* The view may have asked by itself. */
  if (comes && turn === asked) {
    look();
  }
}

/* The question of every minute */

/* A question that is answered after a later one was asked is dropped. */
let turn = 0;

/* While the server takes no recordings for want of room, the page says so above every view. The
   sentence goes by itself once there is room. */
function lacking(room) {
  return room ? "The server takes no recordings now: " + (room.free / 1e9).toFixed(1) +
    " GB are free on its disk, and it keeps " + room.reserve / 1e9 + " GB free. It goes on " +
    "by itself when there is more room." : "";
}

/* Whether the keyboard's place is in a field of several lines, or in the one of a form of a task or
   of an answer to the agent, in a window that the person has in front. Another field of one line
   can keep the place for hours, as the one for the words of a search does. */
function typing() {
  return document.hasFocus() &&
    document.activeElement.matches("textarea, .whole input, .whole select, .entry input");
}

/* Ask for the open tasks of the job and for the paired computers: when a job or a view is chosen,
   when a view asks for it, and by itself. The page says how many drafts are ready, what else of
   the autopilot needs the person and whether the server has room, and the view that is shown hears
   the answer. Where the job was given another time zone since, by a command or on another page, the
   view is shown anew by that clock and asks once more, unless something that was typed would go
   with it. While the person types the page's own lines and the clock stay as they are: they stand
   above the field, and would move it. */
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
    if (mine === turn && state.view.missed) {
      state.view.missed(found);
    }
    return;
  }
  if (mine !== turn) {
    return;
  }
  if (!typing()) {
    const zone = answers[0].zone;
    /* Of what is typed into these two views they keep nothing when they are left. */
    const goes = state.view.typed && ["variables", "telegram"].includes(state.view.name);
    if (zone !== undefined && zone !== named(state.job).zone && !goes) {
      taken(state.jobs.map(function (job) {
        return job.slug === state.job ? Object.assign({}, job, { zone: zone }) : job;
      }));
      return;
    }
    counted(answers[0].tasks.filter(function (task) {
      return task.state === "ready";
    }).length, answers[0].autopilot || null);
    put(byId("full"), lacking(answers[1].no_room));
    /* The sentence stands above the picture, which gives way to it. */
    fit();
  }
  if (state.view.heard) {
    state.view.heard(Object.assign({}, answers[0], {
      clients: answers[1].clients, newer: answers[1].newer
    }));
  }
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

/* The picture lies in a button. `large` is the same one in its own size, for a press on that. */
const enlarge = byId("enlarge");
const large = byId("large");

/* The point of the picture that is to stay where it is when `large` takes its place, and where the
   page stood before that and stands since. */
let point = [0, 0];
let stood = null;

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
    whole();
    if (blob) {
      picture.alt = words;
      picture.src = URL.createObjectURL(blob);
    } else {
      picture.removeAttribute("src");
      picture.hidden = true;
      enlarge.hidden = true;
    }
    if (before) {
      URL.revokeObjectURL(before);
    }
  },

  /* Show the picture that is there in its own size, in which `blob` has it. What lies at the point
     `kept` stays where it is in the window. That is given in parts of the picture's width and of
     its height. */
  enlarge: function (blob, kept) {
    point = kept;
    large.src = URL.createObjectURL(blob);
  },

  /* Show the whole picture again. False where it is shown already. */
  whole: whole,

  /* Play a recording that began at the moment `start`, from its second `from` on, and up to the
     moment `end` or to its own end (null). `moved(at)` is called with every second, `over(at)` when
     it has come to its end or to that moment, at which it stands then, and again where a person
     moves it there, and `failed()` where the browser cannot play it. */
  play: function (blob, recording) {
    player.stop();
    player.still(null);
    playing = Object.assign({ file: URL.createObjectURL(blob), told: null }, recording);
    video.hidden = false;
    video.src = playing.file;
  },

  /* Go to a moment of the recording that is played. False where it does not hold the moment. How
     long it is, is known once the browser has read its beginning. Until then it is taken to hold
     the moment, and begins with it. */
  seek: function (at) {
    if (!playing || at < playing.start || at >= playing.start + video.duration) {
      return false;
    }
    playing.from = at - playing.start;
    video.currentTime = playing.from;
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
  },

  /* What stands above the frame takes more or less room now. */
  fit: fit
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
   is what the window leaves for the section of the screen with the panel of the chosen
   stretch above it, and where that is too little as well, for the section alone. `reveal`
   moves the page there. The size is given to the two elements as their attributes `width`
   and `height`, in the proportions of the recording, because the page is allowed no style
   in its markup. The style sheet keeps them from being wider than their frame. */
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
  const panel = byId("stretch");
  const height = [-window.scrollY, panel.hidden ? head : panel.getBoundingClientRect().top, head]
    .map(function (top) {
      return view - (head - top) - around;
    }).filter(function (room) {
      return room >= least;
    })[0] || least;
  const width = Math.floor(height * shape);
  [picture, video].forEach(function (element) {
    element.width = width;
    element.height = Math.round(width / shape);
  });
}

picture.addEventListener("load", function () {
  shape = picture.naturalWidth / picture.naturalHeight;
  picture.hidden = false;
  enlarge.hidden = false;
  fit();
  reveal(byId("controls"));
});

/* Have the picture in its own size in the frame, or the whole one. The section of the screen is as
   high as the window for the first, which the style sheet sees to, and its frame scrolls. */
function grown(is) {
  large.hidden = !is;
  picture.hidden = is;
  frame.parentNode.classList.toggle("large", is);
  enlarge.setAttribute("aria-label",
    is ? "Show the picture as a whole" : "Show the picture in its own size");
}

/* The page moves so that the section is in sight. The point that is kept lies where it was in the
   window then, as far as the picture reaches, or in the middle where the frame is not at that
   place. */
large.addEventListener("load", function () {
  const box = picture.getBoundingClientRect();
  const before = window.scrollY;
  grown(true);
  reveal(byId("controls"));
  const now = frame.getBoundingClientRect();
  function scrolled(own, place, room) {
    return own - (place < 0 || place > room ? room / 2 : place);
  }
  const [across, down] = point;
  frame.scrollTo(
    scrolled(across * large.width,
             box.left + across * box.width - now.left - frame.clientLeft, frame.clientWidth),
    scrolled(down * large.height,
             box.top + down * box.height - now.top - frame.clientTop, frame.clientHeight));
  stood = { before: before, since: window.scrollY };
});

/* The page goes back to where it stood too, unless the person has moved it since. */
function whole() {
  const file = large.getAttribute("src");
  if (file) {
    large.removeAttribute("src");
    URL.revokeObjectURL(file);
  }
  if (large.hidden) {
    return false;
  }
  const stays = window.scrollY !== stood.since;
  grown(false);
  fit();
  if (!stays) {
    window.scrollTo(0, stood.before);
  }
  return true;
}

window.addEventListener("resize", fit);

video.addEventListener("loadedmetadata", function () {
  if (playing) {
    shape = video.videoWidth / video.videoHeight;
    fit();
    video.currentTime = playing.from;
    started(video.play());
  }
});

/* A browser says where the player stands four times a second at the least. So the player can go on
   for as long behind the moment at which the recording is to end. It is sent back there then, and
   also where a person moves it behind that moment. */
video.addEventListener("timeupdate", function () {
  if (!playing || video.seeking) {
    return;
  }
  const at = Math.floor(playing.start + video.currentTime);
  if (playing.end !== null && at >= playing.end) {
    if (!video.paused || at > playing.end) {
      video.pause();
      video.currentTime = playing.end - playing.start;
    }
    playing.over(playing.end);
  } else if (at !== playing.told) {
    playing.told = at;
    playing.moved(at);
  }
});

/* The speed that a person sets in the player holds for the next recording too: a player takes the
   default one for each. */
video.addEventListener("ratechange", function () {
  video.defaultPlaybackRate = video.playbackRate;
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

/* The keys of the view that is shown. In a field a key is what the person types, but not in one
   that is a choice. With Alt, Ctrl or the command key it is the browser's. A sign for which a
   keyboard needs AltGr is no such key, although a browser can say of it that Alt and Ctrl are held
   down. `/` leads to the search from every view, as a press on its link would, and that view takes
   the key then. */
document.addEventListener("keydown", function (event) {
  const sign = event.getModifierState("AltGraph") || !(event.altKey || event.ctrlKey);
  const typed = document.activeElement.matches(
    "input:not([type=radio]):not([type=checkbox]), select, textarea");
  if (sign && !event.metaKey && !typed && state.key && state.view) {
    if (event.key === "/") {
      location.hash = viewOf("search").link.hash;
      follow();
    }
    if (state.view.pressed) {
      state.view.pressed(event);
    }
  }
});

/* Another job is shown in the same view. Of the words of the address the lasting ones stay, also
   those of a view that is not shown. The others name something of the job before. */
byId("job").addEventListener("change", function () {
  const words = {};
  views.forEach(function (view) {
    view.lasting.forEach(function (word) {
      words[word] = state.words[word];
    });
  });
  show(byId("job").value, state.view, words);
});

/* The address was changed in this tab: by hand, by a link that was opened in it, or by the
   browser's way back. For a ticket the page is loaded again, because everything that this
   document holds of the earlier sign-in goes with it. Anything else is something to show. */
window.addEventListener("hashchange", function () {
  if (wanted().ticket) {
    forget();
    location.reload();
  } else if (state.key && state.job) {
    follow();
  }
});

begin();
