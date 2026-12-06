import Link from "next/link";

/** Static 404: no data, no app state, just a clear way back. */
export default function NotFound() {
  return (
    <main id="main" className="notfound">
      <div>
        <div className="code">404</div>
        <h1 className="u-m-head">This page isn&apos;t here</h1>
        <p className="muted u-mb-20">The link may be old, or the page has moved.</p>
        <Link className="btn" href="/">Back to home</Link>
      </div>
    </main>
  );
}
