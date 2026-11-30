"""Listing segment for a stock already observed in the provider's limit-up pool."""
import json
from pathlib import Path


# BSE historical stock codes and listing dates: https://www.bse.cn/service/code_mapping.html
# For companies transferred from the NEEQ Select tier the table gives the earlier NEEQ date.
_BSE_LEGACY = json.loads(Path(__file__).with_name('bse-legacy-listings.json').read_text(encoding='utf-8'))
# BSE notice 2025-04-11: https://www.bse.cn/important_news/200025487.html
_BSE_PILOTS = {'833819', '830799', '831445', '430489', '839167', '834682'}


def listing_market(code, day):
    if not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    if '000001' <= code <= '004999' or code.startswith(('600', '601', '603', '605')):
        return '主板'
    if code.startswith('30'):
        return '创业板'
    if code.startswith(('688', '689')):
        return '科创板'
    if not isinstance(day, str) or day < '2021-11-15':
        return None
    if code.startswith('920') and day >= '2024-04-22':
        return '北交所'
    listed = _BSE_LEGACY.get(code)
    if listed:
        switched = '2025-05-06' if code in _BSE_PILOTS else '2025-10-09'
        if listed <= day < switched:
            return '北交所'
    return None
