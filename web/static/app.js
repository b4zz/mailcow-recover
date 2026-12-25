"use strict";
// Recover's pages. Text from mail is only ever put in as text, never as HTML.
let me, view, timer;
const $main = () => document.querySelector("main");
const fill = (...kids) => $main().replaceChildren(...kids.filter(Boolean));

async function api(order, args = {}) {
  const r = await fetch("/recover/api/" + order, {method: "POST", headers: {"Content-Type": "application/json", "X-Recover": "1"}, body: JSON.stringify(args)});
  if (r.status === 401) { location.reload(); throw new Oops("signin"); }
  let a;
  try { a = await r.json(); } catch { throw new Oops("down"); }
  if (a.error) throw new Oops(a.error);
  return a.ok;
}
class Oops extends Error { constructor(code) { super(code); this.code = code; } }
const said = (e) => e instanceof Oops ? tr(ERRORS[e.code] || ERRORS.failed) : tr(ERRORS.down);

const day = (t) => new Date(t * 1000).toLocaleDateString(lang, {day: "numeric", month: "long", ...(new Date(t * 1000).getFullYear() === new Date().getFullYear() ? {} : {year: "numeric"})});
const hour = (t) => new Date(t * 1000).toLocaleTimeString(lang, {hour: "numeric", minute: "2-digit"});
const when = (t) => {
  const d = new Date(t * 1000), midnight = new Date(); midnight.setHours(0, 0, 0, 0);
  return d >= midnight ? tr("today") + ", " + hour(t) : d >= midnight - 864e5 ? tr("yesterday") + ", " + hour(t) : day(t);
};
const exact = (t) => { const w = when(t); return w === day(t) ? w + ", " + hour(t) : w; };      // always with the time
const num = (n) => Number(n).toLocaleString(lang);
const size = (b) => { const u = ["KB", "MB", "GB", "TB"]; let i = 0, v = Math.max(b, 0) / 1000; while (v >= 999.5 && i < 3) { v /= 1000; i++; } return num(v < 10 && i ? Math.round(v * 10) / 10 : Math.ceil(v)) + " " + u[i]; };
const span = (s) => s < 90 ? tr("{n} seconds", {n: Math.max(0, Math.round(s))}) : s < 5400 ? tr("{n} min", {n: Math.round(s / 60)}) : s < 172800 ? tr("{n} h", {n: Math.round(s / 3600)}) : tr("{n} days", {n: Math.round(s / 86400)});
const ago = (t) => t ? tr("{t} ago", {t: span(Date.now() / 1000 - t)}) : tr("never");
const mails = (n) => n === 1 ? tr("1 email") : tr("{n} emails", {n: num(n)});
const folder = (f) => tr({INBOX: "Inbox", Sent: "Sent", Trash: "Trash", Junk: "Junk", Drafts: "Drafts", Archive: "Archive"}[f] || "") || f;
// "Inbox and Sent"; with many folders only how many.
const places = (folders) => {
  const all = Object.keys(folders || {}).map(folder);
  return all.length > 3 ? tr("{n} folders", {n: all.length}) : new Intl.ListFormat(lang).format(all);
};
const backTo = (o) => tr(places(o.folders) ? "{x} restored to {where}." : "{x} restored.", {x: mails(o.count), where: places(o.folders)});
// What became of the email that lists the restored mail.
const told = (o) => o.told === false ? " " + tr("The email about it could not be delivered.") : "";
const note = (text, bad) => h("div", {class: "note" + (bad ? " alert" : ""), role: bad ? "alert" : "status"}, h("div", {}, text));

async function busy(button, work) {
  if (button) button.disabled = true;
  try { return await work(); } finally { if (button) button.disabled = false; }
}
async function follow(answer) {
  // Waits for a restore that runs on the server.
  for (let wait = 300; ; wait = Math.min(wait * 1.5, 3000)) {
    await new Promise((r) => setTimeout(r, wait));
    const o = await api("op", {op: answer.op});
    if (o.state === "done") return o;
    if (o.state === "failed") throw new Oops(o.error);
  }
}

// ------------------------------------------------------------ groups in a long list

const PLAIN = 30, STEP = 25, PICK_MAX = 2000, SOON = 3 * 86400;      // shorter lists stay as they are; emails shown at a time; restored at once
// Everybody has an address there, so the same domain does not mean the same organisation.
const SHARED = /^(gmail|googlemail|outlook|hotmail|live|msn|yahoo|ymail|icloud|me|mac|aol|gmx|web|mail|proton|protonmail|pm|t-online|freenet|yandex|zoho|fastmail)\.[a-z.]{2,6}$/;
const address = (m) => ((m.sender || "").match(/<([^<>]*)>\s*$/)?.[1] || m.sender || "").trim().toLowerCase();
const person = (m) => (m.sender || "").replace(/\s*<[^<>]*>\s*$/, "").replace(/^"(.*)"$/, "$1").trim() || address(m) || tr("unknown sender");
const domain = (a) => a.includes("@") ? a.slice(a.lastIndexOf("@") + 1) : "";
const month = (t, year) => new Date(t * 1000).toLocaleDateString(lang, {month: "long", ...(year ? {year: "numeric"} : {})});
const capital = (t) => t.charAt(0).toLocaleUpperCase(lang) + t.slice(1);
// [{key, name, list}] in the order in which the keys first turn up.
function gather(list, key, name) {
  const out = new Map();
  for (const m of list) { const k = key(m); out.has(k) ? out.get(k).list.push(m) : out.set(k, {key: String(k), list: [m]}); }
  return [...out.values()].map((g) => ({...g, name: name(g.list, g.key)}));
}
const newest = (list, by = "received") => [...list].sort((a, b) => b[by] - a[by]);
const biggest = (groups) => groups.sort((a, b) => b.list.length - a.list.length || a.name.localeCompare(b.name, lang));

function bySender(list, ownDomain) {
  list = newest(list);
  const people = new Map();
  for (const m of list) { const a = address(m), d = domain(a); people.has(d) ? people.get(d).add(a) : people.set(d, new Set([a])); }
  const together = (a) => { const d = domain(a); return d && d !== ownDomain && !SHARED.test(d) && people.get(d).size > 1; };
  const groups = biggest(gather(list, (m) => together(address(m)) ? "@" + domain(address(m)) : address(m), (l, k) => k.startsWith("@") ? k.slice(1) : person(l[0])));
  for (const g of groups) { g.mixed = g.key.startsWith("@"); g.more = g.mixed ? tr("{n} senders", {n: num(people.get(g.name).size)}) : g.name === g.key ? "" : g.key; }
  // Many small ones would be a long list again.
  let keep = groups.filter((g) => g.list.length > 2).length;
  keep = Math.min(20, Math.max(keep, Math.min(5, groups.length)));
  if (groups.length - keep < 3) return groups;
  const rest = groups.slice(keep), all = newest(rest.flatMap((g) => g.list));
  return [...groups.slice(0, keep), {key: "rest", name: tr("{n} other senders", {n: num(rest.length)}), mixed: true, list: all}];
}
function byReceived(list) {
  const now = Date.now() / 1000, year = new Date().getFullYear(), y = (m) => new Date(m.received * 1000).getFullYear();
  const months = (l, inYear) => gather(l, (m) => "m" + y(m) + "-" + new Date(m.received * 1000).getMonth(), (x) => capital(month(x[0].received, inYear)));
  list = newest(list);
  const week = list.filter((m) => m.received > now - 7 * 86400), older = list.filter((m) => m.received <= now - 7 * 86400);
  let years = gather(older.filter((m) => y(m) < year), (m) => "y" + y(m), (l) => String(y(l[0]))).map((g) => ({...g, mixed: true, ...(g.list.length > STEP ? {parts: months(g.list, false)} : {})}));
  if (years.length > 7) {
    const rest = years.slice(5);
    years = [...years.slice(0, 5), {key: "early", name: tr("{year} and earlier", {year: rest[0].name}), list: rest.flatMap((g) => g.list), parts: rest.map(({parts, ...g}) => g)}];
  }
  return [...(week.length ? [{key: "week", name: tr("The last 7 days"), list: week}] : []), ...months(older.filter((m) => y(m) >= year), false), ...years].map((g) => ({...g, mixed: true}));
}
function byDeleted(list) {
  list = newest(list, "deleted");
  let last = Infinity, first = 0;
  // What went within ten minutes went together.
  const times = gather(list, (m) => { if (last - m.deleted > 600) first = m.deleted; last = m.deleted; return "t" + first; }, (l) => capital(exact(l[0].deleted)));
  const days = () => gather(list, (m) => "d" + new Date(m.deleted * 1000).toDateString(), (l) => capital(day(l[0].deleted)));
  const months = () => gather(list, (m) => "m" + month(m.deleted, true), (l) => capital(month(l[0].deleted, true)));
  return [() => times, days, months].map((f) => f()).find((g, i) => g.length <= 20 || i === 2).map((g) => ({...g, mixed: true}));
}
const byFolder = (list) => biggest(gather(newest(list), (m) => m.folder, (l) => folder(l[0].folder))).map((g) => ({...g, mixed: true}));
const SORTS = {
  deleted: (l) => newest(l, "deleted"), received: (l) => newest(l), size: (l) => newest(l, "size"),
  sender: (l) => [...l].sort((a, b) => person(a).localeCompare(person(b), lang) || b.received - a.received),
};
// Senders when ten of them make up half of the list, else the time: every email has one.
function best(list) {
  const counts = [...gather(list, address, () => "")].map((g) => g.list.length).sort((a, b) => b - a);
  return counts.slice(0, 10).reduce((a, b) => a + b, 0) >= list.length / 2 && counts.length > 1 ? "sender" : "received";
}

// ------------------------------------------------------------ one mailbox

const GROUPINGS = [["sender", "Sender"], ["received", "Received"], ["deleted", "Deleted"], ["folder", "Folder"], ["none", "No groups"]];
const ORDERS = [["deleted", "Last deleted first"], ["received", "Newest first"], ["size", "Largest first"], ["sender", "Sender, A to Z"]];

function mailbox(box) {
  const own = !box, s = {source: "recent", q: "", list: [], total: 0, more: false, on: new Set(), open: null, text: {}, loading: true, said: null, turn: 0,
    group: null, sort: "deleted", period: "", folder: "", large: false, turned: new Set(), shown: {}};
  try { s.group = GROUPINGS.some(([k]) => k === localStorage.getItem("recover-group")) ? localStorage.getItem("recover-group") : null; } catch {}
  const mine = domain(own ? me.user : box);
  const who = own ? {} : {mailbox: box};
  const listBox = h("section", {class: "card", "aria-label": tr("Deleted emails")}), notes = h("div", {hidden: true}), warn = h("div", {hidden: true}), bar = h("div", {class: "bar", hidden: true});
  const tools = h("div", {class: "row sieve", hidden: true});
  const inPeriod = (m) => !s.period || (s.period.startsWith("y") ? new Date(m.received * 1000).getFullYear() === Number(s.period.slice(1)) : m.received > Date.now() / 1000 - Number(s.period) * 86400);
  const match = (m) => inPeriod(m) && (!s.folder || m.folder === s.folder) && (!s.large || m.size > me.limits.large_mb * 1e6) && (s.source === "older" || s.q.toLowerCase().split(/\s+/).every((w) => (m.subject + " " + m.sender + " " + folder(m.folder)).toLowerCase().includes(w)));

  async function load() {
    const turn = ++s.turn;
    s.loading = true; s.failed = false; draw();
    try {
      const a = await api(s.source, {...who, ...(s.source === "older" ? {q: s.q} : {})});
      if (turn !== s.turn) return;
      Object.assign(s, {list: a.mails, total: a.total, more: a.more});
      if (s.folder && !s.list.some((m) => m.folder === s.folder)) s.folder = "";
      if (s.period.startsWith("y") && !s.list.some(inPeriod)) s.period = "";
    } catch (e) {
      if (turn !== s.turn) return;
      if (e.code === "reason_needed") { location.hash = "backups"; return; }      // not opened, or the 30 minutes are over
      Object.assign(s, {list: [], more: false, failed: true, said: [said(e), true]});
    }
    s.loading = false; draw();
  }
  const left = (m) => Math.max(0, Math.ceil((m.due - Date.now() / 1000) / 86400));
  const stay = (m) => m.due ? h("span", {class: left(m) < 5 ? "warn" : "muted"}, left(m) === 1 ? tr("Kept for 1 more day") : tr("Kept for {n} more days", {n: left(m)})) : h("span", {class: "muted"}, tr("In the backup"));
  const from = (m) => tr(m.to === m.folder ? "{who}, was in {folder}" : "{who}, was in {folder}, goes back to {to}", {who: m.sender || tr("unknown sender"), folder: folder(m.folder), to: folder(m.to)});
  // slim: one line in a long list; the rest shows when it is opened. mixed: the group does not say who sent it.
  function row(m, slim, mixed) {
    const open = s.open === m.id, title = m.subject || tr("(no subject)");
    return h("div", {class: "mail" + (slim ? " slim" : "") + (s.on.has(m.id) ? " on" : "")},
      h("label", {class: "tick"}, h("input", {type: "checkbox", "aria-label": tr("Select {x}", {x: title}), checked: s.on.has(m.id), "data-id": m.id,
        onchange: (e) => { e.target.checked ? pick([m]) : s.on.delete(m.id); draw(m.id); }})),
      h("div", {},
        h("button", {class: "open", type: "button", "aria-expanded": String(open), "data-open": m.id, onclick: () => peek(m)},
          ...(slim ? [h("span", {}, h("b", {}, title), mixed && h("span", {class: "muted"}, person(m))), h("span", {class: "muted"}, day(m.received) + ", " + size(m.size))]
            : [h("span", {}, h("b", {}, title), h("span", {class: "muted"}, from(m)), h("span", {class: "muted"}, tr("Received {t}", {t: exact(m.received)}) + ", " + size(m.size))),
              h("span", {}, h("span", {}, tr("Deleted {t}", {t: when(m.deleted)})), stay(m))])),
        open && slim && h("div", {class: "facts muted"}, h("span", {}, from(m)), h("span", {}, tr("Received {t}", {t: exact(m.received)})), h("span", {}, tr("Deleted {t}", {t: exact(m.deleted)})), stay(m)),
        open && h("div", {class: "peek"}, s.text[m.id] ?? tr("Loading…"))));
  }
  // Selects as many as can be restored at once.
  function pick(list) {
    s.said = null;
    for (const m of list) { if (s.on.has(m.id)) continue; if (s.on.size >= PICK_MAX) { s.said = [tr("At most {n} emails can be restored at a time.", {n: num(PICK_MAX)}), true]; break; } s.on.add(m.id); }
  }
  const tickAll = (list, id, label) => {
    const n = list.reduce((a, m) => a + s.on.has(m.id), 0);
    return h("input", {type: "checkbox", "aria-label": label, checked: n > 0 && n === list.length, indeterminate: n > 0 && n < list.length, disabled: !list.length, "data-id": id,
      onchange: (e) => { n < list.length && e.target.checked ? pick(list) : list.forEach((m) => s.on.delete(m.id)); draw(id); }});
  };
  function rows(list, key, mixed) {
    const n = s.shown[key] || STEP, rest = list.length - n;
    return [...list.slice(0, n).map((m) => row(m, true, mixed)),
      rest > 0 && h("div", {class: "further"}, h("button", {class: "btn plain", type: "button", onclick: () => { s.shown[key] = n + (n >= 100 ? 100 : STEP); draw(null, list[n].id); }}, tr("Show {n} more", {n: num(Math.min(rest, n >= 100 ? 100 : STEP))})), h("span", {class: "muted"}, tr("{n} of {all} shown", {n: num(n), all: num(list.length)})))].filter(Boolean);
  }
  function section(g, few, path = "", deep = false) {
    const key = path + g.key, open = few !== s.turned.has(key);       // with few emails left, the groups start open
    return h("section", {class: "group" + (deep ? " deep" : ""), "aria-label": g.name},
      h("div", {class: "group-head"}, h("label", {class: "tick"}, tickAll(g.list, "group " + key, tr("Select all: {x}", {x: g.name}))),
        h("button", {type: "button", class: "fold", "aria-expanded": String(open), "data-open": "group " + key, onclick: () => { s.turned.has(key) ? s.turned.delete(key) : s.turned.add(key); draw(null, "group " + key); }},
          svg("0 0 12 12", "chev", [[{}, "M4 2l4 4-4 4"]]), h("span", {}, h("b", {}, g.name), g.more && h("span", {class: "muted"}, g.more)), h("span", {class: "muted"}, size(g.list.reduce((a, m) => a + m.size, 0))), h("span", {class: "count"}, num(g.list.length)))),
      open && h("div", {class: "inside"}, ...(g.parts ? g.parts.map((p) => section({...p, mixed: true}, few, key + "/", true)) : rows(g.list, key, g.mixed))));
  }
  const menu = (label, value, options, set, id) => h("label", {class: "pickone"}, h("span", {class: "muted"}, label), h("select", {"data-id": id, onchange: (e) => { set(e.target.value); draw(id); }}, ...options.map(([v, t]) => h("option", {value: v, selected: v === value}, t))));
  function sieve(group) {
    const years = [...new Set(s.list.map((m) => new Date(m.received * 1000).getFullYear()))].sort((a, b) => b - a), folders = gather(s.list, (m) => m.folder, (l) => folder(l[0].folder)).sort((a, b) => a.name.localeCompare(b.name, lang));
    const narrow = (k) => (v) => { s[k] = v; s.on.clear(); s.turned.clear(); s.shown = {}; };
    return [menu(tr("Group by"), group, GROUPINGS.map(([k, t]) => [k, tr(t)]), (v) => { s.group = v; s.turned.clear(); s.shown = {}; try { localStorage.setItem("recover-group", v); } catch {} }, "by"),
      group === "none" && menu(tr("Order"), s.sort, ORDERS.map(([k, t]) => [k, tr(t)]), (v) => { s.sort = v; s.shown = {}; }, "sort"),
      menu(tr("Received"), s.period, [["", tr("Any time")], ["30", tr("Last {n} days", {n: 30})], ["365", tr("Last 12 months")], ...years.map((y) => ["y" + y, String(y)])], narrow("period"), "period"),
      folders.length > 1 && menu(tr("Folder"), s.folder, [["", tr("All folders")], ...folders.map((g) => [g.key, g.name])], narrow("folder"), "folder"),
      h("label", {class: "pick"}, h("input", {type: "checkbox", checked: s.large, "data-id": "large", onchange: (e) => { narrow("large")(e.target.checked); draw("large"); }}), tr("Over {mb} MB", {mb: me.limits.large_mb}))].filter(Boolean);
  }
  // Tells in time when much of the list is about to go.
  function leaving() {
    const soon = s.source === "recent" ? s.list.filter((m) => m.due < Date.now() / 1000 + SOON) : [];
    if (soon.length < 10 || soon.length < s.list.length / 5) return null;
    const days = Math.max(1, ...soon.map(left));
    return note(tr(days === 1 ? "{x} ({size}) leave this list within a day." : "{x} ({size}) leave this list within {n} days.", {x: mails(soon.length), size: size(soon.reduce((a, m) => a + m.size, 0)), n: days}) + " " + (me.backup ? tr("After that, look for them under “Older, from backup”.") : tr("After that, they cannot be restored here.")));
  }
  async function peek(m) {
    s.open = s.open === m.id ? null : m.id; draw(null, m.id);
    if (!s.open || (m.id in s.text && !s.failed?.has(m.id))) return;
    (s.failed ||= new Set()).delete(m.id); delete s.text[m.id];
    try { s.text[m.id] = (await api("preview", {...who, id: m.id, source: s.source})).text || tr("This email has no text."); }
    catch (e) { s.text[m.id] = said(e); s.failed.add(m.id); }      // opening it again asks again
    if (s.open === m.id) draw(null, m.id);
  }
  function draw(keepTick, keepOpen) {
    const seen = s.list.filter(match), picked = s.on.size, long = s.list.length >= PLAIN, group = long ? s.group || best(s.list) : "none", few = seen.length < PLAIN;
    const make = {sender: () => bySender(seen, mine), received: () => byReceived(seen), deleted: () => byDeleted(seen), folder: () => byFolder(seen)}[group];
    tools.hidden = !long; tools.replaceChildren(...(long ? sieve(group) : []));
    listBox.setAttribute("aria-busy", s.loading);
    const narrowed = s.q || s.period || s.folder || s.large;
    listBox.replaceChildren(...[
      h("div", {class: "list-head muted"},
        h("label", {class: "row"}, tickAll(seen, "all", tr("Select all emails")), s.loading ? tr("Loading…") : long && seen.length < s.list.length ? tr("{n} of {all} emails", {n: num(seen.length), all: num(s.list.length)}) : mails(seen.length)),
        h("span", {}, s.source === "recent" ? tr("Restored right away") : tr("Restoring takes a minute or more"))),
      ...(!long ? seen.map((m) => row(m)) : make ? make().map((g) => section(g, few)) : rows(SORTS[s.sort](seen), "all", true)),
      !s.loading && !s.failed && !seen.length && h("div", {class: "empty"}, h("div", {}, h("b", {}, s.q ? tr("No deleted emails match “{q}”.", {q: s.q}) : narrowed ? tr("No emails match these choices.") : tr("There are no deleted emails here."))),
        s.source === "recent" && me.backup && h("button", {class: "btn", type: "button", onclick: () => go("older")}, tr("Search the backups"))),
      s.more && h("div", {class: "empty muted"}, tr("Only the newest are shown. Search to find the others."))].filter(Boolean));
    const soon = !s.loading && leaving();
    warn.hidden = !soon; warn.replaceChildren(...(soon ? [soon] : []));
    notes.hidden = !s.said; notes.replaceChildren(...(s.said ? [note(...s.said)] : []));
    bar.hidden = !picked;
    bar.replaceChildren(h("div", {}, h("b", {}, tr("{x} selected", {x: mails(picked)})), h("button", {type: "button", onclick: () => { s.on.clear(); draw(); }}, tr("Clear")),
      h("button", {type: "button", class: "go", onclick: (e) => restore(e.target)}, picked === 1 ? tr("Restore email") : tr("Restore {x}", {x: mails(picked)}))));
    const focus = keepTick ? `[data-id="${CSS.escape(keepTick)}"]` : keepOpen ? `[data-open="${CSS.escape(keepOpen)}"]` : null;
    if (focus) (listBox.querySelector(focus) || tools.querySelector(focus))?.focus();
  }
  async function restore(button) {
    await busy(button, async () => {
      button.textContent = tr("Restoring…");
      try {
        const o = await follow(await api("restore", {...who, source: s.source, ids: [...s.on].slice(0, PICK_MAX)}));
        s.said = [backTo(o) + (o.missing ? " " + tr("{x} could not be found in the backups.", {x: mails(o.missing)}) : "") + (o.told ? " " + (own ? tr("You get an email with the details.") : tr("The user gets an email with the details.")) : told(o)), o.missing > 0 || o.told === false];
        s.on.clear(); s.open = null;
      } catch (e) { s.said = [said(e), true]; }
    });
    await load(); notes.scrollIntoView({block: "nearest"}); loadLog();
  }
  function go(source) {
    if (s.source === source) return;
    Object.assign(s, {source, open: null, said: null, list: [], period: "", folder: "", large: false, shown: {}}); s.on.clear(); s.turned.clear();
    tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.source === source));
    load();
  }
  const tabs = h("div", {class: "tabs", role: "group", "aria-label": tr("Where to look")},
    h("button", {type: "button", "aria-pressed": "true", "data-source": "recent", onclick: () => go("recent")}, tr("Last {n} days", {n: me.limits.normal_days})),
    h("button", {type: "button", "aria-pressed": "false", "data-source": "older", onclick: () => go("older")}, tr("Older, from backup")));
  const search = h("input", {class: "search", type: "search", maxlength: 200, "aria-label": tr("Search by sender, subject or folder"), placeholder: tr("Sender, subject or folder"),
    oninput: (e) => { s.q = e.target.value.trim(); s.on.clear(); s.turned.clear(); s.shown = {}; clearTimeout(timer); s.source === "older" ? timer = setTimeout(load, 350) : draw(); }});
  const log = h("section", {class: "card pad", "aria-label": tr("Activity"), hidden: true});
  async function loadLog() {
    if (!own) return;
    try { const {rows} = await api("activity"); log.hidden = !rows.length; log.replaceChildren(h("h2", {}, tr("What was done with your deleted emails")), logList(rows.slice(0, 20), true)); } catch { log.hidden = true; }
  }
  const l = me.limits;
  $main().className = "narrow";
  $main().after(bar);
  fill(
    h("div", {class: "head"}, h("h1", {}, own ? tr("Find a deleted email") : tr("Deleted emails of {x}", {x: box})),
      h("p", {class: "muted"}, tr("Emails you restore go back to the folder they came from. Nothing in the mailbox is removed.") + (own ? "" : " " + tr("{x} was told that you opened this list.", {x: box})))),
    ...(own ? me.requests.map((r) => request(r, load)) : []),
    h("div", {class: "row"}, search, me.backup && tabs), notes, warn, tools, listBox,
    h("p", {class: "muted"}, tr("Permanently deleted emails stay here for up to {n} days, those over {mb} MB for up to {l} days, and shorter if there are many.", {n: l.normal_days, l: l.large_days, mb: l.large_mb}) + " " +
      (me.backup ? tr("After that, look in the backups. Last backup: {t}.", {t: ago(me.last_backup)}) : "")), own && log);
  load(); loadLog();
}

function request(r, reload) {
  const box = h("div", {class: "note alert", role: "status"}), where = r.folder === "all" ? tr("all folders") : groupName(r.folder);
  const answer = (yes) => async (e) => busy(e.target, async () => {
    try {
      const a = await api("decide", {id: r.id, yes});
      if (a.op) { box.replaceChildren(tr("Restoring…")); const o = await follow(a); box.className = "note"; box.replaceChildren(backTo(o) + (o.told ? " " + tr("You get an email with the details.") : told(o))); reload(); }
      else box.replaceChildren(tr("Declined. Nothing was restored."));
    } catch (err) { box.replaceChildren(said(err)); }
  });
  box.append(h("div", {}, h("b", {}, tr("{who} asks to restore {x} for you.", {who: r.actor, x: mails(r.count)})), h("br"),
    tr("Deleted {a} to {b}, from {where}. {who} cannot see what they are.", {a: when(r.since), b: when(r.until), where, who: r.actor})),
    h("div", {class: "row"}, h("button", {class: "btn main", type: "button", onclick: answer(true)}, tr("Approve")), h("button", {class: "btn", type: "button", onclick: answer(false)}, tr("Decline"))));
  return box;
}

const groupName = (g) => tr({all: "all folders", inbox: "Inbox", sent: "Sent", trash: "Trash", junk: "Junk", drafts: "Drafts", archive: "Archive", own: "the user’s own folders"}[g]);

function logList(rows, own) {
  const T = {restored: "restored {x}", restored_backup: "restored {x} from the backup", asked: "asked to restore {x}", approved: "approved restoring {x}", declined: "declined restoring {x}",
    opened: "opened the list of deleted emails", started: "started a job", settings: "changed the settings"};
  return h("ul", {class: "log"}, ...rows.map((r) => h("li", {}, h("time", {}, when(r.time)), h("span", {}, h("b", {}, r.actor + (r.role === "admin" ? " (" + tr("administrator") + ")" : r.role === "domainadmin" ? " (" + tr("domain admin") + ")" : "")), " ",
    tr(T[r.action] || r.action, {x: mails(r.count)}), h("small", {}, [own || !r.mailbox || r.mailbox === r.actor ? "" : r.mailbox, r.note].filter(Boolean).join(": "))))));
}

// ------------------------------------------------------------ domain admins and administrators

const COLUMNS = ["Mailbox", "Emails", "Storage", "Deleted, kept", "Leave in 7 days", "Get mail back"], JOBS = ["Job", "Last run", "Next", "Start"];

async function mailboxes() {
  const data = await api("overview"), rows = data.rows, sum = (k) => rows.reduce((a, r) => a + (r[k] || 0), 0);
  const side = h("section", {class: "card pad side", "aria-label": tr("Restore for a user"), hidden: true}), body = h("tbody");
  const domains = [...new Set(rows.map((r) => r.domain))];
  let q = "";
  const draw = () => body.replaceChildren(...table(COLUMNS, rows.filter((r) => (r.user + " " + r.name).toLowerCase().includes(q)).slice(0, 500).map((r) => h("tr", {},
    h("th", {scope: "row"}, r.name || r.user, h("small", {}, r.user)), h("td", {}, num(r.messages)),
    h("td", {}, r.quota ? tr("{a} of {b}", {a: size(r.bytes), b: size(r.quota)}) : size(r.bytes), r.quota ? h("meter", {min: 0, max: r.quota, high: r.quota * .85, optimum: 0, value: Math.min(r.bytes, r.quota), "aria-label": tr("Storage used")}) : null),
    h("td", {}, r.kept == null ? "–" : r.kept ? num(r.kept) + " (" + size(r.kept_bytes) + ")" : tr("None")), h("td", {class: r.soon ? "warn" : ""}, r.soon == null ? "–" : r.soon ? num(r.soon) : tr("None")),
    h("td", {}, me.policy === "off" && me.role !== "admin" ? null : h("button", {class: "btn", type: "button", "aria-label": tr("Restore for {x}", {x: r.name || r.user}), onclick: () => pick(r)}, tr("Restore…")),
      r.request && h("small", {}, tr({waiting: "Waiting for an answer", approved: "Approved {t}", declined: "Declined {t}", expired: "No answer"}[r.request.state], {t: when(r.request.decided || r.request.created)})))))));
  function pick(r) {
    const s = {days: 7, folder: "all", how: "ask", n: null}, name = r.name || r.user, found = h("div", {class: "box", "aria-live": "polite"}), out = h("div", {hidden: true});
    const button = h("button", {class: "btn main", type: "button", disabled: true, onclick: () => busy(button, async () => {
      try {
        const a = await api("ask", {mailbox: r.user, days: s.days, folder: s.folder, how: s.how});
        if (a.op) { const o = await follow(a); done(tr(o.told ? "{x} restored to where they came from. {who} was told by email." : "{x} restored.", {x: mails(o.count), who: name}) + told(o)); }
        else { r.request = {state: "waiting", created: Date.now() / 1000}; draw(); done(tr("{who} was asked by email to approve {x}.", {who: name, x: mails(a.asked)})); }
      } catch (e) { out.hidden = false; out.replaceChildren(note(said(e), true)); }
    })});
    const done = (t) => { side.replaceChildren(h("h2", {}, tr("Restore for {x}", {x: name})), note(t), h("button", {class: "btn", type: "button", onclick: () => pick(r)}, tr("Restore something else"))); };
    const label = () => { button.textContent = s.how === "ask" ? tr("Send request") : tr("Restore {x}", {x: mails(s.n || 0)}); };
    let turn = 0;
    async function count() {
      const t = ++turn; button.disabled = true; found.replaceChildren(tr("Counting…"));
      try { const a = await api("count", {mailbox: r.user, days: s.days, folder: s.folder}); if (t !== turn) return; s.n = a.count; button.disabled = !a.count;
        found.replaceChildren(h("b", {}, a.count ? tr("{x} found", {x: mails(a.count)}) : tr("Nothing to restore")), h("span", {class: "muted"}, tr("Senders, subjects and contents are private, so you only see numbers. The names of the user’s own folders are hidden too.")));
      } catch (e) { if (t === turn) found.replaceChildren(said(e)); }
      label();
    }
    const how = (v, t) => h("label", {class: "pick"}, h("input", {type: "radio", name: "how", checked: s.how === v, onchange: () => { s.how = v; label(); }}), t);
    side.hidden = false;
    side.replaceChildren(h("h2", {tabindex: -1}, tr("Restore for {x}", {x: name})),
      select(tr("Deleted during"), [[1, tr("the last 24 hours")], [7, tr("the last {n} days", {n: 7})], [30, tr("the last {n} days", {n: 30})]], 7, (v) => { s.days = Number(v); count(); }),
      select(tr("From"), ["all", "inbox", "sent", "trash", "junk", "drafts", "archive", "own"].map((g) => [g, groupName(g)]), "all", (v) => { s.folder = v; count(); }), found,
      me.policy === "choose" || me.role === "admin" ? h("fieldset", {}, h("legend", {}, tr("How")), how("ask", tr("Ask {x} to approve first", {x: name})), how("now", tr("Restore now and tell {x}", {x: name}))) : h("p", {class: "muted"}, tr("{x} has to approve before anything is restored.", {x: name})),
      button, out);
    count(); side.scrollIntoView({block: "nearest"}); side.querySelector("h2").focus({preventScroll: true});
  }
  draw();
  fill(
    h("div", {class: "head"}, h("h1", {}, domains.length === 1 ? domains[0] : tr("Mailboxes")), h("p", {class: "muted"}, (me.backup ? tr("Last backup: {t}.", {t: ago(me.last_backup)}) + " " : "") + tr("Deleted emails counted {t}.", {t: ago(data.updated)}))),
    h("section", {class: "card stats", "aria-label": tr("Summary")},
      stat(tr("Emails"), num(sum("messages")), rows.length === 1 ? tr("in 1 mailbox") : tr("in {n} mailboxes", {n: num(rows.length)})), stat(tr("Storage used"), size(sum("bytes")), rows.every((r) => r.quota) && rows.length ? tr("of {b}", {b: size(sum("quota"))}) : ""),
      stat(tr("Deleted, still kept"), num(sum("kept")), tr("{b}, not counted in quotas", {b: size(sum("kept_bytes"))})), stat(tr("Leave within 7 days"), num(sum("soon")), me.backup ? tr("then only in the backups") : tr("then gone for good"), sum("soon") > 0)),
    rows.length > 8 && h("div", {class: "row"}, h("input", {class: "search", type: "search", "aria-label": tr("Find a mailbox"), placeholder: tr("Find a mailbox"), oninput: (e) => { q = e.target.value.trim().toLowerCase(); draw(); }})),
    h("div", {class: "columns"}, h("section", {class: "card scroll wide", tabindex: 0, "aria-label": tr("Mailboxes")}, h("table", {}, h("thead", {}, h("tr", {}, ...COLUMNS.map((x) => h("th", {scope: "col"}, tr(x))))), body)), side),
    me.role === "admin" || me.policy !== "off" ? contact(rows) : null);
}
// Admins have no email address in mailcow, so they choose a mailbox for the notices about what they started.
function contact(rows) {
  const out = h("div", {hidden: true}), names = rows.map((r) => r.user), save = h("button", {class: "btn main", type: "submit"}, tr("Save"));
  if (me.notify && !names.includes(me.notify)) names.push(me.notify);
  let box = me.notify;
  return h("form", {class: "card pad", "aria-label": tr("Emails about your restores"), onsubmit: async (e) => { e.preventDefault(); await busy(save, async () => {
    try { me.notify = (await api("notify", {mailbox: box})).notify; out.replaceChildren(note(me.notify ? tr("Saved. Emails go to {x}.", {x: me.notify}) : tr("Saved. You get no emails."))); } catch (x) { out.replaceChildren(note(said(x), true)); } out.hidden = false; }); }},
    h("h2", {}, tr("Emails about your restores")), h("p", {class: "muted"}, tr("When a restore that you started is done, you get an email with numbers only. The user gets the list.")),
    h("div", {class: "row pickbox"}, select(tr("Send them to"), [["", tr("Nowhere")], ...names.map((n) => [n, n])], me.notify || "", (v) => { box = v; }), save), out);
}
// A table; on a phone every row becomes a card, with the column names in front of the values.
function table(columns, rows) {
  rows.forEach((r) => [...r.children].slice(1).forEach((c, i) => c.setAttribute("data-name", tr(columns[i + 1]))));
  return rows;
}
const stat = (label, n, sub, warn) => h("div", {}, h("span", {class: "muted"}, label), h("b", {class: warn ? "warn" : ""}, n), h("span", {class: "muted"}, sub));
const select = (label, options, value, change) => h("label", {class: "field"}, label, h("select", {onchange: (e) => change(e.target.value)}, ...options.map(([v, t]) => h("option", {value: v, selected: v === value}, t))));

async function activity() {
  const {rows} = await api("activity");
  fill(h("h1", {}, tr("Activity")), h("section", {class: "card pad"}, rows.length ? logList(rows) : h("p", {}, tr("Nothing has been restored yet."))));
}

// ------------------------------------------------------------ administrators

async function backups() {
  const d = await api("status"), log = (await api("activity")).rows, b = d.backup, s = d.settings, bad = d.jobs.filter((j) => j.state === "failed" || j.state === "late");
  const stale = b.on && (!b.last || d.now - b.last > s.backup_max_hours * 3600), good = b.hours.filter(Boolean).length;
  const J = {ok: "Went well", running: "Running now", failed: "Failed", late: "Overdue", unknown: "Unknown"};
  const badly = (j) => j.state === "failed" || j.state === "late";
  // What a copy tells about itself.
  const told = (j) => [j.facts.checked && tr("Checked {t}", {t: ago(j.facts.checked)}), j.facts.compared && tr("{a} of {b} compared emails were identical", {a: num(j.facts.same), b: num(j.facts.compared)}),
    j.facts.size_bytes && size(j.facts.size_bytes) + (j.facts.free_bytes ? ", " + tr("{b} free", {b: size(j.facts.free_bytes)}) : "")].filter(Boolean);
  // The way of the mail from place to place, with how the last trip went. A job whose place is the backup's own name fills it.
  const hop = (j) => h("div", {class: "hop"}, h("span", {class: badly(j) ? "bad" : "muted"}, tr(J[j.state])));
  const filler = d.jobs.find((j) => b.on && j.place === b.name), copies = d.jobs.filter((j) => j.place && j !== filler);
  const places = [h("div", {}, h("b", {}, tr("Mail server")), mails(d.server.messages) + ", " + size(d.server.bytes), h("span", {class: d.server.free < s.low_disk_gb * 1e9 ? "warn" : "muted"}, tr("{b} free", {b: size(d.server.free)}))),
    b.on && (filler ? hop(filler) : h("div", {class: "hop"})), b.on && h("div", {}, h("b", {}, b.name), tr("Last backup: {t}", {t: ago(b.last)}), h("span", {class: "muted"}, b.first ? tr("{n} backups, the oldest from {t}", {n: num(b.count), t: day(b.first)}) : ""), b.bytes ? h("span", {class: "muted"}, size(b.bytes)) : null),
    ...copies.flatMap((j) => [hop(j), h("div", {}, h("b", {}, j.place), h("span", {}, j.last ? tr("Last copy: {t}", {t: ago(j.last)}) : tr("No result yet")), ...told(j).map((x) => h("span", {class: "muted"}, x)),
      j.problem && h("span", {class: badly(j) ? "warn" : "muted"}, tr(j.problem)))])];
  fill(
    h("div", {class: "head"}, h("h1", {}, bad.length || stale ? tr("The backups need attention") : b.on ? tr("All backups are running") : tr("No backup is connected")),
      h("p", {class: "muted"}, !b.on ? tr("Deleted emails can be restored until they are cleaned up. For older ones, connect a restic repository in .env.") : stale ? tr("The last backup is too old, so deleted emails are not cleaned up.") :
        bad.length ? bad.map((j) => j.name + ": " + tr(J[j.state])).join(", ") : tr("If the mail server were lost now, up to {t} of mail would be missing.", {t: span(d.now - b.last)}))),
    d.alerts ? null : h("div", {class: "note"}, h("div", {}, tr("Nobody gets an email when a backup fails."), " ", h("a", {href: "#settings"}, tr("Choose a mailbox")))),
    h("section", {class: "card pad", "aria-label": tr("Where the mail is")}, h("div", {class: "places flow"}, ...places),
      b.on && h("div", {}, h("div", {class: "hours", role: "img", "aria-label": tr("{n} of the last 48 hours have a backup", {n: good})}, ...b.hours.map((x) => h("i", {class: x ? "" : "gap"}))),
        h("div", {class: "ends muted"}, h("span", {}, tr("48 hours ago")), h("span", {}, tr("{n} of the last 48 hours have a backup", {n: good})), h("span", {}, tr("Now"))))),
    h("div", {class: "columns"},
      h("section", {class: "card scroll wide", tabindex: 0, "aria-label": tr("Jobs")}, h("table", {}, h("thead", {}, h("tr", {}, ...JOBS.map((x) => h("th", {scope: "col"}, tr(x))))), h("tbody", {}, ...table(JOBS, d.jobs.map((j) => h("tr", {},
        h("th", {scope: "row"}, tr(j.name), h("small", {}, j.description || tr({index: "Sender, subject and date, for searching the backups", clean: "By the limits on this page"}[j.id] || ""))),
        h("td", {}, h("span", {class: j.state === "failed" || j.state === "late" ? "bad" : ""}, tr(J[j.state])), h("small", {}, [j.last && ago(j.last), j.seconds != null && j.state !== "running" && tr("took {t}", {t: span(j.seconds)}), j.problem && tr(j.problem)].filter(Boolean).join(", "))),
        h("td", {}, j.next ? j.next <= d.now ? tr("now") : tr("in {t}", {t: span(j.next - d.now)}) : "–"),
        h("td", {}, j.can_start && h("button", {class: "btn plain", type: "button", disabled: j.state === "running", "aria-label": tr("Run {x} now", {x: tr(j.name)}), onclick: (e) => busy(e.target, async () => { try { await api("start", {job: j.id}); e.target.textContent = tr("Started"); setTimeout(() => view === "backups" && show("backups"), 4000); } catch (x) { e.target.textContent = said(x); } })}, tr("Run now"))))))))),
      h("section", {class: "card pad side", "aria-label": tr("Deleted mail is kept for")}, h("h2", {}, tr("Deleted mail is kept for")), h("dl", {}, ...[["Normal emails", tr("{n} days", {n: s.normal_days})], [tr("Over {n} MB", {n: s.large_mb}), tr("{n} days", {n: s.large_days})], ["Most per user", s.per_user_mb + " MB"], ["Always at least", tr("{n} days", {n: s.least_days})]].map(([a, v]) => h("div", {}, h("dt", {}, tr(a)), h("dd", {}, v)))),
        h("a", {class: "btn", href: "#settings"}, tr("Change limits")))),
    h("div", {class: "columns"},
      h("section", {class: "card pad wide", "aria-label": tr("Activity")}, h("div", {class: "row"}, h("h2", {}, tr("Who restored what")), h("a", {href: "#activity"}, tr("Show all"))), log.length ? logList(log.slice(0, 6)) : h("p", {class: "muted"}, tr("Nothing has been restored yet."))), opener()));
}

function opener() {
  const box = h("input", {type: "email", required: true, autocomplete: "off", placeholder: "name@example.org"}), why = h("input", {required: true, minlength: 5, maxlength: 300, autocomplete: "off", placeholder: tr("For example: lost invoice, phone call")}), out = h("div", {hidden: true});
  return h("form", {class: "card pad side", "aria-label": tr("Open a user’s deleted mail"), onsubmit: async (e) => { e.preventDefault(); await busy(e.submitter, async () => {
    try { const a = await api("open", {mailbox: box.value.trim(), reason: why.value}); location.hash = "mailbox=" + encodeURIComponent(a.mailbox); } catch (x) { out.hidden = false; out.replaceChildren(note(said(x), true)); } }); }},
    h("h2", {}, tr("Open a user’s deleted mail")), h("p", {class: "muted"}, tr("You will see senders and subjects for 30 minutes. The user is told by email, with your reason.")),
    h("label", {class: "field"}, tr("Mailbox"), box), h("label", {class: "field"}, tr("Reason"), why), h("button", {class: "btn main", type: "submit"}, tr("Open list")), out);
}

async function settings() {
  const [all, over] = await Promise.all([api("status"), api("overview")]), s = all.settings, f = {}, out = h("div", {hidden: true});
  const n = (k, label, min, max) => h("label", {class: "field"}, tr(label), f[k] = h("input", {type: "number", min, max, step: 1, required: true, value: s[k]}));
  const P = [["ask", "Only after the user has approved"], ["choose", "They may also restore at once; the user is told"], ["off", "Not at all"]];
  fill(h("h1", {}, tr("Settings")), h("form", {class: "card pad", onsubmit: async (e) => { e.preventDefault(); await busy(e.submitter, async () => {
    const v = Object.fromEntries(Object.entries(f).map(([k, i]) => [k, Number(i.value)])); v.policy = new FormData(e.target).get("policy");
    try { await api("settings", v); me = await api("me"); out.replaceChildren(note(tr("Saved. The clean-up uses it from its next run."))); } catch (x) { out.replaceChildren(note(x.code === "invalid" ? tr("“Always at least” cannot be longer than the other times.") : said(x), true)); } out.hidden = false; }); }},
    h("h2", {}, tr("How long deleted mail is kept")), h("div", {class: "grid"}, n("normal_days", "Normal emails (days)", 1, 365), n("large_days", "Large emails (days)", 1, 365), n("large_mb", "Large means over (MB)", 1, 1000), n("per_user_mb", "Most per user (MB)", 1, 1000000),
      n("least_days", "Always at least (days)", 0, 30), n("low_disk_gb", "Keep less when the disk has under (GB)", 0, 10000), n("backup_max_hours", "Pause the clean-up when the backup is older than (hours)", 1, 168)),
    h("p", {class: "muted"}, tr("A lower limit removes emails at the next clean-up. They can then only come from a backup.")),
    h("fieldset", {}, h("legend", {}, tr("May domain admins restore mail for users?")), ...P.map(([v, t]) => h("label", {class: "pick"}, h("input", {type: "radio", name: "policy", value: v, checked: s.policy === v}), tr(t)))),
    h("div", {}, h("button", {class: "btn main", type: "submit"}, tr("Save"))), out), alertCard(all.alerts, over.rows.map((r) => r.user)), senderCard(all.sender));
}

// Who the emails from Recover come from.
function alertCard(box, names) {
  const out = h("div", {hidden: true}), save = h("button", {class: "btn main", type: "submit"}, tr("Save"));
  return h("form", {class: "card pad", "aria-label": tr("Emails when a backup fails"), onsubmit: async (e) => { e.preventDefault(); await busy(save, async () => {
    try { box = (await api("alerts", {mailbox: box})).alerts; out.replaceChildren(note(box ? tr("Saved. A first email is on its way to {x}. Check that it arrives.", {x: box}) : tr("Saved. Nobody gets an email when a backup fails."))); } catch (x) { out.replaceChildren(note(said(x), true)); } out.hidden = false; }); }},
    h("h2", {}, tr("Emails when a backup fails")), h("p", {class: "muted"}, tr("Sent when a job on the Backups page has failed or is overdue for half an hour, once a day until it is solved, and when it works again.")),
    h("div", {class: "row pickbox"}, select(tr("Send them to"), [["", tr("Nowhere")], ...names.map((n) => [n, n])], box, (v) => { box = v; }), save),
    h("p", {class: "muted"}, tr("If the whole mail server is down, it cannot send these. Let the second copy, or a service outside, watch as well.")), out);
}
function senderCard(s) {
  const out = h("div", {hidden: true}), say = (text, bad) => { out.replaceChildren(note(text, bad)); out.hidden = false; };
  const address = h("input", {type: "email", list: "sender-domains", maxlength: 254, placeholder: s.default, value: s.address, autocomplete: "off"});
  const name = h("input", {maxlength: 60, placeholder: "Recover", value: s.name, autocomplete: "off"});
  return h("form", {class: "card pad", onsubmit: async (e) => { e.preventDefault(); await busy(e.submitter, async () => {
    try { const v = (await api("sender", {address: address.value, name: name.value})).sender; address.value = v.address; name.value = v.name; say(tr("Saved. The next emails come from this sender.")); }
    catch (x) { say(x.code === "bad_sender" ? tr("The address must be in one of this server’s mail domains.") : said(x), true); } }); }},
    h("h2", {}, tr("Sender of the emails")), h("p", {class: "muted"}, tr("Recover emails people when mail is restored for them, or when somebody asks to.")),
    h("div", {class: "grid"}, h("label", {class: "field"}, tr("From address"), address), h("label", {class: "field"}, tr("Sender name"), name)),
    h("datalist", {id: "sender-domains"}, ...s.domains.map((d) => h("option", {value: "postmaster@" + d}))),
    h("p", {class: "muted"}, tr("The address must be in one of this server’s mail domains. Replies go to it, so it should have a mailbox or an alias.")),
    h("div", {}, h("button", {class: "btn main", type: "submit"}, tr("Save"))), out);
}

// ------------------------------------------------------------ frame

const PAGES = {admin: [["backups", "Backups"], ["mailboxes", "Mailboxes"], ["activity", "Activity"], ["settings", "Settings"]], domainadmin: [["mailboxes", "Mailboxes"], ["activity", "Activity"]], user: []};
const VIEWS = {backups, mailboxes, activity, settings};

async function show(name) {
  view = name;
  document.querySelector(".bar")?.remove();
  document.querySelectorAll("nav a").forEach((a) => a.hash === "#" + name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  try {
    if (me.role === "user") return mailbox(null);
    if (me.role === "admin" && name.startsWith("mailbox=")) return mailbox(decodeURIComponent(name.slice(8)));
    $main().className = "";
    await VIEWS[name]();
  } catch (e) { fill(note(e.code === "login_as" ? tr("You are signed in as somebody else. Recover only opens for the owner of the mailbox.") : said(e), true)); }
}
function route() {
  const want = location.hash.slice(1), pages = PAGES[me.role].map(([p]) => p);
  show(pages.includes(want) || (me.role === "admin" && want.startsWith("mailbox=")) ? want : pages[0] || "own");
}
function frame() {
  const back = {user: "/SOGo/so/", domainadmin: "/domainadmin/mailbox", admin: "/admin/dashboard"}[me?.role] || "/";
  document.querySelector(".bar")?.remove();
  document.body.replaceChildren(h("header", {}, h("div", {class: "brand"}, logo(), "Recover"), me && PAGES[me.role].length > 0 && h("nav", {"aria-label": tr("Pages")}, ...PAGES[me.role].map(([p, t]) => h("a", {href: "#" + p}, tr(t)))),
    h("span", {class: "who"}, me && h("span", {}, me.user + (me.role === "user" ? "" : ", " + tr(me.role === "admin" ? "administrator" : "domain admin")))), h("div", {class: "tools"}, languages((x) => { frame(); if (me) { route(); api("language", {lang: x}).catch(() => $main().prepend(note(tr("Your language could not be saved."), true))); } }), themes()), h("a", {class: "back", href: back}, me?.role === "user" ? tr("Back to webmail") : tr("Back to mailcow"))), h("main", {}));
}
(async () => {
  try { me = await api("me"); choose(me.lang); frame(); addEventListener("hashchange", route); route(); }
  catch (e) { choose(); frame(); $main().className = "narrow"; fill(note(e.code === "login_as" ? tr("You are signed in as somebody else. Recover only opens for the owner of the mailbox.") : said(e), true)); }
})();
