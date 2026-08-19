# Turning on dictation

Analysts can speak their feedback instead of typing it. This is off when the
app is installed and takes two deliberate steps to switch on — one to give the
machine a speech model, one to allow its use.

Everything happens on this Mac. Audio is transcribed locally, is never
uploaded, and is deleted the moment the transcript exists — there is no path
in the product that writes a recording to disk.

---

## 1. Install the speech-to-text component

**Admin → Content → Components → “Install from file…”**

Pick the archive matching this Mac:

| Mac | File |
|---|---|
| Apple Silicon (M1–M4) | `whisper-small-en-1.1.0-darwin-arm64.tar.gz` |
| Intel | `whisper-small-en-1.1.0-darwin-x86_64.tar.gz` |

They are in the **IRB Explorer ML packs** folder you were given. About 500 MB,
and it installs in under a minute.

There is no Download button: publishing a pack by URL requires a pinned
checksum, and these are distributed as files instead. `CHECKSUMS.txt` sits
beside them if you want to verify one first:

```
shasum -a 256 -c CHECKSUMS.txt
```

## 2. Switch dictation on

**Admin → Setup → Analyst feedback → “Enable dictation” → Save**

Off is the default on purpose. Nothing about dictation runs — no microphone
access, no model loaded — until an administrator turns it on here.

## 3. Use it

A microphone button appears on the feedback box wherever an analyst can
comment on a check, a gate, or a finding. Press it, speak, press it again.

The transcript lands in the text box **editable**. It is never submitted for
you: read it, fix anything that came out wrong, then send it like typed
feedback.

macOS asks for microphone permission the first time. If it was declined, it
can be restored in **System Settings → Privacy & Security → Microphone**.

---

## If the microphone button does not appear

The app will tell you which step is missing rather than failing silently. The
button is disabled with the reason attached, and the reasons map to this page:

| What it says | What to do |
|---|---|
| “Dictation is turned off in settings.” | Step 2 above. |
| “Speech-to-text model is not installed.” | Step 1 above. |
| “…does not support this platform.” | Wrong archive — check Apple Silicon vs Intel in step 1. |

The dashboard **Getting started** card lists the same thing while it is
outstanding.

## What to expect from it

Measured against a real dictated review (2m17s, August 2026):

- **Regulatory language is reliable.** Every risk determination and every
  citation came through correctly — “greater than minimal risk”, “21 CFR Part
  812”, “45 CFR 46 Subpart B”. These are the terms where a wrong transcript
  looks right on the page, which is why they were tested first.
- **Study-specific names are the weak point**, and the app compensates. Device
  and drug brand names are what a general speech model mishears. It is given
  the names from the submission being reviewed, which is what turns a mangled
  device name into the right one.
- **Still read it back.** The transcript is a draft. It arrives in an editable
  box precisely because nobody should send words they have not read.
