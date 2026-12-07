// Replays a recording from record.py into the real browser client and saves one
// screenshot per frame. The WebSocket is answered from the recording (no live
// session), and a fake clock advances 80 ms per frame, so slow software WebGL
// still gives evenly timed frames and the client's toasts last as long as live.
//
//   node scripts/demo_gif/replay.mjs PLAY.json OUT_DIR BASE_URL
// BASE_URL serves the built frontend and assets (a running crane_backend).
import fs from "node:fs";

const { chromium } = await import(new URL("../../frontend/node_modules/playwright/index.mjs", import.meta.url));
const [, , playFile, outDir, baseUrl] = process.argv;
const play = JSON.parse(fs.readFileSync(playFile, "utf8"));
fs.mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch({
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
let socket;
await page.routeWebSocket(/\/ws/, (ws) => {
  socket = ws;
  ws.onMessage((raw) => {
    const msg = JSON.parse(raw);
    if (msg.type === "ping") ws.send(JSON.stringify({ type: "pong", t: msg.t }));
  });
  ws.send(JSON.stringify(play.hello));
  ws.send(JSON.stringify(play.frames[0].msgs.at(-1)));
});
await page.clock.install();
await page.goto(baseUrl);
await page.waitForFunction((s) => window.__craneState?.stage === s, play.hello.stage, { timeout: 60_000 });
await page.waitForTimeout(8000); // GLB load and scene build, in real time
await page.clock.pauseAt(Date.now() + 60_000);
for (const [i, frame] of play.frames.entries()) {
  for (const m of frame.msgs) socket.send(JSON.stringify(m));
  await page.clock.fastForward(80); // one animation frame per step
  await page.screenshot({ path: `${outDir}/f${String(i).padStart(4, "0")}.png`, timeout: 300_000 });
  if (i % 20 === 0) console.log(`frame ${i}/${play.frames.length} ${frame.phase}`);
}
await browser.close();
if (errors.length) {
  console.error(errors.join("\n"));
  process.exit(1);
}
