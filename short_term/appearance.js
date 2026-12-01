(() => {
    'use strict';
    const key = 'observatory-appearance';
    const root = document.documentElement;
    let memoryOnly = false;
    function stored(fallback = 'dark') {
        try { return localStorage.getItem(key) === 'light' ? 'light' : 'dark'; }
        catch { return fallback; }
    }
    function markButtons() {
        for (const button of document.querySelectorAll('[data-set-appearance]')) {
            button.setAttribute('aria-pressed', String(button.dataset.setAppearance === root.dataset.appearance));
        }
    }
    function paint(name) {
        if (name !== 'light' && name !== 'dark') return;
        const changed = root.dataset.appearance !== name;
        root.dataset.appearance = name;
        markButtons();
        if (changed) window.dispatchEvent(new CustomEvent('observatory-themechange', {detail: {appearance: name}}));
    }
    function apply(name) {
        if (name !== 'light' && name !== 'dark') return;
        paint(name);
        try { localStorage.setItem(key, name); memoryOnly = false; }
        catch { memoryOnly = true; }
    }
    paint(stored());
    document.addEventListener('DOMContentLoaded', markButtons, {once: true});
    document.addEventListener('click', event => {
        const button = event.target.closest?.('[data-set-appearance]');
        if (button) apply(button.dataset.setAppearance);
    });
    window.addEventListener('storage', event => {
        if (event.key === key || event.key === null) {
            memoryOnly = false;
            paint(stored(root.dataset.appearance));
        }
    });
    window.addEventListener('pageshow', () => {
        if (!memoryOnly) paint(stored(root.dataset.appearance));
    });
    window.observatoryAppearance = {apply};
})();
