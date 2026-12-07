import { useEffect, useRef } from "react";
import { ApiError } from "../api/client";

export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong. Please try again.";
}

export function ErrorMessage({ error, title = "There was a problem" }: { error: unknown; title?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (error) ref.current?.focus();
  }, [error]);
  if (!error) return null;
  const fields = error instanceof ApiError ? error.fieldErrors : [];
  const requestId = error instanceof ApiError ? error.requestId : null;
  return (
    <div ref={ref} tabIndex={-1} role="alert" className="rounded-md border-2 border-red-700 bg-red-50 p-3 text-red-900">
      <p className="font-semibold">{title}</p>
      <p>{errorText(error)}</p>
      {fields.length > 0 && (
        <ul className="ml-5 list-disc">
          {fields.map((f) => (
            <li key={`${f.field}-${f.message}`}>
              {f.field ? `${f.field}: ` : ""}
              {f.message}
            </li>
          ))}
        </ul>
      )}
      {requestId && <p className="mt-1 text-xs">Reference for support: {requestId}</p>}
    </div>
  );
}
