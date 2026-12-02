/**
 * Crane Physics Lab browser client.
 *
 * The server is the only authority: this page sends coin and control
 * messages, renders the poses it receives, and plays effects only after the
 * server has reported an event (a win effect never comes before the physics
 * decides the win).
 */
import "./style.css";
import { Sfx } from "./audio";
import { changedParams, countdownSeconds, formatValue, isUrgent } from "./hud";
import { combine, keyDirection, newCoinRequestId, InputSequencer, type Direction } from "./input";
import { StateBuffer, type StateMsg, type Tunable } from "./interp";
import { Connection, type Message } from "./net";
import { StageView, type CameraView, type Manifest } from "./scene";

// ---------------------------------------------------------------- storage
interface Settings {
  stage: string | null;
  view: CameraView;
  sound: boolean;
  showCollision: boolean;
  showContacts: boolean;
  showCom: boolean;
  lifetimeWon: number;
}
const SETTINGS_KEY = "cpl.settings.v1";
const SESSION_KEY = "cpl.session";

function loadSettings(): Settings {
  const base: Settings = {
    stage: null, view: "front", sound: true, showCollision: false, showContacts: true, showCom: true, lifetimeWon: 0,
  };
  try {
    return { ...base, ...JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? "{}") };
  } catch {
    return base;
  }
}
function saveSettings(): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    /* storage may be unavailable (private mode); settings then last for this page only */
  }
}
function storeSession(id: string | null): void {
  try {
    if (id) sessionStorage.setItem(SESSION_KEY, id);
    else sessionStorage.removeItem(SESSION_KEY);
  } catch {
    /* ignore */
  }
}
function readSession(): string | null {
  try {
    return sessionStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}

const settings = loadSettings();

// ------------------------------------------------------------------- DOM
const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;
const el = {
  status: $("#status-line"),
  coins: $("#coins"),
  won: $("#won"),
  labelCoins: $("#label-coins"),
  labelWon: $("#label-won"),
  lifetime: $("#lifetime"),
  coin: $<HTMLButtonElement>("#coin"),
  coinLabel: $("#coin-label"),
  hint: $("#hint"),
  drop: $<HTMLButtonElement>("#drop"),
  dirs: Array.from(document.querySelectorAll<HTMLButtonElement>(".pad .dir")),
  phases: Array.from(document.querySelectorAll<HTMLLIElement>("#phases li")),
  toasts: $("#toasts"),
  banner: $("#banner"),
  views: Array.from(document.querySelectorAll<HTMLButtonElement>(".views button")),
  modeGame: $<HTMLButtonElement>("#mode-game"),
  modeExp: $<HTMLButtonElement>("#mode-exp"),
  stage: $<HTMLSelectElement>("#stage"),
  reset: $<HTMLButtonElement>("#reset"),
  showCol: $<HTMLInputElement>("#show-col"),
  sound: $<HTMLInputElement>("#sound"),
  conn: $("#conn"),
  timer: $("#timer"),
  timerValue: $("#timer-value"),
  timerFill: $("#timer-fill"),
  pausedBadge: $("#paused-badge"),
  expPanel: $("#exp-panel"),
  pause: $<HTMLButtonElement>("#pause"),
  step: $<HTMLButtonElement>("#step"),
  speed: $<HTMLSelectElement>("#speed"),
  showContacts: $<HTMLInputElement>("#show-contacts"),
  showCom: $<HTMLInputElement>("#show-com"),
  contactSummary: $("#contact-summary"),
  params: $("#params"),
  apply: $<HTMLButtonElement>("#apply"),
  defaults: $<HTMLButtonElement>("#defaults"),
  stockKind: $<HTMLSelectElement>("#stock-kind"),
  stockRandom: $<HTMLButtonElement>("#stock-random"),
  stockPick: $<HTMLButtonElement>("#stock-pick"),
  stockInfo: $("#stock-info"),
  viewport: $("#viewport"),
};

const view = new StageView($("#viewport"));
const buffer = new StateBuffer();
const sfx = new Sfx();
const seq = new InputSequencer();
sfx.enabled = settings.sound;
el.sound.checked = settings.sound;
el.showCol.checked = settings.showCollision;
el.showContacts.checked = settings.showContacts;
el.showCom.checked = settings.showCom;

function toast(text: string, kind: "" | "win" | "warn" = "", ms = 2600): void {
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.textContent = text;
  el.toasts.appendChild(t);
  setTimeout(() => t.remove(), ms);
  while (el.toasts.children.length > 4) el.toasts.firstChild?.remove();
}

function banner(text: string | null): void {
  el.banner.hidden = !text;
  el.banner.textContent = text ?? "";
}

const REASONS: Record<string, string> = {
  insert_coin_first: "Insert a coin first.",
  not_aiming: "The claw is running; controls unlock after the next coin.",
  play_in_progress: "A play is already running; the coin was not taken.",
  no_prizes_remaining: "All prizes are won. Reset the stage to restock.",
  experiment_mode_is_free: "Experiment mode is free; no coin needed.",
  start_trial_first: "Start a free trial first.",
  insert_coin_to_play: "Switch to experiment mode for free trials.",
  only_when_idle: "Only possible while the machine is idle.",
  params_locked_in_game_mode: "Parameters can only be changed in experiment mode.",
  rate_limited: "Too many inputs.",
  experiment_only: "Pause, step and slow motion are available in experiment mode.",
  pause_first: "Pause the simulation before stepping.",
  machine_full: "The machine is full. Reset the stage to empty it.",
  over_exit: "Too close to the exit: pick a spot on the play field.",
  outside_play_field: "Outside the play field: pick a spot inside the glass.",
  no_room: "No room to drop it there: pick another spot.",
  invalid_kind: "Unknown plush.",
  stale_seq: "",
};

// ------------------------------------------------------------- the stage
let loadedStage: string | null = null;

async function loadStage(stage: string, manifestUrl: string, scene: { name: string; version: number }) {
  const manifest = (await (await fetch(manifestUrl)).json()) as Manifest;
  if (manifest.scene.name !== scene.name || manifest.scene.version !== scene.version) {
    banner(
      `Asset version mismatch: server runs ${scene.name} v${scene.version}, assets are ` +
        `${manifest.scene.name} v${manifest.scene.version}. Rebuild the assets (scripts/build_assets.sh).`,
    );
  } else {
    banner(null);
  }
  await view.load(manifestUrl.replace(/\/manifest\.json$/, ""), manifest);
  view.setCollisionVisible(settings.showCollision);
  loadedStage = stage;
  buffer.clear();
}

// ------------------------------------------------------------ connection
let latest: StateMsg | undefined;
let lastPhase = "";
const conn = new Connection(settings.stage ?? "bridge", {
  onStatus(status) {
    el.conn.textContent = status === "open" ? "online" : status === "connecting" ? "connecting…" : "offline, reconnecting…";
    if (status !== "open") el.status.textContent = "Reconnecting… (your coins and play are kept)";
  },
  onMessage(msg) {
    void handleMessage(msg);
  },
}, readSession());

async function handleMessage(msg: Message): Promise<void> {
  if (msg.type === "hello") {
    storeSession(msg.session_id as string);
    settings.stage = msg.stage as string;
    saveSettings();
    el.stage.value = settings.stage;
    buildParamForm((msg.tunables as Tunable[] | undefined) ?? []);
    buildSpeeds((msg.sim_speeds as number[] | undefined) ?? [1]);
    buildStockKinds((msg.plush_kinds as { kind: string; label: string; description: string }[] | undefined) ?? []);
    if (msg.stage !== loadedStage) {
      await loadStage(msg.stage as string, msg.manifest as string, msg.scene as { name: string; version: number });
    }
    return;
  }
  if (msg.type === "error") {
    if (msg.reason === "unknown_stage") {
      storeSession(null);
      settings.stage = null;
      saveSettings();
    }
    banner(`Server error: ${String(msg.reason)}`);
    return;
  }
  if (msg.type === "state") {
    const st = msg as unknown as StateMsg;
    latest = st;
    (window as unknown as { __craneState?: StateMsg }).__craneState = st; // read-only hook for e2e tests
    seq.syncFromServer(st.last_seq);
    buffer.push(st, performance.now() / 1000);
    updateUi(st);
    return;
  }
  if (msg.type === "event") handleEvent(msg);
}

const recentEvents: Message[] = [];
(window as unknown as { __craneEvents?: Message[] }).__craneEvents = recentEvents; // read-only hook for e2e tests

function handleEvent(ev: Message): void {
  const name = ev.event as string;
  recentEvents.push(ev);
  if (recentEvents.length > 50) recentEvents.shift();
  switch (name) {
    case "coin_accepted":
      sfx.coin();
      toast(`Coin accepted. Play #${ev.play_id}: aim and drop!`);
      break;
    case "trial_started":
      sfx.coin();
      toast(`Free trial #${ev.trial}`);
      break;
    case "coin_rejected":
    case "input_rejected": {
      const text = REASONS[ev.reason as string] ?? `Rejected: ${String(ev.reason)}`;
      if (text) toast(text, "warn", 2000);
      if (name === "coin_rejected") sfx.reject();
      break;
    }
    case "coin_duplicate":
      break; // a resend after reconnecting: already handled, nothing charged
    case "prize_acquired":
      // only the server issues this, after the prize has settled in the exit
      sfx.win();
      toast("PRIZE WON!", "win", 4000);
      if (ev.mode === "game") {
        settings.lifetimeWon += 1;
        saveSettings();
      }
      break;
    case "play_result":
      if (!ev.success) toast("No prize this time. The prize stays where it landed.");
      break;
    case "prize_added":
      sfx.click();
      toast(`${labelOf(ev.kind as string)} dropped into the machine.`);
      break;
    case "stage_cleared":
      toast("Stage cleared! Reset the stage to restock.", "", 4000);
      break;
    case "coin_refunded":
      toast("A physics error stopped the play. Your coin was refunded.", "warn", 5000);
      break;
    case "error":
      toast(`Physics error (${String(ev.reason)}); the stage was reset safely.`, "warn", 5000);
      break;
    case "timeout":
      if (ev.phase === "AIM") toast(ev.reason === "disconnected" ? "Disconnected too long: the claw dropped." : "Time is up: dropping the claw.");
      break;
    case "reconnected":
      toast("Reconnected. Nothing was charged.");
      break;
    case "stage_reset":
      buffer.clear();
      paramsDirty = false;
      toast("Stage reset to its initial layout.");
      break;
    case "mode_changed":
      buffer.clear();
      paramsDirty = false;
      toast(ev.mode === "experiment" ? "Experiment mode: free trials, separate counters." : "Game mode");
      break;
    case "stage_changed":
      buffer.clear();
      paramsDirty = false;
      break;
  }
}

// ------------------------------------------------------------------- UI
/** Height (m, MuJoCo) of the plane a "Pick a spot" click falls back to when it hits no surface. */
const PICK_PLANE_Z = 0.32;
const AUTO_PHASES = new Set(["DESCEND", "CLOSE", "LIFT", "RETURN", "RELEASE", "SETTLE", "RESULT"]);

function updateUi(st: StateMsg): void {
  const exp = st.mode === "experiment";
  const idle = st.phase === "WAIT_COIN" || st.phase === "READY";
  el.labelCoins.textContent = exp ? "Free trials" : "Coins used";
  el.labelWon.textContent = exp ? "Won in trials" : "Prizes won";
  el.coins.textContent = String(exp ? st.experiment.trials : st.coins_used);
  el.won.textContent = String(exp ? st.experiment.obtained : st.obtained);
  el.lifetime.textContent = String(settings.lifetimeWon);
  el.coinLabel.textContent = exp ? "Start free trial" : "Insert coin (1 play)";
  el.coin.disabled = !(exp ? st.phase === "READY" : st.coin_accepted_now);
  const controls = st.controls_enabled;
  for (const b of el.dirs) b.disabled = !controls;
  el.drop.disabled = !controls;
  el.modeGame.classList.toggle("active", !exp);
  el.modeExp.classList.toggle("active", exp);
  for (const b of [el.modeGame, el.modeExp, el.reset]) b.disabled = !idle;
  el.stage.disabled = !idle;
  const count = st.bodies.length - 6; // six claw bodies; the rest are prizes
  const full = st.max_prizes !== undefined && count >= st.max_prizes;
  el.stockKind.disabled = el.stockRandom.disabled = el.stockPick.disabled = !idle || full;
  if (!idle || full) setPicking(false);
  el.stockInfo.textContent =
    `${count} prize${count === 1 ? "" : "s"} in the machine` + (st.max_prizes ? ` (at most ${st.max_prizes})` : "") +
    (!idle
      ? ". Available while the machine is idle."
      : picking
        ? ". Click in the view to drop a plush there; click the same spot again to pile them up."
        : ". Reset the stage to return to its starting contents.");

  let hint: string;
  if (st.phase === "AIM") hint = "Aim with the arrows (or WASD), then press Drop (Space).";
  else if (AUTO_PHASES.has(st.phase)) hint = "The claw is running automatically…";
  else if (!exp && st.prizes_remaining === 0) hint = "All prizes won. Reset the stage to restock.";
  else hint = exp ? "Experiment mode is free: start a trial." : "Insert a coin to unlock the controls.";
  el.hint.textContent = hint;

  const shown = st.phase === "READY" ? "WAIT_COIN" : st.phase === "RESULT" ? "SETTLE" : st.phase;
  for (const li of el.phases) li.classList.toggle("active", li.dataset.phase === shown);
  const modeText = exp ? "Experiment mode" : "Game mode";
  const phaseText = st.phase === "WAIT_COIN" ? "Insert coin" : st.phase === "READY" ? "Ready" : st.phase;
  el.status.textContent = `${modeText} / ${phaseText}` + (st.lag_ms ? ` (server ${st.lag_ms.toFixed(0)} ms behind)` : "");
  el.conn.textContent = `online, ${st.stage ?? st.scene.name} v${st.scene.version}` + (st.coins_refunded ? `, refunded ${st.coins_refunded}` : "");

  if (st.phase !== lastPhase) {
    sfx.setMotor(st.phase === "DESCEND" || st.phase === "LIFT" || st.phase === "RETURN");
    lastPhase = st.phase;
  }
  updateTimer(st);
  updateExperiment(st, idle);
  view.setGeomOffsets(st.geom_offsets);
}

// ------------------------------------------------------- drop in a plush
let plushKinds: { kind: string; label: string; description: string }[] = [];
let picking = false;

function labelOf(kind: string): string {
  return plushKinds.find((k) => k.kind === kind)?.label ?? kind;
}

function buildStockKinds(kinds: { kind: string; label: string; description: string }[]): void {
  plushKinds = kinds;
  const keep = el.stockKind.value;
  el.stockKind.replaceChildren(
    ...kinds.map((k) => {
      const o = document.createElement("option");
      o.value = k.kind;
      o.textContent = k.label;
      o.title = k.description;
      return o;
    }),
  );
  if (kinds.some((k) => k.kind === keep)) el.stockKind.value = keep;
}

function setPicking(on: boolean): void {
  picking = on;
  el.stockPick.classList.toggle("active", on);
  // picking stays on after a drop: click the same spot again to pile plush up
  el.stockPick.textContent = on ? "Done picking" : "Pick a spot";
  el.viewport.classList.toggle("picking", on);
}

function addPrize(pos?: [number, number]): void {
  sfx.unlock();
  conn.send({ type: "add_prize", kind: el.stockKind.value, ...(pos ? { pos } : {}) });
}

// ---------------------------------------------------------------- timer
let lastTickSecond = -1;

/** AIM countdown from the server's simulation clock (it pauses with the simulation). */
function updateTimer(st: StateMsg): void {
  const remaining = st.timer?.aim_remaining;
  el.timer.hidden = remaining === null || remaining === undefined;
  if (remaining === null || remaining === undefined) {
    lastTickSecond = -1;
    return;
  }
  const secs = countdownSeconds(remaining);
  const urgent = isUrgent(remaining);
  el.timerValue.textContent = String(secs);
  el.timerFill.style.transform = `scaleX(${Math.max(0, Math.min(1, remaining / st.timer!.aim_timeout))})`;
  el.timer.classList.toggle("urgent", urgent);
  if (urgent && secs !== lastTickSecond && secs > 0) sfx.tick();
  lastTickSecond = secs;
}

// ------------------------------------------------------- experiment tools
let tunables: Tunable[] = [];
let paramValues: Record<string, number | number[]> = {};
let paramsDirty = false;
const paramInputs = new Map<string, { inputs: HTMLInputElement[]; outputs: HTMLOutputElement[]; row: HTMLElement[] }>();

function buildParamForm(list: Tunable[]): void {
  tunables = list;
  paramsDirty = false;
  paramInputs.clear();
  el.params.replaceChildren();
  let group = "";
  for (const t of list) {
    if (t.group !== group) {
      group = t.group;
      const h = document.createElement("h4");
      h.textContent = group;
      el.params.appendChild(h);
    }
    const entry = { inputs: [] as HTMLInputElement[], outputs: [] as HTMLOutputElement[], row: [] as HTMLElement[] };
    const axes = t.size > 1 ? ["x", "y", "z"].slice(0, t.size) : [""];
    axes.forEach((axis, i) => {
      const row = document.createElement("label");
      row.className = "param";
      const name = document.createElement("span");
      name.textContent = axis ? `${t.label} ${axis}` : t.label;
      const out = document.createElement("output");
      const input = document.createElement("input");
      Object.assign(input, { type: "range", min: String(t.min), max: String(t.max), step: String(t.step) });
      input.dataset.path = t.path;
      input.addEventListener("input", () => {
        paramsDirty = true;
        const cur = paramValues[t.path];
        if (Array.isArray(cur)) cur[i] = Number(input.value);
        else paramValues[t.path] = Number(input.value);
        renderParams();
      });
      row.append(name, out, input);
      el.params.appendChild(row);
      entry.inputs.push(input);
      entry.outputs.push(out);
      entry.row.push(row);
    });
    paramInputs.set(t.path, entry);
  }
  paramValues = Object.fromEntries(list.map((t) => [t.path, structuredClone(t.default)]));
  renderParams();
}

function renderParams(): void {
  for (const t of tunables) {
    const entry = paramInputs.get(t.path);
    const v = paramValues[t.path];
    if (!entry || v === undefined) continue;
    const vals = Array.isArray(v) ? v : [v];
    const defs = Array.isArray(t.default) ? t.default : [t.default];
    vals.forEach((x, i) => {
      if (document.activeElement !== entry.inputs[i]) entry.inputs[i].value = String(x);
      entry.outputs[i].textContent = `${formatValue(x, t.step)}${t.unit ? ` ${t.unit}` : ""}`;
      entry.row[i].classList.toggle("changed", Math.abs(x - defs[i]) > 1e-9);
    });
  }
}

function buildSpeeds(speeds: number[]): void {
  el.speed.replaceChildren(
    ...speeds.map((v) => {
      const o = document.createElement("option");
      o.value = String(v);
      o.textContent = `${v}x`;
      return o;
    }),
  );
}

function updateExperiment(st: StateMsg, idle: boolean): void {
  const exp = st.mode === "experiment";
  el.expPanel.hidden = !exp;
  const paused = !!st.sim?.paused;
  el.pausedBadge.hidden = !(exp && paused);
  if (!exp) return;
  el.pause.textContent = paused ? "Resume" : "Pause";
  el.pause.classList.toggle("active", paused);
  el.step.disabled = !paused;
  if (st.sim && document.activeElement !== el.speed) el.speed.value = String(st.sim.speed);
  if (!paramsDirty && st.params) {
    paramValues = structuredClone(st.params);
    renderParams();
  }
  for (const e of paramInputs.values()) for (const i of e.inputs) i.disabled = !idle;
  el.apply.disabled = el.defaults.disabled = !idle;
  const contacts = st.contacts ?? [];
  const maxF = contacts.reduce((m, c) => Math.max(m, Math.hypot(c.force[0], c.force[1], c.force[2])), 0);
  el.contactSummary.textContent = `${contacts.length} contact${contacts.length === 1 ? "" : "s"}` +
    (contacts.length ? `, largest force ${maxF.toFixed(2)} N` : "") + ` (arrow: 4 cm per N)`;
}

function simControl(msg: Record<string, unknown>): void {
  conn.send({ type: "sim_control", ...msg });
}


// ---------------------------------------------------------------- input
const heldKeys = new Map<string, Direction>();
const heldButtons = new Map<HTMLButtonElement, Direction>();
let wasMoving = false;

function currentDirection(): Direction {
  return combine([...heldKeys.values(), ...heldButtons.values()]);
}

function insertCoin(): void {
  sfx.unlock();
  if (!latest) return;
  if (latest.mode === "experiment") conn.send({ type: "trial_start" });
  else conn.send({ type: "coin_insert", request_id: newCoinRequestId() });
}

function drop(): void {
  sfx.unlock();
  if (latest?.phase === "AIM") conn.send(seq.drop());
}

// repeat moves while a direction is held; the server stops the claw if inputs stop
setInterval(() => {
  if (latest?.phase !== "AIM") {
    wasMoving = false;
    return;
  }
  const dir = currentDirection();
  const moving = dir[0] !== 0 || dir[1] !== 0;
  if (moving || wasMoving) conn.send(seq.move(moving ? dir : [0, 0]));
  wasMoving = moving;
}, 100);

window.addEventListener("keydown", (e) => {
  if ((e.target as HTMLElement).closest("select, input")) return;
  const dir = keyDirection(e.code);
  if (dir) {
    e.preventDefault();
    heldKeys.set(e.code, dir);
  } else if (e.code === "Escape" && picking) {
    setPicking(false);
  } else if (e.code === "Space") {
    e.preventDefault();
    if (!e.repeat) drop();
  } else if (e.code === "KeyC" && !e.repeat) {
    insertCoin();
  } else if (e.code === "KeyP" && !e.repeat && latest?.mode === "experiment") {
    simControl({ pause: !latest.sim?.paused });
  } else if (e.code === "KeyN" && latest?.mode === "experiment" && latest.sim?.paused) {
    simControl({ step: 1 });
  }
});
window.addEventListener("keyup", (e) => heldKeys.delete(e.code));
window.addEventListener("blur", () => heldKeys.clear());

for (const b of el.dirs) {
  const dir = b.dataset.dir!.split(",").map(Number) as Direction;
  const release = () => {
    heldButtons.delete(b);
    b.classList.remove("held");
  };
  b.addEventListener("pointerdown", (e) => {
    sfx.unlock();
    b.setPointerCapture(e.pointerId);
    heldButtons.set(b, dir);
    b.classList.add("held");
  });
  b.addEventListener("pointerup", release);
  b.addEventListener("pointercancel", release);
  b.addEventListener("lostpointercapture", release);
}
el.drop.addEventListener("click", drop);
el.coin.addEventListener("click", insertCoin);

for (const b of el.views) {
  b.classList.toggle("active", b.dataset.view === settings.view);
  b.addEventListener("click", () => {
    settings.view = b.dataset.view as CameraView;
    saveSettings();
    view.setView(settings.view);
    for (const o of el.views) o.classList.toggle("active", o === b);
  });
}
view.setView(settings.view);

el.modeGame.addEventListener("click", () => conn.send({ type: "set_mode", mode: "game" }));
el.modeExp.addEventListener("click", () => conn.send({ type: "set_mode", mode: "experiment" }));
el.reset.addEventListener("click", () => conn.send({ type: "reset" }));
el.stage.addEventListener("change", () => conn.send({ type: "set_stage", stage: el.stage.value }));
el.showCol.addEventListener("change", () => {
  settings.showCollision = el.showCol.checked;
  saveSettings();
  view.setCollisionVisible(settings.showCollision);
});
el.stockRandom.addEventListener("click", () => addPrize());
el.stockPick.addEventListener("click", () => setPicking(!picking));
// a click (not a drag of the free camera) on the play field drops the plush there
let downAt: [number, number] | null = null;
el.viewport.addEventListener("pointerdown", (e) => {
  downAt = [e.clientX, e.clientY];
});
el.viewport.addEventListener("pointerup", (e) => {
  if (!picking || !downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 6) return;
  const hit = view.pickSurface(e.clientX, e.clientY, PICK_PLANE_Z);
  if (hit) addPrize([Number(hit[0].toFixed(4)), Number(hit[1].toFixed(4))]);
});
el.pause.addEventListener("click", () => simControl({ pause: !latest?.sim?.paused }));
el.step.addEventListener("click", () => simControl({ step: 1 }));
el.speed.addEventListener("change", () => simControl({ speed: Number(el.speed.value) }));
el.apply.addEventListener("click", () => {
  conn.send({ type: "reset", params: changedParams(tunables, paramValues) });
});
el.defaults.addEventListener("click", () => {
  paramValues = Object.fromEntries(tunables.map((t) => [t.path, structuredClone(t.default)]));
  renderParams();
  conn.send({ type: "reset", params: {} });
});
el.showContacts.addEventListener("change", () => {
  settings.showContacts = el.showContacts.checked;
  saveSettings();
});
el.showCom.addEventListener("change", () => {
  settings.showCom = el.showCom.checked;
  saveSettings();
});
el.sound.addEventListener("change", () => {
  settings.sound = el.sound.checked;
  sfx.enabled = settings.sound;
  if (!sfx.enabled) sfx.setMotor(false);
  saveSettings();
});

// ----------------------------------------------------------------- start
async function start(): Promise<void> {
  try {
    const res = (await (await fetch("/api/stages")).json()) as {
      stages: { name: string; description: string }[];
      default: string;
    };
    for (const s of res.stages) {
      const opt = document.createElement("option");
      opt.value = s.name;
      opt.textContent = s.name.replace(/_/g, " ");
      opt.title = s.description;
      el.stage.appendChild(opt);
    }
    if (!settings.stage || !res.stages.some((s) => s.name === settings.stage)) settings.stage = res.default;
  } catch {
    banner("Cannot reach the server. Start it with: uv run python -m crane_backend");
  }
  conn.stage = settings.stage ?? "bridge";
  conn.connect();
  const frame = () => {
    const t = buffer.renderTime(performance.now() / 1000);
    if (t !== undefined) {
      if (latest?.prize_kinds) view.syncPrizes(latest.prize_kinds);
      view.applyPoses(buffer.poses(t));
      // overlays from the state being shown, so arrows stay on the interpolated bodies
      const shown = buffer.stateAt(t);
      const exp = shown?.mode === "experiment";
      view.setContacts(exp && settings.showContacts ? shown?.contacts : undefined);
      view.setCentresOfMass(exp && settings.showCom ? shown?.com : undefined);
    }
    view.render();
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}
void start();
