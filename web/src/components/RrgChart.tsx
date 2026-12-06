import type { RrgItem } from "../types";

interface Props {
  items: RrgItem[];
}

const QUADRANT_COLOR: Record<string, string> = {
  Memimpin: "#34d399",
  Melemah: "#fbbf24",
  Tertinggal: "#f87171",
  Membaik: "#38bdf8",
};

export function RrgChart({ items }: Props) {
  if (!items.length) {
    return <div className="empty-state">Belum ada data rotasi sektor RRG pada snapshot ini.</div>;
  }

  const W = 400;
  const H = 270;
  const padX = 52;
  const padY = 28;
  const mapX = (r: number) => {
    const clamped = Math.max(93, Math.min(107, r));
    return padX + ((clamped - 93) / 14) * (W - padX * 2);
  };
  const mapY = (m: number) => {
    const clamped = Math.max(93, Math.min(107, m));
    return H - padY - ((clamped - 93) / 14) * (H - padY * 2);
  };
  const cx = mapX(100);
  const cy = mapY(100);

  return (
    <div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        role="img"
        aria-label="Diagram 4 kuadran rotasi sektor RRG"
        style={{ backgroundColor: "#0b0f17", borderRadius: 8, border: "1px solid var(--border)" }}
      >
        <rect x={cx} y={padY} width={W - padX - cx} height={cy - padY} fill="rgba(16, 185, 129, 0.07)" />
        <rect x={padX} y={padY} width={cx - padX} height={cy - padY} fill="rgba(56, 189, 248, 0.06)" />
        <rect x={cx} y={cy} width={W - padX - cx} height={H - padY - cy} fill="rgba(245, 158, 11, 0.06)" />
        <rect x={padX} y={cy} width={cx - padX} height={H - padY - cy} fill="rgba(239, 68, 68, 0.07)" />

        <line x1={cx} y1={padY} x2={cx} y2={H - padY} stroke="#3b4c66" strokeDasharray="4 4" />
        <line x1={padX} y1={cy} x2={W - padX} y2={cy} stroke="#3b4c66" strokeDasharray="4 4" />

        <text x={W - padX - 6} y={padY + 14} textAnchor="end" fill="#34d399" fontSize="10" fontWeight="600">Memimpin</text>
        <text x={padX + 6} y={padY + 14} textAnchor="start" fill="#38bdf8" fontSize="10" fontWeight="600">Membaik</text>
        <text x={W - padX - 6} y={H - padY - 6} textAnchor="end" fill="#fbbf24" fontSize="10" fontWeight="600">Melemah</text>
        <text x={padX + 6} y={H - padY - 6} textAnchor="start" fill="#f87171" fontSize="10" fontWeight="600">Tertinggal</text>

        <text x={cx} y={H - 8} textAnchor="middle" fill="#94a3b8" fontSize="9.5">RS-Ratio (Pusat = 100)</text>
        <text x={14} y={cy} textAnchor="middle" fill="#94a3b8" fontSize="9.5" transform={`rotate(-90 14 ${cy})`}>
          RS-Momentum
        </text>

        {items.map((item) => {
          const x = mapX(item.rs_ratio);
          const y = mapY(item.rs_momentum);
          const color = QUADRANT_COLOR[item.quadrant] ?? "#cbd5e1";
          const trailPts = (item.trail ?? []).map((pt) => `${mapX(pt.rs_ratio)},${mapY(pt.rs_momentum)}`).join(" ");
          const alignRight = x > W - 125;
          return (
            <g key={item.name}>
              {trailPts && <polyline points={trailPts} fill="none" stroke={color} strokeWidth="1.6" strokeOpacity="0.65" />}
              <circle cx={x} cy={y} r={5} fill={color} stroke="#0b0f17" strokeWidth="1.5" />
              <text
                x={alignRight ? x - 8 : x + 8}
                y={y - 6}
                textAnchor={alignRight ? "end" : "start"}
                fill="#f1f5f9"
                fontSize="10.5"
                fontWeight="600"
              >
                {item.name}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
