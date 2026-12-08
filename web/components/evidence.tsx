"use client";
/** F-03: the in-app evidence viewer. A page rendered by the backend (GET /docs/{id}/page/{n}.png?dpi=110) with boxes
 *  drawn over it. Boxes are in PDF points, so on the rendered image one point is dpi/72 pixels; the image is then
 *  scaled to fit, so the factor is (shown width / natural width) * dpi/72. Blue boxes mark the cited line, red boxes mark
 *  hidden or suspicious text. Each box also carries a text label, so the meaning never depends on colour alone. */
import { useEffect, useRef, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import { docName } from "@/lib/humanize";
import { Icon } from "./icons";

export const PAGE_DPI = 110;
const PT_PER_INCH = 72;

export type BBox = [number, number, number, number];
export interface PageBox { bbox: BBox; tone: "hl" | "bad"; label?: string }
interface HighlightOut { boxes: { line: number; bbox: BBox }[] }

interface DocPageProps { docId: string; page: number; boxes: PageBox[]; alt: string }

/** One rendered page with its boxes. */
export function DocPage({ docId, page, boxes, alt }: DocPageProps) {
  const { t } = useApp();
  const img = useRef<HTMLImageElement>(null);
  const [k, setK] = useState(0);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const measure = () => { const el = img.current; if (el && el.naturalWidth) setK((el.clientWidth / el.naturalWidth) * (PAGE_DPI / PT_PER_INCH)); };
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);
  if (failed) return <p className="err" role="alert">{t("This page could not be shown.")}</p>;
  return (
    <div className="pdfpage" id="pg">
      {/* eslint-disable-next-line @next/next/no-img-element -- server-rendered PDF page; the overlay needs the natural size */}
      <img ref={img} src={`/api/v1/docs/${docId}/page/${page}.png?dpi=${PAGE_DPI}`} alt={alt} onError={() => setFailed(true)}
        onLoad={(e) => { const el = e.currentTarget; if (el.naturalWidth) setK((el.clientWidth / el.naturalWidth) * (PAGE_DPI / PT_PER_INCH)); }} />
      {k > 0 && boxes.map((b, i) => (
        <div key={i} className={`hl ${b.tone === "bad" ? "bad" : ""}`} title={b.label}
          style={{ left: b.bbox[0] * k - 2, top: b.bbox[1] * k - 2, width: (b.bbox[2] - b.bbox[0]) * k + 4, height: (b.bbox[3] - b.bbox[1]) * k + 4 }}>
          {b.label && <span className="hl-label">{b.label}</span>}
        </div>))}
    </div>
  );
}

export interface EvidenceTarget {
  /** The database id of the document, when known (uploads). Otherwise it is looked up by file name in the project. */
  docId?: string;
  filename?: string;
  page: number;
  bbox?: BBox | null;
  lineStart?: number | null;
  lineEnd?: number | null;
  tone?: "hl" | "bad";
  label?: string;
  quote?: string | null;
  verified?: boolean;
}

/** Resolves the document, finds the box (given, or from the line numbers) and shows the page. `compact` shows the quoted
 *  line first and keeps the full page folded until the reader asks for it (used by the source drawer). */
export function EvidenceView({ projectId, target, compact = false }: { projectId: string; target: EvidenceTarget; compact?: boolean }) {
  const { t } = useApp();
  const [docId, setDocId] = useState(target.docId || "");
  const [boxes, setBoxes] = useState<PageBox[] | null>(null);
  const [err, setErr] = useState("");
  const tone = target.tone || "hl";
  const key = JSON.stringify(target);
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const id = target.docId || (await api<{ id: string }>(`/documents/by-name/${projectId}/${encodeURIComponent(target.filename || "")}`)).id;
        let found: PageBox[] = target.bbox ? [{ bbox: target.bbox, tone, label: target.label }] : [];
        if (!found.length && target.lineStart) {
          const h = await api<HighlightOut>(`/documents/${id}/highlight?page=${target.page}&line_start=${target.lineStart}&line_end=${target.lineEnd || target.lineStart}`);
          found = h.boxes.map((b) => ({ bbox: b.bbox, tone, label: target.label }));
        }
        if (live) { setDocId(id); setBoxes(found); }
      } catch (e) { if (live) setErr(errorText(e)); }
    })();
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, key]);
  if (err) return <p className="err" role="alert">{err}</p>;
  const page = boxes && <DocPage docId={docId} page={target.page} boxes={boxes} alt={`${t("Page")} ${target.page}, ${docName(target.filename || "")}`} />;
  if (!boxes) return <div className="sk sk-420" role="status" aria-label={t("Loading page")} />;
  return (
    <>
      {target.quote && <blockquote className="quote"><span>“{target.quote}”</span>
        {target.verified !== false && tone === "hl" && <span className="verified"><Icon name="check" size={13} />{t("Matches the document")}</span>}</blockquote>}
      {!boxes.length && <p className="small muted">{t("The exact position on the page is not known; the whole page is shown.")}</p>}
      {compact && target.quote ? <details className="ev-page"><summary>{t("Show the page")}</summary>{page}</details> : page}
    </>
  );
}
