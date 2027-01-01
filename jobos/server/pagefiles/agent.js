/* What the daily pass of the job's agent does, as a view says it by the key `agent` of its answer
   (`jobos/server/agent_state.py`): when it comes, or what hinders it and the command that changes
   that. The switch of a job alone does not tell whether anything comes. */

import { make, worded } from "./common.js";
import { ago, dayOf, minute, when } from "./clock.js";

/* Why no pass comes from a Hermes agent, by the word of the server. The command stands behind. */
const BUT = {
  none: "none is set. This sets one: ",
  paused: "it is paused in Hermes. This has it go on: ",
  no_gateway: "no gateway of Hermes runs. This has one start by itself: ",
  no_account: "no account is signed in for your agent. This signs one in: ",
  restart: "Hermes's gateway has not taken it over. This starts it anew: ",
  stays_open: "Hermes's gateway has not taken it over. This starts it anew, in a terminal that " +
    "has to stay open: "
};

/* What stands behind the sentence that no Hermes agent has the job, as its parts: the command
   `does`, which gives it to one. That is the person's own, as `yours` says. An agent works for one
   job, so where theirs works for another one, the command that `makes` one for this job comes
   first. */
export function gives(agent, does, yours) {
  const command = make("code", "", does);
  return agent.makes ? ["Your Hermes agent works for another job. With ",
    make("code", "", agent.makes), " you make one for this job, and this gives it the job: ",
    command] : [yours, command];
}

/* A sentence of the server in which each command stands between two backticks, as its parts for
   `worded`. */
export function commands(sentence) {
  return sentence.split("\x60").map(function (words, index) {
    return index % 2 ? { command: words } : words;
  });
}

/* That the last run of something failed, when and why, and what changes that, as the parts of what
   is said. It begins with `which` run that was. */
export function failed(which, { at, because, then }) {
  return Array.from(worded("p", "", [which + " failed " + (dayOf(at) === dayOf()
    ? "at " + minute(at) : "on " + when(at)) + (because ? ", because " + because : "") +
    ". "].concat(commands(then))).childNodes);
}

/* A sentence that begins with `pass`, words that end with the daily pass, as its parts. It goes on
   with what the pass `does` where it comes, and with what it `would` do where it does not, or where
   its last run failed. An answer that has nothing of the agent claims no more than the switch
   does. */
export function daily(agent, pass, does, would) {
  const its = agent ? agent.daily : { stands: "comes" };
  const next = pass + (its.at ? ", next on " + when(its.at) + "," : "") + " ";
  if (its.stands === "comes") {
    return [next + does + "."];
  }
  if (its.stands === "failed") {
    return failed(next + would + ", but its last run", its.failed);
  }
  const but = pass + " " + would + ", but ";
  if (agent.has === "hermes") {
    return [but + BUT[its.stands], make("code", "", its.does)];
  }
  return [but + (agent.has ? "only a Hermes agent has one. " : "no agent has this job. ")].concat(
    gives(agent, its.does, agent.has ? "This gives the job to yours: "
      : "This gives it to your Hermes agent: "));
}

/* When the record of today comes, as the parts of a line for a view that shows today and has no
   record of it: at the time of the daily pass while that is ahead, or what hinders the pass, or
   that its last run failed. There are none where nobody set a pass, and where today gets no record
   any more or Hermes does not say when the pass comes. */
export function recordToday(agent) {
  const its = agent ? agent.daily : { stands: "none" };
  const at = its.at && dayOf(its.at) === dayOf() && ago(its.at) < 0
    ? " at " + minute(its.at) + "," : "";
  if (its.stands === "none") {
    return [];
  }
  if (its.stands === "failed") {
    return failed("Today's record is to come" + at + " with the daily pass, but its last run",
      its.failed);
  }
  if (its.stands !== "comes") {
    return daily(agent, "Today's record", "comes", "is to come with the daily pass");
  }
  return at ? ["Today's record comes" + at + " with the daily pass."] : [];
}

/* How a day comes to names that has none, as lines of such parts: a second one where two things are
   off. `naming` is the switch of the job by which its daily pass gives them, and it is called here
   as under Settings. Without an account an agent does nothing, also when it is asked. */
export function unnamed(agent, naming) {
  const away = agent && [agent.daily, agent.meetings].find(function (its) {
    return its.stands === "no_account";
  });
  const its = away ? Object.assign({}, agent, { daily: away }) : agent;
  const lines = [daily(its, "Nobody has named this day yet. " +
    (agent && !agent.has ? "An" : "Your") + " agent " + (away ? "would" : "does") +
    " when you ask it, and its daily pass", naming ? "does by itself"
    : "would by itself, but the naming of each day's work is off under Settings",
  "would by itself")];
  return naming || !agent || its.daily.stands === "comes" ? lines
    : lines.concat([["The naming of each day's work is off under Settings as well."]]);
}
