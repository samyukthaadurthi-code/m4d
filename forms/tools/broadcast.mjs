/**
 * Send an approved template to everyone we have ever spoken to on WhatsApp.
 *
 *   node tools/broadcast.mjs diwali_2026_v2                    # dry run
 *   node tools/broadcast.mjs diwali_2026_v2 --send             # send now
 *   node tools/broadcast.mjs diwali_2026_v2 --watch            # wait for Meta, then send
 *   node tools/broadcast.mjs diwali_2026_v2 --send --add 9876543210,9123456789
 *
 * Recipients come from WA_Threads, so the list is whoever has actually been in
 * a conversation with us — not a bought list. --add appends numbers by hand.
 *
 * Safe to re-run. Every send is written into the inbox, and anyone who already
 * has this template logged against them is skipped, so a second run only
 * catches the people a first run missed.
 *
 * Run from forms/, with .env.local beside it.
 */
import fs from "node:fs";
import { JWT } from "google-auth-library";

const env = Object.fromEntries(
  fs.readFileSync(".env.local", "utf8").split("\n").filter((l) => l.includes("=")).map((l) => {
    const i = l.indexOf("=");
    return [l.slice(0, i).trim(), l.slice(i + 1).trim().replace(/^["']|["']$/g, "")];
  }),
);
const TOKEN = env.WHATSAPP_TOKEN;
const PHONE_ID = env.WHATSAPP_PHONE_NUMBER_ID;
const WABA = "1619372023218910";
const GRAPH = "https://graph.facebook.com/v21.0";

/** Meta will not start more than this many conversations in a rolling day. */
const DAILY_CAP = 250;

const ten = (m) => (m ?? "").replace(/\D/g, "").slice(-10);
const arg = (name) => {
  const i = process.argv.indexOf(name);
  return i === -1 ? null : process.argv[i + 1];
};

async function sheets() {
  const jwt = new JWT({
    email: env.GOOGLE_SERVICE_ACCOUNT_EMAIL,
    key: env.GOOGLE_PRIVATE_KEY.replace(/\\n/g, "\n"),
    scopes: ["https://www.googleapis.com/auth/spreadsheets"],
  });
  const { token } = await jwt.getAccessToken();
  const base = `${"https://sheets.googleapis.com/v4/spreadsheets"}/${env.GOOGLE_SHEET_ID}`;
  const hdr = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const get = async (p, tries = 4) => {
    for (let i = 1; ; i++) {
      try {
        const r = await fetch(base + p, { headers: hdr, signal: AbortSignal.timeout(25_000) });
        const d = await r.json();
        if (d.error) throw new Error(d.error.message ?? "sheets error");
        return d;
      } catch (e) {
        if (i >= tries) throw new Error(`could not read ${p}: ${e.message}`);
        await new Promise((r) => setTimeout(r, 4000 * i));
      }
    }
  };
  return {
    get,
    post: async (p, b) => (await fetch(base + p, { method: "POST", headers: hdr, body: JSON.stringify(b) })).json(),
    put: async (p, b) => (await fetch(base + p, { method: "PUT", headers: hdr, body: JSON.stringify(b) })).json(),
  };
}

/**
 * Meta's view of one template.
 *
 * Retries, because this is polled every two minutes for as long as a review
 * takes and a single dropped connection must not end the watch. One ECONNRESET
 * overnight already cost a festival greeting its send window.
 */
async function templateState(name, tries = 4) {
  for (let i = 1; ; i++) {
    try {
      const r = await fetch(
        `${GRAPH}/${WABA}/message_templates?limit=100&fields=name,status,rejected_reason,components`,
        { headers: { Authorization: `Bearer ${TOKEN}` }, signal: AbortSignal.timeout(20_000) },
      );
      const d = await r.json();
      if (!r.ok) throw new Error(d?.error?.message ?? `HTTP ${r.status}`);
      return (d.data ?? []).find((t) => t.name === name) ?? null;
    } catch (e) {
      if (i >= tries) throw e;
      await new Promise((r) => setTimeout(r, 5000 * i));
    }
  }
}

/** The template's own words, so the inbox shows what the person received. */
function rendered(tpl) {
  const part = (type) => (tpl.components ?? []).find((c) => c.type === type)?.text ?? "";
  return [part("HEADER"), part("BODY"), part("FOOTER")].filter(Boolean).join("\n\n");
}

async function recipients(api, extra) {
  const data = await api.get("/values/WA_Threads!A1:H2000");
  const threads = data.values ?? [];
  // An empty conversation list is never right once the inbox has been running.
  // Treating a failed read as "nobody to message" is how a broadcast silently
  // reaches seven people instead of fifty-three and still reports success.
  if (threads.length < 2) {
    throw new Error("WA_Threads came back empty — refusing to send to a partial list");
  }
  const names = new Map();
  for (const r of threads.slice(1)) {
    const m = ten(r[0]);
    // Blank rows and voided test data are not people.
    if (m.length === 10 && !(r[0] ?? "").startsWith("VOID-")) names.set(m, r[1] || "");
  }
  for (const m of extra) if (ten(m).length === 10) names.set(ten(m), names.get(ten(m)) ?? "");
  return [...names].map(([mobile, name]) => ({ mobile, name }));
}

/** Who already has this template logged against them. */
async function alreadySent(api, marker) {
  const msgs = (await api.get("/values/WA_Messages!A1:E8000")).values || [];
  const done = new Set();
  for (const r of msgs.slice(1)) if ((r[4] ?? "").includes(marker)) done.add(ten(r[1]));
  return done;
}

/**
 * One message, with a deadline and a couple of retries.
 *
 * The connection to Meta from here stalls on roughly one request in three —
 * sometimes for minutes. Without a timeout a single bad connection stops the
 * whole broadcast part-way, which is the worst outcome: some people greeted,
 * some not, and no clear record of which.
 */
/**
 * What a template needs filled in before it can be sent.
 *
 * Read off the template itself rather than trusted to the command line: this
 * one carries a picture and a date, and a send that quietly dropped either
 * would reach five hundred people as a bare paragraph with "{{1}}" in it.
 */
function requirements(tpl) {
  const comps = tpl.components ?? [];
  const header = comps.find((c) => c.type === "HEADER");
  const body = comps.find((c) => c.type === "BODY");
  const params = new Set([...(body?.text ?? "").matchAll(/\{\{(\d+)\}\}/g)].map((m) => m[1]));
  return { image: header?.format === "IMAGE", params: params.size };
}

function components(tpl, image, params) {
  const need = requirements(tpl);
  const out = [];
  if (need.image) out.push({ type: "header", parameters: [{ type: "image", image: { link: image } }] });
  if (need.params) out.push({ type: "body", parameters: params.map((text) => ({ type: "text", text })) });
  return out;
}

async function send(to, name, tries = 3, parts = []) {
  for (let i = 1; ; i++) {
    try {
      const res = await fetch(`${GRAPH}/${PHONE_ID}/messages`, {
        method: "POST",
        headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
        signal: AbortSignal.timeout(25_000),
        body: JSON.stringify({
          messaging_product: "whatsapp",
          to: `91${to}`,
          type: "template",
              template: { name, language: { code: "en" }, ...(parts.length ? { components: parts } : {}) },
        }),
      });
      const data = await res.json();
      // A refusal from Meta is an answer, not a network fault — do not retry it.
      if (!res.ok) throw Object.assign(new Error(data?.error?.message ?? `HTTP ${res.status}`), { final: true });
      return data;
    } catch (e) {
      if (e.final || i >= tries) throw e;
      await new Promise((r) => setTimeout(r, 3000 * i));
    }
  }
}

async function logToInbox(api, people, text) {
  const now = new Date().toISOString();
  const threads = (await api.get("/values/WA_Threads!A1:H2000")).values || [];
  const rowOf = new Map(threads.slice(1).map((r, i) => [ten(r[0]), i + 2]));

  const messages = people.map((p) => [now, p.mobile, "out", "MRC", text]);
  const fresh = [];
  const updates = [];
  for (const p of people) {
    const preview = text.slice(0, 180);
    const row = rowOf.get(p.mobile);
    if (row) {
      const old = threads[row - 1];
      updates.push({ range: `WA_Threads!A${row}:H${row}`,
        values: [[p.mobile, old[1] || p.name, now, old[3] ?? "", preview, old[5] ?? "0", old[6] || "bot", old[7] ?? ""]] });
    } else {
      fresh.push([p.mobile, p.name, now, "", preview, "0", "bot", ""]);
    }
  }
  await api.post("/values/WA_Messages!A:A:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS", { values: messages });
  if (fresh.length) await api.post("/values/WA_Threads!A:A:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS", { values: fresh });
  if (updates.length) await api.post("/values:batchUpdate", { valueInputOption: "RAW", data: updates });
}

// Several names may be given, in order of preference. With --watch we wait on
// all of them and send the first one Meta approves — a festival greeting that
// arrives in the wrong language beats one that arrives the day after.
const names = process.argv.slice(2).filter((a) => !a.startsWith("--") && !/^[\d,\s]+$/.test(a));
if (!names.length) {
  console.log("usage: node tools/broadcast.mjs <template> [more templates...] [--send|--watch] [--add 98765...]");
  process.exit(1);
}
const doSend = process.argv.includes("--send");
const watch = process.argv.includes("--watch");
const extra = (arg("--add") ?? "").split(",").map((s) => s.trim()).filter(Boolean);
const skip = new Set((arg("--skip") ?? "").split(",").map((s) => ten(s.trim())).filter(Boolean));
const image = arg("--image");
const params = (arg("--param") ?? "").split("|").map((s) => s.trim()).filter(Boolean);
const newest = Number(arg("--newest") || 0);

const api = await sheets();

const states = async () => (await Promise.all(names.map(templateState))).filter(Boolean);
const approved = (all) => names.map((n) => all.find((t) => t.name === n)).find((t) => t?.status === "APPROVED");

let all = await states();
if (!all.length) { console.log(`none of ${names.join(", ")} is at Meta.`); process.exit(1); }
let tpl = approved(all);

if (watch && !tpl) {
  console.log(`waiting on ${all.map((t) => `${t.name}=${t.status}`).join("  ")} — checking every 2 minutes.`);
  while (!tpl && all.some((t) => t.status === "PENDING")) {
    await new Promise((r) => setTimeout(r, 120_000));
    try {
      all = await states();
      tpl = approved(all);
      console.log(`  ${new Date().toLocaleTimeString("en-IN")} — ${all.map((t) => `${t.name}=${t.status}`).join("  ")}`);
    } catch (e) {
      // Keep the last known state and try again. A watch that gives up on a
      // network hiccup is worse than no watch, because it looks like it is
      // still running.
      console.log(`  ${new Date().toLocaleTimeString("en-IN")} — could not reach Meta (${e.message}); still waiting`);
    }
  }
  if (!tpl) {
    console.log(`\nSTOPPED: nothing was approved. ${all.map((t) => `${t.name}: ${t.status} ${t.rejected_reason ?? ""}`).join(" | ")}`);
    console.log("Nothing was sent.");
    process.exit(1);
  }
  console.log(`\nAPPROVED: ${tpl.name}. Sending.\n`);
}

if (!tpl) {
  console.log(`nothing approved yet — ${all.map((t) => `${t.name}=${t.status}`).join("  ")}. Add --watch to wait.`);
  process.exit(doSend ? 1 : 0);
}
const name = tpl.name;

const need = requirements(tpl);
if (need.image && !image) {
  console.log(`${name} has a picture in its header. Pass --image <public url>. Nothing sent.`);
  process.exit(1);
}
if (need.params !== params.length) {
  console.log(`${name} takes ${need.params} parameter(s); ${params.length} given. Pass --param "a|b". Nothing sent.`);
  process.exit(1);
}

const text = rendered(tpl);
const done = await alreadySent(api, text.slice(0, 40));
let list = (await recipients(api, extra)).filter((p) => !done.has(p.mobile) && !skip.has(p.mobile));
if (skip.size) console.log(`${skip.size} excluded by --skip.`);

if (done.size) console.log(`${done.size} already had this; skipping them.`);
if (newest) {
  const order = new Map((await api.get("/values/WA_Threads!A1:H3000")).values.slice(1)
    .map((r) => [ten(r[0]), r[2] || ""]));
  list.sort((a, b) => (order.get(b.mobile) ?? "").localeCompare(order.get(a.mobile) ?? ""));
  console.log(`newest ${newest} of ${list.length}, most recently active first.`);
  list = list.slice(0, newest);
}

if (list.length > DAILY_CAP) {
  console.log(`${list.length} recipients is over Meta's ${DAILY_CAP}-a-day limit. Sending the first ${DAILY_CAP}; re-run tomorrow for the rest.`);
  list = list.slice(0, DAILY_CAP);
}

console.log(`${doSend ? "SENDING" : "DRY RUN"} — ${list.length} people\n`);
if (!doSend) {
  for (const p of list) console.log(`   ${(p.name || "(no name)").padEnd(18)} ${p.mobile}`);
  console.log(`\nNothing sent. Add --send.`);
  process.exit(0);
}

const sent = [];
let failed = 0;
for (const p of list) {
  try {
    await send(p.mobile, name, 3, components(tpl, image, params));
    sent.push(p);
    console.log(`   sent ${(p.name || "(no name)").padEnd(18)} ${p.mobile}`);
  } catch (e) {
    failed++;
    console.log(`   FAIL ${(p.name || "(no name)").padEnd(18)} ${p.mobile}  ${e.message}`);
  }
  await new Promise((r) => setTimeout(r, 700));
}

if (sent.length) await logToInbox(api, sent, text);
console.log(`\nsent ${sent.length}, failed ${failed} — all written into the inbox`);
