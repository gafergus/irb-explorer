// Generate one narration clip per segment with OpenAI TTS (voice: nova,
// model: tts-1-hd), convert to 44.1k mono wav, and record each clip's
// duration. Output:
//   out/audio/<id>.wav
//   out/durations.json   { id: seconds, ... }
//
// The key is read from OPENAI_API_KEY, else /tmp/openai_key.txt. (Whisper is
// OpenAI's speech-to-TEXT model; the *voice* comes from the TTS endpoint.)

import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync, rmSync, readFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { NARRATION } from "./narration.mjs";

// Iterate the per-step narration map as {id, narration} in a stable order.
const segments = Object.entries(NARRATION).map(([id, narration]) => ({ id, narration }));

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = join(HERE, "out");
const AUDIO = join(OUT, "audio");
mkdirSync(AUDIO, { recursive: true });

const VOICE = process.env.DEMO_VOICE || "nova";
const MODEL = process.env.DEMO_TTS_MODEL || "tts-1-hd";
const SPEED = process.env.DEMO_TTS_SPEED || "1.0";

function apiKey() {
  if (process.env.OPENAI_API_KEY) return process.env.OPENAI_API_KEY.trim();
  const f = "/tmp/openai_key.txt";
  if (existsSync(f)) return readFileSync(f, "utf8").trim();
  throw new Error("No OpenAI key: set OPENAI_API_KEY or write /tmp/openai_key.txt");
}
const KEY = apiKey();

async function synthesize(text, mp3Path, attempt = 1) {
  const res = await fetch("https://api.openai.com/v1/audio/speech", {
    method: "POST",
    headers: { Authorization: `Bearer ${KEY}`, "Content-Type": "application/json" },
    body: JSON.stringify({ model: MODEL, voice: VOICE, input: text, speed: Number(SPEED), response_format: "mp3" }),
  });
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    if ((res.status === 429 || res.status >= 500) && attempt <= 4) {
      const backoff = 1500 * attempt;
      process.stdout.write(`(HTTP ${res.status}, retry in ${backoff}ms) `);
      await new Promise((r) => setTimeout(r, backoff));
      return synthesize(text, mp3Path, attempt + 1);
    }
    throw new Error(`TTS HTTP ${res.status}: ${body.slice(0, 200)}`);
  }
  const buf = Buffer.from(await res.arrayBuffer());
  writeFileSync(mp3Path, buf);
}

function wavDuration(wav) {
  const out = execFileSync("ffprobe", [
    "-v", "error", "-show_entries", "format=duration",
    "-of", "default=noprint_wrappers=1:nokey=1", wav,
  ]).toString().trim();
  return parseFloat(out);
}

const durations = {};
let totalChars = 0;

for (const seg of segments) {
  if (!seg.narration) { durations[seg.id] = seg.hold ?? 3; continue; }
  const mp3 = join(AUDIO, `${seg.id}.mp3`);
  const wav = join(AUDIO, `${seg.id}.wav`);
  totalChars += seg.narration.length;

  process.stdout.write(`tts ${seg.id} (${VOICE}/${MODEL}) … `);
  await synthesize(seg.narration, mp3);

  // Normalize to 44.1k mono wav so the assembly filter graph is uniform.
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", mp3, "-ar", "44100", "-ac", "1", wav]);
  rmSync(mp3, { force: true });

  durations[seg.id] = wavDuration(wav);
  console.log(`${durations[seg.id].toFixed(1)}s`);
}

writeFileSync(join(OUT, "durations.json"), JSON.stringify(durations, null, 2));
const est = (totalChars / 1e6) * (MODEL === "tts-1-hd" ? 30 : 15);
console.log(`\n✓ ${Object.keys(durations).length} clips, ${totalChars} chars (~$${est.toFixed(2)} at ${MODEL})`);
console.log(`✓ durations.json`);
