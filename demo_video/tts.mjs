// Generate one narration clip per segment with macOS `say` (Samantha),
// convert to wav, and record each clip's duration. Output:
//   out/audio/<id>.wav
//   out/durations.json   { id: seconds, ... }

import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { segments } from "./segments.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = join(HERE, "out");
const AUDIO = join(OUT, "audio");
mkdirSync(AUDIO, { recursive: true });

const VOICE = process.env.DEMO_VOICE || "Samantha";
const RATE = process.env.DEMO_RATE || "180"; // words per minute

const durations = {};

for (const seg of segments) {
  const aiff = join(AUDIO, `${seg.id}.aiff`);
  const wav = join(AUDIO, `${seg.id}.wav`);

  // -f via a temp text file avoids any shell-quoting issues with the prose.
  const txt = join(AUDIO, `${seg.id}.txt`);
  writeFileSync(txt, seg.narration, "utf8");

  process.stdout.write(`say  ${seg.id} … `);
  execFileSync("say", ["-v", VOICE, "-r", RATE, "-f", txt, "-o", aiff]);

  // Normalize to 44.1k mono wav so the assembly filter graph is uniform.
  execFileSync("ffmpeg", [
    "-y", "-loglevel", "error",
    "-i", aiff,
    "-ar", "44100", "-ac", "1",
    wav,
  ]);
  rmSync(aiff, { force: true });
  rmSync(txt, { force: true });

  const probe = execFileSync("ffprobe", [
    "-v", "error",
    "-show_entries", "format=duration",
    "-of", "default=noprint_wrappers=1:nokey=1",
    wav,
  ]).toString().trim();
  durations[seg.id] = parseFloat(probe);
  console.log(`${durations[seg.id].toFixed(2)}s`);
}

writeFileSync(join(OUT, "durations.json"), JSON.stringify(durations, null, 2));
const total = Object.values(durations).reduce((a, b) => a + b, 0);
console.log(`\nTotal narration: ${(total / 60).toFixed(1)} min across ${segments.length} segments`);
