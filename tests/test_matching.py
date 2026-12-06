from datetime import datetime, timedelta, timezone

from hedge.intel.normalize import IntelItem, assign_stories, group_independent, match_symbols

T = datetime(2026, 12, 3, 10, tzinfo=timezone.utc)
UNI = {
    "IDX": {"ADRO": "Alamtri Resources Indonesia Tbk", "PPRI": "Paperocks Indonesia Tbk", "BBCA": "Bank Central Asia Tbk"},
    "US": {"SOL": "Emeren Group Ltd", "AAPL": "Apple Inc.", "F": "Ford Motor Company"},
    "CRYPTO": {"SOL": "Solana", "ADRO": "Adroverse", "BTC": "Bitcoin", "ETH": "Ethereum"},
}


def it(title, market=None, summary="", source="s1", t=T, url=None):
    return IntelItem(kind="berita", source=source, source_market=market, title=title, summary=summary,
                     published_at=t, source_url=url or f"https://ex.com/{source}/{abs(hash(title))}")


def test_adro_in_idx_news_not_matched_to_crypto():
    assert match_symbols(it("ADRO cetak laba bersih naik 20%", "IDX"), UNI) == [("IDX", "ADRO")]


def test_idx_code_in_parentheses():
    assert match_symbols(it("Direktur Utama Paperocks Indonesia (PPRI) Mundur", "IDX"), UNI) == [("IDX", "PPRI")]


def test_sol_needs_context():
    assert match_symbols(it("SOL naik 10% hari ini", "CRYPTO"), UNI) == []
    assert match_symbols(it("Solana (SOL) naik 10% hari ini", "CRYPTO"), UNI) == [("CRYPTO", "SOL")]
    assert match_symbols(it("Traders pile into $SOL", "CRYPTO"), UNI) == [("CRYPTO", "SOL")]
    # berita crypto yang menyebut SOL tidak dicocokkan ke saham US
    assert ("US", "SOL") not in match_symbols(it("Solana (SOL) ETF approved", "CRYPTO"), UNI)


def test_lowercase_word_not_matched():
    assert match_symbols(it("Harga sol sepatu naik", "IDX"), UNI) == []
    assert match_symbols(it("The eth-ics of trading", "CRYPTO"), UNI) == []


def test_source_market_first_then_others_only_if_none():
    # sumber umum (tanpa pasar): cari di semua pasar
    assert match_symbols(it("Apple Inc. dan Bitcoin melonjak"), UNI) == [("US", "AAPL"), ("CRYPTO", "BTC")]
    # sumber US yang menyebut Bitcoin dengan nama penuh tetap boleh dicocokkan ke crypto bila tidak ada simbol US
    assert match_symbols(it("Bitcoin hits record", "US"), UNI) == [("CRYPTO", "BTC")]


def test_same_story_five_sources_counted_independent_5():
    base = "Bank Central Asia (BBCA) umumkan pembagian dividen interim Rp50 per saham"
    variants = [base, base + ".", "BBCA umumkan pembagian dividen interim Rp50 per saham",
                "Bank Central Asia (BBCA) Umumkan Pembagian Dividen Interim Rp50/Saham", base.upper()]
    items = [it(v, "IDX", source=f"src{i}", url=f"https://ex{i}.com/a") for i, v in enumerate(variants)]
    items.append(it(base, "IDX", source="src0", url="https://ex0.com/b"))  # sumber sama, tidak dihitung dua kali
    items.append(it("Harga emas dunia turun", "IDX", source="src9", url="https://ex9.com/z"))
    counts = group_independent(items)
    assert counts[items[0].hash] == 5
    assert counts[items[-1].hash] == 1


def test_story_older_than_48h_not_grouped():
    a = it("Bank Central Asia (BBCA) umumkan dividen interim", "IDX", source="a", t=T - timedelta(hours=50))
    b = it("Bank Central Asia (BBCA) umumkan dividen interim", "IDX", source="b")
    assert group_independent([a, b])[b.hash] == 1


def test_assign_stories_reuses_recent_story_id():
    old = it("Bank Central Asia (BBCA) umumkan dividen interim Rp50", "IDX", source="a", t=T - timedelta(hours=3))
    old.story_id = "11111111-1111-1111-1111-111111111111"
    old.independent_sources = 1
    new = [it("Bank Central Asia (BBCA) umumkan dividen interim Rp50!", "IDX", source="b"),
           it("Saham teknologi AS menguat", "US", source="c")]
    assign_stories(new, recent=[old])
    assert new[0].story_id == old.story_id and new[0].independent_sources == 2
    assert new[1].story_id and new[1].story_id != old.story_id and new[1].independent_sources == 1


def test_same_source_filings_with_generic_titles_get_own_story():
    a = it("BBCA: Laporan Informasi atau Fakta Material", "IDX", source="bei", url="https://idx.co.id/a.pdf")
    b = it("BBRI: Laporan Informasi atau Fakta Material", "IDX", source="bei", url="https://idx.co.id/b.pdf")
    a.kind = b.kind = "fakta_resmi"
    a.assets, b.assets = [("IDX", "BBCA")], [("IDX", "BBRI")]
    assign_stories([a, b], recent=[])
    assert a.story_id != b.story_id and a.independent_sources == b.independent_sources == 1


def test_similar_titles_about_different_assets_not_merged():
    a = it("Apple Inc. files 8-K current report", "US", source="sec", url="https://sec.gov/a")
    b = it("Apple Inc files 8-K current report!", "US", source="news", url="https://n.com/b")
    a.assets, b.assets = [("US", "AAPL")], [("US", "AAPLX")]
    assert group_independent([a, b])[b.hash] == 1


def test_assign_stories_does_not_regroup_recent_items():
    r1 = it("Bank Central Asia umumkan dividen interim Rp50", "IDX", source="a", t=T - timedelta(hours=5))
    r2 = it("Bank Central Asia umumkan dividen interim Rp50.", "IDX", source="b", t=T - timedelta(hours=4))
    r1.story_id, r2.story_id = "s1", "s2"
    changed = assign_stories([it("Harga emas dunia turun", "IDX", source="c")], recent=[r1, r2])
    assert changed == [] and (r1.story_id, r2.story_id) == ("s1", "s2")


def test_assign_stories_fast_with_many_recent_items():
    import random
    import time
    rnd = random.Random(1)
    words = [f"kata{i}" for i in range(400)]
    recent = []
    for k in range(800):
        r = it(" ".join(rnd.choice(words) for _ in range(9)), "IDX", source=f"s{k % 7}",
               t=T - timedelta(minutes=k), url=f"https://ex.com/r{k}")
        r.story_id = f"sid{k}"
        recent.append(r)
    new = [it(" ".join(rnd.choice(words) for _ in range(9)), "IDX", source="n", url=f"https://ex.com/n{k}")
           for k in range(20)]
    t0 = time.perf_counter()
    assign_stories(new, recent)
    assert time.perf_counter() - t0 < 2.0


def test_avoid_common_word_false_positives_and_match_crypto_aliases():
    uni = {
        "IDX": {"BBCA": "PT Bank Central Asia Tbk"},
        "US": {"BILL": "BILL Holdings Inc. Common Stock", "NWSA": "News Corporation Class A Common Stock",
               "META": "Meta Platforms Inc. Class A Common Stock"},
        "CRYPTO": {"BTC": "BTC", "NEAR": "NEAR", "META": "META"},
    }
    assert match_symbols(it("I split a $6,000 bill for parents, says Sky News", "US"), uni) == []
    assert match_symbols(it("Meta removes 1.5M Australian teen accounts", "US"), uni) == [("US", "META")]
    assert match_symbols(it("Saylor beri sinyal pembelian bitcoin lagi", "CRYPTO"), uni) == [("CRYPTO", "BTC")]
    assert match_symbols(it("NEAR Protocol luncurkan upgrade sharding", "CRYPTO"), uni) == [("CRYPTO", "NEAR")]
    assert match_symbols(it("Bitcoin is near support today", "CRYPTO"), uni) == [("CRYPTO", "BTC")]
