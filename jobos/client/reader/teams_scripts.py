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
`MARK_ITEM` only finds the menu item that the reader then asks its browser to click. The
scripts that click or scroll do neither in a page that does not say that it is hidden: the
person is in that tab then.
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

# The message pane, `[data-tid=message-pane-list-viewport]`, taken only where the page
# holds exactly one: `pane` is null without one and with several. Which of two panes shows
# the chat that the header names cannot be told, and a message read from the wrong one
# would be given as that chat's.
_PANE = r"""
  const panes = document.querySelectorAll('[data-tid=message-pane-list-viewport]');
  const pane = panes.length === 1 ? panes[0] : null;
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

# What a look at the page gives, and `otherwise` where it fails. It is for what a message can
# do without: a mark of another build than the one that is expected costs what the mark would
# have said, and never the message.
_QUIETLY = r"""
  const quietly = (look, otherwise) => {
    try { return look(); } catch (fault) { return otherwise; }
  };
"""

# The names that the page marks as mentioned in the words of a message, as they are shown,
# each once and 20 at the most. A mark is expected to be an element whose `itemtype` holds
# `Mention`, as that of a picture holds `AMSImage`, with the name as its text. No such mark
# was seen on the page of a real account yet. One in a quoted message or in the preview of a
# link stands in words that are not the message's own. A name is cut to 120 characters, as a
# chat's title is.
_MENTIONS = r"""
  const mentionsIn = (body) => {
    const names = new Set();
    for (const mark of body ? body.querySelectorAll('[itemtype*="Mention"]') : []) {
      if (mark.closest('[data-tid=quoted-reply-card], [data-tid=url-preview]')) continue;
      const name = cut((mark.innerText || '').trim(), 120);
      if (name) names.add(name);
    }
    return [...names].slice(0, 20);
  };
"""

# The id of the one message of the pane that was deleted, or '' where the page does not tell.
# What the application leaves in the place of a deleted message was not seen on the page of a
# real account yet. It is expected to be a row that keeps its id and shows nothing in the
# elements of its words and its files: no text, no file's card and no `img`, which can be an
# emoji as well as a picture that was sent.
#
# A page that is still drawing has such rows as well. So nothing is said while the pane shows
# a busy mark, nor unless every other message of it shows something and there is another one.
# Where two rows are without anything, neither is said to be deleted.
_GONE = r"""
  const goneIn = (pane, mids) => {
    if (pane.querySelector('[role=progressbar]')) return '';
    const empty = mids.filter((mid) => {
      const parts = pane.querySelectorAll(
        '[id="content-' + mid + '"], [id="attachments-' + mid + '"]');
      return ![...parts].some((part) => (part.innerText || '').trim()
        || part.querySelector('img, [role=group][aria-label]'));
    });
    return empty.length === 1 && mids.length > 1 ? empty[0] : '';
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
OPEN = r"""(id) => {""" + _ROW_OF + _TITLE_OF + _BOLD + _NEWEST + _IN_CONTROL + _PANE + r"""
  const row = rowOf(id);
  const title = row ? titleOf(row) : null;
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
# the header carries the conversation's id, `panes` how many message panes the page holds,
# `pane` that it holds exactly one, and `busy` how many busy marks (`[role=progressbar]`)
# that pane shows, or -1 without it. `newest` is the id of the newest message in the pane,
# or '': the header takes a conversation's id before the pane has changed, and by the
# newest message the reader sees that it has.
STATE = r"""(id) => {""" + _NEWEST + _PANE + r"""
  return {
    open: !!document.getElementById('chat-header-' + id),
    panes: panes.length,
    pane: !!pane,
    busy: pane ? pane.querySelectorAll('[role=progressbar]').length : -1,
    newest: newestIn(pane),
  };
}"""

# Whether the page says that it is hidden. The reader asks this before every click and
# every key that it makes through its browser. The script does nothing else.
HIDDEN = r"""() => document.visibilityState === 'hidden'"""

# Scroll the message pane to its end, where the newest messages are. `shown`, and nothing
# is scrolled, where the page does not say that it is hidden; `none` where the page does
# not hold exactly one pane.
BOTTOM = r"""() => {""" + _PANE + r"""
  if (document.visibilityState !== 'hidden') return 'shown';
  if (!pane) return 'none';
  pane.scrollTop = pane.scrollHeight;
  return 'ok';
}"""

# Scroll the message pane up by 85 hundredths of its height, so that the application loads
# older messages. `top` says that the pane stood at its top already, `shown` that the page
# does not say that it is hidden, in which case nothing is scrolled, and `none` that the
# page does not hold exactly one pane.
UP = r"""() => {""" + _PANE + r"""
  if (document.visibilityState !== 'hidden') return 'shown';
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
# Of the messages on the page that are not newer than `after`, the newest `overlap` are
# given as well. Whoever holds them already sees by them that a message was edited, or
# gets the words of one that was read before the page had drawn them. Anything but a
# count above zero gives none of them.
#
# A message is `[data-tid=chat-pane-message]` with a `data-mid` of the pattern `MESSAGE_ID`,
# which is the time the service received it, in milliseconds. A message that is still being
# sent shows a longer number of the sender's own until then, and a line that is no message
# shows none: neither is read. The words are the text of `content-<id>`, the author that of
# `author-<id>`, and the files the lines of `attachments-<id>`. The rows and these three
# are looked up inside the pane and not on the whole page, which can show a message a
# second time elsewhere, under the same ids.
#
# A quoted message (`[data-tid=quoted-reply-card]`) is taken out of the words and given
# apart; the preview of a link (`[data-tid=url-preview]`) is taken out and dropped. A file's
# card (`[role=group][aria-label]`) that shows a picture and no name adds its label to the
# files, after the lines that are shown, which stay as they are: a later change of them is
# how an edited message is known. Pictures in the words (`img` whose `itemtype` names an
# `AMSImage`) are counted. The names that a message mentions are its `mentions`, and a
# message that was deleted has `gone`, which is true, and no author, whatever its row shows.
# Both keys are left out where there is nothing to say.
#
# Instead of messages the answer is `{error: 'wrong_chat'}` while the header does not carry
# the conversation's id, `{error: 'no_pane'}` without a message pane, and
# `{error: 'panes'}` with more than one.
MESSAGES = r"""({id, after, overlap}) => {""" + (
    _CUT + _IS_MESSAGE + _PANE + _QUIETLY + _MENTIONS + _GONE) + r"""
  if (!document.getElementById('chat-header-' + id)) return {error: 'wrong_chat'};
  if (!panes.length) return {error: 'no_pane'};
  if (!pane) return {error: 'panes'};
  const shown = (element) => (element && element.innerText) || '';
  // An id of 13 digits needs no escaping in a selector.
  const inPane = (prefix, mid) => pane.querySelector('[id="' + prefix + mid + '"]');
  const floor = isMessage(after) ? Number(after) : 0;
  const count = Number.isInteger(overlap) && overlap > 0 ? overlap : 0;
  const mids = [...pane.querySelectorAll('[data-tid=chat-pane-message]')]
    .map((row) => row.dataset.mid || '').filter(isMessage);
  const held = mids.filter((mid) => Number(mid) <= floor)
    .sort((one, other) => Number(one) - Number(other));
  const again = new Set(held.slice(Math.max(0, held.length - count)));
  const gone = quietly(() => goneIn(pane, mids), '');
  const rows = [];
  let oldest = '';
  for (const mid of mids) {
    if (!oldest || Number(mid) < Number(oldest)) oldest = mid;
    if (Number(mid) <= floor && !again.has(mid)) continue;
    const body = inPane('content-', mid);
    let words = shown(body), quote = '';
    const quoted = body && body.querySelector('[data-tid=quoted-reply-card]');
    if (quoted) {
      quote = cut(shown(quoted).trim(), 600);
      if (shown(quoted)) words = words.replace(shown(quoted), '');
    }
    for (const preview of body ? body.querySelectorAll('[data-tid=url-preview]') : []) {
      if (shown(preview)) words = words.replace(shown(preview), '');
    }
    const cards = inPane('attachments-', mid);
    const files = shown(cards).split('\n').map((line) => line.trim()).filter(Boolean);
    for (const card of cards ? cards.querySelectorAll('[role=group][aria-label]') : []) {
      const name = card.getAttribute('aria-label').trim();
      if (name && !files.includes(name)) files.push(name);
    }
    const mentions = quietly(() => mentionsIn(body), []);
    rows.push({
      id: mid,
      author: shown(inPane('author-', mid)).trim(),
      text: cut(words.trim(), 6000),
      quote,
      files: files.slice(0, 10),
      images: body ? body.querySelectorAll('img[itemtype*="AMSImage"]').length : 0,
      ...(mentions.length ? {mentions} : {}),
      ...(mid === gone ? {author: '', gone: true} : {}),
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

# The place of one conversation's row in the list: the left, top, width and height of its
# box on the page, in whole pixels, and null where the list has no such row. The reader
# takes it before the right click on the row and again when the menu's item is found. A
# list that has moved in between may have opened another chat's menu.
PLACE = r"""(id) => {""" + _ROW_OF + r"""
  const row = rowOf(id);
  if (!row) return null;
  const box = row.getBoundingClientRect();
  const [left, top, width, height] = [box.left, box.top, box.width, box.height].map(Math.round);
  return {left, top, width, height};
}"""

# Tag the one item (`[role=menuitem]`) of the open menu (`[role=menu]`) whose text is the
# label given, with case and the space around it set aside, so that a click can be aimed at
# it and at nothing else (`MARKED_ITEM`). The item is looked for inside the menu, and only
# where the page shows exactly one menu: with two, nothing says which is the chat's. The
# answer is `tagged`; `none` while no menu is open or the open one has no item yet; and
# `absent` when no item of the menu, or more than one, has the label, or the page shows
# more than one menu. A tag of an earlier call is taken away first.
MARK_ITEM = r"""(label) => {
  for (const item of document.querySelectorAll('[data-jobos-mark]')) {
    item.removeAttribute('data-jobos-mark');
  }
  const menus = document.querySelectorAll('[role=menu]');
  if (menus.length > 1) return 'absent';
  const items = menus.length ? [...menus[0].querySelectorAll('[role=menuitem]')] : [];
  if (!items.length) return 'none';
  const wanted = String(label).trim().toLowerCase();
  const found = items.filter(
    (item) => (item.innerText || item.textContent || '').trim().toLowerCase() === wanted);
  if (found.length !== 1) return 'absent';
  found[0].setAttribute('data-jobos-mark', '');
  return 'tagged';
}"""
