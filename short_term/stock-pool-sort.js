const StockPoolSort = (() => {
    const pools = new Map();
    const escape = value => String(value).replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[c]);

    class Pool {
        constructor(id, initialField) {
            this.id = id;
            this.initialField = initialField;
            this.set(initialField);
        }

        set(field, direction = 'descending') {
            this.field = field;
            this.direction = direction;
        }

        rows(source, value = (row, field) => row[field], code = row => row.code) {
            if (!this.field) return source;
            const sign = this.direction === 'ascending' ? 1 : -1;
            return [...source].sort((a, b) => {
                const av = value(a, this.field), bv = value(b, this.field);
                const hasA = Number.isFinite(av), hasB = Number.isFinite(bv);
                if (hasA !== hasB) return hasA ? -1 : 1;
                if (hasA && av !== bv) return sign * (av - bv);
                return String(code(a) ?? '').localeCompare(String(code(b) ?? ''));
            });
        }

        button(field, label) {
            const active = this.field === field;
            const desc = active && this.direction === 'descending';
            const arrow = active ? (desc ? '↓' : '↑') : '↕';
            const action = label + (active ? (desc ? '，当前降序' : '，当前升序') : '') +
                (desc ? '，切换升序' : '，切换降序');
            return '<button type="button" class="pool-sort" data-sort-pool="' + escape(this.id) +
                '" data-sort-field="' + escape(field) + '" data-active="' + active +
                '" aria-label="' + escape(action) + '" title="' + escape(action) + '">' +
                escape(label) + ' ' + arrow + '</button>';
        }

        header(field, label) {
            const state = this.field === field ? this.direction : 'none';
            return '<th scope="col" aria-sort="' + state + '">' + this.button(field, label) + '</th>';
        }

        reset(label = '原顺序') {
            if (this.field === this.initialField && this.direction === 'descending') return '';
            return '<button type="button" class="pool-sort pool-reset" data-sort-pool="' +
                escape(this.id) + '" data-sort-field="" title="恢复' + escape(label) + '">' + escape(label) + '</button>';
        }
    }

    document.addEventListener('click', event => {
        const button = event.target.closest?.('button[data-sort-pool]');
        if (!button) return;
        const pool = pools.get(button.dataset.sortPool);
        if (!pool) return;
        const field = button.dataset.sortField;
        const focused = document.activeElement === button;
        const selector = 'button[data-sort-pool="' + CSS.escape(pool.id) + '"]';
        if (field) {
            pool.set(field, pool.field === field && pool.direction === 'descending' ? 'ascending' : 'descending');
        } else {
            pool.set(pool.initialField);
        }
        button.dispatchEvent(new CustomEvent('stockorderchange', {bubbles: true, detail: pool}));
        if (focused && !button.isConnected) {
            const next = document.querySelector(selector + '[data-sort-field="' + CSS.escape(field) + '"]') ||
                document.querySelector(selector);
            next?.focus({preventScroll: true});
        }
    });

    return {
        pool(id, initialField = '') {
            if (!pools.has(id)) pools.set(id, new Pool(id, initialField));
            return pools.get(id);
        }
    };
})();
