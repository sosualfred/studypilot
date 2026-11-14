import { useRef } from "react";
import { Dialog } from "radix-ui";
import { ExternalLinkIcon, XIcon } from "lucide-react";
import type { Citation } from "@studypilot/api-client";
import { where } from "./where";
import { Button } from "@/components/ui/button";
import { TAP_ICON } from "@/features/courses/touch";

const isPdfPage = (c: Citation) =>
  c.mime === "application/pdf" && c.page_no != null;

/** Opens in the browser's own viewer, at the page for a PDF. */
const fileHref = (c: Citation) =>
  `/api/materials/${c.material_id}/file${isPdfPage(c) ? `#page=${c.page_no}` : ""}`;

/**
 * The passage on its page, outlined, with its text as the material has it. The page scrolls in
 * its own pane, so the title and Close stay in view. Slides and documents show the text only.
 */
export function CitationDialog({
  citation: c,
  onClose,
}: {
  citation: Citation | null;
  onClose: () => void;
}) {
  const pane = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLSpanElement>(null);
  const src =
    c &&
    (isPdfPage(c)
      ? `/api/materials/${c.material_id}/file?page=${c.page_no}`
      : c.mime.startsWith("image/")
        ? `/api/materials/${c.material_id}/file`
        : null);
  const bbox = c && isPdfPage(c) ? c.bbox : null;
  return (
    <Dialog.Root open={c != null} onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <Dialog.Content className="fixed top-1/2 left-1/2 z-50 grid max-h-[calc(100dvh-2rem)] w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 overflow-y-auto rounded-lg border bg-background p-4 shadow-lg sm:max-w-2xl sm:p-6">
          {c && (
            <>
              <div className="flex items-start gap-2">
                <div className="grid min-w-0 flex-1 gap-1">
                  <Dialog.Title className="font-medium wrap-break-word">
                    {where(c)}
                  </Dialog.Title>
                  <Dialog.Description className="text-sm text-muted-foreground wrap-break-word">
                    {c.heading_path.join(" › ") || "The cited passage"}
                  </Dialog.Description>
                </div>
                <Dialog.Close asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    className={TAP_ICON}
                    aria-label="Close"
                  >
                    <XIcon />
                  </Button>
                </Dialog.Close>
              </div>
              {src && (
                <div
                  ref={pane}
                  className="max-h-[60dvh] overflow-y-auto rounded-md border bg-muted"
                >
                  <div className="relative">
                    <img
                      src={src}
                      alt={
                        bbox ? `${where(c)}, the passage outlined` : where(c)
                      }
                      className="block w-full"
                      onLoad={() => {
                        const p = pane.current;
                        const b = box.current;
                        if (p && b)
                          p.scrollTop =
                            b.offsetTop +
                            b.offsetHeight / 2 -
                            p.clientHeight / 2;
                      }}
                    />
                    {bbox && (
                      <span
                        ref={box}
                        data-testid="passage-box"
                        aria-hidden="true"
                        className="absolute rounded-sm border-2 border-amber-500 bg-amber-300/30"
                        style={{
                          left: `${bbox[0] * 100}%`,
                          top: `${bbox[1] * 100}%`,
                          width: `${(bbox[2] - bbox[0]) * 100}%`,
                          height: `${(bbox[3] - bbox[1]) * 100}%`,
                        }}
                      />
                    )}
                  </div>
                </div>
              )}
              {/* ponytail: plain text, so a table shows as its rows; remark-gfm would render it. */}
              <p className="rounded-md bg-muted/50 p-3 text-sm whitespace-pre-wrap wrap-break-word">
                {c.text}
              </p>
              <a
                href={fileHref(c)}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex w-fit items-center gap-1 rounded-sm text-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                Open the file
                <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** A source under a paragraph or a card: its material and page, numbered when `n` is set. */
export function SourceChip({
  citation: c,
  n,
  onCite,
}: {
  citation: Citation;
  n?: number;
  onCite: (c: Citation) => void;
}) {
  return (
    <button
      type="button"
      aria-label={`Source${n ? ` ${n}` : ""}: ${where(c)}`}
      title={where(c)}
      onClick={() => onCite(c)}
      className="inline-flex min-h-8 max-w-full items-center gap-1 rounded-md border px-2 text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-6"
    >
      {n && <span className="font-medium text-foreground">[{n}]</span>}
      <span className="text-left">{where(c)}</span>
    </button>
  );
}
