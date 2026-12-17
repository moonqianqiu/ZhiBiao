interface Segment {
  value: number;
  color: string;
  label?: string;
}

interface Props {
  segments: Segment[];
  size?: number;
  thickness?: number;
  center?: string;
  sub?: string;
}

export default function Donut({ segments, size = 108, thickness = 11, center, sub }: Props) {
  const total = segments.reduce((sum, s) => sum + Math.max(0, s.value), 0) || 1;
  const r = (size - thickness) / 2;
  const c = 2 * Math.PI * r;
  let offset = 0;

  return (
    <div className="donut-wrap" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label="分布图">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="#eef1f6"
          strokeWidth={thickness}
        />
        {segments.map((s, i) => {
          const value = Math.max(0, s.value);
          if (value === 0) return null;
          const len = (value / total) * c;
          const dash = `${len} ${c - len}`;
          const dashOffset = -offset;
          offset += len;
          return (
            <circle
              key={i}
              cx={size / 2}
              cy={size / 2}
              r={r}
              fill="none"
              stroke={s.color}
              strokeWidth={thickness}
              strokeDasharray={dash}
              strokeDashoffset={dashOffset}
              strokeLinecap="butt"
              transform={`rotate(-90 ${size / 2} ${size / 2})`}
            />
          );
        })}
      </svg>
      <div className="donut-center">
        {center != null && <strong>{center}</strong>}
        {sub && <span>{sub}</span>}
      </div>
    </div>
  );
}