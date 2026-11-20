import type { Citation } from "@/lib/agui";

export default function Citations({ items }: { items: Citation[] }) {
  if (!items.length) return null;
  return (
    <div className="citations">
      <h4>Sources</h4>
      {items.map((c) => (
        <div className="citation" key={`${c.marker}-${c.document}`}>
          <div className="top">
            <span className="cite-ref">{c.marker}</span>
            <span className="doc">{c.document}</span>
            <span className="score">score {c.score.toFixed(2)}</span>
          </div>
          <div className="snippet">{c.snippet}</div>
          {c.s3_uri && <div className="uri">{c.s3_uri}</div>}
        </div>
      ))}
    </div>
  );
}
