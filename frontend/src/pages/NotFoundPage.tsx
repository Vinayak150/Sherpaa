import { Link } from "react-router-dom";

export default function NotFoundPage() {
  return (
    <div className="page" style={{ padding: 24 }}>
      <h1>Page not found</h1>
      <p style={{ color: "var(--muted)" }}>That route does not exist in Code Sherpa.</p>
      <Link to="/">Back to Explorer</Link>
    </div>
  );
}
