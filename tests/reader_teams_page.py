"""A page that stands in for Teams on the web, for the tests of the reader's page scripts.

It is written by hand and holds nothing of a real page but the marks the reader goes by: a
tree of chats in sections, one of them a folder of the person's own; a title drawn bold on
an unread chat; a header whose id carries the open conversation's id; a pane of messages
whose ids are their times in milliseconds. Every name and every word in it is invented.

How it behaves, which is what the reader's waits and retries are for:

- It draws only inside an animation frame. Before the first frame the list is empty, and
  nothing a click or a scroll starts is seen before the next frame.
- A click on a chat takes a mark the person set on it (`marked`), and leaves a chat unread
  that has new messages (`unread`).
- A chat with `control="button"` draws its title inside a button of the row. A click on that
  button opens nothing: it does something of its own, which the page records.
- The header takes the conversation's id one frame after the click and shows a busy mark;
  the messages come `open_frames` frames after the click. With `lag_frames`, a pane that
  shows another chat goes on showing it for that many frames more, under the new header
  and without a busy mark, and everything in the pane comes that much later.
- The pane holds sixteen messages at most. Scrolled near its top it shows a busy mark, and
  `load_frames` frames later six older messages are there and the newest are gone; scrolled
  to its end it shows the newest again.
- A message with `mentions` has a mark around each of these names in its words. The mark names
  its kind in its `itemtype`, as a picture's does.
- A message with `deleted` is a row with its id and its time and nothing beside them. That is
  what the reader expects of a deleted message, and no such row of the application was seen.
- With `side_pane` the page holds a second message pane from its first frame on, beside
  the chat, with one message in it. With `pinned` an open chat shows its newest message
  once more above the pane, in other words and under the same ids as in the pane.
- A right click on a chat opens a menu at the next frame, whose first item marks the chat
  unread, or read where it is unread. With `menu="second"` the first right click opens
  nothing, and with `menu="bare"` the menu lacks that item.
- With `moves`, the last chat of the first section goes to the top of it in the frame
  after a right click, as a chat with a new message does, and the rows above it move down.
- With `other_menu` the page holds an open menu from its first frame on that is no chat's,
  with an item of the same label as the one that marks a chat unread.
- With `shown_when` the person brings the tab to the front at one moment, and from then on
  the page says that it is shown: `opened`, when the messages of a chat that was clicked
  are drawn; `older`, when older messages are; `menu`, when a menu is.

`window.fixture` in the page is for the tests: `opened` lists the chats that were clicked,
`pressed` the menu items, `controls` the chats whose button was clicked,
`receive(id, message)` lets a new message arrive, and `mark(id)` marks a chat unread as the
person does.
"""

from __future__ import annotations

import json

BASE = 1798000000000
"""When the first message of every chat here was sent, in milliseconds since 1970. A
message's id is its time, as in the application."""

PERSON = "11111111-1111-4111-8111-111111111111"
COLLEAGUE = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"
"""What stands for the person and for two others in the id of a chat of two people."""

RELEASE = "19:0a1b2c3d0a1b2c3d0a1b2c3d0a1b2c3d@thread.v2"
ADA = f"19:{PERSON}_{COLLEAGUE}@unq.gbl.spaces"
BEN = f"19:{OTHER}_{PERSON}@unq.gbl.spaces"
SYNC = "19:meeting_weekly-sync@thread.v2"
BUDGET = "19:budget@thread.v2"
"""The ids of the page's chats: a group, two chats of two people, the chat of a meeting, and an
id of a form that says nothing of its chat."""

SENDING = "1798000600000123456"
"""The id a message shows while it is being sent: the sender's own number, of 19 digits."""

LONG = "x" * 5999 + "\U0001F600" + " and the rest of a long message"
"""A text whose 6,000th character is the first half of a pair."""

LABELS = {"chats": "Chats", "meetings": "Meetings", "custom-folder": "Projects"}


def at(number: int) -> str:
    """The id of the message sent `number` minutes after the first."""
    return str(BASE + number * 60_000)


def message(number: int, author: str = "Ada Example", text: str | None = None, **more) -> dict:
    return {"id": at(number), "author": author,
            "text": f"Message {number}" if text is None else text, **more}


def chat(cid: str, title: str, messages=(), section: str = "chats", **more) -> dict:
    """A chat of the list. `unread` says that it has new messages, `marked` that the person
    marked it unread, `badge` a count beside its title, `value` the row's value where it
    is not the plain one, and `control` the control its title is drawn in (`button`)."""
    return {"id": cid, "title": title, "messages": list(messages), "section": section,
            "value": "chat|" + cid, "unread": False, "marked": False, "badge": 0,
            "control": "", **more}


def chats() -> list:
    """The chats of the page as most tests use it."""
    release = [
        message(0, text="Good morning. The release is planned for the ninth."),
        message(1, "Ben Sample", "Which tests are still open?"),
        message(2, text="Two of the importer, and the page for the timeline."),
        message(3, "Ben Sample", "I take the importer."),
        message(4, "User Name", "Then the page is mine."),
        message(5, "Ben Sample", "Yes, if the tests pass.",
                quote={"author": "Ada Example", "text": "Can we ship on the ninth?"}),
        message(6, text="The notes are at https://example.com/notes?week=3",
                preview={"title": "Release notes", "text": "example.com"}),
        message(7, "Ben Sample", "Here is the plan.", lines=["2 files"],
                files=[{"name": "plan.pdf", "shown": True},
                       {"name": "diagram.png", "shown": False}]),
        message(8, text="Two pictures of the board.", images=2),
        message(9, "Ben Sample", LONG),
        {"id": SENDING, "author": "User Name", "text": "On my way."},
        {"id": "", "author": "", "text": "Ben Sample joined the chat."},
        message(12, text="See you there."),
    ]
    budget = [
        message(0, "Ben Sample", "All the receipts of the quarter.",
                files=[{"name": f"receipt-{n}.pdf", "shown": True} for n in range(12)]),
        message(1, text="Thank you.", quote={"author": "Ben Sample", "text": "q" * 700}),
    ]
    sync = [
        message(0, "Ben Sample"),
        message(1, "Ben Sample", "Ada Example and User Name, who of you has the notes?",
                mentions=["Ada Example", "User Name"]),
        message(2, "Ben Sample", deleted=True),
        message(3, text="I have them."),
    ]
    return [
        chat(RELEASE, "Release planning", release, unread=True, badge=2),
        chat(ADA, "Ada Example", [message(n) for n in range(3)], marked=True),
        chat(BEN, "Ben Sample", [message(n, "Ben Sample") for n in range(60)]),
        chat(SYNC, "Weekly sync", sync, section="meetings"),
        chat(BUDGET, "Budget review", budget, section="custom-folder",
             value="folder|chat|" + BUDGET),
    ]


def page(listed: list | None = None, menu: str = "first", open_frames: int = 2,
         load_frames: int = 1, lag_frames: int = 0, side_pane: bool = False,
         pinned: bool = False, shown_when: str = "", moves: bool = False,
         other_menu: bool = False) -> str:
    """The page's HTML, with `listed` (or `chats()`) as its chats."""
    listed = chats() if listed is None else listed
    sections = []
    for entry in listed:
        if entry["section"] not in sections:
            sections.append(entry["section"])
    data = {"chats": listed, "menu": menu, "openFrames": open_frames,
            "loadFrames": load_frames, "lagFrames": lag_frames,
            "sidePane": at(90) if side_pane else "", "pinned": pinned,
            "shownWhen": shown_when, "moves": moves, "otherMenu": other_menu,
            "sections": [{"type": kind, "label": LABELS.get(kind, kind)} for kind in sections]}
    # Nothing of the data may end the script element it stands in.
    return _HTML.replace("__DATA__", json.dumps(data).replace("<", "\\u003c"))


_HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>Chat | Teams stand-in</title>
<style>
  body { font: 14px sans-serif; margin: 0; display: flex; height: 100vh; }
  #list { width: 240px; overflow: auto; border-right: 1px solid #999; }
  #chat { flex: 1; min-width: 0; }
  [role=treeitem] [role=treeitem] > div { display: flex; gap: 6px; padding: 4px; }
  [data-tid=message-pane-list-viewport] { height: 300px; overflow: auto; overflow-anchor: none; }
  [data-tid=chat-pane-message] { height: 40px; box-sizing: border-box; overflow: hidden; }
  [role=menu] { position: fixed; left: 260px; top: 10px; background: #fff; border: 1px solid; }
  #other { top: 200px; }
  [role=menuitem] { padding: 4px 12px; }
</style></head>
<body>
<div id="list" role="tree" aria-label="Chats"></div>
<div id="chat"><div id="head"></div></div>
<script>
const DATA = __DATA__;
const SHOWN = 16, BATCH = 6, NEAR = 100, ROW = 40;
const state = {frames: 0, wanted: null, step: 0, lag: 0, open: null, low: 0, high: 0,
               loading: null, menu: null, drawn: null, rights: 0, moving: false};
const fixture = window.fixture = {opened: [], pressed: [], controls: [], state};
state.chats = DATA.chats;
const titles = new Map();
const chatOf = (id) => DATA.chats.find((chat) => chat.id === id);

function make(tag, attributes, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

// The person brings the tab to the front. What a hidden tab says of itself is set up by
// the test's browser, and is set anew here.
function comeToFront(when) {
  if (DATA.shownWhen !== when) return;
  Object.defineProperty(document, 'visibilityState',
                        {get: () => 'visible', configurable: true});
  Object.defineProperty(document, 'hidden', {get: () => false, configurable: true});
}

function pane() {
  let view = document.querySelector('#chat [data-tid=message-pane-list-viewport]');
  if (!view) {
    view = make('div', {'data-tid': 'message-pane-list-viewport'});
    document.getElementById('chat').append(view);
  }
  return view;
}

// The list. A row is a picture with the title's initials as its text, the title, and a
// count on some. The click that opens a chat is heard inside the row, not on the row.
function drawRow(chat) {
  const title = make('span', {}, chat.title);
  let drawn = title;
  if (chat.control === 'button') {
    drawn = make('button', {type: 'button'}, title);
    drawn.addEventListener('click', (event) => {
      event.stopPropagation();
      fixture.controls.push(chat.id);
    });
  }
  const initials = chat.title.split(' ').map((word) => word[0]).join('');
  const inner = make('div', {}, make('span', {role: 'img', 'aria-label': chat.title}, initials),
                     make('div', {}, drawn));
  if (chat.badge) inner.append(make('span', {}, String(chat.badge)));
  inner.addEventListener('click', () => choose(chat));
  const row = make('div', {role: 'treeitem', 'data-item-type': 'chat', 'aria-level': '2',
                           'data-fui-tree-item-value': chat.value}, inner);
  row.addEventListener('contextmenu', (event) => { event.preventDefault(); ask(chat); });
  titles.set(chat.id, title);
  return row;
}

function drawList() {
  const tree = document.getElementById('list');
  if (!tree.firstChild) {
    for (const section of DATA.sections) {
      const group = make('div', {role: 'group'});
      for (const chat of DATA.chats) if (chat.section === section.type) group.append(drawRow(chat));
      tree.append(make('div', {role: 'treeitem', 'data-item-type': section.type,
                               'aria-level': '1'}, make('div', {}, section.label), group));
    }
  }
  for (const chat of DATA.chats) {
    titles.get(chat.id).style.fontWeight = chat.unread || chat.marked ? '700' : '400';
  }
  if (state.moving) {
    state.moving = false;
    const group = tree.querySelector('[role=group]');
    group.prepend(group.lastElementChild);
  }
}

// Opening a chat.
function choose(chat) {
  fixture.opened.push(chat.id);
  chat.marked = false;
  state.wanted = chat.id;
  state.step = 0;
  state.lag = state.open && state.open !== chat.id ? DATA.lagFrames : 0;
}

function open() {
  const chat = chatOf(state.wanted);
  state.step += 1;
  if (state.step === 1) {
    const title = make('span', {'data-tid': 'chat-title'}, chat.title);
    const header = make('div', {id: 'chat-header-' + chat.id}, title);
    document.getElementById('head').replaceChildren(header);
    const last = chat.messages[chat.messages.length - 1];
    if (DATA.pinned && last) {
      const again = {id: last.id, author: 'Pinned by Ben Sample', text: 'Pinned: ' + last.text,
                     lines: ['pinned.pdf']};
      document.getElementById('head').append(
        make('div', {'data-tid': 'pinned-message'}, drawMessage(again)));
    }
    state.open = chat.id;
    state.loading = null;
  }
  if (state.step === 1 + state.lag) {
    pane().replaceChildren(make('div', {role: 'progressbar'}, 'Loading'));
  }
  if (state.step >= DATA.openFrames + state.lag) {
    state.wanted = null;
    newest(chat);
    comeToFront('opened');
  }
}

// The words of a message, with a mark around each name that it mentions.
function drawWords(message) {
  const words = make('div', {});
  let rest = message.text;
  for (const name of message.mentions || []) {
    const place = rest.indexOf(name);
    words.append(rest.slice(0, place),
                 make('span', {itemtype: 'https://example.com/schema/Mention'}, name));
    rest = rest.slice(place + name.length);
  }
  words.append(rest);
  return words;
}

function drawMessage(message) {
  const row = make('div', {'data-tid': 'chat-pane-message'});
  if (!message.id) {
    row.append(make('div', {}, message.text));
    return row;
  }
  row.setAttribute('data-mid', message.id);
  const sent = new Date(Number(message.id.slice(0, 13))).toISOString();
  const time = make('time', {id: 'timestamp-' + message.id, datetime: sent}, sent.slice(11, 16));
  if (message.deleted) {
    row.append(time);
    return row;
  }
  const body = make('div', {id: 'content-' + message.id});
  if (message.quote) {
    body.append(make('div', {'data-tid': 'quoted-reply-card'},
                     make('div', {}, message.quote.author), make('div', {}, message.quote.text)));
  }
  body.append(drawWords(message));
  if (message.preview) {
    body.append(make('div', {'data-tid': 'url-preview'}, make('div', {}, message.preview.title),
                     make('div', {}, message.preview.text)));
  }
  for (let n = 0; n < (message.images || 0); n += 1) {
    body.append(make('img', {itemtype: 'https://example.com/schema/AMSImage', alt: '',
                             width: '32', height: '24'}));
  }
  row.append(make('span', {id: 'author-' + message.id}, message.author), time, body);
  if (message.files || message.lines) {
    const box = make('div', {id: 'attachments-' + message.id});
    for (const file of message.files || []) {
      const face = file.shown ? file.name : make('img', {alt: '', width: '32', height: '24'});
      box.append(make('div', {role: 'group', 'aria-label': file.name}, face));
    }
    for (const line of message.lines || []) box.append(make('div', {}, line));
    row.append(box);
  }
  return row;
}

function show(chat, view) {
  view.replaceChildren(...chat.messages.slice(state.low, state.high).map(drawMessage));
}

function newest(chat) {
  const view = pane();
  state.high = chat.messages.length;
  state.low = Math.max(0, state.high - SHOWN);
  show(chat, view);
  view.scrollTop = view.scrollHeight;
}

function older(chat, view) {
  const count = Math.min(BATCH, state.low);
  const top = view.scrollTop;
  state.low -= count;
  state.high = Math.min(state.high, state.low + SHOWN);
  state.loading = null;
  show(chat, view);
  view.scrollTop = top + count * ROW;
  comeToFront('older');
}

function scroll() {
  const chat = chatOf(state.open), view = pane();
  if (state.loading !== null) {
    state.loading -= 1;
    if (state.loading <= 0) older(chat, view);
  } else if (view.scrollTop < NEAR && state.low > 0) {
    if (!DATA.loadFrames) return older(chat, view);
    state.loading = DATA.loadFrames;
    view.prepend(make('div', {role: 'progressbar'}, 'Loading'));
  } else if (state.high < chat.messages.length
             && view.scrollTop + view.clientHeight >= view.scrollHeight - 2) {
    newest(chat);
  }
}

// The menu of a chat.
function ask(chat) {
  state.rights += 1;
  if (DATA.menu === 'second' && state.rights < 2) return;
  state.menu = {chat};
  state.moving = DATA.moves;
}

function press(chat, label) {
  fixture.pressed.push(label);
  if (label === 'Mark as unread') chat.marked = true;
  if (label === 'Mark as read') chat.marked = chat.unread = false;
  state.menu = null;
}

function drawMenu() {
  if (state.drawn === state.menu) return;
  const old = document.getElementById('menu');
  if (old) old.remove();
  state.drawn = state.menu;
  if (!state.menu) return;
  const chat = state.menu.chat;
  const mark = chat.unread || chat.marked ? 'Mark as read' : 'Mark as unread';
  const menu = make('div', {role: 'menu', id: 'menu'});
  for (const label of DATA.menu === 'bare' ? ['Mute', 'Hide'] : [mark, 'Mute', 'Hide']) {
    const item = make('div', {role: 'menuitem'}, label);
    item.addEventListener('click', () => press(chat, label));
    menu.append(item);
  }
  document.body.append(menu);
  comeToFront('menu');
}

// A menu that is no chat's, and that Escape does not close here.
function drawOther() {
  if (!DATA.otherMenu || document.getElementById('other')) return;
  const menu = make('div', {role: 'menu', id: 'other'});
  for (const label of ['Mark as unread', 'Mute']) {
    const item = make('div', {role: 'menuitem'}, label);
    item.addEventListener('click', () => fixture.pressed.push('other: ' + label));
    menu.append(item);
  }
  document.body.append(menu);
}

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') state.menu = null;
});

fixture.receive = (id, message) => {
  const chat = chatOf(id);
  chat.messages.push(message);
  chat.unread = true;
};

fixture.mark = (id) => { chatOf(id).marked = true; };

// A second message pane, as of a chat that is shown beside the one that is open.
function drawSide() {
  if (!DATA.sidePane || document.getElementById('side')) return;
  const message = {id: DATA.sidePane, author: 'Ben Sample', text: 'A message at the side.'};
  document.body.append(make('div', {id: 'side'},
    make('div', {'data-tid': 'message-pane-list-viewport'}, drawMessage(message))));
}

function draw() {
  state.frames += 1;
  drawList();
  drawSide();
  drawOther();
  if (state.wanted) open(); else if (state.open) scroll();
  drawMenu();
  requestAnimationFrame(draw);
}
requestAnimationFrame(draw);
</script>
</body></html>
"""
