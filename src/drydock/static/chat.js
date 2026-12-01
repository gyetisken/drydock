// One window. The sidebar picks a project, the thread shows what the crew did,
// the composer starts the next job. Everything in the thread arrived as an
// event from the server, so nothing here can claim progress that was not made.

const S = { projects: [], commands: [], runs: [], project: null, key: null, menu: -1,
  engines: [], models: [], engine: "claude", model: "opus",
  // Whether stop has already been asked once for the run in flight.
  stopAsked: false,
  // How much planning to spend. Empty is "work it out", which is what it
  // has always done; the other three are a person overruling that.
  depth: "" };

// What each one does, in the words somebody choosing would use. The
// notes are checked against what the profiles actually do: "fast" turns
// the diff review off and looks at the finished thing once rather than
// at every step, and saying "all the checks still run" about it was not
// true.
const DEPTHS = [
  { id: "", label: "Automatic",
    note: "reads your request and the repository, then picks one of the three below" },
  { id: "fast", label: "No plan",
    note: "starts now. Build, tests and the scope check still run; the diff review is skipped and the page is looked at once at the end" },
  { id: "balanced", label: "Plan first",
    note: "a written brief, acceptance criteria and your approval before anything changes" },
  { id: "deep", label: "Extra careful",
    note: "more time, three attempts instead of two, and the work split into at least four pieces" },
];// There is one way to run the crew and it is not a question anybody was
// answering. `api` still exists for anything headless - the CLI takes
// `--engine`, and CI has no account to be signed in as - but the window
// is a person at their own machine, signed in, and the picker only ever
// offered them a way to start paying per token by mistake.
window.S = S;
const $ = (id) => document.getElementById(id);

// How long a run took, said the way somebody waiting would say it.
function took(seconds) {
  const s = Math.round(seconds || 0);
  if (!s) return "done";
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return s % 60 ? `${m}m ${s % 60}s` : `${m}m`;
}

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const MK = { done: "✓", reverted: "✗", blocked: "✗", working: "▸", waiting: "·" };

/* ---------- thread ---------- */

// `before` puts the message above an existing one rather than at the end.
// Only the history uses it, to load older jobs in above the newer ones.
function say(who, html, cls = "", before = null) {
  const el = document.createElement("div");
  el.className = `msg ${cls}`;
  el.innerHTML = (who ? `<div class="from">${esc(who)}</div>` : "") + html;
  if (before) {
    before.parentNode.insertBefore(el, before);
    return el;
  }
  $("thread-inner").appendChild(el);
  $("thread").scrollTop = $("thread").scrollHeight;
  return el;
}

function youSaid(text, before = null) {
  say("", `<div class="bubble">${esc(text)}</div>`, "you", before);
}

/* ---------- live run ---------- */

const live = { items: new Map(), baseline: null, tests: null, reverted: 0,
               el: {}, crew: {} };

function elapsed(item) {
  if (!item.began) return "";
  const seconds = Math.round(((item.ended || Date.now()) - item.began) / 1000);
  if (seconds < 2) return "";
  // Floored, not rounded: 392 seconds shown as 7m is a minute longer than
  // it took and disagrees with the seconds beside it.
  return seconds < 90
    ? `${seconds}s`
    : `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

let ticking = 0;
function tick() {
  // One timer for the whole panel, started when something starts working
  // and stopped when nothing is. A timer per item leaks one per item.
  if (ticking) return;
  ticking = setInterval(() => {
    const working = [...live.items.values()].some(i => i.status === "working");
    if (!working) {
      clearInterval(ticking);
      ticking = 0;
      return;
    }
    live.el.plan?.querySelectorAll(".step.working .took").forEach(el => {
      const item = live.items.get(Number(el.closest(".step")
        ?.querySelector(".n")?.textContent));
      if (item) el.textContent = elapsed(item);
    });
  }, 1000);
}

function renderPlan() {
  if (!live.el.plan) return;
  const items = [...live.items.values()];
  live.el.plan.querySelector(".steps").innerHTML = items.map(i => `
      <div class="step ${i.status}">
        <span class="mk">${i.status === "working"
          ? '<span class="spin"></span>' : (MK[i.status] || "·")}</span>
        <span class="n mono">${i.id}</span>
        <div>
          <div class="ttl">${esc(i.plain || i.title)}${
            elapsed(i) ? `<span class="took mono">${elapsed(i)}</span>` : ""
          }</div>
          ${i.status === "working" && i.doing
            ? `<div class="doing"><span class="now">${esc(i.doing)}</span>${
                (i.steps || []).length > 1
                  ? `<span class="count">${i.steps.length} steps</span>` : ""
              }</div>
`
            : ""}
          ${i.note ? `<div class="why">${esc(i.note)}</div>` : ""}
          ${i.gates ? `<div class="gates">${i.gates}</div>` : ""}
          ${(i.talk || []).length ? `<div class="talk">${
            i.talk.map(t => `<div class="${t.who}"><b>${
              t.who === "asked" ? "Engineer asked" : "Planner settled it"
            }</b> ${esc(t.said)}</div>`).join("")
          }</div>` : ""}
          ${i.plain || (i.steps || []).length ? `<details class="more"
            data-item="${i.id}" ${
              // Open while it is working, unless somebody closed it. The
              // panel is rebuilt on every step, so the choice has to be kept
              // somewhere other than the element.
              (i.openHow === undefined ? i.status === "working" : i.openHow)
                ? "open" : ""
            }><summary>how</summary>
            <div class="tech">
              ${(i.steps || []).length ? `<div class="steps-list">${
                i.steps.slice(-60).map(x => `<div>${esc(x)}</div>`).join("")
              }</div>` : ""}
              ${i.plain ? `<b>${esc(i.title)}</b>
                <p>${esc(i.rationale || "")}</p>` : ""}
            </div></details>` : ""}
        </div>
      </div>`).join("");

  live.el.plan.querySelectorAll("details[data-item]").forEach(box => {
    box.addEventListener("toggle", () => {
      const item = live.items.get(Number(box.dataset.item));
      if (item) item.openHow = box.open;
    });
  });

  // The item being worked on is the one thing anyone is looking for, so it
  // is also kept in view when the plan is longer than the panel.
  const live_el = live.el.plan.querySelector(".step.working");
  if (live_el && !live.pinned) live_el.scrollIntoView({ block: "nearest" });
}

function renderStats() {
  const b = live.baseline;
  if (!b || !live.el.stats) return;
  const now = live.tests === null ? b.tests : live.tests;
  const landed = [...live.items.values()].filter(i => i.status === "done").length;
  const started = b.tests || b.failed || b.builds;
  const total = live.items.size;
  live.el.stats.innerHTML = `
    ${started ? `
      <div class="stat ${now < b.tests ? "bad" : "ok"}"><b>${now}</b><span>tests running</span></div>
      <div class="stat"><b>${b.tests}</b><span>before any change</span></div>`
    : `<div class="stat ${now ? "ok" : ""}"><b>${now}</b><span>tests exist now</span></div>`}
    <div class="stat"><b>${landed}${total ? ` / ${total}` : ""}</b><span>items landed</span></div>
    <div class="stat"><b>${live.reverted || 0}</b><span>rolled back</span></div>`;
}

// Each landed item offers its own diff, read back out of git on demand. It
// is not kept with the run: the commit is the record, and a second copy is a
// copy that can disagree with it.
// What each item left behind, from the run record. Nothing here is
// inferred: a field that was not written down is shown as not recorded,
// because a check nobody ran is not a check that passed.
function whatLanded(e) {
  const items = e.landed || [];
  if (!items.length) return "";
  return `<div class="landed">${items.map(it => `
    <div class="landed-item">
      <div class="landed-head">
        <span class="landed-plain">${esc(it.plain)}</span>
        ${it.commit
          ? `<code class="landed-commit">${esc(it.commit)}</code>`
          : `<span class="landed-commit flat">commit not recorded</span>`}
      </div>
      <div class="landed-facts">
        ${(it.checks || []).length
          ? it.checks.map(c =>
              `<span class="fact ${c.passed ? "ok" : "bad"}">
                 ${esc(c.name)}${c.command ? ` · <code>${esc(c.command)}</code>` : ""}
                 ${c.passed ? "passed" : "failed"}
               </span>`).join("")
          : `<span class="fact flat">no checks recorded</span>`}
        ${it.attempts > 1
          ? `<span class="fact flat">${it.attempts} attempts</span>` : ""}
        ${it.verified === false
          ? `<span class="fact flat">not verified on the branch</span>` : ""}
      </div>
      ${it.outstanding ? `<div class="landed-facts">
          <span class="fact bad">kept, with this against it</span>
          <span class="why">${esc(it.outstanding)}</span>
        </div>` : ""}
      ${noticedBy(it)}
      ${(it.files || []).length
        ? `<div class="landed-files">${
             it.files.map(f => `<code>${esc(f)}</code>`).join(" ")
           }</div>`
        : `<div class="landed-files flat">files not recorded</div>`}
    </div>`).join("")}</div>`;
}

// What the request was taken to mean, and what was read into it that
// nobody said. This is the one moment it can be caught: after approval it
// has been built against. Folded, because on a request that was already a
// brief there is nothing here worth a reader's eye - and the assumptions
// are open, because an assumption nobody reads is the failure this is for.
function understood(e) {
  const brief = (e.expanded || "").trim();
  const took = (e.assumptions || []).filter(a => (a || "").trim());
  if (!brief && !took.length) return "";
  return `<details class="understood">
    <summary>What this was taken to mean${
      took.length ? ` · ${took.length} assumption${took.length > 1 ? "s" : ""}` : ""
    }</summary>
    ${brief ? `<div class="took-it">${marked(brief)}</div>` : ""}
    ${took.length ? `<ul class="assumed">${
      took.map(a => `<li>${esc(a)}</li>`).join("")
    }</ul>` : ""}
    <p class="why">Nothing here was asked for — it is how the request was
       read. What you actually asked for wins over all of it. If a line is
       wrong, say so instead of approving.</p>
  </details>`;
}

// What the stations said and did not stop anything over.
//
// Three of them produce these - the engineer reports what it saw outside
// its scope, the reviewer what it read in the diff, the critic what it
// saw on the page - and all three used to be dropped on the floor. One
// reviewer wrote that a failure path could hang a request for the life
// of the process, approved the item correctly because the path is
// unreachable today, and the sentence existed only in a transcript
// nobody opens.
//
// They are shown apart from the things that refused, and apart from
// `outstanding`, which is a judgement an item was kept despite. These
// stopped nothing: they are true and somebody should know.
function noticedBy(it) {
  const said = it.noticed || [];
  if (!said.length) return "";
  return `<details class="noticed">
    <summary>${said.length} finding${said.length > 1 ? "s" : ""},
      which stopped nothing</summary>
    ${said.map(line => {
      const at = line.indexOf(": ");
      const who = at > 0 ? line.slice(0, at) : "";
      const what = at > 0 ? line.slice(at + 2) : line;
      return `<div class="noticed-one">
        ${who ? `<span class="fact flat">${esc(who)}</span>` : ""}
        <span class="why">${esc(what)}</span>
      </div>`;
    }).join("")}
  </details>`;
}

// What was planned and is not here. Named, with the reason that was
// recorded - a run that quietly omits them reads as a run that did
// everything.
function whatDidNot(e) {
  const items = e.missed || [];
  if (!items.length) return "";
  return `<div class="missed">
    <p class="why"><b>Not in the branch:</b></p>
    ${items.map(it => `<div class="missed-item">
      <span class="missed-plain">${esc(it.plain)}</span>
      <span class="fact flat">${esc(it.outcome)}</span>
      ${it.note ? `<div class="why">${esc(it.note)}</div>` : ""}
      ${noticedBy(it)}
    </div>`).join("")}
  </div>`;
}

// Taking the work, or throwing it away. The two things a finished run
// has always needed and never offered: until this existed the office
// said "nothing touched your main branch" and left somebody to finish
// the job in a terminal.
//
// Both ask twice. The first press says what would happen - which branch,
// how many commits, how many files - and the second one does it. Nothing
// here pushes, opens a pull request or touches a remote; that is the row
// above this one, and it is a different decision.
async function offerDelivery(msg, runId) {
  const row = msg.querySelector("#deliver-row");
  if (!row) return;
  const d = await (await fetch("/api/delivery/" + runId)).json();
  if (!d.ok) return;
  row.style.display = "flex";

  const draw = () => {
    const take = d.accept, drop = d.discard;
    if (!take.ok && !drop.ok) {
      row.innerHTML = `<span class="hint">${esc(take.why)}</span>`;
      return;
    }
    row.innerHTML = `
      ${take.ok ? `<button class="btn" data-take>Put it on
        <code>${esc(take.onto)}</code></button>` : ""}
      ${drop.ok ? `<button class="btn small ghost" data-drop>Throw it
        away</button>` : ""}
      <span class="hint" id="deliver-said">${esc(d.standing.why)}${
        take.ok ? ` · ${take.commits.length} commit(s),
        ${take.files.length} file(s)` : ""}</span>`;
    const said = row.querySelector("#deliver-said");

    // The second press. The plan is spelled out in the button itself, so
    // what is agreed to and what happens are the same sentence.
    const confirm = (btn, question, then) => {
      btn.onclick = () => {
        btn.textContent = question;
        btn.classList.add("danger");
        btn.onclick = then;
      };
    };

    const send = async (what, btn) => {
      row.querySelectorAll("button").forEach(b => { b.disabled = true; });
      said.textContent = "asking git…";
      const res = await fetch("/api/" + what, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run: runId, confirm: true }),
      });
      const out = await res.json();
      if (!out.ok) {
        row.innerHTML = `<span class="hint bad">${esc(out.reason)}</span>`;
        return;
      }
      row.innerHTML = `<span class="hint">${esc(out.reason)}</span>`;
    };

    const take_btn = row.querySelector("[data-take]");
    if (take_btn) {
      confirm(take_btn, `Merge into ${take.onto} — press again`,
              () => send("accept", take_btn));
    }
    const drop_btn = row.querySelector("[data-drop]");
    if (drop_btn) {
      confirm(drop_btn,
              `Delete ${drop.commits.length} commit(s) — press again`,
              () => send("discard", drop_btn));
    }
  };
  draw();
}

async function offerPullRequest(msg, runId) {
  const row = msg.querySelector("#pr-row");
  if (!row) return;
  const can = await (await fetch("/api/can-publish/" + runId)).json();
  row.style.display = "flex";
  if (!can.ok) {
    row.innerHTML = `<span class="hint">${esc(can.reason)}. The work is on its
      branch either way.</span>`;
    return;
  }
  row.innerHTML = `<button class="btn" id="open-pr">Open a pull request</button>
    <span class="hint" id="pr-said">As <b>${esc(can.author)}</b>, in draft.
    The description carries what each gate said about each commit.</span>`;
  row.querySelector("#open-pr").onclick = async (ev) => {
    ev.target.disabled = true;
    row.querySelector("#pr-said").textContent = "pushing the branch…";
    const res = await fetch("/api/publish", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run: runId, draft: true }),
    });
    const out = await res.json();
    if (!out.ok) {
      ev.target.disabled = false;
      row.querySelector("#pr-said").className = "hint bad";
      row.querySelector("#pr-said").textContent = out.reason;
      return;
    }
    row.innerHTML = `<span class="hint">Opened:
      <a href="${esc(out.url)}" target="_blank" rel="noopener">${esc(out.url)}</a></span>`;
  };
}

function showDiffLink(e) {
  // The run id is taken now rather than when the panel is opened. A resumed
  // job has a different session key from the run it is continuing, and the
  // commit belongs to the run.
  const runId = (S.key || "").replace(/-resumed$/, "");
  const msg = say("crew", `<div class="body">
    <p><b>Item ${e.id} landed.</b> ${esc(e.note)}</p>
    <details class="diff"><summary><span class="sum">See what changed</span></summary>
      <div class="patch"><div class="dl meta">reading the commit…</div></div>
    </details></div>`, "dim");
  const box = msg.querySelector("details");
  const out = msg.querySelector(".patch");
  box.addEventListener("toggle", async () => {
    if (!box.open || box.dataset.loaded) return;
    box.dataset.loaded = "1";
    try {
      const res = await fetch(`/api/diff/${encodeURIComponent(runId)}/${e.id}`);
      const r = await res.json();
      if (!r.ok) {
        out.innerHTML = `<div class="dl meta">${esc(r.reason)}</div>`;
        return;
      }
      out.innerHTML = paint(r.patch) +
        (r.clipped ? `<div class="dl meta">The rest is not shown. An item this
          large cannot be read as one change.</div>` : "");
      msg.querySelector(".sum").textContent =
        `What changed in item ${e.id} · ${r.commit}`;
    } catch (err) {
      // A panel stuck on "reading the commit" is worse than one that says
      // what went wrong, because it looks like it is still working.
      out.innerHTML = `<div class="dl meta">Could not read the commit: ${
        esc(String(err))}</div>`;
      box.dataset.loaded = "";
    }
  });
}

// Colouring a diff is four lines of CSS and makes the difference between a
// wall of text and something a person will actually read.
function paint(patch) {
  return patch.split("\n").map(line => {
    const cls = line.startsWith("+++") || line.startsWith("---") ? "meta"
      : line.startsWith("+") ? "add"
      : line.startsWith("-") ? "del"
      : line.startsWith("@@") ? "hunk"
      : line.startsWith("diff ") || line.startsWith("index ") ? "meta" : "";
    return `<div class="dl ${cls}">${esc(line) || "&nbsp;"}</div>`;
  }).join("");
}

// A tool call as a sentence. The raw line is the tool name followed by its
// arguments, which is readable only if you already know the tool.
function readable(detail) {
  const text = String(detail || "");
  const tool = text.split(" ")[0];
  const path = (/(?:file_path|path|notebook_path)=([^\s,]+)/.exec(text) || [])[1];
  const short = path ? path.split("/").slice(-2).join("/") : "";
  const command = (/command=(.+?)(?:, description=|$)/.exec(text) || [])[1];

  if (tool === "Write") return `Writing ${short || "a file"}`;
  if (tool === "Edit" || tool === "MultiEdit") return `Editing ${short || "a file"}`;
  if (tool === "Read") return `Reading ${short || "a file"}`;
  if (tool === "Glob" || tool === "Grep") return `Searching the project`;
  if (tool === "Bash") {
    const c = (command || "").trim();
    if (/\btest\b/.test(c)) return "Running the tests";
    if (/^(npm|pnpm|yarn) (i|install|ci)\b/.test(c)) return "Installing dependencies";
    if (/^(npm|pnpm|yarn) run build|^mvn|^gradle|^go build|^cargo build/.test(c))
      return "Building";
    if (/^(ls|cat|find|head|tail|wc)\b/.test(c)) return "Looking around";
    return c ? `Running ${c.split(" ").slice(0, 3).join(" ")}` : "Running a command";
  }
  if (tool === "thinking") return "";
  return "";
}

// Just enough markdown for an answer: paragraphs, code, lists, bold. Not a
// renderer - an answer that arrives as one wall of text is an answer nobody
// reads, and pulling in a library for four shapes is not worth it.
function marked(text) {
  const safe = esc(text || "");
  return safe
    .replace(/```([\s\S]*?)```/g, (_, code) => `<pre class="block">${code.trim()}</pre>`)
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .split(/\n{2,}/)
    .map(para => {
      if (para.startsWith("<pre")) return para;
      const lines = para.split("\n");
      if (lines.every(l => /^\s*[-*]\s/.test(l))) {
        return "<ul>" + lines.map(l =>
          `<li>${l.replace(/^\s*[-*]\s/, "")}</li>`).join("") + "</ul>";
      }
      return `<p>${para.replace(/\n/g, "<br>")}</p>`;
    })
    .join("");
}

function toolLine(agent, detail) {
  if (!live.el.tools) return;
  live.el.tools.querySelector("details").style.display = "";
  const box = live.el.tools.querySelector(".lines");
  const row = document.createElement("div");
  row.className = "toolline";
  row.textContent = `${agent}  ${detail}`;
  box.appendChild(row);
  const n = box.children.length;
  live.el.tools.querySelector("summary").textContent =
    `${n} step${n === 1 ? "" : "s"} taken`;
}

const on = {
  "run.started": (e) => {
    S.skillsOn = e.skills || [];
    Office.reset();
    const NEEDS = {
      Verifier: "baseline", Analyst: "analyst",
      Architect: "planner", Designer: "planner", Planner: "planner",
      Engineer: "engineer", Inspector: "engineer", Reviewer: "engineer",
      Critic: "engineer",
    };
    Object.entries(NEEDS).forEach(([who, stage]) => {
      if (e.stages && !e.stages.includes(stage)) {
        Office.at(who, "skipped", "this job stops before this desk");
      }
    });
    drawOffice();
    // Somebody said hello. Which repository is being looked at, and the
    // drawer of steps taken, are both worth having when a question is
    // answered out of a codebase - and neither is worth having under a
    // hello, where they are the machinery showing through.
    if (e.chatting) return;
    say("crew", `<div class="body"><p>Looking at <b>${esc(e.repo)}</b> ·
      ${esc(e.toolchain)}${e.skills.length ? ` · skill <code>${esc(e.skills[0])}</code>` : ""}</p></div>`);
    // Hidden until there is something to put in it: a job that uses no tools
    // should not leave an empty drawer sitting in the thread.
    live.el.tools = say("", `<details class="tools" style="display:none">
      <summary>working</summary><div class="lines"></div></details>`)
      .querySelector("details").parentElement;
  },
  "baseline": (e) => {
    live.baseline = e;
    station("Verifier", "done", e.green
      ? `${e.tests} tests pass before anything is touched`
      : `${e.failed} failing before anything is touched`);
    const nothing = !e.tests && !e.failed && !e.builds;
    const opening = nothing
      ? `There is nothing here yet - no build, no suite. Nothing can be verified
         until an item creates a way to run something, which is what the first
         item is for.`
      : e.green
      ? `The suite is green before anything is touched: <b>${e.tests} tests</b> pass.`
      : `The suite is <b>not green</b>: ${e.failed} failing. Nothing after this can be called a regression.`;
    const msg = say("crew", `<div class="body"><p>${opening}</p>
      <div class="card"><div class="stats"></div></div></div>`);
    live.el.stats = msg.querySelector(".stats");
    renderStats();
  },
  "agent.tool": (e) => {
    const was = remember(e.agent);
    was.tool_calls += 1;
    was.tools.push({ what: e.what, detail: e.detail, at: e.at });
    if (was.tools.length > 40) was.tools.shift();
    if (Office.picked() === e.agent) drawDetail();
    toolLine(e.agent, e.detail);
    // While an item is running, what the engineer is doing right now belongs
    // on that item. The drawer at the top of the thread holds everything;
    // nobody watching a job wants to go and open it.
    const item = live.items.get(live.current);
    if (!item || item.status !== "working") return;
    const said = readable(e.detail);
    if (!said) return;
    item.doing = said;
    item.steps = (item.steps || []);
    if (item.steps[item.steps.length - 1] !== said) item.steps.push(said);
    renderPlan();
  },
  // Cost is still recorded and still reported in Settings, where a question
  // about money belongs. It is not what anyone watching a job wants to know.
  "spend": () => {},
  "agent.state": (e) => {
    const was = remember(e.agent);
    was.visits.push({ state: e.state, note: e.note, at: e.at });
    if (e.state === "working") was.began = was.began || e.at;
    else was.ended = e.at;
    station(e.agent, e.state, e.note);
    if (e.state === "working") running(true, `${e.agent}: ${e.note}`);
  },
  "survey": (e) => {
    say("analyst", `<div class="body"><p>${e.findings.length} findings,
      ${e.risks.length} risks.</p>
      <div class="card"><h4>What could go wrong</h4>
      ${e.risks.slice(0, 4).map(r => `<p class="why">${esc(r.slice(0, 260))}</p>`).join("")}
      </div></div>`, "dim");
  },
  // What the designer decided, shown rather than buried in a prompt.
  "look": (e) => {
    const swatches = (e.palette || []).map(c => {
      const hex = (/#[0-9a-fA-F]{3,8}/.exec(c) || [])[0] || "#888";
      return `<span class="swatch" title="${esc(c)}"
        style="background:${esc(hex)}"></span>`;
    }).join("");
    say("designer", `<div class="body">
      <p>${esc(e.idea || "")}</p>
      <div class="card look">
        <div class="brandline">
          <div class="mark-box">${e.logo_svg || ""}</div>
          <div><div class="swatches">${swatches}</div>
          <p class="why">${esc(e.logo_reasoning || "")}</p></div>
        </div>
        <h4>Type</h4><p class="why">${esc(e.type_scale || "")}</p>
        <h4>Layout</h4><p class="why">${esc(e.layout || "")}</p>
        <h4>Voice</h4><p class="why">${esc(e.words || "")}</p>
        ${(e.avoid || []).length ? `<h4>Deliberately not</h4>
          <p class="why">${esc((e.avoid || []).join(" · "))}</p>` : ""}
      </div></div>`);
  },
  "qa": (e) => {
    const mark = { met: "ok", missing: "no", "could not check": "flat" };
    const checks = (e.checks || []).map(c =>
      `<div class="finding ${mark[c.verdict] || "flat"}">
         <b>${esc(c.verdict)}</b>
         <span>${esc(c.claim)}${c.evidence
           ? ` — <i>${esc(c.evidence.slice(0, 90))}</i>` : ""}${c.why
           ? `<br><i>${esc(c.why)}</i>` : ""}</span>
       </div>`).join("");
    const broken = (e.broken || []).map(b =>
      `<div class="finding no"><b>broken</b><span>${esc(b)}</span></div>`).join("");
    // What was pressed, and what was deliberately not. "Not pressed" and
    // "pressed and nothing happened" are different things to know.
    const pressed = (e.pressed || []).length
      ? `<details class="tools"><summary>${e.pressed.length} control${
          e.pressed.length === 1 ? "" : "s"}</summary><div class="lines">${
          e.pressed.map(p => `<div>${p.tried ? "pressed" : "not pressed"} · ${
            esc(p.said)} — ${esc(p.did)}</div>`).join("")}</div></details>`
      : "";
    // What somebody looking said, kept apart from what was measured. The
    // difference is the whole arrangement and collapsing it into one list
    // would undo it.
    const noticed = (e.noticed || []).map(n =>
      `<div class="finding seen"><b>looks wrong</b><span>${esc(n)}</span></div>`).join("");
    const unchecked = (e.unchecked || []).map(u =>
      `<div class="finding flat"><b>not checked</b><span>${esc(u)}</span></div>`).join("");
    say("crew", `<div class="body">
      <p><b>${e.builds ? "It builds" : "It does not build"}</b> ·
        ${e.tests} test${e.tests === 1 ? "" : "s"}${e.failing
          ? `, <b>${e.failing} failing</b>` : ""}${e.tests
            ? "" : " — a suite of nothing is green and proves nothing"}</p>
      <p class="why">${esc(e.serving)}${e.page ? "" : " — not a page, so nothing was looked at"}</p>
      ${e.checks && e.checks.length
        ? `<p class="why">${esc(e.said)}</p>` : ""}
      ${broken + checks + noticed + unchecked
        ? `<div class="findings">${broken}${checks}${noticed}${unchecked}</div>` : ""}
      ${pressed}
      <p class="hint">Nothing was changed. The suite, the measurements and the
      presses are arithmetic. Anything marked <i>looks wrong</i> is somebody's
      eye and can be mistaken; anything marked <i>could not check</i> needed
      something this cannot do.</p></div>`);
  },
  "review": (e) => {
    const found = (e.findings || []).length + (e.counted || []).length;
    const counted = (e.counted || []).map(c =>
      `<div class="finding counted"><b>counted</b>
       <span>${esc(c)}</span></div>`).join("");
    const findings = (e.findings || []).map(f =>
      `<div class="finding${f.sure ? "" : " unsure"}">
         <b>${esc(f.where)}</b>
         <span>${esc(f.what)}</span>
         ${f.sure ? "" : '<i>not checked, worth a look</i>'}
       </div>`).join("");
    const good = (e.good || []).map(g =>
      `<div class="finding good"><b>right as it is</b>
       <span>${esc(g)}</span></div>`).join("");
    say("crew", `<div class="body">
      <p>${esc(e.verdict || e.about)}</p>
      <p class="why">${esc(e.about)}${found
        ? ` · ${found} thing${found === 1 ? "" : "s"} to look at`
        : " · nothing to report"}</p>
      ${counted + findings + good
        ? `<div class="findings">${counted}${findings}${good}</div>` : ""}
      <p class="hint">Nothing was changed. This is a reading, not a job.</p>
      </div>`);
  },
  // The floor, said out loud. It was carried, it raised the attempts and
  // the turns, and the window never mentioned it - so a run that had been
  // quietly made more careful looked exactly like one that had not.
  "policy.raised": (e) => {
    say("crew", `<div class="body"><p><b>Taking this one seriously.</b>
      ${esc(e.why)}.</p><p class="why">${esc(e.say || "")} You can overrule
      it with the control beside the model, but the reason above is why it
      was raised.</p></div>`, "dim");
  },
  // And the one case where the floor overrules the router outright.
  "plan.required": (e) => {
    say("crew", `<div class="body"><p><b>This one gets a plan.</b>
      ${esc(e.note)}: ${esc(e.why)}.</p><p class="why">A short sentence
      about a dangerous thing reads like any other short sentence, so what
      it names decides this rather than how long it is. You will be shown
      the plan before anything is changed.</p></div>`, "dim");
  },
  "plan.skipped": (e) => {
    say("crew", `<div class="body"><p class="why">Going straight to it —
      ${esc(e.why)}. Every change is still its own commit and still has to
      pass the checks, so it can be undone if it is not what you meant.</p>
      </div>`, "dim");
  },
  "plan.ready": (e) => {
    const msg = say("planner", `<div class="body"><p>${esc(e.summary)}</p>
      ${understood(e)}
      <div class="card"><h4>${e.items.length} items</h4><div class="steps"></div></div>
      <div class="actions">${S.alreadyApproved || e.approved
        ? `<span class="hint working-now">Approved · working through it, one item
           at a time</span>`
        : `<button class="btn" id="approve">Approve and start</button>
           <span class="hint" id="planhint">Nothing is changed until you approve.</span>`
      }</div></div>`);
    live.el.plan = msg.querySelector(".card");
    station("Planner", "done", `${e.items.length} items, waiting for you`);
    // The note under an item is its state, not its reasoning. The reasoning
    // is behind "how", where somebody who wants it can go and get it.
    e.items.forEach(i => live.items.set(i.id, { ...i, status: "waiting", note: "" }));
    renderPlan(); renderStats();
    const button = msg.querySelector("#approve");
    if (button) button.onclick = async (ev) => {
      ev.target.disabled = true;
      msg.querySelector("#planhint").textContent = "working, one item at a time";
      running(true, "working through the plan");
      await fetch("/api/approve/" + S.key, { method: "POST" });
    };
  },
  "item.start": (e) => {
    live.current = e.id;
    const i = live.items.get(e.id);
    if (i) {
      i.status = "working";
      i.note = "";
      i.gates = "";
      i.doing = "getting started";
      i.steps = [];
      // "Is it still going" was the most asked question about this program,
      // and the answer was a spinner, which answers a different one.
      i.began = Date.now();
      i.ended = 0;
      tick();
      renderPlan();
    }
    Office.at("Engineer", "working", `item ${e.id}: ${e.title}`);
    Office.send("Engineer");
    drawOffice();
  },
  "gate": (e) => {
    // Not a gate: the engineer stopping to ask, and the planner settling
    // it. Shown because it is the one place two stations actually talk, and
    // because an item that was about to be done twice and reverted is
    // instead done once.
    if (e.who === "asked" || e.who === "answered") {
      const item = live.items.get(e.id);
      if (item) {
        item.talk = (item.talk || []).concat({ who: e.who, said: e.note });
        renderPlan();
      }
      say(e.who === "asked" ? "engineer" : "planner",
        `<div class="body"><p class="${e.who === "asked" ? "asking" : ""}">${
          esc(e.note)}</p>${e.who === "asked"
            ? '<p class="why">Nothing was written. It is waiting to be told.</p>'
            : '<p class="why">Settled. The engineer carries on with that.</p>'
        }</div>`, "dim");
      return;
    }
    // Which desk this belongs to is decided by the server. What used to be
    // here was `[e.who] || "Reviewer"`, so a restart and a split - neither
    // of which is a verdict - were both shown as the Reviewer passing the
    // item, on an item the Reviewer had not read.
    const who = e.station;
    const item = live.items.get(e.id);
    if (!who) {
      if (item) {
        item.gates = (item.gates || "") +
          `<span class="gate flat">${esc(e.note || e.who)}</span>`;
        renderPlan();
      }
      return;
    }
    // Each gate reports itself on the item it judged, so the plan shows how
    // far through the three checks a change actually got.
    if (item) {
      item.gates = (item.gates || "") +
        `<span class="gate ${e.passed ? "ok" : "no"}">${esc(who)} ${
          e.passed ? "passed it" : "sent it back"}</span>`;
      renderPlan();
    }
    const was = remember(who);
    was.gates.push({ item: e.id, passed: e.passed, note: e.note, at: e.at });
    if (Office.picked() === who) drawDetail();
    if (e.passed) { Office.send(who); Office.at(who, "done", e.note); drawOffice(); return; }
    Office.bounce(who);
    Office.at(who, "failed", e.note);
    Office.at("Engineer", "working", "told to try again");
    drawOffice();
    say("crew", `<div class="body"><p><b>${esc(e.who === "inspector"
      ? "The inspector refused item " + e.id
      : e.who === "critic" ? "The critic refused item " + e.id
      : "The reviewer refused item " + e.id)}.</b>
      ${esc(e.note)}</p><p class="why">The suite was green. That is not the same
      as the change being right, which is what this desk is for.</p></div>`, "dim");
  },
  "item.done": (e) => {
    // Every landed item is its own commit, so the diff can be shown exactly
    // as the repository holds it rather than as something reconstructed.
    if (e.outcome === "done") { showDiffLink(e); Pv.refresh(); }
    const i = live.items.get(e.id);
    if (i) {
      i.status = e.outcome;
      i.ended = Date.now();
      i.note = e.note + (e.attempts > 1 ? ` · ${e.attempts} attempts` : "");
      renderPlan();
    }
    const m = /(\d+) tests/.exec(e.note || "");
    if (m) live.tests = parseInt(m[1], 10);
    const judged = e.outcome === "done" || e.outcome === "reverted";
    if (e.outcome === "done") Office.land();
    else if (judged) Office.bounce("Verifier");
    if (judged) {
      station("Verifier", e.outcome === "done" ? "done" : "failed",
        e.outcome === "done"
          ? `item ${e.id} held the suite, so it stays`
          : `item ${e.id} did not hold the suite, so it was rolled back`);
    }
    renderStats();
    if (e.outcome === "out_of_budget") {
      say("crew", `<div class="body"><p><b>Stopped at item ${e.id}: the run reached
        its spending limit.</b></p><p class="why">This item was not attempted and
        nothing was rolled back. Everything before it is committed, and the job can
        be carried on from the project view.</p></div>`);
    } else if (e.outcome === "stopped") {
      say("crew", `<div class="body"><p><b>Stopped before item ${e.id}.</b></p>
        <p class="why">You asked it to stop. The tree is clean and the job can be
        carried on from the project view.</p></div>`);
    } else if (e.outcome !== "done") {
      say("crew", `<div class="body"><p><b>Item ${e.id} was rolled back.</b>
        ${esc(e.note)}</p><p class="why">The tree is back where it was. Nothing after
        this item was attempted, because each one assumes the last one landed.</p></div>`);
    }
  },
  "resumed": (e) => {
    say("crew", `<div class="body"><p class="why">${esc(e.note)}</p></div>`, "dim");
  },
  "stopping": (e) => {
    say("crew", `<div class="body"><p>Stopping. ${esc(e.note)}</p></div>`, "dim");
  },
  // The run was given a clock and the clock ran out. Said in its own
  // right rather than as another stop, because "it was stopped" and
  // "it ran out of time" are different things to read afterwards: one
  // was somebody's decision and the other was the bound they set.
  "deadline": (e) => {
    say("crew", `<div class="body deadline">
      <p><b>Time is up.</b> ${esc(e.note)}</p>
      <p class="why">The workers of this run have been ended and nothing
         further will start. What landed before this is committed and
         stays; the item in flight was thrown away unfinished.</p>
    </div>`, "dim");
  },
  // An answer, not a job. No plan, no items, no branch.
  "answer": (e) => {
    say("crew", `<div class="body answer">${marked(e.text)}${
      e.remembered
        ? `<p class="why remembered">Answered earlier and nothing in the
           repository has changed since, so it was not read for again.</p>`
        : ""
    }</div>`);
    running(false);
    $("go").disabled = false;
  },
  // How long that took, and which part of it was the work rather than the
  // checking. It was asked after every run and answered with a guess.
  "pace": (e) => {
    const lines = (e.lines || []).map(esc);
    if (!lines.length) return;
    say("crew", `<div class="body pace">
      <p>${lines[0]}</p>
      ${lines.length > 1
        ? `<ul>${lines.slice(1).map(l => `<li>${l}</li>`).join("")}</ul>`
        : ""}
      ${e.working && e.checking
        ? `<p class="why">${Math.round(e.working / (e.working + e.checking) * 100)}%
           of the item time was writing code; the rest was the four gates
           reading it.</p>`
        : ""}
    </div>`, "dim");
  },

  "run.summary": (e) => {
    running(false);
    $("go").disabled = false;
    Keys.notify(
      e.read_only ? "drydock finished reading" : `${e.done} of ${e.total} items landed`,
      e.read_only ? "Nothing was changed." :
        `${S.projects.find(p => p.path === S.project)?.name || "The project"} · ` +
        // Time, not money. On a subscription the dollar figure is an
        // estimate of what the API would have charged and nobody is
        // billed it, so it is only shown when somebody asked for it.
        // The number itself is still on the run record either way.
        (e.cost_shown
          ? `$${(e.cost || 0).toFixed(2)} ${e.cost_is_enforced ? "of a capped budget" : "observed"}`
          : took(e.seconds)));
    drawOffice();
    if (e.read_only) {
      const kept = e.remembered
        ? `<p class="why">${e.remembered} facts about this repository were kept,
           so the next job here starts from them.</p>`
        : "";
      say("crew", `<div class="body"><p>That was a read, not a change. Nothing in
        your repository was touched.</p>${kept}</div>`);
      return;
    }
    const b = live.baseline;
    const now = live.tests === null ? (b ? b.tests : 0) : live.tests;
    const suite = b && (b.tests || b.failed)
      ? `The suite is at <b>${now} tests</b>, against ${b.tests} before any of
         this started.`
      : now
      ? `There are <b>${now} tests</b> where there were none.`
      : "";
    const kept = e.remembered
      ? `${e.remembered} facts about this repository were kept, so the next job
         here starts from them instead of reading it all again.`
      : "";
    const finished = e.done === e.total && e.total > 0;
    const msg = say("crew", `<div class="body">
      <p><b>${e.done} of ${e.total} items landed.</b> ${suite}</p>
      <p class="why">Each one is its own commit on
      <code>${esc(e.branch || "the run's branch")}</code>, and nothing
      touched your main branch. ${kept}</p>
      ${whatLanded(e)}
      ${whatDidNot(e)}
      ${e.integration_error
        ? `<p class="why bad">${esc(e.integration_error)}</p>` : ""}
      <div class="actions" id="deliver-row" style="display:none"></div>
      <div class="pr" id="pr-row" style="display:none"></div>
      ${e.url ? `<div class="live-link">
        <span class="dot ok"></span>
        <span>It is running at
          <a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.url)}</a></span>
        <button class="btn small ghost" id="stop-preview">Stop it</button>
      </div>` : finished ? `<div class="actions">
        <button class="btn" id="open-it">Open it</button>
        <span class="hint" id="open-said">Starts the project and opens it in a tab.</span>
      </div>` : ""}</div>`);

    if (e.url) { Pv.url = e.url; $("pv-url").value = e.url; Pv.refresh(); }

    // A finished run is only finished when somebody else can look at it.
    // Everything needed for that was recorded while the work happened.
    if (e.done) {
      const id = (S.key || "").replace(/-resumed$/, "");
      offerDelivery(msg, id);
      offerPullRequest(msg, id);
    }

    const stopper = msg.querySelector("#stop-preview");
    if (stopper) stopper.onclick = async () => {
      stopper.disabled = true;
      await fetch("/api/preview", {
        method: "DELETE", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: S.project }),
      });
      msg.querySelector(".live-link").innerHTML =
        `<span class="hint">Stopped. Run it again from the command below.</span>`;
    };

    const open = msg.querySelector("#open-it");
    if (open) open.onclick = async () => {
      const said = msg.querySelector("#open-said");
      open.disabled = true;
      said.textContent = "starting it…";
      const res = await fetch("/api/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: S.project }),
      });
      const body = await res.json();
      open.disabled = false;
      if (!body.ok) {
        said.className = "hint bad";
        said.textContent = body.reason;
        return;
      }
      said.className = "hint";
      said.innerHTML = `running <code>${esc(body.command)}</code> at
        <a href="${esc(body.url)}" target="_blank" rel="noopener">${esc(body.url)}</a>`;
      window.open(body.url, "_blank", "noopener");
    };
  },
  // Opened by itself, now that nobody is pressing a button for it.
  "published": (e) => {
    if (e.ok) {
      say("crew", `<div class="body"><div class="live-link">
        <span class="dot ok"></span>
        <span>A draft pull request is open as <b>${esc(e.author)}</b>:
          <a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.url)}</a></span>
      </div><p class="why">It carries what each gate said about each commit,
      and what was planned and did not land.</p></div>`);
    } else {
      say("crew", `<div class="body"><p class="why">No pull request:
        ${esc(e.reason)}. The work is on its branch either way.</p></div>`, "dim");
    }
  },
  "preview.failed": (e) => say("crew", `<div class="body"><p>The work is done,
    but starting it did not go well.</p><pre class="why">${esc(e.detail)}</pre></div>`,
    "dim"),
  "run.error": (e) => (running(false),
    Keys.notify("drydock stopped", e.detail), say("crew", `<div class="body"><p class="why">${esc(e.detail)}</p></div>`)),
  "awaiting.approval": () => {
    running(false);
    Keys.notify("A plan is waiting for you", "Nothing is changed until you approve it.");
  },
};

function watch(key, { already = false } = {}) {
  S.key = key;
  // Reattaching to a job that is already running. The plan is replayed from
  // the feed, so without this the approve button comes back for a plan that
  // was approved twenty minutes ago - and pressing it starts nothing, which
  // is worse than it looking wrong.
  S.alreadyApproved = already;
  live.items.clear(); live.tests = null; live.baseline = null; live.crew = {};
  S.crew = null;
  live.reverted = 0; live.el = {};
  Office.reset();
  const src = new EventSource("/api/stream/" + key);
  src.onmessage = (m) => {
    const e = JSON.parse(m.data);
    (on[e.kind] || (() => {}))(e);
  };
}

/* ---------- the office ---------- */

// The room itself lives in office.js and is built once. This half only says
// what changed: who is at which desk, what is on the board, and where the
// item currently is. Everything that moves, moves there.

const WORDS = {
  idle: "waiting for the station before it",
  working: "working",
  done: "done",
  skipped: "not needed for this job",
  failed: "sent it back",
  // Two states only a finished run can be in. Both exist because "idle"
  // was being shown for them, and "waiting for the station before it" is
  // a lie about a run that stopped an hour ago.
  cut: "the run ended before this reported",
  never: "never ran in this job",
};

// What each station did, kept as it arrives so the detail pane has
// something to show. The states themselves live in office.js; this is the
// history behind them, and nothing in it is computed - every line is one
// event that was received.
function remember(id) {
  if (!live.crew[id]) {
    live.crew[id] = { visits: [], tools: [], tool_calls: 0, gates: [],
                      began: null, ended: null };
  }
  return live.crew[id];
}

function crewOf(id) {
  // A finished run read back from disk, or the one happening now. The
  // record from the server wins: it was built from the whole log, and the
  // browser only ever sees what arrived after it connected.
  return (S.crew && S.crew[id]) || live.crew[id] || null;
}

function station(id, state, note) {
  Office.at(id, state, note);
  drawLegend();
  drawDetail();
}

const MARK_STATE = { done: "\u2713", working: "\u25b8", skipped: "\u2013",
                     failed: "\u2717", idle: "\u00b7", cut: "\u2014",
                     never: "\u00b7" };

function drawLegend() {
  const picked = Office.picked();
  // Buttons rather than divs. The room is a canvas, so clicking a desk can
  // never be the only way in: this list is the half that works with a
  // keyboard and with a screen reader.
  $("who-list").innerHTML = Office.states().map(s => `
    <button type="button" class="who-row ${s.state}${s.id === picked ? " on" : ""}"
      data-who="${esc(s.id)}" aria-pressed="${s.id === picked}">
      <span class="mk">${MARK_STATE[s.state] || "\u00b7"}</span>
      <b>${esc(s.id)}</b>
      <span class="st">${esc(
        // For a station that was cut off or never ran, the last thing it
        // said is the wrong line to show: "running the build and the
        // suite" under a desk that stopped reads as a desk still running.
        s.state === "cut" || s.state === "never"
          ? WORDS[s.state] : s.note || WORDS[s.state] || s.state)}</span>
      ${s.code ? '<span class="tag">no model, just code</span>' : ""}
    </button>`).join("");
  $("who-list").querySelectorAll("[data-who]").forEach(b =>
    (b.onclick = () => Office.pick(b.dataset.who)));

  $("shelf").innerHTML = (S.skillsOn || []).length
    ? S.skillsOn.map(n => `<code>${esc(n)}</code>`).join("")
    : `<i>none for this job - the crew is working from the repository alone</i>`;
}

// One station, in as much detail as was actually recorded. Everything here
// is read off events: a field nobody wrote says so rather than being filled
// in with something plausible.
function drawDetail() {
  const box = $("who-detail");
  if (!box) return;
  const id = Office.picked();
  if (!id) {
    box.innerHTML = `<p class="hint">Pick a desk to see what that station
      did.</p>`;
    return;
  }
  const now = Office.states().find(s => s.id === id) || {};
  const was = crewOf(id) || {};
  const span = was.seconds === null || was.seconds === undefined
    ? "" : `<span class="fact flat">${was.seconds}s working</span>`;
  const visits = (was.visits || []).length;

  box.innerHTML = `
    <div class="wd-head">
      <b>${esc(id)}</b>
      <span class="fact ${now.state === "done" ? "ok"
        : now.state === "failed" ? "bad" : "flat"}">${
        esc(WORDS[now.state] || now.state || "not recorded")}</span>
      ${now.code ? '<span class="fact flat">no model, just code</span>' : ""}
    </div>
    <p class="why">${esc(now.role || "")}</p>
    <p class="why last">${esc(now.note || "nothing reported yet")}</p>
    <div class="wd-facts">
      <span class="fact flat">${was.began
        ? `started ${esc(was.began)}` : "start not recorded"}</span>
      <span class="fact flat">${was.ended
        ? `last reported ${esc(was.ended)}` : "end not recorded"}</span>
      ${span}
      ${visits > 1 ? `<span class="fact flat">${visits} turns at the desk</span>` : ""}
    </div>
    ${(was.gates || []).length ? `<div class="wd-list">
      <h5>What it decided</h5>
      ${was.gates.map(g => `<div class="wd-row">
        <span class="fact ${g.passed ? "ok" : "bad"}">item ${g.item} ${
          g.passed ? "passed" : "sent back"}</span>
        <span class="why">${esc(g.note || "nothing said")}</span>
      </div>`).join("")}</div>` : ""}
    ${id === "Engineer" && (was.tools || []).length ? `<p class="hint">
      Everything a worker does inside an item is recorded against this desk,
      including the gates that judge that item. Per-station attribution is
      not recorded yet.</p>` : ""}
    ${(was.tools || []).length ? `<div class="wd-list">
      <h5>What it did${was.tool_calls > (was.tools || []).length
        ? ` <span class="why">(last ${was.tools.length} of ${was.tool_calls})</span>`
        : ""}</h5>
      ${was.tools.slice().reverse().map(t => `<div class="wd-row">
        <span class="mono dim">${esc(t.at || "")}</span>
        <span class="why">${esc(t.detail || t.what || "")}</span>
      </div>`).join("")}</div>`
      : `<p class="hint">No tool calls recorded for this station.</p>`}`;
}

// Said once, not per draw: the list beside the room can be used before the
// room has ever been mounted.
Office.onPick(() => {
  drawLegend();
  drawDetail();
  // The list and the room are above it, so on a short window the pane
  // opens out of sight - which looks exactly like nothing happening.
  const box = $("who-detail");
  if (box) box.scrollIntoView({ block: "nearest", behavior: "smooth" });
});

function drawOffice() {
  Office.mount($("room"));
  const items = [...live.items.values()];
  Office.board(items, items.filter(i => i.status === "done").length);
  const b = live.baseline;
  if (b) {
    const now = live.tests === null ? b.tests : live.tests;
    Office.suite(now, b.tests, !!(b.tests || b.failed || b.builds));
  } else {
    Office.suite(null, 0, false);
  }
  drawLegend();
  drawDetail();
}

function view(which) {
  $("thread").style.display = which === "thread" ? "" : "none";
  $("office").style.display = which === "office" ? "" : "none";
  document.querySelectorAll("#views button").forEach(b =>
    b.classList.toggle("on", b.dataset.view === which));
  if (which === "office") drawOffice(); else Office.pause();
}
document.querySelectorAll("#views button").forEach(b =>
  (b.onclick = () => view(b.dataset.view)));

/* ---------- the project, while it is being built ---------- */

// A split pane rather than a tab. The point is to watch the thing change as
// items land, and you cannot watch it change if looking at it means leaving
// the run.
const Pv = {
  open: false,
  url: "",
  // What the server last observed at this url, or null when nothing has
  // been observed yet. Never assumed.
  seen: null,

  async show() {
    Pv.open = true;
    $("preview").style.display = "flex";
    document.body.classList.add("split");
    $("toggle-preview").classList.add("on");
    if (!S.project) { Pv.say("Choose a project first."); return; }
    await Pv.start();
  },

  hide() {
    Pv.open = false;
    $("preview").style.display = "none";
    document.body.classList.remove("split");
    $("toggle-preview").classList.remove("on");
  },

  say(text, bad = false) {
    $("pv-body").innerHTML =
      `<p class="empty ${bad ? "bad" : ""}">${esc(text)}</p>`;
    $("pv-dot").className = "dot" + (bad ? " bad" : "");
  },

  // Three facts, not one. The code landing, the server answering, and the
  // page being there are separate, and the window used to have a single
  // green dot standing for all three - so a service with a /health
  // endpoint and no root showed its own 404 under "1 of 1 items landed",
  // which reads as the whole thing having failed. It had not.
  standing(body) {
    const rows = [
      ["the server", true, body.command ? `started with ${body.command}` : "running"],
      ["this page", body.is_a_page, body.served || "not checked"],
    ];
    $("pv-state").innerHTML = rows
      .map(([what, good, said]) =>
        `<span class="pv-fact ${good ? "ok" : "flat"}">
           <b>${esc(what)}</b> ${esc(said)}
         </span>`)
      .join("");
    $("pv-dot").className = "dot " + (body.is_a_page ? "ok" : "flat");
  },

  // What to show when the root is not a page. Not an error - a service
  // with one JSON endpoint is working exactly as it was asked to. What is
  // not known is which endpoint, and this does not guess: drydock keeps no
  // route metadata, and reading a path out of the task prose would be
  // inventing one.
  nothingToRender(body) {
    $("pv-body").innerHTML = `<div class="empty">
      <p>Nothing to show at the root of this project.</p>
      <p class="why">
        <code>${esc(body.url)}</code> answered <b>${esc(body.served)}</b>.
        That is a fact about the project, not a failure: a service with one
        endpoint and no home page looks exactly like this. drydock does not
        know which paths this project serves, so it is not going to guess at
        one.
      </p>
      <p class="why">The work that landed is in the thread and in the diff.</p>
      <button class="btn small" id="pv-external">Open it in a tab</button>
    </div>`;
    const go = $("pv-external");
    if (go) go.onclick = () => window.open(body.url, "_blank", "noopener");
  },

  async start() {
    Pv.say("starting it…");
    const res = await fetch("/api/preview", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project: S.project }),
    });
    const body = await res.json();
    if (!body.ok) { Pv.url = ""; Pv.seen = null; Pv.say(body.reason, true); return; }
    Pv.url = body.url;
    Pv.seen = body;
    $("pv-url").value = body.url;
    Pv.standing(body);
    if (!body.is_a_page) { Pv.nothingToRender(body); return; }
    Pv.load();
  },

  load() {
    if (!Pv.url) return;
    // A query that changes is the only reliable way to make a cross-origin
    // frame fetch again; reload() on it is not ours to call.
    $("pv-body").innerHTML =
      `<iframe src="${esc(Pv.url)}?_=${Date.now()}" title="the project"></iframe>`;
  },

  // Called when an item lands. A preview that is open should show the change
  // that just happened, and one that is not open should stay shut.
  refresh() {
    if (!Pv.open) return;
    if (!Pv.url) { Pv.start(); return; }
    Pv.load();
  },
};

$("toggle-preview").onclick = () => (Pv.open ? Pv.hide() : Pv.show());
$("pv-close").onclick = () => Pv.hide();
// Re-ask rather than re-frame: what is at the url may have changed, and
// the only way to know is to look again.
$("pv-reload").onclick = () => Pv.start();
$("pv-open").onclick = () => Pv.url && window.open(Pv.url, "_blank", "noopener");

/* ---------- is it running ---------- */

// Without this the page is indistinguishable from a page that has crashed.
// A job can sit for two minutes inside one tool call, so the question "is it
// still going" has to be answered by something that moves.

let ticker = null;

function running(on, what) {
  S.running = on;
  // A fresh run has not been asked to stop, whatever the last one did.
  if (!on) { S.stopAsked = false; $("go").disabled = false; }
  Keys.awake(on);
  $("running").style.display = on ? "" : "none";
  $("go-icon").innerHTML = on ? "&#9632;" : "&#8593;";
  $("go").className = on ? "go stopping" : "go";
  $("go").title = on
    ? (S.stopAsked ? "ending it now" : "stop after the current item")
    : "send";
  if (what) $("running-what").textContent = what;
  if (on && !ticker) {
    S.since = Date.now();
    ticker = setInterval(() => {
      const t = Math.floor((Date.now() - S.since) / 1000);
      $("clock").textContent = `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
    }, 1000);
  }
  if (!on && ticker) { clearInterval(ticker); ticker = null; }
}

/* ---------- sidebar ---------- */

async function refresh() {
  const full = await (await fetch("/api/state")).json();
  S.projects = full.projects;
  S.commands = full.commands; S.runs = full.runs;
  S.engines = full.engines; S.models = full.models; S.crew = full.crew || [];
  S.projectsHome = full.projects_home || "";
  drawVersion(full.version);
  S.model = localStorage.getItem("drydock.model") || S.model;
  S.depth = localStorage.getItem("drydock.depth") || "";
  // Whatever was picked before the picker went. Nothing reads it now, and
  // leaving it would have it look like a choice that is still in force.
  localStorage.removeItem("drydock.engine");
  drawPicks();
  drawEngine();
  drawDeadline();
  if (!S.project && S.projects.length) {
    drawSide();
    openProject(S.projects[0].path);
    return;
  }
  drawSide();
}

// Which drydock is running. A server keeps the code it was started with,
// so a fix that is in the repository and not in this process does not
// exist for the run in front of you - and until this, nothing said so.
// Four separate mistakes in one afternoon came from exactly that.
function drawVersion(v) {
  const box = $("version");
  if (!box) return;
  if (!v || !v.known) { box.hidden = true; return; }
  box.hidden = false;
  box.className = v.stale ? "version stale" : "version";
  box.innerHTML = v.stale
    ? `<b>running ${esc(v.short)}</b>
       <i>the repository is on ${esc((v.on_disk || "").slice(0, 7))} &mdash;
          this server is older. Restart it to pick the newer code up;
          a run in flight keeps the code it started with.</i>`
    : `<b>${esc(v.short)}</b><i>up to date with the repository</i>`;
}

// How long this run may take. Empty is no deadline and is the default:
// the mechanism existed for two days with nothing able to ask for it, so
// every run was unbounded and the only way to end one on time was a
// person watching the clock.
//
// It is remembered like the model, because somebody who
// wants a bound usually wants it again.
function deadlineAsked() {
  const box = $("minutes");
  const asked = Number(box && box.value);
  return Number.isFinite(asked) && asked > 0 ? asked : 0;
}

function drawDeadline() {
  const box = $("minutes");
  if (!box) return;
  box.value = localStorage.getItem("drydock.minutes") || "";
  box.addEventListener("change", () => {
    const asked = deadlineAsked();
    if (asked) localStorage.setItem("drydock.minutes", String(asked));
    else localStorage.removeItem("drydock.minutes");
    box.value = asked || "";
  });
}

/* ---------- the model picker ---------- */

// One choice now: how hard the model should think. It is remembered,
// because nobody wants to re-pick it every session.

function drawPicks() {
  const m = S.models.find(x => x.id === S.model) || S.models[0];
  if (m) { S.model = m.id; $("model-label").textContent = m.label; }
  const d = DEPTHS.find(x => x.id === S.depth) || DEPTHS[0];
  $("depth-label").textContent = d.label;
}

// Not a choice, but still worth saying when it is not there. The window
// always runs as the signed-in account; if Claude Code is not installed
// then nothing will run at all, and finding that out after pressing send
// is finding it out too late.
function drawEngine() {
  const hint = $("hint");
  if (!hint) return;
  const claude = (S.engines || []).find(e => e.id === "claude");
  if (!claude || claude.ready) { hint.textContent = ""; hint.className = "hint"; return; }
  hint.textContent = claude.why + ". Nothing will run until it is.";
  hint.className = "hint bad";
}

function popup(id, rows, onpick) {
  const el = $(id);
  const open = el.style.display === "block";
  document.querySelectorAll(".pop").forEach(p => (p.style.display = "none"));
  if (open) return;
  el.innerHTML = rows.map(r => `
    <div class="pi ${r.on ? "on" : ""} ${r.disabled ? "off" : ""}" data-id="${esc(r.id)}">
      <span class="mk">${r.on ? "✓" : ""}</span>
      <div><div class="t">${esc(r.label)}</div>
      <div class="s">${esc(r.note)}</div></div></div>`).join("");
  el.style.display = "block";
  el.querySelectorAll(".pi").forEach(row => {
    row.onclick = () => {
      if (row.classList.contains("off")) return;
      onpick(row.dataset.id);
      el.style.display = "none";
      drawPicks();
      save();
    };
  });
}

function save() {
  localStorage.setItem("drydock.model", S.model);
  localStorage.setItem("drydock.depth", S.depth);
}

$("pick-depth").onclick = (ev) => {
  ev.stopPropagation();
  popup("pop-depth", DEPTHS.map(d => ({
    id: d.id, label: d.label, note: d.note, on: d.id === S.depth,
  })), id => (S.depth = id));
};

$("pick-model").onclick = (ev) => {
  ev.stopPropagation();
  popup("pop-model", S.models.map(m => ({
    id: m.id, label: m.label, note: m.note, on: m.id === S.model,
  })), id => (S.model = id));
};

document.addEventListener("click", () =>
  document.querySelectorAll(".pop").forEach(p => (p.style.display = "none")));

/* ---------- theme ---------- */

function theme(pref) {
  localStorage.setItem("drydock.theme", pref);
  if (pref === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", pref);
  document.querySelectorAll("#theme button").forEach(b =>
    b.classList.toggle("on", b.dataset.theme === pref));
}
theme(localStorage.getItem("drydock.theme") || "system");
document.querySelectorAll("#theme button").forEach(b =>
  (b.onclick = () => theme(b.dataset.theme)));

/* ---------- settings ---------- */

const money = (n) => "$" + Number(n || 0).toFixed(2);

async function drawSettings() {
  const d = await (await fetch("/api/settings")).json();
  const a = d.account, g = d.github, u = d.usage;

  $("acct").textContent = a.headline;
  $("acct-sub").textContent = a.sub;
  $("acct-dot").className = "dot " + (a.signed_in ? "ok" : "bad");

  $("acct-detail").innerHTML = [
    ["Signed in as", a.email || "unknown"],
    ["Plan", a.plan || "none found"],
    ["Claude Code", a.version || "not installed"],
  ].map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("");

  $("use-stats").innerHTML = `
    <div class="stat"><b>${u.runs}</b><span>jobs run</span></div>
    <div class="stat"><b>${u.items}</b><span>items landed</span></div>
    <div class="stat"><b>${money(u.per_item)}</b><span>per landed item</span></div>
    <div class="stat"><b>${money(u.billed)}</b><span>billed to an API key</span></div>`;

  const lines = [];
  if (u.covered > 0) lines.push(`<p><b>${money(u.covered)}</b> of work ran on your
    Claude plan. That is what the same tokens would have cost through the API,
    and on a plan it is not charged.</p>`);
  if (u.routing_saved > 0) lines.push(`<p>Of the work that did go through the API,
    <b>${money(u.routed)}</b> was spent where <b>${money(u.at_opus)}</b> would have
    gone on Opus alone — <b>${money(u.routing_saved)} less</b>, because reading
    files and running commands does not need the expensive model and only the
    deciding does.</p>`);
  if (!lines.length) lines.push(`<p class="why">Nothing to compare yet. After a
    job finishes, this shows what it cost and what it would have cost without
    splitting the work between models.</p>`);
  $("save-box").innerHTML = lines.join("");

  const auto = $("auto-pr");
  if (auto) {
    auto.checked = !!(d.choices && d.choices.publish_when_done);
    auto.onchange = () => fetch("/api/settings", {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ publish_when_done: auto.checked }),
    });
  }

  $("gh-detail").innerHTML = `<div><span>Account</span><b>${
    esc(g.ready ? g.user : "not connected")}</b></div>`;
  $("gh-why").textContent = g.note;
}

$("open-settings").onclick = () => { $("sheet").style.display = "flex"; drawSettings(); };
$("close-settings").onclick = () => ($("sheet").style.display = "none");
$("sheet-bg").onclick = () => ($("sheet").style.display = "none");
document.addEventListener("keydown", e => {
  if (e.key === "Escape") $("sheet").style.display = "none";
});

function drawSide() {
  $("projects").innerHTML = S.projects.map(p => `
    <a class="side-item ${p.path === S.project ? "on" : ""}" data-path="${esc(p.path)}"
       title="${esc(p.path)}">
      ${p.pinned ? '<span class="pin">&#9679;</span>' : ""}${esc(p.name)}
      <small>${p.ok ? esc(p.toolchain) : "not a git repository"}${
        p.runs.length ? ` · ${p.runs.length} ${p.runs.length === 1 ? "job" : "jobs"}` : ""
      }</small></a>`).join("")
    || `<p class="empty">Nothing here yet. Press + and give it the path to a
        folder - a git repository, or an empty folder to start something in.</p>`;
  document.querySelectorAll("#projects .side-item").forEach(el => {
    el.onclick = () => openProject(el.dataset.path);
    el.oncontextmenu = (ev) => { ev.preventDefault(); menuFor(el.dataset.path, ev); };
  });
  drawTop();
}

// Opening a project shows what has happened in it. Somebody coming back two
// days later wants the work on this repository, not a global list of
// everything that has ever run on this machine.
function openProject(path) {
  S.project = path;
  S.key = null;
  drawSide();
  view("thread");
  const p = S.projects.find(x => x.path === path);
  if (!p) return;
  Office.reset();
  live.items.clear(); live.tests = null; live.baseline = null; live.crew = {};
  S.crew = null;
  live.reverted = 0; live.el = {};

  $("thread-inner").innerHTML = "";
  say("", `<div class="body">
    <h3 class="proj-h">${esc(p.name)}</h3>
    <p class="why">${p.ok ? esc(p.toolchain) : "not a git repository yet"} ·
      <span class="mono dim">${esc(p.path)}</span></p>
    ${p.instructions ? `<div class="standing"><b>Standing instructions</b>
      <p>${esc(p.instructions)}</p></div>` : ""}
    <p>Type a command below. <code>/</code> shows what the crew can do. Work
    happens on its own branch, one item at a time, and nothing is changed until
    you approve the plan.</p>
  </div>`, "intro");

  // What happened here before, as the conversation it was rather than a
  // list of records to click. Opening a project should look like coming
  // back to a chat: what you said, what came back, oldest first, and the
  // box at the bottom carries on from there.
  //
  // The history list already carries everything these lines need, so this
  // costs no requests. Opening a job in full is one request, made when
  // somebody asks for it.
  earlierHere(p.runs, 4);
  $("thread").scrollTop = $("thread").scrollHeight;
}

// How many jobs are shown without being asked for. Four is about a
// screenful; the rest are one line away.
function earlierHere(runs, howMany) {
  if (!runs || !runs.length) return;
  const order = runs.slice().reverse();          // oldest first, like a chat
  const hidden = Math.max(0, order.length - howMany);

  if (hidden) {
    const more = say("", `<div class="body"><button class="linky" id="more-past">
      ${hidden} earlier job${hidden === 1 ? "" : "s"}</button></div>`, "dim");
    more.querySelector("#more-past").onclick = () => {
      // Built where the button is and put in its place, so the older jobs
      // land above the newer ones and the page does not jump.
      const keep = $("thread").scrollTop;
      order.slice(0, hidden).forEach(r => pastJob(r, more));
      more.remove();
      $("thread").scrollTop = keep;
    };
  }

  order.slice(hidden).forEach(r => pastJob(r));
}

// One job, said the way it was asked and answered. `before` puts it above
// an existing element instead of at the end, which is what loading older
// jobs needs.
function pastJob(r, before) {
  youSaid(r.task, before);
  // A question is answered; a change lands items. Saying "nothing was
  // planned" about somebody saying hello is true and is not the answer.
  const outcome = r.answer
    ? esc(r.answer)
    : r.items
    ? `<b>${r.done} of ${r.items} items landed.</b>${
        r.unfinished ? " It stopped partway." : ""}`
    : "Nothing was planned.";
  const msg = say("crew", `<div class="body">
    <p>${outcome} <span class="why">${esc(r.started)}</span></p>
    <p class="hint">
      ${r.answer ? "" : `<button class="linky" data-open="${esc(r.id)}">open this job</button>`}
      ${r.unfinished
        ? ` · <button class="linky" data-carry="${esc(r.id)}">carry on from here</button>`
        : ""}
    </p></div>`, "dim", before);
  const open = msg.querySelector("[data-open]");
  if (open) {
    open.onclick = () => {
      if (msg.querySelector(".opened")) {
        // Open already: close it rather than stacking a second copy.
        msg.querySelectorAll(".opened").forEach(el => el.remove());
        open.textContent = "open this job";
        return;
      }
      open.textContent = "hide this job";
      replay(r.id, msg.querySelector(".body"));
    };
  }
  const carry = msg.querySelector("[data-carry]");
  if (carry) carry.onclick = () => carryOn(r.id);
}

// Reading back a finished job. Built from the run on disk rather than from
// the event stream, because the stream is gone and the run is not.
// Opening an older job. It used to replace everything on screen, which in
// a thread that now holds the whole conversation means losing the
// conversation to look at one part of it. It opens where it is instead,
// under the line that names it.
async function replay(id, into) {
  const r = await (await fetch("/api/run/" + id)).json();
  if (!r.ok) { fail(r.reason); return; }
  S.key = id;
  // The room, for a run that is over. Without this it kept whatever the
  // last reset left - nine idle desks - which says "waiting for the station
  // before it" about a job that finished two days ago.
  Office.reset();
  S.crew = {};
  (r.crew || []).forEach(c => {
    S.crew[c.name] = c;
    Office.at(c.name, c.state, c.note);
  });
  // The board as it was left. Read back from the record for the same
  // reason as the desks: "nothing pinned up yet" is not what a finished
  // plan of four items looks like.
  const outcome = Object.fromEntries(r.results.map(x => [x.id, x.outcome]));
  Office.board(r.items.map(i => ({ status: outcome[i.id] || "waiting" })),
               r.results.filter(x => x.outcome === "done").length);
  // The last count anything actually recorded, or nothing. A run whose
  // items never ran a suite says so rather than borrowing the baseline.
  const ran = r.results.map(x => x.tests_run).filter(n => n > 0);
  const before = r.baseline ? r.baseline.tests_run : 0;
  Office.suite(ran.length ? ran[ran.length - 1] : (before || null), before,
               !!before);
  drawLegend();
  drawDetail();

  // Everything this job has to say, written into one block. `put` is where
  // it goes: inside the message that offered to open it, or - with nothing
  // to open into - the thread, the way it used to work.
  const here = into || null;
  const put = (html, cls = "") => {
    // Nowhere to open into: the thread, the way this worked before.
    if (!here) return say("crew", html, cls);
    const el = document.createElement("div");
    el.className = `opened ${cls}`;
    el.innerHTML = html;
    here.appendChild(el);
    return el;
  };

  if (!here) {
    $("thread-inner").innerHTML = "";
    youSaid(r.task);
  }
  put(`<div class="body"><p>${esc(r.started)} · ${esc(r.repo)}${
    r.skills.length ? ` · skill <code>${esc(r.skills[0])}</code>` : ""}${
    here ? " · the Office is showing this job" : ""}</p></div>`, "dim");

  if (r.baseline) {
    const b = r.baseline;
    put(`<div class="body"><p>${b.tests_run
      ? `The suite ran <b>${b.tests_run} tests</b> before anything was touched.`
      : "There was nothing to run before this started."}</p></div>`);
  }
  if (r.findings.length) {
    put(`<div class="body"><p>${r.findings.length} findings,
      ${r.risks.length} risks.</p><div class="card"><h4>What could go wrong</h4>
      ${r.risks.slice(0, 4).map(x => `<p class="why">${esc(x.slice(0, 260))}</p>`).join("")}
      </div></div>`, "dim");
  }
  if (r.items.length) {
    const by = Object.fromEntries(r.results.map(x => [x.id, x]));
    put(`<div class="body"><p>${esc(r.summary)}</p>
      <div class="card"><h4>${r.items.length} items</h4><div class="steps">
      ${r.items.map(i => {
        const res = by[i.id];
        const st = res ? res.outcome : "waiting";
        return `<div class="step ${st}"><span class="mk">${MK[st] || "·"}</span>
          <span class="n mono">${i.id}</span><div>
          <div class="ttl">${esc(i.plain || i.title)}</div>
          <div class="why">${esc(res ? res.note : "never reached")}</div>
          ${i.plain ? `<details class="more"><summary>how</summary>
            <div class="tech"><b>${esc(i.title)}</b><p>${esc(i.rationale || "")}</p>
            </div></details>` : ""}</div></div>`;
      }).join("")}</div></div></div>`);
  }
  // A job that was a question has an answer and no items. "0 of 0 items
  // landed" is arithmetic about something that was never counted.
  if (r.answer && !r.items.length) {
    put(`<div class="body"><p>${esc(r.answer)}</p></div>`);
    return;
  }
  const landed = r.results.filter(x => x.outcome === "done").length;
  const o = r.outcome || {};

  // What was measured, and what was only said. The command line printed
  // all three of these and this view printed none of them, so a job read
  // back here showed what changed and never showed whether anybody had
  // checked it. The tally alone - "10 check passed, 3 not verified" - is
  // the half that cannot be acted on: which three, and on whose word, is
  // the reason the ledger exists.
  const ledger = r.results.flatMap(x => x.evidence || []);
  if ((o.checks && o.checks.length) || o.boundary || ledger.length) {
    const checks = (o.checks || []).map(c =>
      `<div class="finding ${c.passed ? "ok" : "no"}">
         <b>${c.passed ? "passed" : "failed"}</b>
         <span>${esc(c.name)}</span></div>`).join("");
    // Measured and taken on trust are kept apart. Collapsing them into one
    // list is exactly the thing the ledger is for.
    const mark = { "check passed": "ok", "check failed": "no",
                   "self-reported": "seen", "not verified": "flat" };
    const row = (l) =>
      `<div class="finding ${mark[l.status] || "flat"}">
         <b>${esc(l.status)}</b>
         <span>${esc(String(l.requirement).slice(0, 200))}${l.pointer
           ? `<br><i>${esc(String(l.pointer).slice(0, 300))}</i>` : ""}</span>
       </div>`;
    const measured = ledger.filter(l => l.status === "check passed"
                                     || l.status === "check failed");
    const taken = ledger.filter(l => l.status !== "check passed"
                                  && l.status !== "check failed");
    put(`<div class="body">
      ${checks ? `<div class="findings">${checks}</div>` : ""}
      ${o.boundary ? `<p class="why">${esc(o.boundary)}</p>` : ""}
      ${ledger.length ? `<div class="card"><h4>What was asked, and who checked it</h4>
        ${measured.length ? `<div class="findings">${measured.map(row).join("")}</div>` : ""}
        ${taken.length ? `<h4>On the engineer's word</h4>
          <div class="findings">${taken.map(row).join("")}</div>
          <p class="hint">Nothing below this line was measured. It is what the
          engineer said about its own work, kept separate so it reads as a
          claim rather than a result.</p>` : ""}
        </div>` : ""}
      ${o.branch && o.onto ? `<p class="hint">Read the whole change:
        <code>git -C ${esc(r.repo)} diff ${esc(o.onto)}...${esc(o.branch)}</code></p>` : ""}
      </div>`);
  }
  const last = put(`<div class="body"><p><b>${landed} of ${r.items.length} items
    landed.</b></p>
    <p class="why">Every item that landed is its own commit on the branch
    <code>${esc(o.branch || "drydock/" + r.id)}</code>.
    ${o.where ? esc(o.where.charAt(0).toUpperCase() + o.where.slice(1)) + "." : ""}</p>
    ${o.files && o.files.length ? `<p class="why">Changed:
      ${o.files.slice(0, 6).map(f => `<code>${esc(f)}</code>`).join(" ")}${
      o.files.length > 6 ? ` and ${o.files.length - 6} more` : ""}</p>` : ""}
    <div class="actions" id="deliver-row" style="display:none"></div></div>`);
  // The same two buttons a job that just finished gets. A run read back
  // two days later is the case where somebody is most likely to want
  // them, and it was the one place they were missing.
  if (landed) offerDelivery(last, r.id);
}

// A run whose plan has items with no result was cut off - the application
// closed, the machine slept, the server restarted. The work that landed is
// still landed, because each item is its own commit, so there is nothing to
// do but start the same loop again at the next item.
async function carryOn(id) {
  const r = S.runs.find(x => x.id === id);
  if (!r) return;
  const res = await fetch("/api/resume/" + id, { method: "POST" });
  const body = await res.json();
  if (!body.ok) { fail(body.reason); return; }
  view("thread");
  $("thread-inner").innerHTML = "";
  youSaid(r.task);
  say("crew", `<div class="body"><p>Carrying on where this stopped.
    <b>${body.left} items</b> still have no result; everything that landed is
    already committed.</p></div>`, "dim");
  watch(body.key, { already: true });
  running(true, "resuming");
}

function drawTop() {
  const p = S.projects.find(x => x.path === S.project);
  $("proj").textContent = p ? p.name : "no project";
  $("chain").textContent = p ? p.toolchain : "";
}

/* ---------- the project menu ---------- */

// Right-click is where anyone looks for rename and remove, so that is where
// they are. Removing a project takes it off this list and leaves the folder
// exactly where it was; nothing in this application deletes anyone's work.

function closeMenu() { $("ctx").style.display = "none"; }

function menuFor(path, ev) {
  const p = S.projects.find(x => x.path === path);
  if (!p) return;
  const rows = [
    { id: "open", label: "Open" },
    { id: "pin", label: p.pinned ? "Unpin" : "Pin to the top" },
    { id: "rename", label: "Rename" },
    { id: "instruct", label: "Standing instructions",
      note: p.instructions ? "set" : "nothing set yet" },
    { id: "copy", label: "Copy path" },
    { id: "forget", label: "Remove from drydock", danger: true,
      note: "the folder stays where it is" },
  ];
  const el = $("ctx");
  el.innerHTML = rows.map(r => `
    <div class="ci ${r.danger ? "danger" : ""}" data-do="${r.id}">
      ${esc(r.label)}${r.note ? `<i>${esc(r.note)}</i>` : ""}</div>`).join("");
  el.style.display = "block";
  // Keep it on screen when the click lands near the bottom edge.
  const h = el.offsetHeight;
  el.style.left = ev.clientX + "px";
  el.style.top = Math.min(ev.clientY, window.innerHeight - h - 12) + "px";
  el.querySelectorAll(".ci").forEach(row => {
    row.onclick = () => { closeMenu(); act(row.dataset.do, p); };
  });
}

async function patch(path, body) {
  await fetch("/api/projects", {
    method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, ...body }),
  });
  await refresh();
}

function act(what, p) {
  if (what === "open") openProject(p.path);
  if (what === "pin") patch(p.path, { pinned: !p.pinned });
  if (what === "copy") navigator.clipboard?.writeText(p.path);
  if (what === "rename") rename(p);
  if (what === "instruct") instruct(p);
  if (what === "forget") forget(p);
}

function rename(p) {
  const el = document.querySelector(`#projects .side-item[data-path="${CSS.escape(p.path)}"]`);
  if (!el) return;
  el.innerHTML = `<input class="rename" value="${esc(p.name)}" spellcheck="false">`;
  const box = el.querySelector("input");
  box.focus(); box.select();
  const save = () => { box.onblur = null; patch(p.path, { label: box.value.trim() }); };
  box.onblur = save;
  box.onkeydown = (e) => {
    if (e.key === "Enter") save();
    if (e.key === "Escape") { box.onblur = null; drawSide(); }
  };
}

// What this person always wants true of work in this repository - the thing
// they would otherwise retype at the end of every command. It is appended to
// the task rather than hidden in a system prompt, so it shows up in the run
// record as part of what was actually asked for.
function instruct(p) {
  $("sheet").style.display = "flex";
  $("sheet").querySelector(".sheet-card").innerHTML = `
    <div class="sheet-top"><b>${esc(p.name)}</b>
      <button class="btn small ghost" id="inst-close">Close</button></div>
    <section>
      <h4>Standing instructions</h4>
      <textarea id="inst" rows="8" spellcheck="false"
        placeholder="Anything that is true of every job in this repository.&#10;&#10;For example: never touch the files under legacy/. Prefer standard library over new dependencies. British spelling in user-facing text."></textarea>
      <p class="why">Added to the end of every command you run here, and
      recorded with the run so it is clear what was asked for. Leave it empty
      and nothing is added.</p>
      <div class="row"><button class="btn" id="inst-save">Save</button>
        <span class="hint" id="inst-said"></span></div>
    </section>`;
  const box = $("inst");
  box.value = p.instructions || "";
  box.focus();
  $("inst-close").onclick = () => { $("sheet").style.display = "none"; refresh(); };
  $("inst-save").onclick = async () => {
    await patch(p.path, { instructions: box.value });
    $("inst-said").textContent = box.value.trim()
      ? "Saved. Every job here will carry this."
      : "Cleared. Nothing will be added.";
  };
}

async function forget(p) {
  const el = document.querySelector(`#projects .side-item[data-path="${CSS.escape(p.path)}"]`);
  if (!el) return;
  el.classList.add("confirming");
  el.innerHTML = `<span class="ask">Remove <b>${esc(p.name)}</b> from the list?</span>
    <span class="row"><button class="btn small" data-yes>Remove</button>
    <button class="btn small ghost" data-no>Keep</button></span>
    <small>The folder on disk is not touched.</small>`;
  el.querySelector("[data-no]").onclick = (e) => { e.stopPropagation(); drawSide(); };
  el.querySelector("[data-yes]").onclick = async (e) => {
    e.stopPropagation();
    await fetch("/api/projects", {
      method: "DELETE", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: p.path }),
    });
    if (S.project === p.path) S.project = null;
    await refresh();
  };
}

document.addEventListener("click", closeMenu);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });

/* ---------- composer ---------- */

function matching() {
  const t = $("box").value.trim();
  if (!t.startsWith("/") || t.includes(" ")) return [];
  const list = S.commands.filter(c => c.name.startsWith(t.toLowerCase()));
  // A command that is already complete and takes no argument is a finished
  // sentence. Leaving the menu open over it means Enter keeps re-picking the
  // thing that is already typed, and the job never starts.
  if (list.length === 1 && list[0].name === t.toLowerCase() && !list[0].asks) return [];
  return list;
}

function drawMenu() {
  const list = matching();
  if (!list.length) { $("menu").style.display = "none"; S.menu = -1; return; }
  if (S.menu < 0 || S.menu >= list.length) S.menu = 0;
  $("menu").style.display = "block";

  // The commands, and then who carries them out. Somebody typing "/" is
  // asking what this can do, and half the answer is the crew - which until
  // now was drawn in the office and named nowhere you would think to look.
  const bare = $("box").value.trim() === "/";
  $("menu").innerHTML = `
    <div class="mh">What you can ask for</div>
    ${list.map((c, i) => `
      <div class="mi ${i === S.menu ? "on" : ""}" data-cmd="${esc(c.name)}">
        <span class="c">${esc(c.name)}</span>
        <span class="s">${esc(c.summary)}</span></div>`).join("")}
    ${bare && (S.crew || []).length ? `
      <div class="mh second">Who does it
        <i>four of them can send a change back</i></div>
      ${S.crew.map(p => `
        <div class="ci-crew">
          <span class="who">${esc(p.name)}</span>
          <span class="what">${esc(p.does)}</span>
          <span class="tags">
            ${p.is_code ? '<em class="code">no model</em>' : ""}
            ${p.can_refuse ? '<em class="no">can refuse</em>' : ""}
          </span>
        </div>`).join("")}
      <div class="mf">Each of them is given one thing and hands on one thing.
        The four that can refuse are not the one that writes the code.</div>
    ` : ""}`;
  $("menu").querySelectorAll(".mi").forEach(el => {
    el.onclick = () => pick(el.dataset.cmd);
  });
}

function pick(name) {
  const c = S.commands.find(x => x.name === name);
  $("box").value = c.name + (c.asks ? " " : "");
  $("menu").style.display = "none";
  $("box").focus();
  $("hint").textContent = c.asks ? `${c.name} needs ${c.asks}` : c.summary;
}

async function send() {
  const text = $("box").value.trim();
  if (!text) return;
  if (!S.project) { fail("Choose a project on the left first."); return; }
  youSaid(text);
  $("box").value = "";
  $("reading").style.display = "none"; $("menu").style.display = "none"; $("hint").textContent = "";
  const res = await fetch("/api/start", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      project: S.project, command: text, engine: S.engine, model: S.model,
      profile: S.depth,
      // Zero is no deadline, which is what an empty box means. The server
      // reads anything <= 0 the same way, so a bad number cannot read as
      // a deadline that has already expired.
      minutes: deadlineAsked(),
    }),
  });
  const body = await res.json();
  if (!body.ok) { fail(body.reason); return; }
  watch(body.key);
  running(true, "starting");
  Keys.askOnce();
}

function fail(reason) {
  $("hint").textContent = reason;
  $("hint").className = "hint bad";
  setTimeout(() => ($("hint").className = "hint"), 4000);
}

/* ---------- global keyboard ---------- */

// Everything bound here is also a thing you can click, and everything is
// listed in the sheet behind "?". A binding nobody can discover is a binding
// nobody has.
function typing(e) {
  const t = e.target;
  return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
}

function closeEverything() {
  Palette.close();
  closeMenu();
  $("sheet").style.display = "none";
  $("keys").style.display = "none";
  document.querySelectorAll(".pop").forEach(p => (p.style.display = "none"));
}

document.addEventListener("keydown", (e) => {
  if (Keys.hit(e) && e.key.toLowerCase() === "k") {
    e.preventDefault(); Palette.open ? Palette.close() : Palette.show(); return;
  }
  if (Keys.hit(e) && e.key.toLowerCase() === "b") {
    e.preventDefault(); collapse(); return;
  }
  if (Keys.hit(e) && e.key === ",") {
    e.preventDefault(); $("sheet").style.display = "flex"; drawSettings(); return;
  }
  if (Keys.hit(e) && e.key === ".") {
    e.preventDefault(); if (S.running) halt(); return;
  }
  if (Keys.hit(e) && e.key.toLowerCase() === "f") {
    e.preventDefault(); Palette.show(); return;
  }
  if (Keys.hit(e) && (e.key === "1" || e.key === "2")) {
    e.preventDefault(); view(e.key === "1" ? "thread" : "office"); return;
  }
  if (e.key === "Escape") { closeEverything(); return; }
  if (typing(e)) return;
  if (e.key === "?") { e.preventDefault(); Keys.sheet(); return; }
  // A plan waiting for a decision is the one place a bare Return means
  // something, and it is the decision anyone is most likely to be making.
  const approve = document.getElementById("approve");
  if (approve && !approve.disabled && e.key === "Enter") {
    e.preventDefault(); approve.click();
  }
});

document.querySelectorAll("[data-close-keys]").forEach(b =>
  (b.onclick = () => ($("keys").style.display = "none")));

function collapse() {
  document.body.classList.toggle("tucked");
  localStorage.setItem("drydock.sidebar",
    document.body.classList.contains("tucked") ? "tucked" : "open");
}
$("collapse").onclick = collapse;
$("show-side").onclick = collapse;
if (localStorage.getItem("drydock.sidebar") === "tucked")
  document.body.classList.add("tucked");

// What the sentence is being read as, shown while it is typed. The call is
// deterministic and server-side, so it is a millisecond and costs nothing -
// but it still only runs when typing stops, because a request per keystroke
// is rude to anything.
let reading = null;

async function readIt() {
  const said = $("box").value.trim();
  if (!said || said.startsWith("/") || said.length < 6) {
    $("reading").style.display = "none";
    S.reading = null;
    return;
  }
  const res = await fetch("/api/read", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project: S.project || "", text: said }),
  });
  const r = await res.json();
  S.reading = r;
  $("reading").style.display = "flex";
  $("reading-verb").textContent = r.command;
  $("reading-verb").className = "verb" + (r.ceremony ? "" : " fast");
  $("reading-why").textContent = r.why;
}

$("box").addEventListener("input", () => {
  drawMenu();
  clearTimeout(reading);
  reading = setTimeout(readIt, 350);
});

// Overruling it: the list of commands, with the reading already explained.
$("reading-change").onclick = () => {
  const said = $("box").value.trim();
  $("box").value = "/";
  drawMenu();
  $("box").value = said;
  $("menu").style.display = "block";
  $("menu").innerHTML = S.commands.map((c, i) => `
    <div class="mi ${i === 0 ? "on" : ""}" data-cmd="${esc(c.name)}">
      <span class="c">${esc(c.name)}</span><span class="s">${esc(c.summary)}</span>
    </div>`).join("");
  document.querySelectorAll(".mi").forEach(el => {
    el.onclick = () => {
      $("box").value = `${el.dataset.cmd} ${said}`;
      $("menu").style.display = "none";
      $("reading").style.display = "none";
      $("box").focus();
    };
  });
};

$("box").addEventListener("input", drawMenu);
$("box").addEventListener("keydown", (e) => {
  const list = matching();
  if (list.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
    e.preventDefault();
    S.menu = (S.menu + (e.key === "ArrowDown" ? 1 : list.length - 1)) % list.length;
    drawMenu();
  } else if (list.length && e.key === "Tab") {
    e.preventDefault(); pick(list[S.menu].name);
  } else if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (list.length) pick(list[S.menu].name); else send();
  }
});

$("plus").onclick = () => {
  $("addbox").classList.toggle("open");
  if ($("addbox").classList.contains("open")) { $("newpath").focus(); whereTo(); }
};

// Where a new project will actually land, said before it lands there. A
// name used to be resolved against whatever directory this server was
// started from, which for a checkout is drydock's own source - so typing
// `gkhntest` made a project inside the harness and nothing said so.
function whereTo() {
  const box = $("wherebox");
  if (!box) return;
  const said = $("newpath").value.trim();
  if (!said) { box.textContent = ""; return; }
  box.textContent = /^[~/]|\//.test(said)
    ? `Opens ${said}, wherever that is.`
    : `Creates ${S.projectsHome || "the projects folder"}/${said}.`;
}
$("cancel").onclick = () => { $("addbox").classList.remove("open"); $("newpath").value = ""; };
$("newpath").onkeydown = (e) => { if (e.key === "Enter") $("add").click(); };
$("newpath").addEventListener("input", whereTo);

// Two presses, because there are two honest answers and only one of
// them was on offer. The first lets the worker finish into a clean tree,
// which is what you want almost always. The second ends it.
//
// The button used to disable itself on the first press, so somebody who
// meant "stop" and got "stopping after the current item" had no way to
// say it again and watched an engineer run for its full twelve minutes.
// That is the whole of why pressing stop looked like it did nothing.
async function halt() {
  const now = S.stopAsked;
  S.stopAsked = true;
  running(true, now
    ? "ending the workers now"
    : "stopping after this item — press again to end it now");
  $("go").title = now ? "ending it now" : "press again to end it now";
  if (now) $("go").disabled = true;
  await fetch(`/api/stop/${S.key}${now ? "?now=true" : ""}`, { method: "POST" });
}

$("go").onclick = () => (S.running ? halt() : send());

$("add").onclick = async () => {
  const path = $("newpath").value.trim();
  if (!path) return;
  const res = await fetch("/api/projects", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  const body = await res.json();
  if (!body.ok) { fail(body.reason); return; }
  $("newpath").value = "";
  $("addbox").classList.remove("open");
  S.project = null;
  // An unfinished edit left `await` here with nothing after it and no
  // closing brace, so adding a project swallowed the next function and
  // never redrew the sidebar: the project existed on the server and was
  // invisible until a reload.
  await refresh();
  openProject(body.path);
};

// The work has always run on the server, so a reload never stopped it. The
// page simply had no way to find it again afterwards, which from where
// anyone is sitting is the same thing as having stopped it.
async function reattach() {
  const { jobs } = await (await fetch("/api/running")).json();
  if (!jobs.length) return false;
  const here = jobs.find(j => j.repo === S.project) || jobs[0];
  S.project = here.repo;
  drawSide();
  view("thread");
  $("thread-inner").innerHTML = "";
  youSaid(here.task);
  say("crew", `<div class="body"><p>This was already running when the page
    loaded. Picking it back up.</p></div>`, "dim");
  watch(here.key, { already: true });
  running(true, "working");
  return true;
}

/* ---------- first-time setup ---------- */

// The same checks `drydock doctor` runs, drawn rather than printed, and
// read from the same function - so the two front doors cannot disagree
// about whether this machine is ready.
//
// Neither login happens in this page. Claude Code has a browser login of
// its own and `gh` has a device flow of its own; both are official, both
// put the credential in their own store, and the most this screen does is
// open a Terminal on the right command and then ask the checks again.
// There is no drydock login and nowhere here for a token to go.

const MARK_SETUP = { ok: "ok", warn: "note", fail: "needs doing" };

async function firstRun() {
  const s = await (await fetch("/api/setup")).json();
  if (!s.needed) return false;
  drawFirstRun(s);
  $("firstrun").style.display = "flex";
  return true;
}

function drawFirstRun(s) {
  $("firstrun-checks").innerHTML = s.checks.map(c => `
    <div class="firstrun__row ${c.state}">
      <span class="firstrun__mark">${MARK_SETUP[c.state] || c.state}</span>
      <span>
        <span class="firstrun__name">${esc(c.name)}</span>
        <div class="firstrun__said">${esc(c.said)}</div>
        ${c.fix && c.state !== "ok"
          ? `<div class="firstrun__fix"><code>${esc(c.fix)}</code></div>` : ""}
      </span>
    </div>`).join("");

  const need = (name, state) =>
    s.checks.some(c => c.name === name && c.state === state);

  const buttons = [];
  if (need("Claude sign-in", "fail")) {
    buttons.push(`<button class="btn" data-login="claude">Sign in to Claude Code</button>`);
  }
  if (!s.checks.some(c => c.name === "GitHub CLI" && c.state === "ok")) {
    buttons.push(`<button class="btn small ghost" data-login="github">Connect GitHub (optional)</button>`);
  }
  if (s.ready) {
    buttons.push(`<button class="btn" id="firstrun-done">Start using drydock</button>`);
  }
  $("firstrun-actions").innerHTML = buttons.join("");

  $("firstrun-actions").querySelectorAll("[data-login]").forEach(b => {
    b.onclick = async () => {
      const which = b.dataset.login;
      b.disabled = true;
      const out = await (await fetch("/api/setup/login/" + which, { method: "POST" })).json();
      b.disabled = false;
      if (!out.ok) { fail(out.reason); return; }
      // The login is happening in a terminal window now. Nothing here can
      // watch it, so the honest move is to wait to be told.
      b.textContent = "waiting — press “check again” when you are done";
    };
  });

  const done = $("firstrun-done");
  if (done) {
    done.onclick = async () => {
      const out = await (await fetch("/api/setup/finish", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: S.project || "" }),
      })).json();
      if (!out.ok) { drawFirstRun(out); return; }
      $("firstrun").style.display = "none";
      refresh();
    };
  }
}

$("firstrun-again").onclick = async () =>
  drawFirstRun(await (await fetch("/api/setup")).json());

// Skipping is allowed and is not recorded as finished: the screen comes
// back next time, because the machine is still not ready.
$("firstrun-skip").onclick = () => { $("firstrun").style.display = "none"; };

Palette.wire();
firstRun();
refresh().then(async () => {
  if (await reattach()) return;
});
drawSettings();
