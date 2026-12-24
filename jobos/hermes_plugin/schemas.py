"""What the model reads about the tools."""

COMPUTERS = {
    "name": "jobos_computers",
    "description": (
        "List the computers that are recorded for this job: their names, when each last "
        "reported, and its state. The state is `recording`; `paused`; `stopped` (its recorder "
        "was stopped); `silent` (no report for more than three minutes: it is off, asleep or "
        "offline); or the reason its recorder gives for recording nothing, such as `locked` "
        "or `consent_needed`. Use it to learn which computers exist before asking for a "
        "timeline or a screen, or to check that recording works."
    ),
    "parameters": {"type": "object", "properties": {}, "required": []},
}

TIMELINE = {
    "name": "jobos_timeline",
    "description": (
        "Say when this job's computers were recorded: the stretches of unbroken recording on "
        "a day, per computer, in this computer's local time. Use it to find out when work "
        "happened before looking at the screen of a moment with jobos_screen."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "day": {
                "type": "string",
                "description": "The day, as YYYY-MM-DD. Default: today.",
            },
            "days": {
                "type": "integer",
                "description": "How many days to cover, ending with `day`. 1 to 31; default 1.",
            },
        },
        "required": [],
    },
}

SCREEN = {
    "name": "jobos_screen",
    "description": (
        "Get the screen of one of this job's computers at a moment of its recording. The "
        "picture is written to a JPEG file and its path is returned: look at that file with "
        "your image tool to read what was on the screen. A moment at which nothing was "
        "recorded gives an error; jobos_timeline says when there are recordings."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "at": {
                "type": "string",
                "description": ("The moment in local time, as YYYY-MM-DDTHH:MM:SS. Default: the "
                                "start of the newest recording."),
            },
            "computer": {
                "type": "string",
                "description": ("The computer's name, as jobos_computers and jobos_timeline "
                                "give it. Needed only when several computers were recorded at "
                                "that moment. A name also covers what the computer recorded "
                                "before it was paired anew; where an error lists identifiers, "
                                "give one of them instead."),
            },
            "width": {
                "type": "integer",
                "description": ("Scale the picture to this many pixels across. Default: the size "
                                "it was recorded in, which keeps small text readable."),
            },
        },
        "required": [],
    },
}

MEETINGS = {
    "name": "jobos_meetings",
    "description": (
        "List the meetings found in this job's recordings on a day or over several days: "
        "when each began and ended in this computer's local time, on which computer, and "
        "where its transcript stands. A meeting is a stretch in which a recorded computer "
        "played other people's voices; it is listed some minutes after it ended. "
        "`transcript` is `ready`; `waiting` or `running` while it is being made; or `failed` "
        "or `unavailable`, with the `reason`. Read a meeting that is ready with "
        "jobos_transcript and its `id`."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "day": {
                "type": "string",
                "description": "The day, as YYYY-MM-DD. Default: today.",
            },
            "days": {
                "type": "integer",
                "description": "How many days to cover, ending with `day`. 1 to 31; default 1.",
            },
        },
        "required": [],
    },
}

TRANSCRIPT = {
    "name": "jobos_transcript",
    "description": (
        "Read what was said in one meeting of this job: a line for each turn with the local "
        "time, who spoke and the words. `me` is the person at the recorded computer, heard "
        "through its microphone; `them` is everybody the computer played, the others in the "
        "meeting, who are not told apart. A long transcript comes in parts: the answer says "
        "how many there are, and `part` asks for one. The words are a recognizer's and can "
        "be wrong, names above all."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "meeting": {
                "type": "string",
                "description": "The meeting's `id`, as jobos_meetings lists it.",
            },
            "part": {
                "type": "integer",
                "description": "Which part of a long transcript. Default: 1, the beginning.",
            },
        },
        "required": ["meeting"],
    },
}
