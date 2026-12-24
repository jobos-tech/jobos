"""The scripts the reader runs in a page of Teams on the web.

Each script is the source of one JavaScript function of one argument. The reader's browser
calls it in the page with the argument as a JSON value and gives back its JSON result, so
that no value from outside ever becomes part of a script.

The scripts go by the marks the application puts on its page for other programs: roles,
`data-` attributes, and element ids that carry a conversation's or a message's id. Each
script says below which ones it needs. No script uses a class name: class names are products
of the application's build and change with it.

No script types, sends or changes a setting. `OPEN` clicks a chat's title in the list, which
is how a chat comes to be read, and never a button, a link or another control of the row.
`MARK_ITEM` only finds the menu item that the reader then asks its browser to click.
"""

from __future__ import annotations

MARK_UNREAD = "Mark as unread"
"""The label of the menu item that marks a chat unread, as the application writes it in its
default language (language code `en`). In any other language the reader finds no such item,
closes the menu and reports the mark as lost."""

ROW_SELECTOR = '[role=treeitem][data-item-type=chat][data-fui-tree-item-value$="|%s"]'
"""The selector of a chat's row in the list, with the conversation's id in the place of
`%s`. An id comes from the page, so it is checked before it is put here."""

MARKED_ITEM = "[role=menuitem][data-jobos-mark]"
"""The selector of the menu item that `MARK_ITEM` has tagged."""

MESSAGE_ID = "[1-9][0-9]{12}"
"""The pattern of a message's id: the time the service received the message, in
milliseconds, which is 13 digits and begins with no zero. The scripts and the reader go by
this one pattern, so that they cannot disagree about which row is a message."""

# Whether a text is the id of a message, and nothing else beside it.
_IS_MESSAGE = r"""
  const isMessage = (mid) => /^""" + MESSAGE_ID + r"""$/.test(mid || '');
"""

# The id of the newest message that a message pane holds, and '' where it holds none or
# there is no pane.
_NEWEST = _IS_MESSAGE + r"""
  const newestIn = (pane) => {
    let newest = '';
    for (const row of pane ? pane.querySelectorAll('[data-tid=chat-pane-message]') : []) {
      const mid = row.dataset.mid || '';
      if (isMessage(mid) && (!newest || Number(mid) > Number(newest))) newest = mid;
    }
    return newest;
  };
"""

# A chat's row in the list is a tree item of the type `chat` whose value ends with a bar
# and the conversation's id.
_ROW_OF = r"""
  const rowOf = (id) => [...document.querySelectorAll('[role=treeitem][data-item-type=chat]')]
    .find((row) => (row.getAttribute('data-fui-tree-item-value') || '').endsWith('|' + id));
"""

# The element that draws a row's title is the one around the first text of the row that is
# not part of a picture: the picture of a person or a group can show initials, which are
# text as well.
_TITLE_OF = r"""
  const titleOf = (row) => {
    const texts = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
    for (let text = texts.nextNode(); text; text = texts.nextNode()) {
      const around = text.parentElement;
      if (text.data.trim() && around && !around.closest('[role=img], svg')) return around;
    }
    return null;
  };
"""

# Whether an element stands in a control of its row, the element itself included: a button,
# a link that leads somewhere, a field of a form, an element with the role of a button, a
# link, a menu item, a checkbox or a switch, or anything that can be edited. A click there
# does whatever the control does, which need not be to open the chat.
_IN_CONTROL = r"""
  const inControl = (element, row) => {
    const controls = 'button, a[href], input, textarea, select, [role=button], [role=link], '
      + '[role=menuitem], [role=checkbox], [role=switch]';
    for (let around = element; around && around !== row; around = around.parentElement) {
      if (around.isContentEditable || around.matches(controls)) return true;
    }
    return false;
  };
"""

# The list has no attribute for "unread". It draws the title of an unread chat bold, and
# bold is a font weight of 600 or more.
_BOLD = r"""
  const bold = (element) =>
    !!element && (parseInt(getComputedStyle(element).fontWeight, 10) || 400) >= 600;
"""

# A text is cut to a number of characters. A character outside the basic plane, as most
# emoji are, is a pair of two, and a cut between the two would leave a half that cannot be
# stored: such a cut is made one character earlier.
_CUT = r"""
  const cut = (text, most) => {
    const last = text.charCodeAt(most - 1);
    return text.slice(0, last >= 0xD800 && last <= 0xDBFF ? most - 1 : most);
  };
"""

# The chat list as the page shows it now, and what tells a page of the application from any
# other page: whether it is shown, its title and its host.
#
# A row is `[role=treeitem][data-item-type=chat]`. Its id is what follows the last bar of
# its `data-fui-tree-item-value`, its section the `data-item-type` of the tree item around
# it (`custom-folder` is a folder the person made), and its index its place among all rows.
#
# Only the rows the application has put on the page are read. A list so long that the
# application leaves part of it out until one scrolls is read as far as it is there.
LIST = r"""() => {""" + _TITLE_OF + _BOLD + _CUT + r"""
  const rows = [...document.querySelectorAll('[role=treeitem][data-item-type=chat]')];
  return {
    visibility: document.visibilityState,
    title: cut(document.title, 120),
    host: location.host,
    rows: rows.map((row, index) => {
      const title = titleOf(row);
      const section = row.parentElement && row.parentElement.closest('[role=treeitem]');
      return {
        id: (row.getAttribute('data-fui-tree-item-value') || '').split('|').pop(),
        title: cut(title ? (title.innerText || '').trim().split('\n')[0] : '', 120),
        section: (section && section.getAttribute('data-item-type')) || '',
        index,
        unread: bold(title),
      };
    }),
  };
}"""

# Open the chat of one conversation by a click on its title in the list, made by the script
# and not by a pointer, and say what was found: `{answer, unread, newest}`.
#
# `answer` is `clicked`; `open` when the chat is open already, which is when an element with
# the id `chat-header-<conversation>` exists; `absent` when the list has no such row;
# `shown` when the page does not say that it is hidden; and `unsure` when the title stands
# in a control of the row. Opening a chat in a tab the person sees marks the chat read, and
# a click on a control does what the control does, so nothing is clicked in either case. A
# row without any title text is clicked as a row.
#
# `unread` says whether the row was drawn unread, and `newest` is the id of the newest
# message in the message pane, or '': both as they were before the click, so that the
# reader can tell afterward what the click has changed.
OPEN = r"""(id) => {""" + _ROW_OF + _TITLE_OF + _BOLD + _NEWEST + _IN_CONTROL + r"""
  const row = rowOf(id);
  const title = row ? titleOf(row) : null;
  const pane = document.querySelector('[data-tid=message-pane-list-viewport]');
  const found = (answer) => ({answer, unread: bold(title), newest: newestIn(pane)});
  if (document.visibilityState !== 'hidden') return found('shown');
  if (!row) return found('absent');
  if (document.getElementById('chat-header-' + id)) return found('open');
  if (title && inControl(title, row)) return found('unsure');
  const seen = found('clicked');
  (title || row).click();
  return seen;
}"""

# Whether the chat of one conversation is open and has finished loading: `open` says that
# the header carries the conversation's id, `pane` that the message pane
# (`[data-tid=message-pane-list-viewport]`) is there, and `busy` how many busy marks
# (`[role=progressbar]`) the pane shows, or -1 without a pane. `newest` is the id of the
# newest message in the pane, or '': the header takes a conversation's id before the pane
# has changed, and by the newest message the reader sees that it has.
STATE = r"""(id) => {""" + _NEWEST + r"""
  const pane = document.querySelector('[data-tid=message-pane-list-viewport]');
  return {
    open: !!document.getElementById('chat-header-' + id),
    pane: !!pane,
    busy: pane ? pane.querySelectorAll('[role=progressbar]').length : -1,
    newest: newestIn(pane),
  };
}"""

# Scroll the message pane to its end, where the newest messages are. `none` without a pane.
BOTTOM = r"""() => {
  const pane = document.querySelector('[data-tid=message-pane-list-viewport]');
  if (!pane) return 'none';
  pane.scrollTop = pane.scrollHeight;
  return 'ok';
}"""

# Scroll the message pane up by 85 hundredths of its height, so that the application loads
# older messages. `top` says that the pane stood at its top already, `none` that there is
# no pane.
UP = r"""() => {
  const pane = document.querySelector('[data-tid=message-pane-list-viewport]');
  if (!pane) return 'none';
  const before = pane.scrollTop;
  pane.scrollTop = Math.max(0, before - Math.round(pane.clientHeight * 0.85));
  return before <= 0 ? 'top' : 'ok';
}"""

# The messages of the open chat that are on the page now and newer than the message
# `after` (all of them where `after` is empty), the chat's title (`[data-tid=chat-title]`),
# and `oldest`, the id of the oldest message on the page whether it is given or not: by it
# the reader sees whether what it has read reaches back to what is known already.
#
# A message is `[data-tid=chat-pane-message]` with a `data-mid` of the pattern `MESSAGE_ID`,
# which is the time the service received it, in milliseconds. A message that is still being
# sent shows a longer number of the sender's own until then, and a line that is no message
# shows none: neither is read. The words are the text of `content-<id>`, the author that of
# `author-<id>`, and the files the lines of `attachments-<id>`.
#
# A quoted message (`[data-tid=quoted-reply-card]`) is taken out of the words and given
# apart; the preview of a link (`[data-tid=url-preview]`) is taken out and dropped. A file's
# card (`[role=group][aria-label]`) that shows a picture and no name adds its label to the
# files, after the lines that are shown, which stay as they are: a later change of them is
# how an edited message is known. Pictures in the words (`img` whose `itemtype` names an
# `AMSImage`) are counted.
#
# Instead of messages the answer is `{error: 'wrong_chat'}` while the header does not carry
# the conversation's id, and `{error: 'no_pane'}` without a message pane.
MESSAGES = r"""({id, after}) => {""" + _CUT + _IS_MESSAGE + r"""
  if (!document.getElementById('chat-header-' + id)) return {error: 'wrong_chat'};
  if (!document.querySelector('[data-tid=message-pane-list-viewport]')) {
    return {error: 'no_pane'};
  }
  const shown = (element) => (element && element.innerText) || '';
  const floor = isMessage(after) ? Number(after) : 0;
  const rows = [];
  let oldest = '';
  for (const row of document.querySelectorAll('[data-tid=chat-pane-message]')) {
    const mid = row.dataset.mid || '';
    if (!isMessage(mid)) continue;
    if (!oldest || Number(mid) < Number(oldest)) oldest = mid;
    if (Number(mid) <= floor) continue;
    const body = document.getElementById('content-' + mid);
    let words = shown(body), quote = '';
    const quoted = body && body.querySelector('[data-tid=quoted-reply-card]');
    if (quoted) {
      quote = cut(shown(quoted).trim(), 600);
      if (shown(quoted)) words = words.replace(shown(quoted), '');
    }
    for (const preview of body ? body.querySelectorAll('[data-tid=url-preview]') : []) {
      if (shown(preview)) words = words.replace(shown(preview), '');
    }
    const cards = document.getElementById('attachments-' + mid);
    const files = shown(cards).split('\n').map((line) => line.trim()).filter(Boolean);
    for (const card of cards ? cards.querySelectorAll('[role=group][aria-label]') : []) {
      const name = card.getAttribute('aria-label').trim();
      if (name && !files.includes(name)) files.push(name);
    }
    rows.push({
      id: mid,
      author: shown(document.getElementById('author-' + mid)).trim(),
      text: cut(words.trim(), 6000),
      quote,
      files: files.slice(0, 10),
      images: body ? body.querySelectorAll('img[itemtype*="AMSImage"]').length : 0,
    });
  }
  const title = shown(document.querySelector('[data-tid=chat-title]')).trim();
  return {title: cut(title, 120), oldest, rows};
}"""

# The row of one conversation in the list: whether it is drawn unread, and whether a menu
# (`[role=menu]`) is open anywhere on the page. Null where the list has no such row.
ROW = r"""(id) => {""" + _ROW_OF + _TITLE_OF + _BOLD + r"""
  const row = rowOf(id);
  if (!row) return null;
  return {unread: bold(titleOf(row)), menu: !!document.querySelector('[role=menu]')};
}"""

# Tag the one item (`[role=menuitem]`) of the open menu whose text is the label given, with
# case and the space around it set aside, so that a click can be aimed at it and at nothing
# else (`MARKED_ITEM`). The answer is `tagged`; `none` while the page shows no menu item at
# all; and `absent` when no item, or more than one, has the label. A tag of an earlier call
# is taken away first.
MARK_ITEM = r"""(label) => {
  for (const item of document.querySelectorAll('[data-jobos-mark]')) {
    item.removeAttribute('data-jobos-mark');
  }
  const items = [...document.querySelectorAll('[role=menuitem]')];
  if (!items.length) return 'none';
  const wanted = String(label).trim().toLowerCase();
  const found = items.filter(
    (item) => (item.innerText || item.textContent || '').trim().toLowerCase() === wanted);
  if (found.length !== 1) return 'absent';
  found[0].setAttribute('data-jobos-mark', '');
  return 'tagged';
}"""
