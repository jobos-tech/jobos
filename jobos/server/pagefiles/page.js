/* The JobOS page: one job and one day of what a JobOS server recorded, and the messages of
   the job's chats that await the person's reply, each with its draft.

   The page is served by the server itself to a browser on the same computer, and it only
   reads. It signs in with the ticket that stands after the # of the address which
   `jobos server page` prints: the ticket is taken out of the address at once and
   exchanged for a key, which is kept in this tab alone and sent with every request.

   Whatever came from a recording, a computer, a transcript or a chat is put into the page
   as text, through textContent, and never as markup. The job, the day, the task that is
   open, the pairing that is asked and the moment stand after the # of the address, so that a
   link to a moment or to a task can be kept. */

(function () {
  "use strict";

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

  /* The name the key has in the storage of this tab. */
  const KEPT = "jobos-page-key";

  /* A key that is held down moves the moment many times a second, and each picture is cut
     by a program that the server starts. So the picture is asked for once the moment has
     rested for this many milliseconds. */
  const REST = 200;

  /* A meeting that began on the day before can reach into this one. The day's meetings
     are asked for from this many seconds before its start. */
  const REACH = 12 * 3600;

  /* A recorder goes on with a file until the next one is open, and the server believes an
     end of up to this many seconds after the file's period (`LATE_SECONDS` of its timeline).
     Where the next pairing of a computer sent a file that the one before had left, the
     recordings of the two can overlap by as much. A file that begins up to this many seconds
     after another one's end is the one that follows it. */
  const LATE = 10;

  /* The tasks of the job are asked for again by themselves after this many milliseconds,
     while the page is in front. */
  const AGAIN = 60000;

  /* How many events of the job's readers are listed, the newest. */
  const EVENTS = 10;

  /* How many characters of its message the line of a task shows, as the line of
     `jobos server tasks` does. */
  const FIRST = 80;

  /* For how many milliseconds a button says that it has copied. */
  const MOMENT = 2000;

  const SAYS = {
    signin: "This page shows what a JobOS server has recorded. To open it, run " +
      "jobos server page on this computer and use the address that it prints.",
    used: "This address was used already, or is older than two minutes. Run " +
      "jobos server page again and use the address that it prints.",
    unauthorized: "This browser is no longer signed in. A sign-in lasts twelve hours and " +
      "ends when the server starts again. Run jobos server page and use the address " +
      "that it prints.",
    unreachable: "The JobOS server does not answer. Start it with jobos server run, " +
      "then load this page again.",
    page_is_local: "The server shows this page to a browser on its own computer only, " +
      "under the address that jobos server page prints.",
    no_jobs: "This server has no job yet. Add one with jobos server job add NAME, and " +
      "pair a computer with jobos server invite NAME.",
    nothing: "Nothing was recorded for this job on this day.",
    no_picture: "Nothing was recorded at this moment.",
    no_ffmpeg: "The server found no ffmpeg, which it needs to show a picture and to " +
      "play a recording.",
    timeout: "The server took too long over this. Try it once more.",
    ends: "The recording ends here.",
    press: "The browser did not start the recording by itself. Press play in the player.",
    unplayable: "The browser cannot play this recording.",
    choose: "No moment is chosen.",
    heard: "A moment within a meeting shows here what was said in it.",
    unsaid: "Nothing was said in this meeting that the recognizer made out.",
    nothing_read: "Nothing is read for this job yet: no reader has delivered its chats.",
    nothing_open: "Nothing awaits you: no task of this job is open.",
    copied: "The text is on the clipboard.",
    not_copied: "The browser did not let this page copy. The text is selected: copy it " +
      "yourself.",
    only_reads: "This page only reads. To dismiss this task, run the command below on " +
      "the server's computer."
  };

  /* Where the transcript of a meeting stands, in words. */
  const STANDS = {
    ready: "transcript ready",
    waiting: "waiting for its transcript",
    running: "its transcript is being made",
    unavailable: "no transcript",
    failed: "no transcript"
  };

  /* Where a task stands, in the words the page has for it wherever it says so, and the
     order in which the tasks are listed: what awaits the person comes first. */
  const AWAITS = {
    ready: "draft ready to send",
    working: "an agent is working on it",
    new: "waiting for an agent"
  };
  const ORDER = ["ready", "working", "new"];

  /* What a reader reported, in the words of `jobos server reader`. */
  const REPORTED = {
    mark_lost: "an unread mark was lost",
    incomplete: "messages may be missing",
    stuck: "cannot be read",
    failing: "the reader keeps failing",
    working: "the reader works again"
  };

  /* Why a task is closed, and how a draft was sent, in the words of `jobos server task`. */
  const CLOSED = {
    sent: "its draft was sent",
    answered: "it was answered without its draft",
    no_reply: "there was nothing to send",
    dismissed: "it was dismissed"
  };
  const SENT = {
    same: "sent as it was written",
    respaced: "sent with other spaces, line breaks or capitals",
    quoted: "not sent: the message was answered in other words"
  };

  /* The errors of a delivery that read nothing through nobody's fault: another program had
     the browser, or the person was looking at the reader's tab. */
  const NO_FAULT = ["busy", "shown"];

  const state = {
    key: null,
    jobs: [],
    job: null,
    task: null,           /* the task that is open, by its number as the address writes it */
    day: null,            /* the day shown, as YYYY-MM-DD on this computer's calendar */
    start: 0,             /* its first second and the first of the next day, since 1970 */
    end: 0,
    clients: {},          /* the pairings of the job, by identifier */
    apart: [],            /* the computers that have a bar for each pairing on this day */
    rows: [],             /* the bars, with the stretches that each shows */
    meetings: [],
    client: null,         /* the pairing and the moment chosen */
    at: null,
    shape: null,          /* how many times its height the recording is wide */
    heard: null,          /* the meeting whose transcript is shown, and its turns */
    turns: [],
    playing: null         /* the recording in the player: its pairing, start, end, file */
  };

  /* A request that is answered after a later one was made is dropped: each kind of
     request counts its own. */
  const turnOf = { day: 0, screen: 0, heard: 0, tasks: 0 };

  /* The request for the screen that is under way: a picture or a recording. Once the
     person has chosen something else it is given up. The browser then closes it, and the
     server, which sees that its asker has gone, ends the program that was making the
     recording. */
  let underWay = new AbortController();

  function turned() {
    underWay.abort();
    underWay = new AbortController();
    turnOf.screen += 1;
    return turnOf.screen;
  }

  function byId(name) {
    return document.getElementById(name);
  }

  const said = byId("said");
  const trouble = byId("trouble");
  const picture = byId("picture");
  const player = byId("player");
  const playButton = byId("play");
  const SVG = byId("mark").namespaceURI;

  const clock = new Intl.DateTimeFormat(undefined,
    { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const minutes = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
  const hourOf = new Intl.DateTimeFormat(undefined, { hour: "numeric" });
  const longDay = new Intl.DateTimeFormat(undefined,
    { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  const dated = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

  function make(tag, className, text) {
    const element = document.createElement(tag);
    if (className) {
      element.className = className;
    }
    if (text !== undefined) {
      element.textContent = text;
    }
    return element;
  }

  function drawn(tag, className, attributes) {
    const element = document.createElementNS(SVG, tag);
    element.setAttribute("class", className);
    Object.keys(attributes).forEach(function (name) {
      element.setAttribute(name, String(attributes[name]));
    });
    return element;
  }

  function empty(element) {
    while (element.firstChild) {
      element.removeChild(element.firstChild);
    }
  }

  function two(number) {
    return (number < 10 ? "0" : "") + number;
  }

  /* Days. A day is from one midnight of this computer's calendar to the next, which is
     23 or 25 hours on the two days of a year on which the clocks are changed. So a day is
     always found by its date and never by adding 24 hours. */

  function dayOf(date) {
    return date.getFullYear() + "-" + two(date.getMonth() + 1) + "-" + two(date.getDate());
  }

  function dateOf(day) {
    const found = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day || "");
    if (!found) {
      return null;
    }
    const date = new Date(Number(found[1]), Number(found[2]) - 1, Number(found[3]));
    return dayOf(date) === day ? date : null;
  }

  function moved(day, by) {
    const date = dateOf(day);
    return dayOf(new Date(date.getFullYear(), date.getMonth(), date.getDate() + by));
  }

  function seconds(date) {
    return Math.floor(date.getTime() / 1000);
  }

  function time(moment) {
    return clock.format(new Date(moment * 1000));
  }

  /* The address after the # */

  function wanted() {
    const hash = new URLSearchParams(location.hash.slice(1));
    const at = hash.get("at") || "";
    const task = hash.get("task") || "";
    return {
      ticket: hash.get("ticket"),
      job: hash.get("job"),
      /* A task by its number, however the address writes it: 012 is 12. */
      task: /^\d{1,15}$/.test(task) ? String(Number(task)) : null,
      day: hash.get("day"),
      client: hash.get("client"),
      at: /^\d{1,12}$/.test(at) ? Number(at) : null
    };
  }

  function note() {
    const hash = new URLSearchParams();
    if (state.job) {
      hash.set("job", state.job);
    }
    if (state.day) {
      hash.set("day", state.day);
    }
    if (state.task !== null) {
      hash.set("task", state.task);
    }
    if (state.client && state.at !== null) {
      hash.set("client", state.client);
      hash.set("at", String(state.at));
    }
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

  function Trouble(error, message) {
    this.error = error;
    this.message = message;
  }

  function sentence(found) {
    if (!(found instanceof Trouble)) {
      throw found;
    }
    if (SAYS[found.error]) {
      return SAYS[found.error];
    }
    return "The server answered: " + (found.message || found.error) + ".";
  }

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
    return new Trouble(answer.error || "server", answer.message || "status " + response.status);
  }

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
    if (response.ok) {
      return response;
    }
    const found = await refused(response);
    if (response.status === 401) {
      signedOut();
    }
    throw found;
  }

  /* Signing in */

  function signedOut() {
    try {
      sessionStorage.removeItem(KEPT);
    } catch (error) {
      /* A browser that keeps nothing has nothing to forget. */
    }
    state.key = null;
    /* No job is chosen any more, so that a browser which signs in again is shown its job
       anew, with the tasks of it. */
    state.job = null;
    turnOf.day += 1;
    turnOf.tasks += 1;
    quiet();
    byId("choose").hidden = true;
    byId("shown").hidden = true;
    byId("ready").hidden = true;
    byId("tasks").hidden = true;
    said.textContent = SAYS.unauthorized;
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
    return (await response.json()).key;
  }

  async function begin() {
    const asked = wanted();
    let kept = null;
    try {
      kept = sessionStorage.getItem(KEPT);
    } catch (error) {
      kept = null;
    }
    if (asked.ticket) {
      /* Out of the address before anything else happens, so that the ticket is in no
         history and in no link that is copied from here. */
      const rest = new URLSearchParams(location.hash.slice(1));
      rest.delete("ticket");
      history.replaceState(null, "", location.pathname + location.search +
        (rest.toString() ? "#" + rest.toString() : ""));
      try {
        kept = await exchanged(asked.ticket);
        try {
          sessionStorage.setItem(KEPT, kept);
        } catch (error) {
          /* Without storage the key lasts until the page is loaded again. */
        }
      } catch (found) {
        /* A ticket that was used already is no fault in a tab that is signed in. */
        if (!(kept && found instanceof Trouble && found.error === "used")) {
          said.textContent = sentence(found);
          return;
        }
      }
    }
    if (!kept) {
      said.textContent = SAYS.signin;
      return;
    }
    state.key = kept;
    said.textContent = "";
    try {
      state.jobs = (await (await ask("jobs")).json()).jobs;
    } catch (found) {
      said.textContent = sentence(found);
      return;
    }
    if (!state.jobs.length) {
      said.textContent = SAYS.no_jobs;
      return;
    }
    const select = byId("job");
    empty(select);
    state.jobs.forEach(function (job) {
      const option = make("option", "", job.name);
      option.value = job.slug;
      select.appendChild(option);
    });
    /* One job needs no list to choose from. */
    select.hidden = byId("job-label").hidden = state.jobs.length < 2;
    byId("choose").hidden = false;
    follow();
  }

  /* One job and one day */

  function named(slug) {
    return state.jobs.filter(function (job) {
      return job.slug === slug;
    })[0];
  }

  /* Show what the address asks for: after the sign-in, and whenever the person changes
     the address by hand or opens a link in this tab. */
  function follow() {
    const asked = wanted();
    const job = named(asked.job) ? asked.job : (named(state.job) ? state.job : state.jobs[0].slug);
    const day = dateOf(asked.day) ? asked.day : (state.day || dayOf(new Date()));
    const other = job !== state.job;
    if (other || day !== state.day) {
      show(job, day, asked.client, asked.at, asked.task);
    } else if (asked.client && asked.at !== null &&
               (asked.client !== state.client || asked.at !== state.at)) {
      choose(asked.client, asked.at);
    }
    /* Within a job, the address opens the task that it names and closes the one that it
       no longer names. */
    if (!other && asked.task !== state.task) {
      sought = asked.task;
      open(asked.task);
    }
  }

  async function show(job, day, client, at, task) {
    const turn = ++turnOf.day;
    const date = dateOf(day);
    const other = job !== state.job;
    state.job = job;
    state.day = day;
    if (other) {
      /* A task belongs to its job: the one that is open is closed with the job, and the
         one that the address names is opened. */
      state.task = task || null;
      sought = state.task;
    }
    state.start = seconds(date);
    state.end = seconds(new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1));
    state.client = null;
    state.at = null;
    quiet();
    byId("job").value = job;
    byId("day").value = day;
    byId("title").textContent = named(job).name + ", " + longDay.format(date);
    document.title = "JobOS: " + named(job).name + ", " + day;
    note();
    if (other) {
      /* The tasks belong to the job and to no day: they are asked for when a job is
         chosen, and stay while the day changes. */
      fresh();
    }
    let answers;
    try {
      answers = await Promise.all([
        ask("clients"),
        ask("timeline", { job: job }, { start: state.start, end: state.end }),
        ask("meetings", { job: job }, { start: state.start - REACH, end: state.end })
      ]);
      answers = await Promise.all(answers.map(function (answer) {
        return answer.json();
      }));
    } catch (found) {
      if (turn === turnOf.day) {
        byId("shown").hidden = true;
        said.textContent = sentence(found);
      }
      return;
    }
    if (turn !== turnOf.day) {
      return;
    }
    state.clients = {};
    answers[0].clients.forEach(function (one) {
      if (one.job === job) {
        state.clients[one.id] = one;
      }
    });
    const stretches = answers[1].stretches.filter(function (stretch) {
      return stretch.end > state.start && stretch.start < state.end;
    });
    state.meetings = answers[2].meetings.filter(function (meeting) {
      return meeting.end > state.start && meeting.start < state.end;
    });
    draw(stretches);
    list();
    said.textContent = stretches.length ? "" : SAYS.nothing;
    byId("shown").hidden = false;
    if (client && at !== null && at >= state.start && at < state.end && rowOf(client)) {
      choose(client, at);
    }
  }

  function nameOf(client) {
    return state.clients[client] ? state.clients[client].name : client;
  }

  /* The computer that a pairing is one of. A computer that is paired anew leaves its
     earlier pairings behind, and the server says which one stands for them all. */
  function computerOf(client) {
    return state.clients[client] ? state.clients[client].computer : client;
  }

  /* The pairing that a bar goes by. The bar of a computer shows what all of its pairings
     recorded, and goes by the one that stands for them. Where a computer has a bar for
     each pairing, each goes by its own. */
  function barOf(client) {
    const computer = computerOf(client);
    return state.apart.indexOf(computer) < 0 ? computer : client;
  }

  function rowOf(client) {
    return state.rows.filter(function (row) {
      return row.client === barOf(client);
    })[0];
  }

  /* The computers of which two pairings recorded at the same time on this day, for longer
     than the files of one recorder can overlap. Only the name says that pairings are one
     computer's, and these are taken for two computers that had one name. One bar could not
     say whose picture a click on it means, so each of the pairings has a bar of its own on
     such a day. */
  function doubled(stretches) {
    const found = [];
    stretches.forEach(function (one) {
      stretches.forEach(function (other) {
        if (one.client !== other.client && one.start <= other.start &&
            other.start < one.end - LATE &&
            computerOf(one.client) === computerOf(other.client)) {
          found.push(computerOf(one.client));
        }
      });
    });
    return found;
  }

  /* The pairing to ask for a moment of a bar: the one whose stretch holds it, or else the
     one that recorded last before it. Both are the one whose stretch was the last to begin
     by then, because the stretches of one bar follow one another, and where two overlap by
     some seconds the later one holds them too. Where none had begun on this day, and for a
     moment of another day, it is `client`, the pairing that was named. */
  function askedOf(client, at) {
    const row = rowOf(client);
    let found = client;
    if (row && at < state.end) {
      row.own.forEach(function (stretch) {
        if (stretch.start <= at) {
          found = stretch.client;
        }
      });
    }
    return found;
  }

  /* The pairings to ask, in turn, for what follows a recording of the pairing `client` that
     ended at the moment `at`: those of its bar whose stretch holds the moment, or begins no
     more than LATE seconds after it, the earliest first. The first of them need not have a
     picture after the moment. A stretch lasts as long as its sound does, and to the end of a
     period where nobody said when its last file ended. Where the bar has none, it is
     `client`, and the server says that nothing follows. */
  function askedAfter(client, at) {
    const row = rowOf(client);
    const next = (row ? row.own : []).filter(function (stretch) {
      return stretch.start <= at + LATE && at < stretch.end;
    });
    return next.length ? next.map(function (stretch) { return stretch.client; }) : [client];
  }

  /* A stretch or a meeting as it lies within the day: where it begins, counted from the
     day's start, and how long it is. */
  function within(from, to) {
    const first = Math.max(from, state.start);
    return { x: first - state.start, width: Math.max(0, Math.min(to, state.end) - first) };
  }

  function draw(stretches) {
    const bars = byId("bars");
    const length = state.end - state.start;
    const began = {};
    state.apart = doubled(stretches);
    /* The server gives the stretches in the order of time, so the first of each bar is
       where its recording of the day began. A bar can have a meeting and no stretch: a
       meeting is widened, and one of the evening before can reach into the day. */
    stretches.concat(state.meetings).forEach(function (found) {
      const client = barOf(found.client);
      if (began[client] === undefined) {
        began[client] = found.start;
      }
    });
    const clients = Object.keys(began).sort(function (one, other) {
      return nameOf(one).localeCompare(nameOf(other)) || began[one] - began[other] ||
        (one < other ? -1 : 1);
    });
    empty(bars);
    state.rows = clients.map(function (client) {
      const row = make("div", "row");
      const name = make("p", "computer", nameOf(client));
      /* Two bars of one name are told apart by the identifiers of their pairings. */
      if (clients.some(function (other) {
        return other !== client && nameOf(other) === nameOf(client);
      })) {
        name.appendChild(make("span", "which", client));
      }
      const bar = make("div", "bar");
      bar.tabIndex = 0;
      bar.setAttribute("role", "slider");
      bar.setAttribute("aria-label", "The day of " + nameOf(client));
      bar.setAttribute("aria-describedby", "keys");
      bar.setAttribute("aria-valuemin", String(state.start));
      bar.setAttribute("aria-valuemax", String(state.end - 1));
      bar.setAttribute("aria-valuenow", String(state.start));
      bar.setAttribute("aria-valuetext", SAYS.choose);
      const drawing = drawn("svg", "day", {
        viewBox: "0 0 " + length + " 12", preserveAspectRatio: "none",
        "aria-hidden": "true", focusable: "false"
      });
      const own = stretches.filter(function (stretch) {
        return barOf(stretch.client) === client;
      });
      own.forEach(function (stretch) {
        const place = within(stretch.start, stretch.end);
        drawing.appendChild(drawn("rect", "stretch",
          { x: place.x, y: 5, width: place.width, height: 7 }));
      });
      state.meetings.forEach(function (meeting) {
        if (barOf(meeting.client) === client) {
          const place = within(meeting.start, meeting.end);
          drawing.appendChild(drawn("rect", "meeting",
            { x: place.x, y: 0, width: place.width, height: 3 }));
        }
      });
      const now = drawn("line", "now", { x1: 0, x2: 0, y1: 0, y2: 12 });
      now.setAttribute("visibility", "hidden");
      drawing.appendChild(now);
      bar.appendChild(drawing);
      bar.addEventListener("click", function (event) {
        choose(client, pointed(event.clientX, drawing.getBoundingClientRect(), own));
      });
      bar.addEventListener("keydown", function (event) {
        stepped(event, client, own);
      });
      row.appendChild(name);
      row.appendChild(bar);
      bars.appendChild(row);
      return { client: client, own: own, bar: bar, now: now };
    });
    if (clients.length) {
      /* The hours as this computer's clock shows them and as its language writes them,
         like every other time on the page, also on a day of 23 or 25. */
      const hours = make("ol", "hours");
      hours.setAttribute("aria-hidden", "true");
      for (let hour = 0; hour < Math.round(length / 3600); hour += 1) {
        const item = make("li");
        item.appendChild(make("span", "",
          hourOf.format(new Date((state.start + hour * 3600) * 1000))));
        hours.appendChild(item);
      }
      bars.appendChild(hours);
    }
  }

  /* The moment that a click on a bar chooses: the one under the pointer, or, where that
     one was not recorded, the nearest recorded moment that the pointer's pixel shows. The
     bar of a whole day shows about a minute in each pixel and draws a pixel as recorded
     when any second of it was, so the first second of a pixel that looks recorded need
     not be. A pixel that shows no recorded moment gives the one under the pointer. `x` is
     where the pointer is, `box` where the drawing lies, which is the bar without its
     border, and `own` the stretches of the bar's computer. */
  function pointed(x, box, own) {
    const length = state.end - state.start;
    function second(place) {
      return state.start + Math.max(0, (place - box.left) * length / box.width);
    }
    const at = Math.min(state.end - 1, Math.floor(second(x)));
    const first = Math.floor(second(Math.floor(x)));
    const last = Math.min(state.end, Math.ceil(second(Math.floor(x) + 1))) - 1;
    let chosen = at;
    let away = Infinity;
    own.forEach(function (stretch) {
      const from = Math.max(stretch.start, first);
      const to = Math.min(stretch.end - 1, last);
      const near = Math.min(to, Math.max(from, at));
      if (from <= to && Math.abs(near - at) < away) {
        chosen = near;
        away = Math.abs(near - at);
      }
    });
    return chosen;
  }

  /* Where a step to the moment `at` lands: there where it was recorded, and else at the
     nearest recorded moment of the day in the direction of the step, `way`, which is 1 for
     forward and -1 for back. That is where the next stretch begins, or the last second of
     the stretch before. Null where nothing was recorded in that direction. */
  function landed(at, way, own) {
    let found = null;
    let away = Infinity;
    own.forEach(function (stretch) {
      const last = Math.min(state.end, stretch.end) - 1;
      const near = way > 0 ? Math.max(stretch.start, at) : Math.min(last, at);
      if (stretch.start <= near && near <= last && Math.abs(near - at) < away) {
        found = near;
        away = Math.abs(near - at);
      }
    });
    return found;
  }

  /* The keys of a bar. An arrow key moves the moment by a minute, and with Shift by ten:
     right and up lead forward, left and down lead back. A step lands on a recorded moment
     (`landed`), and where there is none in its direction the moment stays. Home and End
     lead to where the computer's recording of the day begins and ends, and Enter and the
     space bar show the screen of the moment anew. Every other key is the browser's, the
     page keys among them, which scroll the page. So is every key that is pressed with Alt,
     Ctrl or the command key: Alt with an arrow key is a browser's way back and forward. */
  function stepped(event, client, own) {
    if (event.altKey || event.ctrlKey || event.metaKey) {
      return;
    }
    const ways = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 };
    const way = ways[event.key];
    const first = own.length ? Math.max(state.start, own[0].start) : state.start;
    const last = own.length ? Math.min(state.end, own[own.length - 1].end) - 1 : state.end - 1;
    let at = barOf(state.client) === client && state.at !== null ? state.at : first;
    if (way) {
      at = landed(at + way * (event.shiftKey ? 600 : 60), way, own);
    } else if (event.key === "Home") {
      at = first;
    } else if (event.key === "End") {
      at = last;
    } else if (event.key !== "Enter" && event.key !== " ") {
      return;
    }
    event.preventDefault();
    if (at !== null) {
      choose(client, at, true);
    }
  }

  function list() {
    const meetings = byId("meetings");
    empty(meetings);
    state.meetings.forEach(function (meeting) {
      const button = make("button", "");
      button.type = "button";
      button.appendChild(make("span", "span",
        minutes.format(new Date(meeting.start * 1000)) + " to " +
        minutes.format(new Date(meeting.end * 1000))));
      button.appendChild(document.createTextNode(" "));
      let more = Math.round((meeting.end - meeting.start) / 60) + " min, " +
        nameOf(meeting.client) + ", " + (STANDS[meeting.transcript] || meeting.transcript);
      if (meeting.reason) {
        more += ": " + meeting.reason;
      }
      if (meeting.long) {
        more += " (a long one: it may be more than one meeting)";
      }
      button.appendChild(make("span", "more", more));
      button.addEventListener("click", function () {
        /* This meeting is meant, also where another one holds the moment too. */
        if (meeting.id !== state.heard) {
          hear(meeting);
        }
        choose(meeting.client, Math.max(meeting.start, state.start));
        byId("screen-head").scrollIntoView({ block: "nearest" });
      });
      const item = make("li");
      item.appendChild(button);
      meetings.appendChild(item);
      meeting.button = button;
    });
    byId("met").textContent = state.meetings.length ? "" : "No meeting was found on this day.";
  }

  /* The screen at a moment, and the recording played from there */

  /* Put a picture into the page, or none, and give back what the one before it held. A
     picture is shown once it is loaded, because only then is its size known. */
  function pictured(blob) {
    const before = picture.getAttribute("src");
    if (blob) {
      picture.src = URL.createObjectURL(blob);
    } else {
      picture.removeAttribute("src");
      picture.hidden = true;
    }
    if (before) {
      URL.revokeObjectURL(before);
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
    if (!state.shape) {
      return;
    }
    const frame = byId("screen");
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
    const width = Math.floor(height * state.shape);
    [picture, player].forEach(function (element) {
      element.width = width;
      element.height = Math.round(width / state.shape);
    });
  }

  /* Have the screen and its controls in sight, or the sentence that says why there is no
     picture. The page moves as little as it has to, and not at all where they are in sight.
     A task that has the keyboard's place is kept in sight instead: a link can name a task
     and a moment, and leads to the task, which the picture above it can push out of the
     window. */
  function reveal() {
    const place = document.activeElement;
    if (byId("tasks").contains(place)) {
      place.scrollIntoView({ block: "nearest" });
      return;
    }
    byId("screen-head").scrollIntoView({ block: "nearest" });
    (trouble.textContent ? trouble : byId("controls")).scrollIntoView({ block: "nearest" });
  }

  /* Empty the player, and give back the recording it held. */
  function stopped() {
    if (state.playing) {
      const file = state.playing.file;
      state.playing = null;
      player.pause();
      player.removeAttribute("src");
      player.load();
      URL.revokeObjectURL(file);
    }
    player.hidden = true;
  }

  /* Back to a page on which no moment is chosen. */
  function quiet() {
    turned();
    turnOf.heard += 1;
    stopped();
    pictured(null);
    playButton.disabled = true;
    trouble.textContent = "";
    byId("moment").textContent = SAYS.choose;
    state.heard = null;
    state.turns = [];
    empty(byId("turns"));
    byId("heard").textContent = SAYS.heard;
  }

  /* Show where the chosen moment lies: on the bars, in words, in the address, in the
     list of meetings and among the turns. */
  function marked() {
    const client = barOf(state.client);
    state.rows.forEach(function (row) {
      const chosen = row.client === client && state.at !== null;
      row.now.setAttribute("visibility", chosen ? "visible" : "hidden");
      if (chosen) {
        row.now.setAttribute("x1", String(state.at - state.start));
        row.now.setAttribute("x2", String(state.at - state.start));
        row.bar.setAttribute("aria-valuenow", String(state.at));
        row.bar.setAttribute("aria-valuetext", time(state.at));
      } else {
        row.bar.setAttribute("aria-valuenow", String(state.start));
        row.bar.setAttribute("aria-valuetext", SAYS.choose);
      }
    });
    byId("moment").textContent = nameOf(state.client) + ", " + time(state.at);
    note();
    /* The server finds the meetings pairing by pairing and widens each a little, so two of
       one computer can hold the same moment. The one that is shown already stays. */
    const held = state.meetings.filter(function (one) {
      return barOf(one.client) === client && one.start <= state.at && state.at < one.end;
    });
    const meeting = held.filter(function (one) {
      return one.id === state.heard;
    })[0] || held[0] || null;
    state.meetings.forEach(function (one) {
      if (one === meeting) {
        one.button.setAttribute("aria-current", "true");
      } else {
        one.button.removeAttribute("aria-current");
      }
    });
    if ((meeting ? meeting.id : null) !== state.heard) {
      hear(meeting);
    }
    let spoken = null;
    state.turns.forEach(function (turn) {
      if (turn.start <= state.at + 1) {
        spoken = turn;
      }
      turn.button.removeAttribute("aria-current");
    });
    if (spoken) {
      spoken.button.setAttribute("aria-current", "true");
    }
  }

  function rested() {
    return new Promise(function (resolve) {
      setTimeout(resolve, REST);
    });
  }

  /* A click on a bar or on a meeting, a key on a bar, or an address: the screen of a
     computer at that moment, as a picture. `named` is a pairing of the computer, and the
     one that recorded the moment is asked. `held` says that the moment may move on at
     once, as it does under a key. */
  async function choose(named, at, held) {
    const turn = turned();
    const signal = underWay.signal;
    const client = askedOf(named, at);
    stopped();
    state.client = client;
    state.at = at;
    trouble.textContent = "";
    playButton.disabled = false;
    marked();
    if (held) {
      await rested();
      if (turn !== turnOf.screen) {
        return;
      }
    }
    let blob;
    try {
      const width = Math.round(byId("screen").clientWidth * (window.devicePixelRatio || 1));
      blob = await (await ask("frame", { job: state.job },
        { at: at, client: client, width: Math.max(320, Math.min(1920, width)) },
        signal)).blob();
    } catch (found) {
      if (turn === turnOf.screen) {
        pictured(null);
        trouble.textContent = sentence(found);
        reveal();
      }
      return;
    }
    if (turn !== turnOf.screen) {
      return;
    }
    picture.alt = "The screen of " + nameOf(client) + " at " + time(at);
    pictured(blob);
  }

  /* Play the recording that holds the moment, from the moment on. It is asked of the first of
     the pairings `clients`. `after` is the recording that was played to its end, when this one
     is to follow it. The next pairing is asked then where one has nothing that follows. */
  async function play(clients, at, after) {
    const turn = turned();
    const signal = underWay.signal;
    const client = clients[0];
    trouble.textContent = "";
    playButton.disabled = true;
    let response;
    let blob;
    try {
      response = await ask("play", { job: state.job }, { client: client, at: at }, signal);
      blob = await response.blob();
    } catch (found) {
      if (turn === turnOf.screen) {
        const over = after && found instanceof Trouble && found.error === "no_picture";
        if (over && clients.length > 1) {
          play(clients.slice(1), at, after);
          return;
        }
        playButton.disabled = false;
        trouble.textContent = over ? SAYS.ends : sentence(found);
        /* A recording that ends while the person reads something else on the page does not
           take the page away from it. */
        if (!after) {
          reveal();
        }
      }
      return;
    }
    if (turn !== turnOf.screen) {
      return;
    }
    playButton.disabled = false;
    const start = Number(response.headers.get("X-JobOS-Start"));
    if (after && start <= after.start) {
      trouble.textContent = SAYS.ends;
      return;
    }
    stopped();
    pictured(null);
    state.client = client;
    state.playing = {
      client: client,
      start: start,
      end: Number(response.headers.get("X-JobOS-End")),
      /* A recording that follows another is played from its first picture. */
      from: after ? 0 : Number(response.headers.get("X-JobOS-At")),
      file: URL.createObjectURL(blob)
    };
    player.hidden = false;
    player.src = state.playing.file;
  }

  /* A click on a turn: move the player there. A moment that the recording in the player
     holds needs no new file. */
  function moveTo(client, at) {
    const playing = state.playing;
    if (playing && playing.client === client && at >= playing.start && at < playing.end) {
      player.currentTime = at - playing.start;
      started(player.play());
    } else {
      state.client = client;
      state.at = at;
      playButton.disabled = false;
      marked();
      play([client], at, null);
    }
  }

  function started(playing) {
    if (playing && playing.catch) {
      playing.catch(function () {
        trouble.textContent = SAYS.press;
      });
    }
  }

  picture.addEventListener("load", function () {
    state.shape = picture.naturalWidth / picture.naturalHeight;
    picture.hidden = false;
    fit();
    reveal();
  });

  window.addEventListener("resize", fit);

  player.addEventListener("loadedmetadata", function () {
    if (state.playing) {
      state.shape = player.videoWidth / player.videoHeight;
      fit();
      player.currentTime = state.playing.from;
      started(player.play());
    }
  });

  player.addEventListener("timeupdate", function () {
    if (!state.playing || player.seeking) {
      return;
    }
    const at = Math.floor(state.playing.start + player.currentTime);
    if (at !== state.at && at >= state.start && at < state.end) {
      state.at = at;
      marked();
    }
  });

  player.addEventListener("ended", function () {
    if (state.playing) {
      const at = Math.ceil(state.playing.end);
      play(askedAfter(state.playing.client, at), at, state.playing);
    }
  });

  player.addEventListener("error", function () {
    if (state.playing) {
      trouble.textContent = SAYS.unplayable;
    }
  });

  playButton.addEventListener("click", function () {
    if (state.client && state.at !== null) {
      play([state.client], state.at, null);
    }
  });

  /* What was said in the meeting that holds the chosen moment */

  async function hear(meeting) {
    const turn = ++turnOf.heard;
    const turns = byId("turns");
    const heard = byId("heard");
    state.heard = meeting ? meeting.id : null;
    state.turns = [];
    empty(turns);
    if (!meeting) {
      heard.textContent = SAYS.heard;
      return;
    }
    heard.textContent = "";
    let answer;
    try {
      answer = await (await ask("transcript", { job: state.job, meeting: meeting.id })).json();
    } catch (found) {
      if (turn === turnOf.heard) {
        heard.textContent = sentence(found);
      }
      return;
    }
    if (turn !== turnOf.heard) {
      return;
    }
    const stands = answer.meeting.transcript;
    if (stands !== "ready") {
      heard.textContent = "This meeting has " + (STANDS[stands] || stands) +
        (answer.meeting.reason ? ": " + answer.meeting.reason : ".");
      return;
    }
    if (!answer.turns.length) {
      heard.textContent = SAYS.unsaid;
      return;
    }
    answer.turns.forEach(function (said) {
      const button = make("button", "turn " + (said.side === "me" ? "me" : "them"));
      button.type = "button";
      button.appendChild(make("span", "when", time(said.start)));
      button.appendChild(document.createTextNode(" "));
      button.appendChild(make("span", "who", said.side === "me" ? "me" : "them"));
      button.appendChild(document.createTextNode(" "));
      button.appendChild(make("span", "words", said.text));
      button.addEventListener("click", function () {
        moveTo(meeting.client, Math.floor(said.start));
      });
      const item = make("li");
      item.appendChild(button);
      turns.appendChild(item);
      state.turns.push({ start: said.start, button: button });
    });
    if (state.at !== null) {
      marked();
    }
  }

  /* What awaits the person: the tasks of the job, each with its draft */

  /* The tasks that are listed, by their number: the item of each and the elements of it
     that are filled in. They are kept from one asking to the next and changed in place,
     so that a list which is asked for again takes neither the keyboard's place nor what
     is selected. */
  let listed = {};

  /* The lines above and below the list as they were last written, to write them anew only
     where they have changed. */
  let written = {};

  /* The open tasks as the server listed them last, in the order of the page, and what it
     said last of the task that is open: nothing while no task is open, and until the
     server has answered. */
  let shown = [];
  let whole = null;

  /* The task that the address named, until the keyboard's place has been brought to it. */
  let sought = null;

  /* Write words into an element that does not hold them yet. What stands there already is
     left alone, and with it what is selected of it. */
  function put(element, words) {
    if (element.textContent !== words) {
      element.textContent = words;
    }
  }

  /* A text that somebody else wrote, as it stands within one line: every run of white
     space, line breaks among it, is one space. */
  function line(text) {
    return text.split(/\s+/).filter(Boolean).join(" ");
  }

  /* The first words of a message as `jobos server tasks` shows them. */
  function firstWords(text) {
    const signs = Array.from(line(text));
    if (!signs.length) {
      return "(no words)";
    }
    return signs.length > FIRST ? signs.slice(0, FIRST).join("") + "..." : signs.join("");
  }

  function when(moment) {
    return dated.format(new Date(moment * 1000));
  }

  /* An element for what somebody else wrote, a person or a model, within a line of the
     page. It stands in an isolation of its own, so that a name which turns the direction
     of writing does not reorder the page's own words around it. */
  function quoted(className, text) {
    return make("bdi", className, text);
  }

  /* Put parts into an element with a space between them, so that their words stay apart
     wherever the page is read as text. */
  function joined(holder, parts) {
    parts.forEach(function (part, index) {
      if (index) {
        holder.appendChild(document.createTextNode(" "));
      }
      holder.appendChild(part);
    });
    return holder;
  }

  /* A new item of the list, for the task of that number. Its line is a button that opens
     the task in place and closes it again. `filled` writes into the item what the server
     says of its task. */
  function itemOf(number) {
    const row = {
      item: make("li", "task"),
      line: make("button", "line"),
      number: make("span", "number"),
      who: quoted("who"),
      where: quoted("where"),
      stands: make("span", "stands"),
      words: quoted("words"),
      draft: null,
      whole: null
    };
    row.line.type = "button";
    row.line.addEventListener("click", function () {
      open(state.task === number ? null : number);
    });
    joined(row.line, [row.number, joined(make("span", "about"), [
      joined(make("span", "from"), [row.who, row.where]), row.stands, row.words])]);
    row.item.appendChild(row.line);
    return row;
  }

  /* Write what the server says of a task into its item: who asked, the conversation where
     it has a title of its own, where the task stands, the first words of the message,
     and under the line the draft, while the task has one that awaits the person. */
  function filled(row, task) {
    row.item.classList.toggle("ready", task.state === "ready");
    put(row.number, String(task.id));
    put(row.who, line(task.author));
    /* A conversation with one person goes by that person's name, which the line has. */
    put(row.where, line(task.title) === line(task.author) ? "" : line(task.title));
    put(row.stands, standing(task));
    put(row.words, firstWords(task.text));
    if (task.draft === null) {
      if (row.draft) {
        taken(row, row.draft.block);
        row.draft = null;
      }
      return;
    }
    if (!row.draft) {
      row.draft = drafted();
      row.item.insertBefore(row.draft.block, row.line.nextSibling);
    }
    put(row.draft.words, task.draft);
  }

  /* The draft of a task, whole and with its line breaks, and beside it the button that
     copies it. */
  function drafted() {
    const block = make("div", "draft");
    const words = make("p", "words");
    const button = make("button", "button", "Copy the draft");
    const denied = make("p", "trouble");
    words.dir = "auto";
    button.type = "button";
    denied.setAttribute("role", "alert");
    copier(button, words, denied);
    block.appendChild(words);
    block.appendChild(make("p", "copying")).appendChild(button);
    block.appendChild(denied);
    return { block: block, words: words };
  }

  /* Write a text to the clipboard, from which nothing in this script reads. */
  function copy(text) {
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

  /* Have a button copy the text of `source`. The button says for a moment that it did.
     Where the browser does not let the page copy, the page says so in `denied` and
     selects the text, for the person to copy it. */
  function copier(button, source, denied) {
    const label = button.textContent;
    let clicks = 0;
    button.addEventListener("click", function () {
      const click = ++clicks;
      button.textContent = label;
      denied.textContent = "";
      byId("copied").textContent = "";
      copy(source.textContent).then(function () {
        button.textContent = "Copied";
        byId("copied").textContent = SAYS.copied;
        setTimeout(function () {
          if (click === clicks) {
            button.textContent = label;
            byId("copied").textContent = "";
          }
        }, MOMENT);
      }, function () {
        denied.textContent = SAYS.not_copied;
        selected(source);
      });
    });
  }

  /* Where a task stands, in words. Only a task that is open on the page can be closed:
     the list holds none that is. */
  function standing(task) {
    return task.state === "closed"
      ? "closed: " + (CLOSED[task.why] || task.why) : AWAITS[task.state];
  }

  /* Take a part of a task out of its item. Where the keyboard's place is in that part, it
     goes to the task's line and not to nowhere. */
  function taken(row, part) {
    if (part.contains(document.activeElement)) {
      row.line.focus();
    }
    row.item.removeChild(part);
  }

  /* What became of a draft, in the words of `jobos server task`. `newest` says whether it
     is the task's last. */
  function became(draft, newest) {
    if (draft.state === "ready") {
      return "waits for you to send it";
    }
    if (draft.sent !== null) {
      if (draft.sent.how === "words") {
        return "sent with changes (" + Math.round(draft.sent.share * 100) +
          "% of its words are in the message)";
      }
      return SENT[draft.sent.how] || "sent (" + draft.sent.how + ")";
    }
    /* A draft stops waiting when a newer one takes its place or when its task is closed. */
    return (newest ? "set aside when the task was closed" : "replaced by a newer draft") +
      ", " + when(draft.replaced);
  }

  /* A text that somebody else wrote, whole and with its line breaks, in a direction of
     its own. */
  function passage(className, text) {
    const element = make("p", className, text);
    element.dir = "auto";
    return element;
  }

  /* One message of a conversation: when it was sent and by whom, and under that its words,
     what it quotes, the names of its files and how many pictures it has. A message of the
     person's own says so in words. */
  function messageOf(said) {
    const block = make("div", said.own ? "message own" : "message");
    block.appendChild(worded("p", "by", [
      when(said.sent / 1000) + (said.own ? ", your own, as " : ", from "),
      { quoted: line(said.author) }
    ]));
    if (said.text) {
      block.appendChild(passage("words", said.text));
    }
    if (said.quote) {
      block.appendChild(make("p", "label", "it quotes:"));
      block.appendChild(passage("quote", said.quote));
    }
    if (said.files.length) {
      const files = ["files: "];
      said.files.forEach(function (name, index) {
        if (index) {
          files.push(", ");
        }
        files.push({ quoted: line(name) });
      });
      block.appendChild(worded("p", "files", files));
    }
    if (said.images) {
      block.appendChild(make("p", "pictures", "pictures: " + said.images));
    }
    return block;
  }

  /* The view of an open task: what the server says of it, which `told` writes, and under
     that the command that dismisses it, with the button that copies the command. The page
     itself only reads. */
  function viewOf(number) {
    const view = { block: make("div", "whole"), said: make("div", "said"),
                   dismiss: make("div", "dismiss"), stands: "" };
    const command = make("code", "", "jobos server dismiss " + state.job + " " + number);
    const button = make("button", "button", "Copy the command");
    const denied = make("p", "trouble");
    button.type = "button";
    denied.setAttribute("role", "alert");
    copier(button, command, denied);
    view.dismiss.appendChild(make("p", "", SAYS.only_reads));
    joined(view.dismiss.appendChild(make("p", "command")), [command, button]);
    view.dismiss.appendChild(denied);
    view.block.appendChild(view.said);
    view.block.appendChild(view.dismiss);
    return view;
  }

  /* Write what the server said of the open task into its view, unless it stands there: a
     view that says the same is left alone, and with it what is selected in it. A task that
     is closed has nothing to dismiss. */
  function told(row, task) {
    const view = row.whole;
    const now = JSON.stringify(task);
    const closed = task.state === "closed";
    if (closed && view.dismiss.contains(document.activeElement)) {
      row.line.focus();
    }
    view.dismiss.hidden = closed;
    if (view.stands === now) {
      return;
    }
    view.stands = now;
    empty(view.said);
    view.said.appendChild(make("h3", "", "The message"));
    view.said.appendChild(task.asked
      ? messageOf(task.asked) : make("p", "none", "It is no longer in the records."));
    [
      [task.earlier, "Before it", "Nothing is stored of what was said before it."],
      [task.later, "After it", "Nothing was said after it."]
    ].forEach(function (part) {
      view.said.appendChild(part[0].length
        ? make("h3", "", part[1]) : make("p", "none", part[2]));
      part[0].forEach(function (said) {
        view.said.appendChild(messageOf(said));
      });
    });
    view.said.appendChild(task.drafts.length
      ? make("h3", "", "Drafts") : make("p", "none", "It has no draft yet."));
    task.drafts.forEach(function (draft, index) {
      const block = make("div", "message");
      block.appendChild(make("p", "by", when(draft.created) + ", " +
        became(draft, index === task.drafts.length - 1)));
      block.appendChild(passage("words", draft.text));
      view.said.appendChild(block);
    });
  }

  /* Show a task as open or as closed. Its line says which, and while it is open its view
     stands under it, with what the server said of the task once that is known. */
  function unfolded(row, number) {
    const opened = number === state.task;
    row.line.setAttribute("aria-expanded", String(opened));
    if (opened && !row.whole) {
      row.whole = viewOf(number);
      row.item.appendChild(row.whole.block);
    }
    if (!opened && row.whole) {
      taken(row, row.whole.block);
      row.whole = null;
    }
    if (opened && whole) {
      told(row, whole);
    }
  }

  /* Bring the list to what the server said last, task by task. A task that is listed
     keeps its item, and only what has changed of it is written anew. The task that is open
     stays in the list when it is no longer among the open ones, as the last: the person
     has it open. */
  function lay() {
    const kept = {};
    const tasks = shown.slice();
    if (whole && !tasks.some(function (task) {
      return task.id === whole.id;
    })) {
      tasks.push(whole);
    }
    ordered(byId("open"), tasks.map(function (task) {
      const number = String(task.id);
      const row = listed[number] || itemOf(number);
      filled(row, task);
      unfolded(row, number);
      kept[number] = row;
      return row.item;
    }));
    listed = kept;
  }

  /* Open the task of that number in place, or close the one that is open (null). One task
     is open at a time, and the address names it. */
  function open(number) {
    state.task = number;
    whole = null;
    byId("unopened").textContent = "";
    note();
    lay();
    if (number !== null) {
      look();
    }
  }

  /* Bring the items of a list into the order `wanted`, and take out what is not among
     them. The item that holds the keyboard's place, or else the one in which something is
     selected, is never taken out of the page: the others are moved around it, because an
     element that is moved loses both. */
  function ordered(list, wanted) {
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

  /* An element of the page's own words with what is quoted among them: a word of the page
     is given as text, and what a computer or a person wrote as `{ quoted: text }`. */
  function worded(tag, className, parts) {
    const element = make(tag, className);
    parts.forEach(function (part) {
      element.appendChild(typeof part === "string"
        ? document.createTextNode(part) : quoted("", part.quoted));
    });
    return element;
  }

  /* Write the lines of `holder` anew if they are not the ones that stand in it. */
  function lines(holder, tag, className, all) {
    const now = JSON.stringify(all);
    if (written[holder.id] !== now) {
      written[holder.id] = now;
      empty(holder);
      all.forEach(function (parts) {
        holder.appendChild(worded(tag, className, parts));
      });
    }
  }

  /* Where the last delivery of a reader failed, the page says so above the list, in the
     words of `jobos server reader`. A delivery that read nothing through nobody's fault
     is no failure. */
  function failed(readers, name) {
    lines(byId("failing"), "p", "trouble", readers.filter(function (reader) {
      return reader.error && NO_FAULT.indexOf(reader.error) < 0;
    }).map(function (reader) {
      return [
        { quoted: name(reader) },
        ", " + reader.source + ": last delivery " + when(reader.last) + ", " +
          (reader.good === null ? "no good one yet" : "last good one " + when(reader.good)) +
          "; the last one failed, ",
        { quoted: [reader.error, reader.detail].map(line).filter(Boolean).join(": ") },
        " (" + reader.failed + " failed in a row)"
      ];
    }));
  }

  /* The newest events of the job's readers stand under the tasks, in the words of
     `jobos server reader`. A kind of event that the page does not know is shown by its
     word. */
  function reported(events, name) {
    lines(byId("events"), "li", "", events.map(function (event) {
      const parts = [
        when(event.at) + ", ",
        { quoted: name(event) },
        ": " + (REPORTED[event.kind] || event.kind)
      ];
      return event.title ? parts.concat([", ", { quoted: line(event.title) }]) : parts;
    }));
    byId("reported").hidden = !events.length;
  }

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

  /* Ask for what awaits the person, and for the task that is open, and show it: when a
     job is chosen, when a task is opened, when the person asks for it, and by itself. What
     the page shows stays until the answer is there, and where none comes the page says so
     and keeps what it shows. */
  async function look() {
    const turn = ++turnOf.tasks;
    const opened = state.task;
    const awaited = byId("awaited");
    let answers;
    let found = null;
    let none = null;
    try {
      answers = await Promise.all([
        ask("tasks", { job: state.job }, { state: "open" }),
        ask("reader", { job: state.job }, { events: EVENTS }),
        ask("clients"),
        /* What the server refuses of the task alone, as it does a number that is no task
           of the job, is no fault of the list, and is said by itself. */
        opened === null ? null
          : ask("task", { job: state.job, task: opened }).catch(function (trouble) {
            none = trouble;
            return null;
          })
      ]);
      answers = await Promise.all(answers.map(function (answer) {
        return answer && answer.json();
      }));
    } catch (error) {
      found = error;
    }
    /* An answer that comes when the page has asked anew, for this job or for another, is
       dropped, and so is the news that none came. */
    if (turn !== turnOf.tasks) {
      return;
    }
    if (found) {
      awaited.textContent = sentence(found);
      return;
    }
    /* The server gives the newest first, and the sort keeps that order within each
       state. */
    shown = answers[0].tasks.slice().sort(function (one, other) {
      return ORDER.indexOf(one.state) - ORDER.indexOf(other.state);
    });
    const ready = shown.filter(function (task) {
      return task.state === "ready";
    }).length;
    /* The person may have closed the task while the answer for it was under way. */
    if (opened !== null && opened === state.task) {
      if (none) {
        state.task = null;
        byId("unopened").textContent = sentence(none);
        note();
      } else {
        whole = answers[3].task;
      }
    }
    const names = {};
    answers[2].clients.forEach(function (client) {
      names[client.id] = line(client.name);
    });
    /* A computer goes by its name, and by its identifier where it is no longer known. */
    function name(row) {
      return names[row.client] || row.client;
    }
    lay();
    if (sought !== null && listed[sought]) {
      listed[sought].line.focus();
    }
    sought = null;
    failed(answers[1].readers, name);
    reported(answers[1].events, name);
    put(byId("ready-count"), ready + (ready === 1 ? " draft" : " drafts") + " ready to send");
    byId("ready").hidden = !ready;
    put(full, lacking(answers[2].no_room));
    /* Both of these lines stand above the picture, which gives way to them. */
    fit();
    put(awaited, shown.length ? ""
      : (answers[1].readers.length ? SAYS.nothing_open : SAYS.nothing_read));
  }

  /* A job is chosen: its tasks are asked for, and nothing of another job's stays. */
  function fresh() {
    listed = {};
    written = {};
    shown = [];
    whole = null;
    empty(byId("open"));
    empty(byId("failing"));
    empty(byId("events"));
    byId("reported").hidden = true;
    byId("ready").hidden = true;
    byId("awaited").textContent = "";
    byId("unopened").textContent = "";
    byId("tasks").hidden = false;
    look();
  }

  byId("again").addEventListener("click", function () {
    look();
  });

  /* By itself the page asks while somebody can see it: a tab that is hidden asks for
     nothing. */
  setInterval(function () {
    if (state.key && state.job && document.visibilityState === "visible") {
      look();
    }
  }, AGAIN);

  /* The link at the top leads down to the tasks. What stands after the # of the address
     is the page's own, so the link does not go by the address: the tasks are brought into
     view, and the keyboard's place with them. */
  byId("to-tasks").addEventListener("click", function (event) {
    event.preventDefault();
    byId("tasks").scrollIntoView({ block: "start" });
    byId("tasks-head").focus({ preventScroll: true });
  });

  /* The job and the day */

  byId("job").addEventListener("change", function () {
    show(byId("job").value, state.day, null, null);
  });

  byId("day").addEventListener("change", function () {
    if (dateOf(byId("day").value)) {
      show(state.job, byId("day").value, null, null);
    }
  });

  byId("earlier").addEventListener("click", function () {
    show(state.job, moved(state.day, -1), null, null);
  });

  byId("later").addEventListener("click", function () {
    show(state.job, moved(state.day, 1), null, null);
  });

  /* The address was changed in this tab: by hand, or by a link that was opened in it. A
     new ticket signs the tab in, and anything else is a job, a day or a moment to show. */
  window.addEventListener("hashchange", function () {
    if (wanted().ticket) {
      begin();
    } else if (state.key && state.jobs.length) {
      follow();
    }
  });

  begin();
}());
