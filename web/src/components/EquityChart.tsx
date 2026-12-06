import { useEffect, useRef } from "react";
import { createChart, ColorType, type IChartApi, type Time } from "lightweight-charts";
import { fmtIdr } from "../format";
import type { EquitySnapshot } from "../types";

interface Props {
  snapshots: EquitySnapshot[];
  height?: number;
}

function formatEquityAxis(val: number): string {
  if (!Number.isFinite(val)) return "";
  if (Math.abs(val) >= 1_000_000) {
    return `Rp${new Intl.NumberFormat("id-ID", { maximumFractionDigits: 1 }).format(val / 1_000_000)}jt`;
  }
  return fmtIdr(val);
}

export function EquityChart({ snapshots, height = 280 }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);

  const sorted = [...snapshots]
    .map((s) => ({ ...s, eqVal: Number(s.sim_equity ?? s.equity_idr ?? 0) }))
    .filter((s) => Number.isFinite(s.eqVal) && s.eqVal > 0)
    .sort((a, b) => a.date.localeCompare(b.date));
  const lastSnap = sorted.length ? sorted[sorted.length - 1] : undefined;

  useEffect(() => {
    const el = hostRef.current;
    if (!el || !snapshots.length) return;

    const chart = createChart(el, {
      width: el.clientWidth || 640,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "#0b0f17" },
        textColor: "#cbd5e1",
        fontFamily: "'JetBrains Mono', monospace",
        attributionLogo: false,
      },
      localization: {
        priceFormatter: formatEquityAxis,
      },
      grid: {
        vertLines: { color: "rgba(38, 50, 68, 0.4)" },
        horzLines: { color: "rgba(38, 50, 68, 0.4)" },
      },
      rightPriceScale: { borderColor: "#263244", minimumWidth: 82 },
      timeScale: { borderColor: "#263244", fixLeftEdge: true, fixRightEdge: true, rightOffset: 2 },
    });
    chartRef.current = chart;

    const eqSeries = chart.addAreaSeries({
      lineColor: "#38bdf8",
      topColor: "rgba(56, 189, 248, 0.22)",
      bottomColor: "rgba(56, 189, 248, 0.01)",
      lineWidth: 2,
    });
    eqSeries.setData(sorted.map((s) => ({ time: s.date as Time, value: s.eqVal })));

    const ihsgPoints = sorted.filter((s) => s.ihsg_idx != null);
    if (ihsgPoints.length) {
      const ihsgSeries = chart.addLineSeries({
        color: "#fbbf24",
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      ihsgSeries.setData(ihsgPoints.map((s) => ({ time: s.date as Time, value: Number(s.ihsg_idx) })));
    }

    const spPoints = sorted.filter((s) => s.sp500_idx != null);
    if (spPoints.length) {
      const spSeries = chart.addLineSeries({
        color: "#34d399",
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      spSeries.setData(spPoints.map((s) => ({ time: s.date as Time, value: Number(s.sp500_idx) })));
    }

    chart.timeScale().fitContent();

    let raf = 0;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (!w) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => chartRef.current?.applyOptions({ width: Math.floor(w) }));
    });
    ro.observe(el);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, [snapshots, height]);

  return (
    <div>
      <div ref={hostRef} style={{ width: "100%", height }} />
      <div style={{ display: "flex", gap: 16, marginTop: 8, fontSize: 12, color: "var(--text-muted)", flexWrap: "wrap" }}>
        <span>
          <span style={{ color: "#38bdf8" }}>--</span> Ekuitas Portofolio:{" "}
          <strong className="mono" style={{ color: "var(--text-primary)" }}>{fmtIdr(lastSnap?.eqVal)}</strong>
        </span>
        {lastSnap?.ihsg_idx != null && (
          <span>
            <span style={{ color: "#fbbf24" }}>--</span> Benchmark IHSG:{" "}
            <span className="mono">{fmtIdr(lastSnap.ihsg_idx)}</span>
          </span>
        )}
        {lastSnap?.sp500_idx != null && (
          <span>
            <span style={{ color: "#34d399" }}>--</span> Benchmark S&P 500:{" "}
            <span className="mono">{fmtIdr(lastSnap.sp500_idx)}</span>
          </span>
        )}
      </div>
    </div>
  );
}
