import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { getCaptureOptions } from "@studypilot/api-client/react-query";
import type { CandidateOut } from "@studypilot/api-client";
import { STATUS_LABEL, formatInZone } from "./format";

export function CaptureDetailPage({ id }: { id: string }) {
  const { data, isPending, isError } = useQuery({
    ...getCaptureOptions({ path: { capture_id: id } }),
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === "received" || s === "extracting" ? 3000 : false;
    },
  });
  if (isPending) return <p>Loading...</p>;
  if (isError) return <p role="alert">Could not load this capture.</p>;
  const fileUrl = `/api/captures/${data.id}/file`;
  return (
    <>
      <p className="mb-2 text-sm">
        <Link to="/capture" className="underline">
          Back to capture
        </Link>
      </p>
      <h1 className="mb-1 text-xl font-semibold capitalize">
        {data.kind} capture
      </h1>
      <p className="mb-4 text-sm" aria-live="polite">
        {STATUS_LABEL[data.status]}
        {data.status === "failed" && data.error_code
          ? ` (${data.error_code})`
          : ""}
      </p>
      {data.kind === "image" && (
        <img
          src={fileUrl}
          alt="Captured file"
          className="mb-4 max-h-96 rounded-lg border"
        />
      )}
      {data.kind === "pdf" && (
        <p className="mb-4">
          <a
            href={fileUrl}
            target="_blank"
            rel="noreferrer"
            className="underline"
          >
            Open PDF
          </a>
        </p>
      )}
      {data.kind === "text" && (
        <p className="mb-4 text-sm text-muted-foreground">Pasted text</p>
      )}
      {data.nothing_found_reason && (
        <p className="mb-4">{data.nothing_found_reason}</p>
      )}
      <h2 className="mb-2 font-semibold">Candidates</h2>
      {data.candidates.length === 0 ? (
        <p className="text-sm">No candidates yet.</p>
      ) : (
        <ul className="grid gap-2">
          {data.candidates.map((c) => (
            <CandidateRow key={c.id} c={c} />
          ))}
        </ul>
      )}
    </>
  );
}

function CandidateRow({ c }: { c: CandidateOut }) {
  const when = c.due_at ?? c.start_at;
  return (
    <li className="rounded-lg border p-3 text-sm">
      <div className="font-medium">{c.title}</div>
      <div className="text-muted-foreground">
        {[
          c.type,
          when && formatInZone(when, c.timezone, c.all_day),
          c.weight_pct && `${c.weight_pct}%`,
        ]
          .filter(Boolean)
          .join(" · ")}
      </div>
    </li>
  );
}
