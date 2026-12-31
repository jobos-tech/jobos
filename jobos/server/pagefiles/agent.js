/* What the daily pass of the job's agent does, as a view says it by the key `agent` of its answer
   (`jobos/server/agent_state.py`): when it comes, or what hinders it and the command that changes
   that. The switch of a job alone does not tell whether anything comes. */

import { make } from "./common.js";
import { when } from "./clock.js";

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
