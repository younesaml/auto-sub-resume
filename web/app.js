// Auto Sub Resume: the page's behaviour. Plain JavaScript, no frameworks.
"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let state = null;          // settings, providers, profiles, prompt
let current = null;        // the resume on screen
let editing = null;        // {id, name, profile} in the profile editor
let modelsCache = {};      // provider -> list of model names from "Check key"

// ---------- talking to the local server ----------
async function api(path, body) {
  const opts = { headers: { "X-App-Key": window.APP_KEY } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try { res = await fetch(path, opts); }
  catch { throw new Error("Can't reach Auto Sub Resume. Is its window still open? Start it again with the start file."); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Something went wrong (${res.status}).`);
  return data;
}

// Start a background job and follow its progress messages until it finishes.
async function runJob(path, body, onLog) {
  const { job } = await api(path, body);
  for (;;) {
    await sleep(700);
    const j = await api(`/api/jobs/${job}`);
    if (onLog) onLog(j.log);
    if (j.status === "done") return j.result;
    if (j.status === "error") throw new Error(j.error);
  }
}

function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (isError ? " error" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = "toast"), isError ? 7000 : 3000);
}

async function busy(button, label, fn) {
  const old = button.textContent;
  button.disabled = true;
  button.textContent = label;
  try { return await fn(); }
  catch (e) { toast(e.message, true); }
  finally { button.disabled = false; button.textContent = old; }
}

// ---------- navigation ----------
function show(view) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("hidden", v.id !== `view-${view}`));
  if (view === "settings") fillSettings();
  if (view === "profiles") renderProfileList();
  window.scrollTo({ top: 0 });
}
$$(".tab").forEach((t) => t.addEventListener("click", () => show(t.dataset.view)));
$$("[data-goto]").forEach((b) => b.addEventListener("click", () => show(b.dataset.goto)));

async function refresh() {
  state = await api("/api/state");
  const s = state.settings;
  const isLocal = state.providers[s.provider] && !state.providers[s.provider].needs_key;
  const hasKey = isLocal ? !!s.models[s.provider] : !!s.keys[s.provider];
  const hasFolder = !!s.output_dir;
  const hasProfile = state.profiles.length > 0;
  $("#chk-key").classList.toggle("done", hasKey);
  $("#chk-folder").classList.toggle("done", hasFolder);
  $("#chk-profile").classList.toggle("done", hasProfile);
  $("#setup").classList.toggle("hidden", hasKey && hasFolder && hasProfile);

  const sel = $("#profile-select");
  const keep = sel.value;
  sel.innerHTML = hasProfile
    ? state.profiles.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")
    : `<option value="">No profile yet. Create one in Profiles.</option>`;
  if (state.profiles.some((p) => p.id === keep)) sel.value = keep;
  $("#prompt").textContent = state.prompt;
}

// =====================================================================
// NEW RESUME
// =====================================================================
$("#opt-cover").addEventListener("change", (e) => $("#cover-notes-wrap").classList.toggle("hidden", !e.target.checked));

// A running clock while the AI works, so you can see it isn't frozen.
let timer = null;
function startTimer() {
  const t0 = Date.now();
  const tick = () => {
    const s = Math.floor((Date.now() - t0) / 1000);
    $("#elapsed").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  };
  clearInterval(timer);
  tick();
  timer = setInterval(tick, 1000);
}
function stopTimer() { clearInterval(timer); timer = null; }

function showSteps(log, done = false) {
  $("#steps").innerHTML = log.map((line, i) =>
    `<li class="${!done && i === log.length - 1 ? "current" : ""}">${esc(line)}</li>`).join("");
}

$("#generate").addEventListener("click", async () => {
  const body = {
    profile_id: $("#profile-select").value,
    job_text: $("#job").value,
    cover: $("#opt-cover").checked,
    cover_notes: $("#cover-notes").value,
    two_pages: $("#opt-two").checked,
  };
  if (!body.profile_id) return toast("Create a profile first (Profiles tab).", true);
  if (!body.job_text.trim()) return toast("Paste the job description first.", true);

  $("#generate").disabled = true;
  $("#form").classList.add("hidden");
  $("#progress").classList.remove("hidden");
  $("#progress-title").textContent = "Working on your resume…";
  showSteps(["Starting"]);
  startTimer();
  try {
    const result = await runJob("/api/generate", body, (log) => showSteps(log.length ? log : ["Starting"]));
    showResult(result);
  } catch (e) {
    toast(e.message, true);
    $("#form").classList.remove("hidden");
  } finally {
    stopTimer();
    $("#progress").classList.add("hidden");
    $("#generate").disabled = false;
  }
});

$("#new-resume").addEventListener("click", () => {
  current = null;
  $("#result").classList.add("hidden");
  $("#form").classList.remove("hidden");
  $("#job").value = "";
  $("#cover-notes").value = "";
  $("#gh-status").textContent = "";
  window.scrollTo({ top: 0 });
});

function showResult(r) {
  current = r;
  $("#result").classList.remove("hidden");
  $("#form").classList.add("hidden");
  $("#result-title").textContent = [r.company, r.role].filter(Boolean).join(" – ") || "Your resume";
  $("#result-file").textContent = `Saved as “${r.files.resume}”${r.files.cover ? ` and “${r.files.cover}”` : ""} in ${r.folder}`;
  $("#open-cover").classList.toggle("hidden", !r.cover);
  $("#paper-tabs").classList.toggle("hidden", !r.cover);
  setDoc("resume");

  const score = r.review.match_score;
  const ring = $("#score-ring");
  ring.style.setProperty("--p", score);
  ring.style.setProperty("--c", score >= 80 ? "var(--good)" : score >= 60 ? "var(--ok)" : "var(--bad)");
  $("#score").textContent = score;
  const trail = r.history.length > 1 ? ` (first draft scored ${r.history[0]})` : "";
  $("#score-note").textContent = (score >= 80 ? "Strong match." : score >= 60 ? "Decent match. See what's missing below." : "Weak match. This job asks for a lot your profile doesn't show.") + trail;

  fillList("#strengths", r.review.strengths, "#strengths-card");
  fillList("#changes", r.changes, "#changes-card");
  fillList("#unsupported", r.review.unsupported, "#unsupported-card");

  const missing = r.review.missing;
  $("#missing-card").classList.toggle("hidden", !missing.length);
  $("#missing").innerHTML = missing.map((m, i) => `
    <li>
      <div class="item"><span>${esc(m.item)}</span><span class="badge ${m.importance === "required" ? "required" : ""}">${esc(m.importance)}</span></div>
      <span class="why">${esc(WHY[m.kind] || WHY.not_in_profile)}</span>
      ${m.kind === "lacking" ? "" : `<input type="text" data-i="${i}" placeholder="I have this: describe it in one line (optional)">`}
    </li>`).join("");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

const WHY = {
  not_in_profile: "Not in your profile. If you have it, add it below.",
  left_out: "It's in your profile but didn't fit on this resume.",
  lacking: "Your profile shows you don't meet this yet.",
};

function fillList(sel, items, cardSel) {
  $(sel).innerHTML = (items || []).map((x) => `<li>${esc(x)}</li>`).join("");
  $(cardSel).classList.toggle("hidden", !(items || []).length);
}

$$(".ptab").forEach((b) => b.addEventListener("click", () => setDoc(b.dataset.doc)));
function setDoc(which) {
  $$(".ptab").forEach((b) => b.classList.toggle("active", b.dataset.doc === which));
  $("#paper").innerHTML = which === "cover" && current.cover ? coverHTML(current) : resumeHTML(current.header, current.resume);
}

// The on-screen preview mirrors the Word template.
function resumeHTML(h, r) {
  const contact = [];
  if (h.email) contact.push(`<a href="mailto:${esc(h.email)}">${esc(h.email)}</a>`);
  if (h.phone) contact.push(esc(h.phone));
  if (h.location) contact.push(esc(h.location));
  (h.links || []).forEach((l) => contact.push(`<a>${esc(l)}</a>`));
  const dates = (e) => (e.start && e.end ? `${e.start} – ${e.end}` : e.start || e.end || "");
  const bullets = (list) => (list && list.length ? `<ul>${list.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : "");
  const titles = { summary: "Professional Summary", experience: "Work Experience", education: "Education", skills: "Skills", certificates: "Certifications", projects: "Projects", languages: "Languages" };
  const sec = {
    summary: () => r.summary && `<p class="r-justify" style="margin:0">${esc(r.summary)}</p>`,
    experience: () => r.experience.map((e) => `<div class="r-entry">
        <div class="r-row"><b>${esc(e.organization || e.title)}</b><span>${esc(dates(e))}</span></div>
        <div class="r-row"><i>${esc(e.organization ? e.title : "")}</i><span>${esc(e.location)}</span></div>
        ${bullets(e.bullets)}</div>`).join(""),
    education: () => r.education.map((e) => `<div class="r-entry">
        <div class="r-row"><b>${esc(e.institution || e.degree)}</b><span>${esc(dates(e))}</span></div>
        <div class="r-row"><i>${esc(e.institution ? e.degree : "")}</i><span>${esc(e.location)}</span></div>
        ${bullets(e.details)}</div>`).join(""),
    skills: () => r.skills.length && `<div class="r-justify">${r.skills.map(esc).join(" &nbsp;•&nbsp; ")}</div>`,
    certificates: () => r.certificates.map((c) => `<div>${esc(c.name)}<span class="r-dim">${[c.issuer, c.date].filter(Boolean).length ? " — " + esc([c.issuer, c.date].filter(Boolean).join(", ")) : ""}</span></div>`).join(""),
    projects: () => r.projects.map((p) => `<div class="r-entry"><b>${esc(p.name)}</b> ${p.link ? `<a style="color:#2a7fa0">${esc(p.link)}</a>` : ""}
        ${p.description ? `<div><i>${esc(p.description)}</i></div>` : ""}${bullets(p.bullets)}</div>`).join(""),
    languages: () => r.languages.length && `<div>${r.languages.map(esc).join(" &nbsp;•&nbsp; ")}</div>`,
  };
  const body = r.section_order.map((name) => {
    const html = sec[name] && sec[name]();
    return html ? `<div class="r-h">${titles[name]}</div>${html}` : "";
  }).join("");
  return `<div class="r-name">${esc(h.name || "Your Name")}</div>
    ${r.headline || h.headline ? `<div class="r-headline">${esc(r.headline || h.headline)}</div>` : ""}
    <div class="r-contact">${contact.join(" | ")}</div>${body}`;
}

function coverHTML(c) {
  const h = c.header;
  const d = new Date().toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
  const contact = [h.email, h.phone, h.location].filter(Boolean).map(esc).join(" | ");
  return `<div class="r-name">${esc(h.name)}</div><div class="r-contact">${contact}</div>
    <div class="r-h" style="margin-bottom:22px"></div>
    <p style="text-align:left">${d}</p>
    ${c.company || c.role ? `<p style="text-align:left">Hiring Team${c.company ? ", " + esc(c.company) : ""}${c.role ? `<br><i>Re: ${esc(c.role)}</i>` : ""}</p>` : ""}
    <p style="text-align:left">${esc(c.cover.greeting)}</p>
    ${c.cover.paragraphs.map((p) => `<p>${esc(p)}</p>`).join("")}
    <p style="text-align:left">Sincerely,<br><br><b>${esc(h.name)}</b></p>`;
}

$("#open-resume").addEventListener("click", () => api("/api/open", { run: current.run, what: "resume" }).catch((e) => toast(e.message, true)));
$("#open-cover").addEventListener("click", () => api("/api/open", { run: current.run, what: "cover" }).catch((e) => toast(e.message, true)));
$("#open-folder").addEventListener("click", () => api("/api/open", { run: current.run, what: "folder" }).catch((e) => toast(e.message, true)));

$("#update").addEventListener("click", () => {
  const facts = $$("#missing input").map((i) => {
    const v = i.value.trim();
    return v ? `${current.review.missing[+i.dataset.i].item}: ${v}` : "";
  }).filter(Boolean);
  if (!facts.length) return toast("Type at least one thing you have (in the boxes above), then click Update.", true);
  busy($("#update"), "Updating…", async () => {
    $("#progress").classList.remove("hidden");
    $("#progress-title").textContent = "Updating your resume…";
    $("#result").classList.add("hidden");
    showSteps(["Starting"]);
    startTimer();
    try {
      const r = await runJob("/api/update", { run: current.run, facts, remember: $("#remember").checked }, (log) => showSteps(log.length ? log : ["Starting"]));
      showResult(r);
      toast("Resume updated and saved.");
      if ($("#remember").checked) refresh();
    } finally {
      stopTimer();
      $("#progress").classList.add("hidden");
      $("#result").classList.remove("hidden");
    }
  });
});

$("#gh-save").addEventListener("click", () => busy($("#gh-save"), "Saving…", async () => {
  $("#gh-status").textContent = "";
  const r = await runJob("/api/github", { run: current.run, note: $("#gh-note").value });
  $("#gh-status").innerHTML = `Saved to GitHub ✓ <a href="${esc(r.url)}" target="_blank" rel="noopener">Open on GitHub</a>`;
}));

// =====================================================================
// PROFILES
// =====================================================================
function renderProfileList() {
  const list = state.profiles;
  $("#profile-list").innerHTML = list.length
    ? list.map((p) => `<li data-id="${esc(p.id)}" class="${editing && editing.id === p.id ? "active" : ""}">${esc(p.name)}<small>${esc((p.updated || "").slice(0, 10))}</small></li>`).join("")
    : `<li class="muted" style="cursor:default">No profiles yet</li>`;
  $$("#profile-list li[data-id]").forEach((li) => li.addEventListener("click", () => openProfile(li.dataset.id)));
  if (!editing && $("#profile-new").classList.contains("hidden")) {
    $("#profile-empty").classList.remove("hidden");
    if (!list.length) startNewProfile();
  }
}

function paneShow(which) {
  ["#profile-new", "#profile-edit", "#profile-empty"].forEach((s) => $(s).classList.toggle("hidden", s !== which));
}

function startNewProfile() {
  editing = null;
  $("#paste").value = "";
  $("#new-name").value = state.profiles.length ? "" : "My profile";
  paneShow("#profile-new");
  renderProfileList();
}
$("#new-profile").addEventListener("click", startNewProfile);

$("#copy-prompt").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(state.prompt); toast("Prompt copied. Paste it into ChatGPT."); }
  catch {
    const range = document.createRange(); range.selectNodeContents($("#prompt"));
    const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
    toast("Press Cmd+C (Mac) or Ctrl+C (Windows) to copy.");
  }
});

$("#read-profile").addEventListener("click", () => {
  const text = $("#paste").value;
  if (!text.trim()) return toast("Paste your profile text first.", true);
  busy($("#read-profile"), "Reading your profile…", async () => {
    const r = await runJob("/api/profiles/read", { text });
    editing = { id: "", name: $("#new-name").value.trim() || "My profile", profile: r.profile };
    openEditor();
  });
});

async function openProfile(id) {
  try {
    const p = await api(`/api/profiles/${encodeURIComponent(id)}`);
    editing = { id: p.id, name: p.name, profile: p.profile };
    openEditor();
  } catch (e) { toast(e.message, true); }
}

function openEditor() {
  $("#edit-name").value = editing.name;
  $("#delete-profile").classList.toggle("hidden", !editing.id);
  $("#update-from-text").classList.toggle("hidden", !editing.id);
  $("#update-from-text").open = false;
  $("#update-paste").value = "";
  renderEditor(editing.profile);
  paneShow("#profile-edit");
  renderProfileList();
  window.scrollTo({ top: 0 });
}

// ----- the check sheet: an editable form for every part of the profile -----
const ENTRY_TYPES = {
  experience: { title: "Experience", add: "Add a job", fields: [["title", "Job title"], ["organization", "Organization"], ["location", "Location"], ["start", "Start"], ["end", "End (or Present)"]], list: ["bullets", "What you did (one per line)"] },
  education: { title: "Education", add: "Add education", fields: [["degree", "Degree / program"], ["institution", "Institution"], ["location", "Location"], ["start", "Start"], ["end", "End"]], list: ["details", "Details (one per line)"] },
  certificates: { title: "Certificates", add: "Add a certificate", fields: [["name", "Certificate"], ["issuer", "Issuer"], ["date", "Date"]] },
  projects: { title: "Projects", add: "Add a project", fields: [["name", "Project name"], ["link", "Link"], ["description", "What it is"]], list: ["bullets", "Results (one per line)"] },
};

function input(label, value, attrs = "", wide = false) {
  return `<label class="field ${wide ? "wide" : ""}"><span>${label}</span><input type="text" value="${esc(value)}" ${attrs}></label>`;
}
function area(label, lines, attrs = "", rows = 3) {
  return `<label class="field wide"><span>${label}</span><textarea rows="${rows}" ${attrs}>${esc((lines || []).join("\n"))}</textarea></label>`;
}

function renderEditor(p) {
  let html = `<div class="ed-section"><h3>About you</h3><div class="ed-grid">
    ${input("Full name", p.name, 'data-k="name"')}
    ${input("Headline (job title)", p.headline, 'data-k="headline"')}
    ${input("Email", p.email, 'data-k="email"')}
    ${input("Phone", p.phone, 'data-k="phone"')}
    ${input("Location", p.location, 'data-k="location"')}
    ${input("Links (comma-separated)", (p.links || []).join(", "), 'data-k="links" data-type="csv"')}
    <label class="field wide"><span>Summary</span><textarea rows="3" data-k="summary">${esc(p.summary)}</textarea></label>
    ${area("Skills (one per line)", p.skills, 'data-k="skills" data-type="lines"', 5)}
    ${area("Languages (one per line)", p.languages, 'data-k="languages" data-type="lines"', 2)}
    ${area("Extra information: volunteering, awards, licenses, anything else (one per line)", p.extra_facts, 'data-k="extra_facts" data-type="lines"', 3)}
  </div></div>`;
  for (const [key, t] of Object.entries(ENTRY_TYPES)) {
    html += `<div class="ed-section" data-sec="${key}"><h3>${t.title}<button class="btn small" data-add="${key}">+ ${t.add}</button></h3>
      <div class="entries">${(p[key] || []).map((e) => entryHTML(key, e)).join("")}</div></div>`;
  }
  $("#editor").innerHTML = html;
  $$("#editor [data-add]").forEach((b) => b.addEventListener("click", () => {
    const key = b.dataset.add;
    const blank = {};
    ENTRY_TYPES[key].fields.forEach(([f]) => (blank[f] = ""));
    if (ENTRY_TYPES[key].list) blank[ENTRY_TYPES[key].list[0]] = [];
    $(`[data-sec="${key}"] .entries`).insertAdjacentHTML("beforeend", entryHTML(key, blank));
    wireRemove();
  }));
  wireRemove();
}

function entryHTML(key, e) {
  const t = ENTRY_TYPES[key];
  return `<div class="ed-entry"><button class="btn small ghost danger remove" title="Remove">Remove</button><div class="ed-grid">
    ${t.fields.map(([f, label]) => input(label, e[f], `data-f="${f}"`, f === "description")).join("")}
    ${t.list ? area(t.list[1], e[t.list[0]], `data-f="${t.list[0]}" data-type="lines"`, 3) : ""}
  </div></div>`;
}

function wireRemove() {
  $$("#editor .remove").forEach((b) => (b.onclick = () => b.closest(".ed-entry").remove()));
}

function readValue(el) {
  const v = el.value;
  if (el.dataset.type === "lines") return v.split("\n").map((s) => s.trim()).filter(Boolean);
  if (el.dataset.type === "csv") return v.split(",").map((s) => s.trim()).filter(Boolean);
  return v.trim();
}

function collectProfile() {
  const p = {};
  $$("#editor [data-k]").forEach((el) => (p[el.dataset.k] = readValue(el)));
  for (const key of Object.keys(ENTRY_TYPES)) {
    p[key] = $$(`[data-sec="${key}"] .ed-entry`).map((box) => {
      const e = {};
      box.querySelectorAll("[data-f]").forEach((el) => (e[el.dataset.f] = readValue(el)));
      return e;
    });
  }
  return p;
}

$("#save-profile").addEventListener("click", () => busy($("#save-profile"), "Saving…", async () => {
  const name = $("#edit-name").value.trim() || "My profile";
  const { id } = await api("/api/profiles/save", { id: editing.id, name, profile: collectProfile() });
  editing = { id, name, profile: collectProfile() };
  await refresh();
  $("#profile-select").value = id;
  openEditor();
  toast("Profile saved.");
}));

$("#cancel-edit").addEventListener("click", () => {
  if (editing && editing.id) return openProfile(editing.id);
  startNewProfile();
});

$("#delete-profile").addEventListener("click", async () => {
  if (!editing || !editing.id) return;
  if (!confirm(`Delete the profile “${editing.name}”? This can't be undone.`)) return;
  try {
    await api("/api/profiles/delete", { id: editing.id });
    editing = null;
    await refresh();
    paneShow("#profile-empty");
    renderProfileList();
    toast("Profile deleted.");
  } catch (e) { toast(e.message, true); }
});

$("#read-update").addEventListener("click", () => {
  const text = $("#update-paste").value;
  if (!text.trim()) return toast("Paste the new text first.", true);
  const mode = document.querySelector('input[name="mode"]:checked').value;
  busy($("#read-update"), "Reading…", async () => {
    const r = await runJob("/api/profiles/read", { text, merge_into: mode === "merge" ? editing.id : "" });
    editing.profile = r.profile;
    renderEditor(r.profile);
    $("#update-from-text").open = false;
    toast(mode === "merge" ? "Merged. Check it, then click Save profile." : "Replaced. Check it, then click Save profile.");
  });
});

// =====================================================================
// SETTINGS
// =====================================================================
function fillSettings() {
  const s = state.settings;
  $("#provider").innerHTML = Object.entries(state.providers).map(([id, p]) => `<option value="${id}">${esc(p.label)}</option>`).join("");
  $("#provider").value = s.provider;
  providerChanged();
  $("#output-dir").value = s.output_dir;
  $("#gh-token").value = "";
  $("#gh-token").placeholder = s.github_token ? `Saved (${s.github_token}). Paste a new one to replace it.` : "Paste your GitHub token";
  $("#gh-repo").value = s.github_repo;
}

function providerChanged() {
  const id = $("#provider").value;
  const p = state.providers[id];
  const local = !p.needs_key;
  $("#cloud-fields").classList.toggle("hidden", local);
  $("#local-fields").classList.toggle("hidden", !local);
  const saved = state.settings.keys[id];
  $("#api-key").value = "";
  $("#api-key").placeholder = saved ? `Saved (${saved}). Paste a new key to replace it.` : "Paste your key";
  $("#key-link").href = p.key_url;
  $("#key-status").textContent = "";
  $("#ollama-url").value = state.settings.ollama_url || "";
  fillModels(id, modelsCache[id] || []);
  if (local) checkProvider(true);  // look for Ollama straight away
}

function fillModels(id, list) {
  const p = state.providers[id];
  const chosen = state.settings.models[id] || "";
  const names = Array.from(new Set([chosen, ...list].filter(Boolean)));
  const first = p.default_model
    ? `<option value="">Recommended (${esc(p.default_model)})</option>`
    : (names.length ? "" : `<option value="">No models found yet. Click Check.</option>`);
  $("#model").innerHTML = first + names.map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
  $("#model").value = chosen || (names[0] && !p.default_model ? names[0] : "");
}

async function checkProvider(quiet = false) {
  const provider = $("#provider").value;
  const local = !state.providers[provider].needs_key;
  $("#key-status").textContent = "";
  try {
    const r = await api("/api/check-key", { provider, key: $("#api-key").value.trim(), ollama_url: $("#ollama-url").value.trim() });
    modelsCache[provider] = r.models;
    fillModels(provider, r.models);
    if (local) {
      const box = $("#ollama-status");
      box.textContent = r.message;
      box.className = "status-box " + (r.ok ? "good" : "bad");
      $("#ollama-help").classList.toggle("hidden", r.ok);
    } else {
      $("#key-status").innerHTML = `<span style="color:var(--good)">${esc(r.message)}</span>`;
    }
  } catch (e) {
    if (local) {
      $("#ollama-status").textContent = e.message;
      $("#ollama-status").className = "status-box bad";
      $("#ollama-help").classList.remove("hidden");
    } else if (!quiet) {
      throw e;
    }
  }
}

$("#provider").addEventListener("change", providerChanged);

$("#check-key").addEventListener("click", () => busy($("#check-key"), "Checking…", () => checkProvider(false)));

$("#choose-folder").addEventListener("click", () => busy($("#choose-folder"), "Choosing…", async () => {
  const r = await api("/api/choose-folder", {});
  if (r.path) $("#output-dir").value = r.path;
}));

$("#save-settings").addEventListener("click", () => busy($("#save-settings"), "Saving…", async () => {
  const provider = $("#provider").value;
  const body = {
    provider,
    keys: { [provider]: $("#api-key").value.trim() },
    models: { [provider]: $("#model").value },
    output_dir: $("#output-dir").value.trim(),
    github_token: $("#gh-token").value.trim(),
    github_repo: $("#gh-repo").value.trim() || "auto-sub-resume-history",
  };
  if ($("#ollama-url").value.trim()) body.ollama_url = $("#ollama-url").value.trim();
  state = await api("/api/settings", body);
  await refresh();
  fillSettings();
  toast("Settings saved.");
}));

// ---------- start ----------
refresh().catch((e) => toast(e.message, true));
