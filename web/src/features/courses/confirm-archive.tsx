import { ArchiveIcon, Trash2Icon } from "lucide-react";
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
 * An archive (or delete) button that asks first. The API has no unarchive yet, so a stray click or a double
 * tap must not archive anything; the dialog opens with Cancel focused.
 */
export function ConfirmArchive({
  name,
  children,
  disabled,
  className,
  onConfirm,
  verb = "Archive",
}: {
  /** What is archived, as the user knows it: "SOEN 6441", "Week 1 slides". */
  name: string;
  /** What archiving does, in a sentence or two. */
  children: string;
  disabled?: boolean;
  className?: string;
  onConfirm: () => void;
  verb?: "Archive" | "Delete";
}) {
  const Icon = verb === "Delete" ? Trash2Icon : ArchiveIcon;
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          aria-label={`${verb} ${name}`}
          title={verb}
          disabled={disabled}
          className={cn(TAP_ICON, "text-muted-foreground", className)}
        >
          <Icon />
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle className="wrap-anywhere">
            {verb} {name}?
          </AlertDialogTitle>
          <AlertDialogDescription>{children}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter className="*:h-10 sm:*:h-8">
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={onConfirm}>
            {verb}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
