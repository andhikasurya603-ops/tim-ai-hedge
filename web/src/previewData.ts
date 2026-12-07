import type { CandlePoint, CandleSeriesResponse, DashboardPayload, Market } from "./types";

// Data pratinjau terstruktur agar pengguna dapat mencoba seluruh fitur UI 60fps sebelum menghubungkan Supabase Auth.
// Semua mutasi pada mode ini tersimpan di memori sesi browser dan ditandai jelas sebagai "Mode Pratinjau (Data Contoh)".

export function createPreviewDashboard(): DashboardPayload {
  return {
    mode: "preview",
    generated_at: "2026-12-06T07:15:00+07:00",
    usd_idr: 16180,
    user: { email: "pratinjau@tim-ai-hedge.local" },
    summary: {
      capital_idr: 50_000_000,
      open_count: 3,
      closed_count: 14,
      open_exposure_idr: 21_450_000,
      open_risk_idr: 1_950_000,
      open_risk_pct: 0.039,
      max_risk_pct: 0.08,
      micin_exposure_idr: 0,
      unrealized_pnl_idr: 1_480_000,
      realized_pnl_idr: 6_840_000,
    },
    settings: {
      capital: 50_000_000,
      watchlist: [
        ["IDX", "BBCA"],
        ["IDX", "ADRO"],
        ["US", "NVDA"],
        ["CRYPTO", "BTC"],
      ],
      macro_view: {
        stance: "WASPADA TERUKUR",
        summary: "Arus dana asing ke perbankan besar IDX mulai stabil; indeks semikonduktor US memimpin tren naik.",
        fear_greed: 62,
        btc_dom_pct: 55.4,
        updated_at: "2026-12-06T06:30:00+07:00",
      },
      deepseek_cost: {
        month_rp: 18_450,
        target_rp: 75_000,
        cap_rp: 100_000,
        calls_month: 284,
      },
      system_health: {
        monitor_ok: true,
        last_heartbeat: "2026-12-06T07:14:00+07:00",
        jobs: [
          { name: "Morning Screener", status: "ok", age_min: 45 },
          { name: "Monitor Harga", status: "ok", age_min: 1 },
          { name: "Intel & Sentimen", status: "ok", age_min: 18 },
          { name: "Tracking On-Chain", status: "ok", age_min: 22 },
        ],
      },
      screener_snapshot: {
        updated_at: "2026-12-06T06:32:00+07:00",
        source: "morning",
        last_curated: {
          market: "IDX",
          strategy: "swing",
          symbols: ["BBCA", "BMRI", "NVDA"],
          notes: "Prioritaskan entri di zona pullback berlikuiditas tinggi; jaga risiko terbuka total di bawah 8% modal.",
        },
        breadth: {
          IDX: { ema20_pct: 58, ema50_pct: 64, nh_nl: 14, regime: "Tren Naik Sehat" },
          US: { ema20_pct: 67, ema50_pct: 71, nh_nl: 42, regime: "Risk-On Selektif" },
          CRYPTO: { ema20_pct: 52, ema50_pct: 55, nh_nl: 6, regime: "Konsolidasi" },
        },
        hmm_regimes: {
          IDX: { state: "TREND", label: "Bull Tenang", prob: 0.78 },
          US: { state: "TREND", label: "Ekspansi", prob: 0.82 },
          CRYPTO: { state: "RANGE", label: "Netral", prob: 0.61 },
        },
        rotation: {
          IDX: [
            { name: "Keuangan", quadrant: "Memimpin", rs_ratio: 103.2, rs_momentum: 102.4, rel5: 2.1, score: 1.4, trail: [{ rs_ratio: 100.8, rs_momentum: 101.2 }, { rs_ratio: 102.1, rs_momentum: 101.9 }, { rs_ratio: 103.2, rs_momentum: 102.4 }] },
            { name: "Energi", quadrant: "Membaik", rs_ratio: 98.7, rs_momentum: 102.9, rel5: 1.8, score: 1.1, trail: [{ rs_ratio: 96.4, rs_momentum: 99.8 }, { rs_ratio: 97.6, rs_momentum: 101.5 }, { rs_ratio: 98.7, rs_momentum: 102.9 }] },
            { name: "Teknologi", quadrant: "Melemah", rs_ratio: 101.4, rs_momentum: 98.1, rel5: -1.3, score: -0.4, trail: [{ rs_ratio: 102.9, rs_momentum: 100.2 }, { rs_ratio: 102.2, rs_momentum: 99.0 }, { rs_ratio: 101.4, rs_momentum: 98.1 }] },
            { name: "Konsumer", quadrant: "Tertinggal", rs_ratio: 96.8, rs_momentum: 97.9, rel5: -2.0, score: -1.1, trail: [{ rs_ratio: 97.9, rs_momentum: 98.8 }, { rs_ratio: 97.2, rs_momentum: 98.2 }, { rs_ratio: 96.8, rs_momentum: 97.9 }] },
          ],
          US: [
            { name: "Semikonduktor", quadrant: "Memimpin", rs_ratio: 104.2, rs_momentum: 103.1, rel5: 3.4, score: 1.9, trail: [{ rs_ratio: 101.4, rs_momentum: 101.6 }, { rs_ratio: 102.9, rs_momentum: 102.5 }, { rs_ratio: 104.2, rs_momentum: 103.1 }] },
            { name: "Industri", quadrant: "Membaik", rs_ratio: 99.4, rs_momentum: 101.7, rel5: 1.1, score: 0.8, trail: [{ rs_ratio: 97.8, rs_momentum: 99.5 }, { rs_ratio: 98.7, rs_momentum: 100.8 }, { rs_ratio: 99.4, rs_momentum: 101.7 }] },
            { name: "Utilitas", quadrant: "Tertinggal", rs_ratio: 95.9, rs_momentum: 98.2, rel5: -1.6, score: -0.9, trail: [{ rs_ratio: 97.6, rs_momentum: 99.1 }, { rs_ratio: 96.7, rs_momentum: 98.6 }, { rs_ratio: 95.9, rs_momentum: 98.2 }] },
          ],
        },
        candidates: [
          {
            symbol: "BBCA",
            market: "IDX",
            tier: "L1",
            name: "Bank Central Asia Tbk",
            quote_ccy: "IDR",
            strategy: "pullback",
            style: "swing",
            score: 0.86,
            levels: { entry_low: 9400, entry_high: 9550, sl: 9075, tp1: 10150, tp2: 10850, rr: 2.6, atr: 165 },
            metrics: { close: 9525, rsi14: 47.4, vol_ratio: 1.42, cmf20: 0.16, win_prob_pct: 64, smc_ob: "Demand 9.350", smc_fvg: "Bull FVG", squeeze: false, poc: 9475, rs_20d_pct: 4.8 },
            fund: { piotroski: 8, altman_z: 4.2, pe: 21.4, roe_pct: 20.8, pead: "Positif" },
          },
          {
            symbol: "BMRI",
            market: "IDX",
            tier: "L1",
            name: "Bank Mandiri Tbk",
            quote_ccy: "IDR",
            strategy: "swing",
            style: "swing",
            score: 0.81,
            levels: { entry_low: 6450, entry_high: 6600, sl: 6200, tp1: 7050, tp2: 7500, rr: 2.3, atr: 135 },
            metrics: { close: 6575, rsi14: 51.2, vol_ratio: 1.28, cmf20: 0.11, win_prob_pct: 61, smc_ob: "OB 6.425", squeeze: true, poc: 6525, rs_20d_pct: 3.1 },
            fund: { piotroski: 7, altman_z: 3.8, pe: 11.6, roe_pct: 19.5 },
          },
          {
            symbol: "ADRO",
            market: "IDX",
            tier: "L2",
            name: "Alamtri Resources Tbk",
            quote_ccy: "IDR",
            strategy: "breakout",
            style: "swing",
            score: 0.77,
            levels: { entry_low: 2680, entry_high: 2740, sl: 2540, tp1: 2980, tp2: 3250, rr: 2.1, atr: 72 },
            metrics: { close: 2720, rsi14: 58.6, vol_ratio: 1.84, cmf20: 0.22, win_prob_pct: 58, smc_ob: "BOS 2.700", squeeze: true, poc: 2690, rs_20d_pct: 6.4 },
            fund: { piotroski: 8, altman_z: 5.1, pe: 6.9, roe_pct: 17.2 },
          },
          {
            symbol: "NVDA",
            market: "US",
            tier: "L1",
            name: "NVIDIA Corporation",
            quote_ccy: "USD",
            strategy: "swing",
            style: "swing",
            score: 0.89,
            levels: { entry_low: 136.5, entry_high: 140.0, sl: 130.0, tp1: 152.0, tp2: 164.0, rr: 2.5, atr: 3.9 },
            metrics: { close: 139.2, rsi14: 56.1, vol_ratio: 1.37, cmf20: 0.19, win_prob_pct: 66, smc_fvg: "FVG 137.4", squeeze: false, poc: 138.0, rs_20d_pct: 9.2 },
            fund: { piotroski: 9, altman_z: 11.4, pe: 46.2, roe_pct: 74.1, pead: "Beat +7%" },
          },
          {
            symbol: "BTC",
            market: "CRYPTO",
            tier: "MAJOR",
            name: "Bitcoin",
            quote_ccy: "IDR",
            strategy: "breakout",
            style: "swing",
            score: 0.79,
            levels: { entry_low: 1545000000, entry_high: 1575000000, sl: 1485000000, tp1: 1690000000, tp2: 1810000000, rr: 2.4, atr: 34000000 },
            metrics: { close: 1568000000, rsi14: 59.3, vol_ratio: 1.55, cmf20: 0.14, win_prob_pct: 60, smc_ob: "Order Block 1,54M", squeeze: true, rs_20d_pct: 7.5 },
            fund: null,
          },
        ],
      },
      custom_screeners: [
        {
          id: "leader_asing_preview",
          name: "Leader RS + Asing",
          enabled: true,
          alert_telegram: true,
          schedule: "24h",
          rules: [
            { metric: "rs_rank_3m", op: ">=", value: 75 },
            { metric: "rvol", op: ">=", value: 1.5 },
            { metric: "foreign_net_1d", op: ">", value: 0 },
          ],
        },
      ],
      hunter_snapshot: {
        updated_at: "2026-12-07T15:50:00+07:00",
        source: "lokal",
        market_open: true,
        universe_count: 890,
        auto_rec_min_score: 0.80,
        auto_rec_symbols: ["BREN", "ANTM"],
        hits: [
          {
            hunter_id: "ara_hunter",
            hunter_name: "ARA Hunter (Momentum Kuat)",
            icon: "🚀",
            symbol: "BREN",
            market: "IDX",
            tier: "L1",
            score: 0.91,
            reason: "Naik +18,4% (jarak ke ARA 1,3%) · RVOL 3,4×",
            metrics: { close: 9650, chg_1d_pct: 18.4, rvol: 3.4, value_today: 420_000_000_000, rs_rank_3m: 96, foreign_net_1d: 48_000_000_000, ema20: 8100 },
          },
          {
            hunter_id: "arb_intraday",
            hunter_name: "ARB Hunter (Pantul Intraday)",
            icon: "🧲",
            symbol: "BBRI",
            market: "IDX",
            tier: "L1",
            score: 0.82,
            reason: "Low sentuh area ARB (+0,4%), pantul dari batas ARB · CLV 0,62",
            metrics: { close: 4410, chg_1d_pct: -2.9, rvol: 2.3, value_today: 890_000_000_000, rs_rank_3m: 54, foreign_net_1d: 32_000_000_000, ema20: 4480 },
          },
          {
            hunter_id: "volume_hunter",
            hunter_name: "Volume & Value Spike Hunter",
            icon: "📊",
            symbol: "ANTM",
            market: "IDX",
            tier: "L1",
            score: 0.85,
            reason: "Ledakan RVOL 2,9× · harga +6,2% di atas EMA20",
            metrics: { close: 1620, chg_1d_pct: 6.2, rvol: 2.9, value_today: 185_000_000_000, rs_rank_3m: 84, foreign_net_1d: 21_000_000_000, ema20: 1515 },
          },
          {
            hunter_id: "breakout_hunter",
            hunter_name: "Breakout & RS Leader Hunter",
            icon: "⚡",
            symbol: "ADRO",
            market: "IDX",
            tier: "L2",
            score: 0.83,
            reason: "Breakout 20H · RS Rank 88 · RVOL 1,8×",
            metrics: { close: 2720, chg_1d_pct: 4.6, rvol: 1.84, value_today: 145_000_000_000, rs_rank_3m: 88, foreign_net_1d: 14_000_000_000, ema20: 2590 },
          },
        ],
        universe_metrics: [
          { symbol: "BREN", close: 9650, chg_1d_pct: 18.4, rvol: 3.4, value_today: 420_000_000_000, rs_rank_3m: 96, foreign_net_1d: 48_000_000_000, ema20: 8100, rsi14: 74, clv: 0.92, dist_to_ara_pct: 1.3, dist_to_arb_pct: 22.0 },
          { symbol: "BBRI", close: 4410, chg_1d_pct: -2.9, rvol: 2.3, value_today: 890_000_000_000, rs_rank_3m: 54, foreign_net_1d: 32_000_000_000, ema20: 4480, rsi14: 34, clv: 0.62, dist_to_ara_pct: 23.0, dist_to_arb_pct: 0.4 },
          { symbol: "ANTM", close: 1620, chg_1d_pct: 6.2, rvol: 2.9, value_today: 185_000_000_000, rs_rank_3m: 84, foreign_net_1d: 21_000_000_000, ema20: 1515, rsi14: 63, clv: 0.81, dist_to_ara_pct: 15.0, dist_to_arb_pct: 12.0 },
          { symbol: "ADRO", close: 2720, chg_1d_pct: 4.6, rvol: 1.84, value_today: 145_000_000_000, rs_rank_3m: 88, foreign_net_1d: 14_000_000_000, ema20: 2590, rsi14: 58.6, clv: 0.78, dist_to_ara_pct: 16.5, dist_to_arb_pct: 10.5 },
        ],
      },
      portfolio_risk: {
        updated_at: "2026-12-06T06:35:00+07:00",
        symbols: ["BBCA", "NVDA", "BTC"],
        corr_matrix: [
          [1.0, 0.24, 0.16],
          [0.24, 1.0, 0.42],
          [0.16, 0.42, 1.0],
        ],
        hrp_weights: { BBCA: 0.44, NVDA: 0.36, BTC: 0.20 },
        current_weights: { BBCA: 0.49, NVDA: 0.35, BTC: 0.16 },
        sharpe: 1.72,
        sortino: 2.38,
        calmar: 1.95,
        tail_ratio: 1.46,
        win_rate_pct: 58.3,
        expectancy_r: 0.64,
        avg_slippage_bps: 11,
        top_agents: [
          { agent: "Teknikal & SMC", hit_rate_pct: 64.2, weight: 1.25 },
          { agent: "Fundamental & PEAD", hit_rate_pct: 61.5, weight: 1.15 },
          { agent: "Makro & Rotasi", hit_rate_pct: 57.8, weight: 1.0 },
          { agent: "Sentimen & Whale", hit_rate_pct: 53.0, weight: 0.85 },
        ],
        conviction_stats: [
          { tier: "Keyakinan 8-10", count: 8, win_rate_pct: 75.0, avg_r: 1.42 },
          { tier: "Keyakinan 6-7", count: 9, win_rate_pct: 55.6, avg_r: 0.58 },
          { tier: "Keyakinan <6", count: 4, win_rate_pct: 25.0, avg_r: -0.45 },
        ],
      },
    },
    recommendations: [
      {
        id: "rec-1",
        market: "IDX",
        symbol: "BBCA",
        tier: "L1",
        style: "swing",
        origin: "morning",
        venues: ["Stockbit", "Ajaib"],
        sources: ["Yahoo Finance", "Analisis: tim AI"],
        quote_ccy: "IDR",
        fx_at_entry: 1,
        entry_low: 9400,
        entry_high: 9550,
        sl: 9075,
        tp1: 10150,
        tp2: 10850,
        rr: 2.6,
        atr: 165,
        conviction: 8,
        risk_pct: 0.02,
        status: "aktif",
        status_at: "2026-12-06T09:15:00+07:00",
        fill_price: 9475,
        filled_at: "2026-12-06T09:15:00+07:00",
        stop_current: 9150,
        last_price: 9675,
        high_since: 9750,
        thesis: "Rebound terkonfirmasi dari Demand 9.350 dengan arus beli institusi (CMF +0,16) serta rasio Piotroski 8/9.",
        bull: "Breakout 9.800 membuka ruang menuju 10.150–10.850 dengan dukungan inflow asing.",
        bear: "Kehilangan dukungan 9.075 membatalkan struktur swing naik.",
        created_at: "2026-12-06T06:30:00+07:00",
        expires_at: "2026-12-25T16:15:00+07:00",
      },
      {
        id: "rec-2",
        market: "US",
        symbol: "NVDA",
        tier: "L1",
        style: "investasi",
        origin: "morning",
        venues: ["Ajaib"],
        sources: ["Yahoo Finance", "SEC EDGAR", "Analisis: tim AI"],
        quote_ccy: "USD",
        fx_at_entry: 16180,
        entry_low: 136.5,
        entry_high: 140.0,
        sl: 130.0,
        tp1: 152.0,
        tp2: 164.0,
        rr: 2.5,
        atr: 3.9,
        conviction: 9,
        risk_pct: 0.02,
        status: "aktif",
        status_at: "2026-12-06T21:35:00+07:00",
        fill_price: 138.2,
        filled_at: "2026-12-06T21:35:00+07:00",
        stop_current: 131.5,
        last_price: 142.8,
        high_since: 143.4,
        thesis: "Momentum PEAD pasca-rilis laba kuartal dengan ekspansi margin AI datacenter untuk horizon jangka panjang.",
        bull: "Belanja modal hyperscaler terus naik dan margin kotor terjaga di atas 73%.",
        bear: "Valuasi premium rentan volatilitas menjelang FOMC.",
        created_at: "2026-12-06T06:30:00+07:00",
        expires_at: "2027-03-06T06:30:00+07:00",
      },
      {
        id: "rec-3",
        market: "CRYPTO",
        symbol: "BTC",
        tier: "MAJOR",
        style: "harian",
        origin: "morning",
        venues: ["Tokocrypto", "Pintu"],
        sources: ["Binance Spot", "CoinGecko", "Analisis: tim AI"],
        quote_ccy: "IDR",
        fx_at_entry: 1,
        entry_low: 1545000000,
        entry_high: 1575000000,
        sl: 1485000000,
        tp1: 1690000000,
        tp2: 1810000000,
        rr: 2.4,
        atr: 34000000,
        conviction: 7,
        risk_pct: 0.015,
        status: "menunggu",
        status_at: "2026-12-07T01:30:00+07:00",
        stop_current: 1485000000,
        last_price: 1568000000,
        thesis: "Breakout konsolidasi harian didukung arus ETF spot positif dan squeeze volatilitas.",
        bull: "Tembus 1,58M berpeluang cepat menyentuh TP1 1,69M dalam sesi 24 jam.",
        bear: "Gagal bertahan di atas 1,54M memicu retracement ke area likuiditas bawah.",
        created_at: "2026-12-07T01:30:00+07:00",
        expires_at: "2026-12-08T01:30:00+07:00",
      },
      {
        id: "rec-hist-1",
        market: "IDX",
        symbol: "BMRI",
        tier: "L1",
        style: "swing",
        origin: "morning",
        venues: ["Stockbit", "Ajaib"],
        quote_ccy: "IDR",
        fx_at_entry: 1,
        entry_low: 6400,
        entry_high: 6525,
        sl: 6175,
        tp1: 6900,
        tp2: 7300,
        rr: 2.4,
        atr: 130,
        conviction: 8,
        risk_pct: 0.02,
        status: "tp2",
        status_at: "2026-12-03T14:40:00+07:00",
        fill_price: 6475,
        filled_at: "2026-11-26T09:20:00+07:00",
        stop_current: 6900,
        last_price: 7325,
        thesis: "Akumulasi bank besar pasca-rilis kredit bulanan dengan konfirmasi breakout EMA20.",
        bull: "Kredit korporasi tumbuh dua digit dan NIM stabil.",
        bear: "Tekanan jual asing bila IHSG melemah.",
        created_at: "2026-11-25T06:30:00+07:00",
        expires_at: "2026-12-16T16:15:00+07:00",
      },
      {
        id: "rec-hist-2",
        market: "IDX",
        symbol: "TLKM",
        tier: "L1",
        style: "swing",
        origin: "morning",
        venues: ["Stockbit"],
        quote_ccy: "IDR",
        fx_at_entry: 1,
        entry_low: 2920,
        entry_high: 2980,
        sl: 2820,
        tp1: 3150,
        tp2: 3320,
        rr: 2.2,
        atr: 65,
        conviction: 6,
        risk_pct: 0.015,
        status: "sl",
        status_at: "2026-12-01T10:15:00+07:00",
        fill_price: 2960,
        filled_at: "2026-11-28T09:30:00+07:00",
        stop_current: 2820,
        last_price: 2810,
        thesis: "Percobaan rebound di area support mingguan, namun volume pembeli gagal mengikuti.",
        bull: "Valuasi historis murah dan dividen yield menarik.",
        bear: "Persaingan tarif data menekan ARPU dan aliran dana masih keluar.",
        created_at: "2026-11-27T06:30:00+07:00",
        expires_at: "2026-12-18T16:15:00+07:00",
      },
      {
        id: "rec-hist-3",
        market: "IDX",
        symbol: "ADRO",
        tier: "L2",
        style: "harian",
        origin: "cek",
        venues: ["Ajaib"],
        quote_ccy: "IDR",
        fx_at_entry: 1,
        entry_low: 2560,
        entry_high: 2610,
        sl: 2450,
        tp1: 2860,
        tp2: 3020,
        rr: 2.2,
        atr: 68,
        conviction: 7,
        risk_pct: 0.015,
        status: "tidak_terisi",
        status_at: "2026-12-04T16:15:00+07:00",
        stop_current: 2450,
        last_price: 2710,
        thesis: "Zona tunggu pullback di 2.560–2.610 tidak tersentuh karena harga langsung melesat.",
        bull: "Momentum komoditas kuat.",
        bear: "Risiko mengejar harga di atas resistance.",
        created_at: "2026-12-04T06:30:00+07:00",
        expires_at: "2026-12-04T16:15:00+07:00",
      },
    ],
    positions: [
      {
        id: "pos-1",
        source: "user",
        rec_id: "rec-1",
        symbol: "BBCA",
        market: "IDX",
        tier: "L1",
        qty: 1000,
        qty_open: 1000,
        entry_price: 9450,
        quote_ccy: "IDR",
        fx_at_entry: 1,
        status: "aktif",
        stop_current: 9150,
        tp1_target: 10150,
        tp2_target: 10850,
        last_price: 9675,
        realized_pnl: 0,
        opened_at: "2026-12-04T09:15:00+07:00",
      },
      {
        id: "pos-2",
        source: "user",
        rec_id: "rec-2",
        symbol: "NVDA",
        market: "US",
        tier: "L1",
        qty: 5,
        qty_open: 5,
        entry_price: 137.4,
        quote_ccy: "USD",
        fx_at_entry: 16180,
        status: "aktif",
        stop_current: 131.5,
        tp1_target: 152.0,
        tp2_target: 164.0,
        last_price: 142.8,
        realized_pnl: 0,
        opened_at: "2026-12-03T21:40:00+07:00",
      },
      {
        id: "pos-3",
        source: "user",
        rec_id: null,
        symbol: "ADRO",
        market: "IDX",
        tier: "L2",
        qty: 1500,
        qty_open: 1500,
        entry_price: 2660,
        quote_ccy: "IDR",
        fx_at_entry: 1,
        status: "aktif",
        stop_current: 2540,
        tp1_target: 2980,
        last_price: 2740,
        realized_pnl: 0,
        opened_at: "2026-12-02T10:05:00+07:00",
      },
      {
        id: "pos-4",
        source: "user",
        rec_id: null,
        symbol: "TLKM",
        market: "IDX",
        tier: "L1",
        qty: 2000,
        qty_open: 0,
        entry_price: 2740,
        exit_price: 2960,
        quote_ccy: "IDR",
        fx_at_entry: 1,
        status: "ditutup",
        stop_current: 2620,
        last_price: 2960,
        realized_pnl: 440_000,
        opened_at: "2026-11-18T09:30:00+07:00",
        closed_at: "2026-11-29T14:50:00+07:00",
      },
    ],
    events: [
      { id: "ev-1", type: "SL Naik", market: "IDX", symbol: "BBCA", summary: "Trailing SL BBCA dinaikkan ke Rp9.150 mengikuti struktur low harian.", created_at: "2026-12-06T07:05:00+07:00" },
      { id: "ev-2", type: "Intel Baru", market: "US", symbol: "NVDA", summary: "Kontrak server AI baru mengonfirmasi backlog kuartal depan.", created_at: "2026-12-05T23:20:00+07:00" },
    ],
    intel_items: [
      {
        id: "in-1",
        title: "Arus dana asing bersih masuk ke perbankan buku IV mencapai Rp1,4 triliun pekan ini",
        source_name: "IDX Keterbukaan & Aliran Asing",
        market: "IDX",
        symbol: "BBCA",
        assets: [{ market: "IDX", symbol: "BBCA" }, { market: "IDX", symbol: "BMRI" }],
        importance: "tinggi",
        sentiment: "positif",
        ai_analysis: {
          direction: "positif",
          scope: "aset_spesifik",
          impact_label: "Saham Bank Besar IDX (BBCA, BMRI)",
          reason: "Konsistensi net buy asing 4 hari berturut-turut memperkuat permintaan di saham perbankan berkapitalisasi besar.",
        },
        summary: "Konsistensi net buy selama 4 hari beruntun mendukung struktur kenaikan harga.",
        published_at: "2026-12-06T05:50:00+07:00",
      },
      {
        id: "in-2",
        title: "NEAR Protocol luncurkan upgrade Nightshade sharding untuk percepat transaksi AI agent",
        source_name: "Berita Crypto",
        market: "CRYPTO",
        symbol: "NEAR",
        assets: [{ market: "CRYPTO", symbol: "NEAR" }],
        importance: "tinggi",
        sentiment: "positif",
        ai_analysis: {
          direction: "positif",
          scope: "aset_spesifik",
          impact_label: "Khusus NEAR",
          reason: "Peningkatan kapasitas jaringan langsung mendorong utilitas ekosistem NEAR tanpa langsung mengangkat koin lain.",
        },
        published_at: "2026-12-06T04:40:00+07:00",
      },
      {
        id: "in-3",
        title: "SEC 8-K: NVIDIA memperluas kapasitas pasokan HBM dengan mitra manufaktur utama",
        source_name: "SEC EDGAR Filing",
        market: "US",
        symbol: "NVDA",
        assets: [{ market: "US", symbol: "NVDA" }],
        importance: "sedang",
        sentiment: "positif",
        ai_analysis: {
          direction: "positif",
          scope: "aset_spesifik",
          impact_label: "Khusus NVDA",
          reason: "Mengurangi risiko bottleneck suplai chip AI pada paruh pertama tahun depan.",
        },
        published_at: "2026-12-05T22:15:00+07:00",
      },
      {
        id: "in-4",
        title: "Kiyosaki jual seluruh kepemilikan Bitcoin karena khawatir ancaman retas AI terhadap kripto",
        source_name: "Media Kripto",
        market: "CRYPTO",
        symbol: "BTC",
        assets: [{ market: "CRYPTO", symbol: "BTC" }],
        importance: "sedang",
        sentiment: "negatif",
        ai_analysis: {
          direction: "negatif",
          scope: "semua_crypto",
          impact_label: "Semua Crypto (Sentimen BTC & Altcoin)",
          reason: "Pernyataan tokoh populer yang melepas BTC berpotensi memicu tekanan jual jangka pendek ke seluruh pasar crypto.",
        },
        published_at: "2026-12-06T03:10:00+07:00",
      },
    ],
    theses: [
      {
        market: "IDX",
        symbol: "BBCA",
        stance: "BELI",
        conviction: 8,
        status: "aktif",
        body: {
          story: "Pertumbuhan kredit konsisten dengan kualitas aset terbaik di sektor bank besar dan rasio CASA tinggi.",
          bull: "ROE stabil di atas 20% dan aliran dana asing berbalik masuk pada area demand kuat.",
          bear: "Risiko kompresi NIM bila suku bunga turun terlalu cepat atau tekanan kurs Rupiah berlanjut.",
          invalidations: ["Tutup harian di bawah Rp9.050", "Outflow asing >Rp500 miliar berturut-turut 3 hari"],
        },
        updated_at: "2026-12-05T19:00:00+07:00",
      },
      {
        market: "US",
        symbol: "NVDA",
        stance: "BELI",
        conviction: 9,
        status: "aktif",
        body: {
          story: "Permintaan infrastruktur AI tetap melampaui ekspektasi dengan dukungan penuh ekosistem CUDA.",
          bull: "Revisi naik estimasi laba konsensus dan margin kotor terjaga di atas 73%.",
          bear: "Valuasi premium rentan koreksi tajam jika belanja modal hyperscaler melambat.",
          invalidations: ["Break struktur di bawah $129,50 pada volume besar"],
        },
        updated_at: "2026-12-05T21:30:00+07:00",
      },
    ],
    thesis_history: [
      { id: "th-1", market: "IDX", symbol: "BBCA", note: "Keyakinan dinaikkan dari 7 ke 8 setelah CMF menembus +0,15.", prev_stance: "BELI", new_stance: "BELI", created_at: "2026-12-05T19:00:00+07:00" },
    ],
    catalysts: [
      { id: "cat-1", market: "IDX", symbol: "BBCA", title: "Rapat RDG Bank Indonesia & Outlook Kredit", impact: "Tinggi", event_date: "2026-12-18" },
      { id: "cat-2", market: "US", symbol: "NVDA", title: "Keynote Konferensi Infrastruktur AI Q1", impact: "Sedang", event_date: "2026-12-12" },
      { id: "cat-3", market: "CRYPTO", symbol: "BTC", title: "Keputusan Suku Bunga FOMC", impact: "Tinggi", event_date: "2026-12-17" },
    ],
    check_history: [
      {
        id: "chk-1",
        symbol: "BBCA",
        market: "IDX",
        decision: "Layak beli",
        stance: "BELI",
        conviction: 8,
        entry_low: 9400,
        entry_high: 9550,
        sl: 9075,
        tp1: 10150,
        tp2: 10850,
        rr: 2.6,
        win_prob_pct: 64,
        thesis: "Pullback sehat menuju zona permintaan dengan arus modal positif dan fundamental kokoh (Piotroski 8).",
        bull_case: "Breakout resistance 9.800 membuka ruang menuju 10.150-10.850.",
        bear_case: "Kehilangan dukungan 9.075 membatalkan struktur swing naik.",
        created_at: "2026-12-05T20:10:00+07:00",
      },
      {
        id: "chk-2",
        symbol: "NVDA",
        market: "US",
        decision: "Layak beli",
        stance: "BELI",
        conviction: 9,
        entry_low: 136.5,
        entry_high: 140.0,
        sl: 130.0,
        tp1: 152.0,
        tp2: 164.0,
        rr: 2.5,
        win_prob_pct: 66,
        thesis: "Kombinasi PEAD kuat, momentum sektor semikonduktor memimpin, dan R:R terjaga 1:2,5.",
        bull_case: "Melanjutkan tren ekspansi pasca-konsolidasi.",
        bear_case: "Volatilitas tinggi menjelang keputusan suku bunga FOMC.",
        created_at: "2026-12-04T22:45:00+07:00",
      },
      {
        id: "chk-3",
        symbol: "ADRO",
        market: "IDX",
        decision: "Tunggu",
        conviction: 6,
        summary: {
          wait_zone: { entry_low: 2560, entry_high: 2610, sl: 2450, tp1: 2860, rr: 2.2 },
        },
        thesis: "Struktur masih konstruktif tetapi harga sekarang terlalu dekat ke resistance pendek; tunggu di area pullback.",
        created_at: "2026-12-04T15:30:00+07:00",
      },
    ],
    equity_snapshots: buildPreviewEquitySeries(),
    runs: [],
    rule_proposals: [
      {
        id: "prop-1",
        title: "Kenaikan ambang RVOL minimum strategi Breakout (1,3x -> 1,5x)",
        rationale: "Backtest 120 hari terakhir menunjukkan sinyal breakout dengan RVOL < 1,5x memiliki rasio false-breakout 41% lebih tinggi.",
        diff_summary: "breakout.min_vol_ratio: 1.3 -> 1.5",
        expected_impact: "Estimasi kenaikan win-rate +4,2% dengan pengurangan 18% sinyal lemah.",
        status: "menunggu",
        created_at: "2026-12-05T19:15:00+07:00",
      },
    ],
  };
}

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function buildPreviewEquitySeries() {
  const days = 60;
  const rng = mulberry32(20261206);
  const out = [];
  let eq = 44_200_000;
  let ihsg = 44_200_000;
  let sp = 44_200_000;
  const baseDate = new Date("2026-10-07T00:00:00Z");
  for (let i = 0; i < days; i++) {
    const d = new Date(baseDate.getTime() + i * 86400_000);
    const shockEq = (rng() - 0.44) * 0.017;
    const shockIh = (rng() - 0.47) * 0.012;
    const shockSp = (rng() - 0.46) * 0.014;
    eq = Math.round(eq * (1 + shockEq));
    ihsg = Math.round(ihsg * (1 + shockIh));
    sp = Math.round(sp * (1 + shockSp));
    out.push({
      date: d.toISOString().slice(0, 10),
      equity_idr: eq,
      ihsg_idx: ihsg,
      sp500_idx: sp,
    });
  }
  return out;
}

const PREVIEW_TARGET_CLOSE: Record<string, number> = {
  BBCA: 9525,
  BMRI: 6575,
  ADRO: 2720,
  TLKM: 2960,
  NVDA: 139.2,
  BTC: 1_568_000_000,
};

export function buildPreviewCandles(
  symbol: string,
  market: Market,
  range = "6mo",
  interval = "1d",
): CandleSeriesResponse {
  const seed = [...symbol].reduce((acc, c, idx) => acc + c.charCodeAt(0) * (idx + 7), 17);
  const rng = mulberry32(seed + range.length * 31 + interval.length * 97);
  const targetClose =
    PREVIEW_TARGET_CLOSE[symbol] ??
    (market === "US" ? 185 : market === "CRYPTO" ? 48_000_000 : 3250);

  const count =
    interval === "1h"
      ? range === "1mo"
        ? 140
        : 220
      : range === "1mo"
      ? 24
      : range === "3mo"
      ? 65
      : range === "1y"
      ? 240
      : 125;

  const stepSec = interval === "1h" ? 3600 : 86400;
  const volScale = interval === "1h" ? 0.0045 : market === "CRYPTO" ? 0.022 : 0.0135;

  // Bangun random walk lalu skala agar candle terakhir tepat pada harga penutupan referensi
  const closes: number[] = [100];
  for (let i = 1; i < count; i++) {
    const r = (rng() + rng() - 1) * volScale + 0.0007;
    closes.push(closes[i - 1] * (1 + r));
  }
  const scale = targetClose / closes[closes.length - 1];
  const nowSec = Math.floor(Date.now() / stepSec) * stepSec;
  const round = (v: number) => (market === "US" ? Math.round(v * 100) / 100 : Math.round(v));

  const candles: CandlePoint[] = [];
  for (let i = 0; i < count; i++) {
    const close = round(closes[i] * scale);
    const open = i === 0 ? round(close * (1 - (rng() - 0.5) * volScale)) : candles[i - 1].close;
    const bodyMax = Math.max(open, close);
    const bodyMin = Math.min(open, close);
    const wickUp = bodyMax * rng() * volScale * 0.9;
    const wickDn = bodyMin * rng() * volScale * 0.9;
    candles.push({
      time: nowSec - (count - 1 - i) * stepSec,
      open,
      high: round(bodyMax + wickUp),
      low: round(Math.max(1, bodyMin - wickDn)),
      close,
      volume: Math.round(900_000 + rng() * 3_400_000),
    });
  }

  const calcEma = (period: number) => {
    const k = 2 / (period + 1);
    let ema = candles[0].close;
    return candles.map((c, idx) => {
      ema = idx === 0 ? c.close : c.close * k + ema * (1 - k);
      return { time: c.time, value: round(ema) };
    });
  };
  return {
    symbol,
    market,
    range,
    interval,
    live: false,
    source: "Simulasi Lokal",
    candles,
    ema20: calcEma(20),
    ema50: calcEma(50),
  };
}
