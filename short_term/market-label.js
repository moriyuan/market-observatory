// Display copy only. Keep the original provenance in stored data and API payloads.
function marketLabel(value) {
    const text = String(value ?? '').trim();
    if (text === '开盘啦' || text === '开盘啦公开接口') return '行情快照';
    return text.replaceAll('开盘啦', '').trim();
}
