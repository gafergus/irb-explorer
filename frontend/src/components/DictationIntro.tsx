/** A one-time note the first time dictation is actually available.
 *
 *  Dictation ships off and needs two deliberate acts to switch on — an admin
 *  installs the speech model, then enables it. The analyst who ends up with a
 *  microphone button did neither and was never told any of it: not that the
 *  transcript comes back editable, and not that the audio never leaves the
 *  machine. Both matter. One changes what they should do with the result; the
 *  other is the question anyone sensible asks before speaking into a
 *  regulatory tool.
 *
 *  Keyed on real capability rather than on the setting, so it appears exactly
 *  when the button does — an admin who enables dictation without installing
 *  the model has an analyst who sees neither.
 *
 *  Dismissed per browser and never shown again. The same content lives in the
 *  in-app docs under "Turning on dictation" for anyone who wants it later.
 */
import { useState } from "react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { useDictationCapability } from "@/hooks/useFeedback";

const SEEN_KEY = "irb.dictationIntro.seen";

export function DictationIntro() {
  const capability = useDictationCapability();
  const [seen, setSeen] = useState(
    () => localStorage.getItem(SEEN_KEY) === "1",
  );

  const available = capability.data?.dictation_available ?? false;
  if (seen || !available) return null;

  return (
    <div
      className="rounded-md border border-border bg-background p-3 text-xs"
      role="note"
    >
      <p className="font-medium">Dictation is available on this machine</p>
      <ul className="mt-1 list-disc space-y-0.5 pl-4 text-muted-foreground">
        <li>Press the microphone, speak, press it again to stop.</li>
        <li>
          The transcript arrives <b>editable</b> — read it before you send it.
          Nothing is submitted for you.
        </li>
        <li>
          Audio is transcribed on this Mac, never uploaded, and never written
          to disk.
        </li>
      </ul>
      <div className="mt-2 flex items-center gap-2">
        <Button
          size="sm"
          variant="outline"
          className="h-7 px-2 text-xs"
          onClick={() => {
            localStorage.setItem(SEEN_KEY, "1");
            setSeen(true);
          }}
        >
          Got it
        </Button>
        <Link
          to="/docs?doc=dictation"
          className="text-xs text-muted-foreground underline underline-offset-2"
        >
          More about dictation
        </Link>
      </div>
    </div>
  );
}
