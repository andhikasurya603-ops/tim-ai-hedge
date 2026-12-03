from datetime import date, datetime, timezone

from hedge.intel import catalysts
from hedge.intel.normalize import IntelItem

TODAY = date(2026, 12, 4)


def test_macro_calendar_csv_loaded(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("date,market,kind,title,source_url\n"
                 "2026-12-09,US,fomc,Keputusan suku bunga FOMC,https://www.federalreserve.gov/x\n"
                 "2027-03-01,US,inflasi,CPI AS,https://bls.gov\n"
                 "2026-11-01,US,fomc,Lama,https://x\n", encoding="utf-8")
    got = catalysts.load_macro_calendar(TODAY, 30, path=p)
    assert [(c.date, c.kind, c.symbol) for c in got if c.kind == "fomc"] == [(date(2026, 12, 9), "fomc", None)]
    # rilis inflasi BPS: hari kerja pertama bulan berikut (perkiraan, dihitung kode)
    bps = [c for c in got if c.kind == "inflasi" and c.market == "IDX"]
    assert [c.date for c in bps] == [date(2027, 1, 1)]
    assert all(TODAY <= c.date <= date(2027, 1, 3) for c in got)


def test_real_macro_calendar_file_parses():
    got = catalysts.load_macro_calendar(date(2026, 1, 1), 365)
    assert any(c.kind == "fomc" for c in got)


def item(code, title, summary="", published=datetime(2026, 12, 3, 3, tzinfo=timezone.utc)):
    return IntelItem(kind="fakta_resmi", source="bei", source_market="IDX", source_url=f"https://idx.co.id/{code}{title}",
                     title=f"{code}: {title}", summary=summary, published_at=published, assets=[("IDX", code)])


def test_dividend_keyword_creates_catalyst():
    xs = [item("BBCA", "Jadwal Pembagian Dividen Tunai", "Cum dividen pasar reguler 10 Desember 2026"),
          item("TLKM", "Pemanggilan RUPS Luar Biasa", "RUPSLB akan diselenggarakan pada 2026-12-20"),
          item("GOTO", "Corporate Secretary")]
    got = catalysts.from_disclosures(xs, TODAY, 30)
    kinds = {(c.symbol, c.kind, c.date) for c in got}
    assert ("BBCA", "dividen", date(2026, 12, 10)) in kinds
    assert ("TLKM", "rups", date(2026, 12, 20)) in kinds
    assert not any(c.symbol == "GOTO" for c in got)
    assert all(c.source_url.startswith("https://idx.co.id/") for c in got)


def emission(gecko_id, ts, n):
    return {"gecko_id": gecko_id, "name": gecko_id.title(),
            "metadata": {"events": [{"timestamp": ts, "noOfTokens": [n], "unlockType": "cliff", "kind": "scheduled",
                                     "category": "insiders"},
                                    {"timestamp": ts, "noOfTokens": [0, 5], "unlockType": "linear", "kind": "scheduled"}]}}


def test_unlock_mapped_to_listed_coin_only():
    ts = int(datetime(2026, 12, 15, tzinfo=timezone.utc).timestamp())
    data = {"aptos": emission("aptos", ts, 11_310_000), "obscure": emission("obscure-coin", ts, 5_000_000)}
    got = catalysts.unlocks(TODAY, 30, listed={"aptos": "APT"}, circulating={"aptos": 600_000_000},
                            protocols=list(data), fetch=lambda slug: data[slug])
    assert len(got) == 1
    c = got[0]
    assert (c.market, c.symbol, c.kind, c.date) == ("CRYPTO", "APT", "unlock", date(2026, 12, 15))
    assert c.data == {"amount": 11_310_000, "pct_circ": 1.885}


def test_unlock_without_circulating_is_unknown_not_zero():
    ts = int(datetime(2026, 12, 15, tzinfo=timezone.utc).timestamp())
    got = catalysts.unlocks(TODAY, 30, listed={"aptos": "APT"}, circulating={}, protocols=["aptos"],
                            fetch=lambda slug: emission("aptos", ts, 10))
    assert got[0].data == {"amount": 10, "pct_circ": None}


def test_listing_items_become_catalysts():
    it = IntelItem(kind="fakta_resmi", source="listing_pintu", source_market="CRYPTO", source_url="https://pintu.co.id/x",
                   title="NEWC kini bisa diperdagangkan di Pintu", published_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
                   assets=[("CRYPTO", "NEWC")], data={"jenis": "listing_baru", "exchange": "Pintu", "symbol": "NEWC"})
    got = catalysts.from_listings([it])
    assert [(c.symbol, c.kind, c.date) for c in got] == [("NEWC", "listing", date(2026, 12, 4))]


def test_catalyst_row_for_db():
    c = catalysts.Catalyst(date=date(2026, 12, 9), market="US", symbol=None, kind="fomc", title="FOMC",
                           source_url="https://fed")
    assert c.row() == {"date": "2026-12-09", "market": "US", "symbol": None, "kind": "fomc", "title": "FOMC",
                       "source_url": "https://fed", "data": None}
