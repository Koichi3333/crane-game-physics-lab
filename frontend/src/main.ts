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
import { combine, keyDirection, newCoinRequestId, InputSequencer, type Direction } from "./input";
import { StateBuffer, type StateMsg } from "./interp";
import { Connection, type Message } from "./net";
import { StageView, type CameraView, type Manifest } from "./scene";

// ---------------------------------------------------------------- storage
interface Settings {
  stage: string | null;
  view: CameraView;
  sound: boolean;
  showCollision: boolean;
  lifetimeWon: number;
}
const SETTINGS_KEY = "cpl.settings.v1";
const SESSION_KEY = "cpl.session";

function loadSettings(): Settings {
  const base: Settings = { stage: null, view: "front", sound: true, showCollision: false, lifetimeWon: 0 };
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
};

const view = new StageView($("#viewport"));
const buffer = new StateBuffer();
const sfx = new Sfx();
const seq = new InputSequencer();
sfx.enabled = settings.sound;
el.sound.checked = settings.sound;
el.showCol.checked = settings.showCollision;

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

function handleEvent(ev: Message): void {
  const name = ev.event as string;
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
      if (ev.phase === "AIM") toast("Time is up: dropping the claw.");
      break;
    case "reconnected":
      toast("Reconnected. Nothing was charged.");
      break;
    case "stage_reset":
      buffer.clear();
      toast("Stage reset to its initial layout.");
      break;
    case "mode_changed":
      buffer.clear();
      toast(ev.mode === "experiment" ? "Experiment mode: free trials, separate counters." : "Game mode");
      break;
    case "stage_changed":
      buffer.clear();
      break;
  }
}

// ------------------------------------------------------------------- UI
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
  } else if (e.code === "Space") {
    e.preventDefault();
    if (!e.repeat) drop();
  } else if (e.code === "KeyC" && !e.repeat) {
    insertCoin();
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
    if (t !== undefined) view.applyPoses(buffer.poses(t));
    view.render();
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}
void start();
