from .listing_market import listing_market


def test_stock_segments_and_unrecognized_instruments():
    day = '2026-11-30'
    assert [listing_market(code, day) for code in ('000001', '002001', '003001', '605001')] == ['主板'] * 4
    assert listing_market('301001', day) == '创业板'
    assert listing_market('688001', day) == '科创板'
    assert listing_market('920690', day) == '北交所'
    for unknown in ('399001', '510050', '873999', '000000', None, '１２３４５６', '30001'):
        assert listing_market(unknown, day) is None


def test_historical_beijing_membership_by_snapshot_day():
    assert listing_market('873690', '2024-01-04') is None
    assert listing_market('873690', '2024-01-05') == '北交所'
    assert listing_market('873690', '2025-10-08') == '北交所'
    assert listing_market('873690', '2025-10-09') is None
    assert listing_market('833819', '2021-11-14') is None
    assert listing_market('833819', '2021-11-15') == '北交所'
    assert listing_market('833819', '2025-05-05') == '北交所'
    assert listing_market('833819', '2025-05-06') is None
