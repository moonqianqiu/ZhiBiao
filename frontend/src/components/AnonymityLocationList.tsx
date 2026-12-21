import { Link } from "react-router-dom";
import type { AnonymityLocation } from "../api";

export default function AnonymityLocationList({
  locations,
  tenderId,
}: {
  locations: AnonymityLocation[];
  tenderId?: string;
}) {
  if (!locations.length) return null;
  return (
    <ul>
      {locations.map((loc, i) => (
        <li key={`${loc.where}-${i}`}>
          <div className="anon-loc-head">
            <span className="muted small">{loc.where}</span>
            {tenderId && loc.section_id ? (
              <Link className="small" to={`/tenders/${tenderId}/outline?section=${loc.section_id}`}>
                去这一章 →
              </Link>
            ) : null}
          </div>
          <div className="anon-snippet">{loc.snippet}</div>
        </li>
      ))}
    </ul>
  );
}