// Lay each narration clip onto the recorded video at its segment start
// offset, then mux into a compressed MP4.
//   inputs: out/demo.webm, out/audio/<id>.wav, out/timeline.json
//   output: out/demo_narrated.mp4

import { execFileSync } from "node:child_process";
import { readFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = join(HERE, "out");
const webm = join(OUT, "flow.webm");
// Lay each step's narration clip at the step's start offset (steps.json).
const timeline = JSON.parse(readFileSync(join(OUT, "steps.json"), "utf8"))
  .map((s) => ({ id: s.name, start: s.start }));

const args = ["-y", "-i", webm];
const labels = [];
const filters = [];

timeline.forEach((seg, i) => {
  const wav = join(OUT, "audio", `${seg.id}.wav`);
  if (!existsSync(wav)) return;
  const idx = args.length / 2; // every input adds 2 args (-i path); input 0 is webm
  args.push("-i", wav);
  const ms = Math.round(seg.start * 1000);
  const lbl = `a${i}`;
  filters.push(`[${idx}:a]adelay=${ms}:all=1[${lbl}]`);
  labels.push(`[${lbl}]`);
});

filters.push(`${labels.join("")}amix=inputs=${labels.length}:normalize=0:dropout_transition=0[mix]`);

const out = join(OUT, "demo_narrated.mp4");
args.push(
  "-filter_complex", filters.join(";"),
  "-map", "0:v",
  "-map", "[mix]",
  "-c:v", "libx264",
  "-crf", "23",
  "-preset", "medium",
  "-pix_fmt", "yuv420p",
  "-c:a", "aac",
  "-b:a", "160k",
  "-movflags", "+faststart",
  out,
);

console.log(`Muxing ${labels.length} narration clips onto video…`);
execFileSync("ffmpeg", args, { stdio: ["ignore", "ignore", "inherit"] });

const probe = execFileSync("ffprobe", [
  "-v", "error", "-show_entries", "format=duration:format=size",
  "-of", "default=noprint_wrappers=1", out,
]).toString().trim();
console.log(`\n✓ ${out}\n${probe}`);
