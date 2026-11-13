import { ArchiveIcon } from "lucide-react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { TAP_ICON } from "./touch";

/**
 * An archive button that asks first. The API has no unarchive yet, so a stray click or a double
 * tap must not archive anything; the dialog opens with Cancel focused.
 */
export function ConfirmArchive({
  name,
  children,
  disabled,
  className,
  onConfirm,
}: {
  /** What is archived, as the user knows it: "SOEN 6441", "Week 1 slides". */
  name: string;
  /** What archiving does, in a sentence or two. */
  children: string;
  disabled?: boolean;
  className?: string;
  onConfirm: () => void;
}) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          aria-label={`Archive ${name}`}
          title="Archive"
          disabled={disabled}
          className={cn(TAP_ICON, "text-muted-foreground", className)}
        >
          <ArchiveIcon />
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle className="wrap-anywhere">
            Archive {name}?
          </AlertDialogTitle>
          <AlertDialogDescription>{children}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter className="*:h-10 sm:*:h-8">
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={onConfirm}>
            Archive
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
