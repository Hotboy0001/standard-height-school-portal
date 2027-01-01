// Local Chromium smoke test. Set CHROME_PATH and optionally SHIS_URL / SHIS_SCREENSHOT_DIR.
import { spawn } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile, mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve, relative, isAbsolute } from "node:path";

const chrome = process.env.CHROME_PATH;
if (!chrome) throw new Error("Set CHROME_PATH to a Chromium executable.");
const url = process.env.SHIS_URL || "http://127.0.0.1:8765/sign-in/";
const profile = await mkdtemp(join(tmpdir(), "shis-glass-"));
const browser = spawn(chrome, [
  "--headless=new", "--no-first-run", "--no-default-browser-check",
  "--enable-unsafe-swiftshader", "--remote-debugging-port=0",
  `--user-data-dir=${profile}`, "about:blank",
], { windowsHide: true, stdio: ["ignore", "ignore", "pipe"] });
browser.stderr.resume();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let socket;
try {
  let port;
  for (let i = 0; i < 100; i++) {
    try { port = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]; break; }
    catch { await sleep(100); }
  }
  if (!port) throw new Error("Chromium did not start.");
  const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(tabs.find((tab) => tab.type === "page").webSocketDebuggerUrl);
  await new Promise((resolveOpen, reject) => {
    socket.addEventListener("open", resolveOpen, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  let id = 0;
  const pending = new Map();
  socket.addEventListener("message", ({ data }) => {
    const message = JSON.parse(data);
    if (!message.id || !pending.has(message.id)) return;
    const { resolve: done, reject } = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) reject(new Error(message.error.message)); else done(message.result);
  });
  const send = (method, params = {}) => new Promise((resolveCall, reject) => {
    const key = ++id;
    pending.set(key, { resolve: resolveCall, reject });
    socket.send(JSON.stringify({ id: key, method, params }));
  });
  const evaluate = async (expression) => {
    const result = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
    return result.result.value;
  };
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "no-preference" }] });
  await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url });
  for (let i = 0; i < 100; i++) {
    if (await evaluate('document.readyState === "complete" && !!document.querySelector("[data-signin]")')) break;
    await sleep(100);
  }
  await sleep(1000);
  const snapshot = () => evaluate(`({
    title: document.title,
    shaderReady: !!document.querySelector("glass-atmosphere.is-ready"),
    canvas: [document.querySelector("canvas")?.width, document.querySelector("canvas")?.height],
    horizontalOverflow: document.documentElement.scrollWidth > innerWidth,
    roleCount: document.querySelectorAll("[data-role-switch] input").length
  })`);
  const save = async (name) => {
    if (!process.env.SHIS_SCREENSHOT_DIR) return;
    const dir = resolve(process.env.SHIS_SCREENSHOT_DIR);
    await mkdir(dir, { recursive: true });
    const { data } = await send("Page.captureScreenshot", { format: "png" });
    await writeFile(join(dir, name), Buffer.from(data, "base64"));
  };
  const desktop = await snapshot();
  console.log("Desktop", desktop);
  if (process.env.SHIS_REQUIRE_WEBGL === "1" && !desktop.shaderReady) {
    throw new Error("Expected the WebGL backdrop to render.");
  }
  console.log("Environment", await evaluate(`(() => {
    const el = document.querySelector("glass-atmosphere");
    const gl = document.createElement("canvas").getContext("webgl2");
    return { cores: navigator.hardwareConcurrency, memory: navigator.deviceMemory,
      reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
      webgl2: !!gl, gpuInitialized: !!el?.gpu };
  })()`));
  const interaction = await evaluate(`(() => {
    const role = document.querySelector('[name="role_hint"][value="teacher"]');
    role.click();
    const hint = document.querySelector("[data-identifier-help]").textContent;
    document.querySelector("[data-password-toggle]").click();
    const shown = document.querySelector('[name="password"]').type === "text";
    document.querySelector("[data-password-toggle]").click();
    return { hint, shown, hiddenAgain: document.querySelector('[name="password"]').type === "password" };
  })()`);
  console.log("Interaction", interaction);
  if (!interaction.shown || !interaction.hiddenAgain || !interaction.hint.includes("teaching")) throw new Error("Sign-in controls failed.");
  await evaluate('document.querySelector(\'[name="role_hint"][value="student"]\').click()');
  await save("desktop.png");
  await evaluate('document.querySelector("glass-atmosphere").style.display = "none"');
  await sleep(500);
  if (await evaluate('!!document.querySelector("glass-atmosphere").frame')) {
    throw new Error("Backdrop continued rendering offscreen.");
  }
  await evaluate('document.querySelector("glass-atmosphere").style.display = ""');
  await sleep(500);
  await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await sleep(500);
  const mobile = await snapshot();
  console.log("Mobile", mobile);
  if (mobile.horizontalOverflow) throw new Error("Mobile page overflows horizontally.");
  await save("mobile.png");
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  await sleep(500);
  const reduced = await snapshot();
  console.log("Reduced motion", reduced);
  if (reduced.shaderReady) throw new Error("Shader still active with reduced motion.");
  await save("reduced-motion.png");
  const cleaned = await evaluate(`(() => {
    const el = document.querySelector("glass-atmosphere");
    el.remove();
    return !el.gpu && !el.frame;
  })()`);
  if (!cleaned) throw new Error("Backdrop did not clean up on removal.");
} finally {
  socket?.close();
  browser.kill();
  await sleep(500);
  const rel = relative(tmpdir(), profile);
  if (rel.startsWith("shis-glass-") && !rel.includes("..") && !isAbsolute(rel)) {
    await rm(profile, { recursive: true, force: true, maxRetries: 3 }).catch(() => {});
  }
}
