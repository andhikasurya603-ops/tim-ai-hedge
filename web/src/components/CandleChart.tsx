import { useEffect, useRef, useState } from "react";
import { createChart, ColorType, LineStyle, type IChartApi, type UTCTimestamp } from "lightweight-charts";
import type { CandleSeriesResponse } from "../types";

interface PriceOverlayLevels {
  entryLow?: number | null;
  entryHigh?: number | null;
  sl?: number | null;
  tp1?: number | null;
  tp2?: number | null;
}

interface Props {
  series: CandleSeriesResponse | null;
  levels?: PriceOverlayLevels;
  height?: number;
}

function formatAxisPrice(val: number, market: "IDX" | "US" | "CRYPTO"): string {
  if (!Number.isFinite(val)) return "";
  if (market === "US") {
    return `$${new Intl.NumberFormat("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(val)}`;
  }
  const abs = Math.abs(val);
  if (abs >= 1_000_000_000) {
    return `Rp${new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 }).format(val / 1_000_000_000)}M`;
  }
  if (abs >= 1_000_000) {
    return `Rp${new Intl.NumberFormat("id-ID", { maximumFractionDigits: 1 }).format(val / 1_000_000)}jt`;
  }
  return `Rp${new Intl.NumberFormat("id-ID", { maximumFractionDigits: 0 }).format(Math.round(val))}`;
}

export function CandleChart({ series, levels, height = 380 }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const [showLevels, setShowLevels] = useState(true);

  const lastClose = series?.candles.length ? series.candles[series.candles.length - 1].close : null;
  const levelsCompatible = (() => {
    if (!levels || !lastClose || lastClose <= 0) return false;
    const refs = [levels.sl, levels.tp1].filter((v): v is number => typeof v === "number" && v > 0);
    if (!refs.length) return false;
    return refs.every((v) => Math.abs(v - lastClose) / lastClose <= 0.45);
  })();

  useEffect(() => {
    const el = hostRef.current;
    if (!el || !series || !series.candles.length) return;

    const chart = createChart(el, {
      width: el.clientWidth || 720,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "#0b0f17" },
        textColor: "#cbd5e1",
        fontFamily: "'JetBrains Mono', monospace",
        attributionLogo: false,
      },
      localization: {
        priceFormatter: (price: number) => formatAxisPrice(price, series.market),
      },
      grid: {
        vertLines: { color: "rgba(38, 50, 68, 0.4)" },
        horzLines: { color: "rgba(38, 50, 68, 0.4)" },
      },
      rightPriceScale: {
        borderColor: "#263244",
        minimumWidth: 82,
      },
      timeScale: {
        borderColor: "#263244",
        timeVisible: series.interval !== "1d",
        fixLeftEdge: true,
        fixRightEdge: true,
        rightOffset: 4,
      },
      crosshair: { mode: 0 },
    });
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#ef4444",
      borderVisible: false,
      wickUpColor: "#34d399",
      wickDownColor: "#f87171",
    });
    candleSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.08, bottom: 0.22 },
    });

    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.85, bottom: 0 },
    });

    const ema20Series = chart.addLineSeries({
      color: "#38bdf8",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const ema50Series = chart.addLineSeries({
      color: "#f59e0b",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });

    candleSeries.setData(
      series.candles.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );
    volSeries.setData(
      series.candles.map((c) => ({
        time: c.time as UTCTimestamp,
        value: c.volume,
        color: c.close >= c.open ? "rgba(16, 185, 129, 0.26)" : "rgba(239, 68, 68, 0.26)",
      })),
    );
    ema20Series.setData(series.ema20.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    ema50Series.setData(series.ema50.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));

    const addLine = (price: number | null | undefined, color: string, title: string, style = LineStyle.Dashed) => {
      if (price == null || !Number.isFinite(price) || price <= 0) return;
      candleSeries.createPriceLine({
        price,
        color,
        lineWidth: 1,
        lineStyle: style,
        axisLabelVisible: true,
        title,
      });
    };

    if (showLevels && levels && levelsCompatible) {
      addLine(levels.entryLow, "#38bdf8", "Z-Low", LineStyle.Dotted);
      addLine(levels.entryHigh, "#38bdf8", "Z-High", LineStyle.Dotted);
      addLine(levels.sl, "#ef4444", "SL", LineStyle.Dashed);
      addLine(levels.tp1, "#10b981", "TP1", LineStyle.Dashed);
      addLine(levels.tp2, "#34d399", "TP2", LineStyle.Solid);
    }

    chart.timeScale().fitContent();

    let raf = 0;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (!w) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        chartRef.current?.applyOptions({ width: Math.floor(w) });
      });
    });
    ro.observe(el);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, [series, levels, height, showLevels, levelsCompatible]);

  return (
    <div style={{ position: "relative", width: "100%", minHeight: height }}>
      <div ref={hostRef} style={{ width: "100%", height }} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginTop: 8, fontSize: 12, color: "var(--text-muted)", flexWrap: "wrap" }}>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
          <span><span style={{ color: "#38bdf8" }}>--</span> EMA 20</span>
          <span><span style={{ color: "#f59e0b" }}>--</span> EMA 50</span>
          {showLevels && levelsCompatible && (
            <>
              <span><span style={{ color: "#10b981" }}>--</span> TP1/TP2</span>
              <span><span style={{ color: "#ef4444" }}>--</span> Stop-Loss</span>
            </>
          )}
        </div>
        {levels && (
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
            <input type="checkbox" checked={showLevels && levelsCompatible} disabled={!levelsCompatible} onChange={(e) => setShowLevels(e.target.checked)} />
            <span>{levelsCompatible ? "Tampilkan garis SL/TP" : "Garis setup disembunyikan (beda jauh dari harga pasar)"}</span>
          </label>
        )}
      </div>
    </div>
  );
}
