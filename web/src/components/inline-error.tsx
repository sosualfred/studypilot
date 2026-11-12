import { useState } from "react";
import { CircleAlertIcon, RotateCwIcon } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { problemMessage } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Says what failed, in the server's words when it sent any, with a Retry button. */
export function InlineError({
  title,
  error,
  onRetry,
}: {
  title: string;
  error: unknown;
  onRetry?: () => unknown;
}) {
  const [retrying, setRetrying] = useState(false);
  const retry = async () => {
    if (retrying || !onRetry) return;
    setRetrying(true);
    try {
      await onRetry();
    } finally {
      setRetrying(false);
    }
  };
  return (
    <Alert variant="destructive">
      <CircleAlertIcon aria-hidden="true" />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        {problemMessage(error, "Try again in a moment.")}
      </AlertDescription>
      {onRetry && (
        <div className="col-start-2 mt-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="text-foreground"
            onClick={() => void retry()}
          >
            <RotateCwIcon
              aria-hidden="true"
              className={cn(retrying && "animate-spin")}
            />
            {retrying ? "Retrying..." : "Retry"}
          </Button>
        </div>
      )}
    </Alert>
  );
}
