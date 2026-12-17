/** 404 and other dead ends. */

import { Link } from "react-router-dom";

export function NotFoundPage(): JSX.Element {
  return (
    <div className="card p-8 text-center">
      <h1 className="text-lg font-semibold">Page not found</h1>
      <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
        That address does not match anything in OpsBridge.
      </p>
      <Link to="/tickets" className="btn btn-primary mt-4 inline-flex">
        Back to tickets
      </Link>
    </div>
  );
}
