/* What the daily pass of the job's agent does, as a view says it by the key `agent` of its answer
   (`jobos/server/agent_state.py`): when it comes, or what hinders it and the command that changes
   that. The switch of a job alone does not tell whether anything comes. */

import { make } from "./common.js";
import { ago, dayOf, minute, when } from "./clock.js";

/* Why no pass comes from a Hermes agent, by the word of the server. The command stands behind. */
const BUT = {
  none: "none is set. This sets one: ",
  paused: "it is paused in Hermes. This has it go on: ",
  no_gateway: "no gateway of Hermes runs. This has one start by itself: ",
  no_account: "no account is signed in for your agent. This signs one in: ",
  restart: "Hermes's gateway has not taken it over. This starts it anew: "
};

/* A sentence that begins with `pass`, words that end with the daily pass, as its parts. It goes on
   with what the pass `does` where it comes, and with what it `would` do where it does not. An
   answer that has nothing of the agent claims no more than the switch does. */
export function daily(agent, pass, does, would) {
  const its = agent ? agent.daily : { stands: "comes" };
  if (its.stands === "comes") {
    return [pass + (its.at ? ", next on " + when(its.at) + "," : "") + " " + does + "."];
  }
  const but = agent.has === "hermes" ? BUT[its.stands]
    : agent.has ? "only a Hermes agent has one. This gives the job to yours: "
      : "no agent has this job. This gives it to your Hermes agent: ";
  return [pass + " " + would + ", but " + but, make("code", "", its.does)];
}

/* When the record of today comes, as the parts of a line for a view that shows today and has no
   record of it: at the time of the daily pass while that is ahead, or what hinders the pass. There
   are none where nobody set a pass, and where today gets no record any more or Hermes does not say
   when the pass comes. */
export function recordToday(agent) {
  const its = agent ? agent.daily : { stands: "none" };
  if (its.stands === "none") {
    return [];
  }
  if (its.stands !== "comes") {
    return daily(agent, "The record of this day", "comes", "is to come with the daily pass");
  }
  return its.at && dayOf(its.at) === dayOf() && ago(its.at) < 0
    ? ["The record of this day comes at " + minute(its.at) + ", with the daily pass."] : [];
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
