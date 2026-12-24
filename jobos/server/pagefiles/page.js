/* The JobOS page: one job and one day of what a JobOS server recorded.

   The page is served by the server itself to a browser on the same computer, and it only
   reads. It signs in with the ticket that stands after the # of the address which
   `jobos server page` prints: the ticket is taken out of the address at once and
   exchanged for a key, which is kept in this tab alone and sent with every request.

   Whatever came from a recording, a computer or a transcript is put into the page as
   text, through textContent, and never as markup. The job, the day, the computer and the
   moment stand after the # of the address, so that a link to a moment can be kept. */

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
    transcript: "/v1/owner/jobs/{job}/meetings/{meeting}"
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
    not_kept: "The recording of this time is no longer kept. The server's setting " +
      "keep_video_days says for how many days video stays.",
    no_ffmpeg: "The server found no ffmpeg, which it needs to show a picture and to " +
      "play a recording.",
    timeout: "The server took too long over this. Try it once more.",
    ends: "The recording ends here.",
    press: "The browser did not start the recording by itself. Press play in the player.",
    unplayable: "The browser cannot play this recording.",
    choose: "No moment is chosen.",
    heard: "A moment within a meeting shows here what was said in it.",
    unsaid: "Nothing was said in this meeting that the recognizer made out."
  };

  /* Where the transcript of a meeting stands, in words. */
  const STANDS = {
    ready: "transcript ready",
    waiting: "waiting for its transcript",
    running: "its transcript is being made",
    unavailable: "no transcript",
    failed: "no transcript"
  };

  const state = {
    key: null,
    jobs: [],
    job: null,
    day: null,            /* the day shown, as YYYY-MM-DD on this computer's calendar */
    start: 0,             /* its first second and the first of the next day, since 1970 */
    end: 0,
    clients: {},          /* the paired computers of the job, by identifier */
    rows: [],             /* the computers that have a bar, with what each bar shows */
    meetings: [],
    client: null,         /* the computer and the moment chosen */
    at: null,
    heard: null,          /* the meeting whose transcript is shown, and its turns */
    turns: [],
    playing: null         /* the recording in the player: its computer, start, end, file */
  };

  /* A request that is answered after a later one was made is dropped: each kind of
     request counts its own. */
  const turnOf = { day: 0, screen: 0, heard: 0 };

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
    return {
      ticket: hash.get("ticket"),
      job: hash.get("job"),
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
    turnOf.day += 1;
    quiet();
    byId("choose").hidden = true;
    byId("shown").hidden = true;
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
    if (job !== state.job || day !== state.day) {
      show(job, day, asked.client, asked.at);
    } else if (asked.client && asked.at !== null &&
               (asked.client !== state.client || asked.at !== state.at)) {
      choose(asked.client, asked.at);
    }
  }

  async function show(job, day, client, at) {
    const turn = ++turnOf.day;
    const date = dateOf(day);
    state.job = job;
    state.day = day;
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

  function rowOf(client) {
    return state.rows.filter(function (row) {
      return row.client === client;
    })[0];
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
    const shown = {};
    stretches.concat(state.meetings).forEach(function (found) {
      shown[found.client] = true;
    });
    const clients = Object.keys(shown).sort(function (one, other) {
      return nameOf(one).localeCompare(nameOf(other)) || (one < other ? -1 : 1);
    });
    empty(bars);
    state.rows = clients.map(function (client) {
      const row = make("div", "row");
      const name = make("p", "computer", nameOf(client));
      /* Two computers of one name are told apart by their identifiers. */
      if (clients.some(function (other) {
        return other !== client && nameOf(other) === nameOf(client);
      })) {
        name.appendChild(make("span", "which", client));
      }
      const bar = make("div", "bar");
      bar.tabIndex = 0;
      bar.setAttribute("role", "slider");
      bar.setAttribute("aria-label", "The day of " + nameOf(client));
      bar.setAttribute("aria-valuemin", String(state.start));
      bar.setAttribute("aria-valuemax", String(state.end - 1));
      bar.setAttribute("aria-valuenow", String(state.start));
      bar.setAttribute("aria-valuetext", SAYS.choose);
      const drawing = drawn("svg", "day", {
        viewBox: "0 0 " + length + " 12", preserveAspectRatio: "none",
        "aria-hidden": "true", focusable: "false"
      });
      const own = stretches.filter(function (stretch) {
        return stretch.client === client;
      });
      own.forEach(function (stretch) {
        const place = within(stretch.start, stretch.end);
        drawing.appendChild(drawn("rect", "stretch",
          { x: place.x, y: 5, width: place.width, height: 7 }));
      });
      state.meetings.forEach(function (meeting) {
        if (meeting.client === client) {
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
        const box = bar.getBoundingClientRect();
        const share = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
        choose(client, Math.min(state.end - 1, state.start + Math.floor(share * length)));
      });
      bar.addEventListener("keydown", function (event) {
        stepped(event, client, own);
      });
      row.appendChild(name);
      row.appendChild(bar);
      bars.appendChild(row);
      return { client: client, bar: bar, now: now };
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

  /* The keys of a bar: the arrows move the moment by a minute, the page keys by ten, and
     Home and End lead to where the computer's recording of the day begins and ends. */
  function stepped(event, client, own) {
    const steps = { ArrowLeft: -60, ArrowDown: -60, ArrowRight: 60, ArrowUp: 60,
                    PageDown: -600, PageUp: 600 };
    const first = own.length ? Math.max(state.start, own[0].start) : state.start;
    const last = own.length ? Math.min(state.end, own[own.length - 1].end) - 1 : state.end - 1;
    let at = state.client === client && state.at !== null ? state.at : first;
    if (steps[event.key]) {
      at += steps[event.key];
    } else if (event.key === "Home") {
      at = first;
    } else if (event.key === "End") {
      at = last;
    } else if (event.key !== "Enter" && event.key !== " ") {
      return;
    }
    event.preventDefault();
    choose(client, Math.min(state.end - 1, Math.max(state.start, at)), true);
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

  /* Put a picture into the page, or none, and give back what the one before it held. */
  function pictured(blob) {
    const before = picture.getAttribute("src");
    if (blob) {
      picture.src = URL.createObjectURL(blob);
    } else {
      picture.removeAttribute("src");
    }
    picture.hidden = !blob;
    if (before) {
      URL.revokeObjectURL(before);
    }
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
    state.rows.forEach(function (row) {
      const chosen = row.client === state.client && state.at !== null;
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
    const meeting = state.meetings.filter(function (one) {
      return one.client === state.client && one.start <= state.at && state.at < one.end;
    })[0] || null;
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

  /* A click on a bar or on a meeting, or a key on a bar: the screen at that moment, as a
     picture. `held` says that the moment may move on at once, as it does under a key. */
  async function choose(client, at, held) {
    const turn = turned();
    const signal = underWay.signal;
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
      }
      return;
    }
    if (turn !== turnOf.screen) {
      return;
    }
    picture.alt = "The screen of " + nameOf(client) + " at " + time(at);
    pictured(blob);
  }

  /* Play the recording that holds the moment, from the moment on. `after` is the
     recording that was played to its end, when this one is to follow it. */
  async function play(client, at, after) {
    const turn = turned();
    const signal = underWay.signal;
    trouble.textContent = "";
    playButton.disabled = true;
    let response;
    let blob;
    try {
      response = await ask("play", { job: state.job }, { client: client, at: at }, signal);
      blob = await response.blob();
    } catch (found) {
      if (turn === turnOf.screen) {
        playButton.disabled = false;
        trouble.textContent = after && found instanceof Trouble && found.error === "no_picture"
          ? SAYS.ends : sentence(found);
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
      play(client, at, null);
    }
  }

  function started(playing) {
    if (playing && playing.catch) {
      playing.catch(function () {
        trouble.textContent = SAYS.press;
      });
    }
  }

  player.addEventListener("loadedmetadata", function () {
    if (state.playing) {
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
      play(state.playing.client, Math.ceil(state.playing.end), state.playing);
    }
  });

  player.addEventListener("error", function () {
    if (state.playing) {
      trouble.textContent = SAYS.unplayable;
    }
  });

  playButton.addEventListener("click", function () {
    if (state.client && state.at !== null) {
      play(state.client, state.at, null);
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
