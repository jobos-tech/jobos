/* How the page says what the job's agent does with a task, which the views of the tasks and of the
   autopilot both show. The server makes the sentences, and leaves a mark where a time goes: a time
   is written by the clock of the job, in the reader's language. */

import { make, passage, worded } from "./common.js";
import { dayOf, minute, nearDay } from "./clock.js";

/* What the person reads who presses a yes to a step while words stand beside it: a yes is that word
   alone, so the agent would take the step without them. */
export const BESIDE = "Your agent would not read what you typed with a yes. Choose Answer to " +
  "send it, or empty the field.";

/* What a no sends. The words that the person typed beside it go along. */
export function refusing(typed) {
  return typed.trim() ? "No. " + typed : "no";
}

/* A sentence of the server with the time of `moment` in its place. A time of another day than
   today has that day before it. */
export function said(says, moment) {
  if (moment === null) {
    return says;
  }
  const day = dayOf(moment) === dayOf() ? "" : nearDay(dayOf(moment)) + " ";
  return says.split("at {at}").join((day && "on " + day) + "at " + minute(moment))
    .split("{at}").join(day + minute(moment));
}

/* The name by which the person finds a chat in Hermes, where there is one. */
export function chatOf(name) {
  return name ? [worded("p", "hint", ["Its chat in Hermes: ", { quoted: name }])] : [];
}

/* A turn of the agent: how it stands, each thing that was said in it under what it is about, and
   its chat. */
export function turnOf(turn) {
  const parts = [make("p", "", said(turn.says, turn.at))];
  turn.details.forEach(function (detail) {
    parts.push(make("p", "label", detail.about + ":"));
    detail.words.forEach(function (words) { parts.push(passage("words", words)); });
  });
  return parts.concat(chatOf(turn.title));
}
