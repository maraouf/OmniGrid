"""The confirm dialog behind "Update stack": one dialog from the click to the
answer, and nothing is updated unless the operator said yes to all of it."""
from __future__ import annotations

import pathlib
import re

from tests.support import run_page

ROOT = pathlib.Path(__file__).resolve().parents[1]

# A stand-in that answers the way SweetAlert 11 does, including its habit of
# reporting "confirmed" for a dialog closed while `preConfirm` was running.
SWAL = r'''
const shown = [], updates = [];
const button = () => ({disabled: true, focus() { focused = this; }});
const cancel = button(), popup = {offsetHeight: 100, animate() {}};
let focused = null, open = null;
globalThis.Swal = {
  fire: (o) => new Promise((resolve) => { shown.push(o.title); open = {o, resolve, awaiting: false}; }),
  update: (o) => updates.push(o), hideLoading() {}, isVisible: () => !!open,
  getPopup: () => (open ? popup : null), getCancelButton: () => cancel,
};
async function confirm() {
  const d = open;
  d.awaiting = true;
  const v = d.o.preConfirm ? await d.o.preConfirm() : true;
  d.awaiting = false;
  if (v !== false) { d.o.willClose?.(); open = null; d.resolve({isConfirmed: true}); }
}
function escape() {
  const d = open;
  open = null;
  d.o.willClose?.();
  if (!d.awaiting) d.resolve({isConfirmed: false});
}
function deny() {
  const d = open;
  d.o.willClose?.(); open = null; d.resolve({isConfirmed: false, isDenied: true});
}
const tick = (ms = 0) => new Promise(r => setTimeout(r, ms));
let changes = [], delay = 0, only = null, now = 0, most = 0;
const {page, asked} = make({answer: async (url) => {
  if (url.endsWith('/preview')) {
    now++; most = Math.max(most, now); await tick(delay); now--;
    return {checked: true, changes: only && !only.includes(url.split('/')[4]) ? [] : changes};
  }
  return {op_id: 'x'};
}});
page.items = []; page.pollOpsNow = () => {};
const stack = (id) => ({name: 's' + id, stack_id: id, items: []});
const sent = () => asked.filter(a => a.method === 'POST').map(a => a.url);
const CHANGE = [{service: 'web', field: 'image', running: 'a:1', stored: 'a:2'}];
'''


def test_the_check_starts_with_the_click_and_a_clean_one_goes_straight_ahead(tmp_path):
    out = run_page(tmp_path, SWAL + r'''
const job = page.updateStack(stack(1));
await tick();
const early = asked.filter(a => a.url.endsWith('/preview')).length;
await confirm(); await job;
done({early, previews: asked.filter(a => a.url.endsWith('/preview')).length, sent: sent(), shown, updates});
''')
    assert out["early"] == 1 and out["previews"] == 1, "the check waits for Confirm, or runs twice"
    assert out["sent"] == ["/api/update/stack/1"]
    assert len(out["shown"]) == 1 and out["updates"] == []


def test_a_difference_is_asked_about_in_the_same_dialog(tmp_path):
    out = run_page(tmp_path, SWAL + r'''
changes = CHANGE;
const job = page.updateStack(stack(1));
await tick(); await confirm();
const between = {sent: sent(), open: !!open, onCancel: focused === cancel};
await confirm(); await job;
done({between, sent: sent(), shown, updates});
''')
    assert out["between"] == {"sent": [], "open": True, "onCancel": True}
    assert len(out["shown"]) == 1, "a second dialog was opened"
    assert len(out["updates"]) == 1 and "a:2" in out["updates"][0]["html"]
    assert out["sent"] == ["/api/update/stack/1"]


def test_one_service_s_button_asks_what_the_stack_s_button_asks(tmp_path):
    """It redeploys the whole stack, and used to do so without the check."""
    out = run_page(tmp_path, SWAL + r'''
changes = CHANGE;
const item = (o) => ({id: 'x', raw_id: 'x', name: 'n', type: 'service', status: 'update', ...o});
const job = page.itemAction(item({stack: 's1', stack_id: 1}));
await tick(); await confirm();
const between = {sent: sent(), open: !!open};
await confirm(); await job;
const own = page.itemAction(item({id: 'y', raw_id: 'y', type: 'container'}));
await tick(); await confirm(); await own;
done({between, sent: sent(), updates, previews: asked.filter(a => a.url.endsWith('/preview')).length});
''')
    assert out["between"] == {"sent": [], "open": True}
    assert "a:2" in out["updates"][0]["html"] and len(out["updates"]) == 1
    # A container of its own has no stack, so there is nothing to compare.
    assert out["sent"] == ["/api/update/stack/1", "/api/update/container/y"] and out["previews"] == 1


BULK = r'''
const up = (id, o = {}) => ({id: 'i' + id, raw_id: 'i' + id, name: 'n' + id, stack: 's' + id, stack_id: id, ...o});
const own = up(99, {stack: '', stack_id: null});
'''


def test_a_bulk_update_lists_every_stack_that_differs_and_can_leave_them_out(tmp_path):
    out = run_page(tmp_path, SWAL + BULK + r'''
changes = CHANGE; only = ['2', '5']; delay = 5;
const job = page._bulkUpdateItems([1, 2, 3, 4, 5, 6].map(i => up(i)).concat(up(2), own));
await tick(); await confirm();
const between = {sent: sent(), onCancel: focused === cancel, text: updates[0]};
deny(); await job;
done({between, sent: sent(), dialogs: shown.length, most, previews: asked.filter(a => a.url.endsWith('/preview')).length});
''')
    q = out["between"]
    assert q["sent"] == [] and q["onCancel"] is True and out["dialogs"] == 1
    assert ">s2<" in q["text"]["html"] and ">s5<" in q["text"]["html"] and ">s1<" not in q["text"]["html"]
    assert q["text"]["showDenyButton"] is True
    assert out["sent"] == [f"/api/update/stack/{i}" for i in (1, 3, 4, 6)] + ["/api/update/container/i99"]
    assert out["previews"] == 6 and out["most"] <= 4, "one check per stack, a few at a time"


def test_a_bulk_update_goes_ahead_cancels_or_redeploys_all(tmp_path):
    out = run_page(tmp_path, SWAL + BULK + r'''
const r = {};
const run = async (name, ids, act) => {
  const before = sent().length;
  const job = page._bulkUpdateItems(ids.map(i => up(i)));
  await tick(); await confirm(); await act?.(); await job;
  r[name] = sent().length - before;
};
await run('clean', [1, 2]);
changes = CHANGE;
await run('cancelled', [3, 4], escape);
r.skipOffered = !!updates.at(-1).showDenyButton;
await run('all', [5, 6], confirm);
done(r);
''')
    # Every stack differs, so there are no others to update.
    assert out == {"clean": 2, "cancelled": 0, "skipOffered": False, "all": 2}


def test_leaving_while_the_check_runs_updates_nothing(tmp_path):
    out = run_page(tmp_path, SWAL + r'''
delay = 40;
const ended = [], busy = [];
for (const [id, c] of [[1, []], [2, CHANGE]]) {
  changes = c; cancel.disabled = true;
  const job = page.updateStack(stack(id)).then(() => ended.push(id));
  await tick(); const yes = confirm(); await tick(5);
  busy.push(cancel.disabled);
  escape(); await job; await yes; await tick(60);
}
done({ended, busy, sent: sent(), updates, open: !!open});
''')
    assert out["ended"] == [1, 2], "the press never finished, so the next one would be ignored"
    assert out["busy"] == [False, False], "Cancel can't be pressed while the check runs"
    assert out["sent"] == [] and out["updates"] == [] and out["open"] is False


def test_no_notes_is_remembered_and_a_failed_lookup_is_not(tmp_path):
    out = run_page(tmp_path, r'''
let reply;
const {page, asked} = make({answer: () => reply});
page.items = [];
const r = {};
for (const [name, a] of [['none', {ok: false, error: 'no source label on image'}],
                         ['failed', {ok: false, error: 'release-notes lookup failed'}]]) {
  reply = a;
  await page._fetchReleaseNotes(name); await page._fetchReleaseNotes(name);
  r[name] = [asked.filter(q => q.url.endsWith('=' + name)).length, page._releaseNotesBlockHtml(name) === ''];
}
done(r);
''')
    assert out["none"] == [1, True], "the dialog opens with a notes box that is always empty"
    assert out["failed"] == [2, False]


def test_nothing_blurs_the_window_and_late_notes_keep_their_room():
    css = (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8")
    for rule in re.findall(r"[^{}]*swal2[^{}]*\{[^{}]*\}", css):
        assert "backdrop-filter" not in rule, rule
    assert re.search(r"\.release-notes-block--loading,\s*\.release-notes-block--held\s*\{[^}]*\bheight:", css)
    js = (ROOT / "static" / "js" / "app-drawer-charts.js").read_text(encoding="utf-8")
    assert "classList.add('release-notes-block--held')" in js


CHAT = BULK + r'''
page.items = [1, 2, 3].map(i => up(i, {type: 'service', status: 'update', update: true, updatable: true}));
page.updatableAll = () => page.items;
page.persistAiConversation = () => {}; page._scrollAiSidebarToBottom = () => {};
const say = async (id, item) => {
  const action = page._actionDescriptorById(id);
  page.aiConversation.push({role: 'assistant', action_id: id, action_label: action.label, action_item: item || ''});
  await page._runCommandPaletteAction(action, {surface: 'sidebar', actionItem: item || ''});
  const at = page.aiConversation.length - 1, turn = page.aiConversation[at];
  const waits = !!turn.pending_confirm;
  if (waits) await page.confirmInlineAction(at);
  return {at, turn, waits};
};
const state = (t) => ({asks: t.ask ? t.ask.title || 'checking' : null, ran: !!t.action_ran, cancelled: !!t.cancelled});
'''


def test_the_chat_asks_on_its_own_turn_before_an_update_that_changes_what_runs(tmp_path):
    out = run_page(tmp_path, SWAL + CHAT + r'''
changes = CHANGE; delay = 5;
const r = {};
for (const answer of ['no', 'yes']) {
  const {at, turn, waits} = await say('update_stack', 's1');
  const first = state(turn);
  await tick(20);
  r[answer] = {waits, first, asked: state(turn), html: turn.ask.html, before: sent().length};
  page.answerInlineAsk(at, answer); await tick(5);
  r[answer].after = [state(turn), sent().length];
}
changes = [];
const clean = await say('update_stack', 's2'); await tick(20);
done({r, clean: state(clean.turn), sent: sent(), popups: shown.length});
''')
    for answer in ("no", "yes"):
        q = out["r"][answer]
        assert q["waits"] is True and q["first"]["asks"] == "checking"
        assert q["asked"] == {"asks": "dialogs.stack_drift_title", "ran": False, "cancelled": False}
        assert "a:2" in q["html"] and q["before"] == 0, "the update was sent before the answer"
    assert out["r"]["no"]["after"] == [{"asks": None, "ran": False, "cancelled": True}, 0]
    assert out["r"]["yes"]["after"] == [{"asks": None, "ran": True, "cancelled": False}, 1]
    assert out["clean"] == {"asks": None, "ran": True, "cancelled": False}
    assert out["sent"] == ["/api/update/stack/1", "/api/update/stack/2"] and out["popups"] == 0


def test_the_chat_can_leave_out_the_stacks_that_differ_and_asks_in_autonomous_mode_too(tmp_path):
    out = run_page(tmp_path, SWAL + CHAT + r'''
changes = CHANGE; only = ['2'];
page.aiSidebarMode = 'autonomous';
const {at, turn, waits} = await say('update_all_updatable'); await tick(20);
const asked1 = {...state(turn), skip: !!turn.ask.skipText, sent: sent()};
page.answerInlineAsk(at, 'skip'); await tick(5);
done({waits, asked1, end: state(turn), sent: sent(), popups: shown.length});
''')
    assert out["waits"] is False
    assert out["asked1"] == {"asks": 'dialogs.stack_drift_bulk_title {"count":1,"total":3}', "ran": False,
                             "cancelled": False, "skip": True, "sent": []}
    assert out["sent"] == ["/api/update/stack/1", "/api/update/stack/3"]
    assert out["end"]["ran"] is True and out["popups"] == 0


def test_the_page_never_answers_the_chat_s_question_itself():
    """Alpine calls a function that an expression returns: `x-show="turn.ask.answer"`
    answered "no" the moment the question appeared."""
    page = (ROOT / "static/index.html").read_text(encoding="utf-8")
    assert "turn.ask.checking" in page
    assert not re.findall(r'(?:x-[\w-]+|[:@][\w-]+)="[^"]*turn\.ask\.(?:answer|onSkip)\b[^"]*"', page)
