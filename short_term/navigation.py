from pathlib import Path


ROOT = Path(__file__).parent
APPEARANCE_PICKER = (
    '<div class="appearance-picker" role="group" aria-label="页面配色">'
    '<button type="button" data-set-appearance="dark" aria-pressed="true">深色</button>'
    '<button type="button" data-set-appearance="light" aria-pressed="false">浅色</button></div>'
)


def appearance_head():
    appearance = (ROOT / "appearance.js").read_text(encoding="utf-8")
    style = (ROOT / "appearance.css").read_text(encoding="utf-8")
    wake = (ROOT / "wake-sync.js").read_text(encoding="utf-8")
    labels = (ROOT / "market-label.js").read_text(encoding="utf-8")
    return f"<script>{appearance}</script><style>{style}</style><script>{wake}\n{labels}</script>"


def with_appearance(template):
    return (template.replace("</head>", appearance_head() + "</head>", 1)
            .replace("<!-- OBSERVATORY_APPEARANCE -->", APPEARANCE_PICKER))


def with_navigation(template, current):
    links = []
    for key, label, target in (('overview', '盘中全景', './'), ('auction', '竞价观察', './auction'),
                               ('review', '复盘', './review')):
        if key == current:
            links.append(f'<a href="" aria-current="page" onclick="event.preventDefault()">{label}</a>')
        else:
            links.append(f'<a href="{target}">{label}</a>')
    navigation = (
        '<div class="observatory-heading">'
        '<div class="observatory-brand"><span class="observatory-mark" aria-hidden="true">盘</span>'
        '<h2>短线观察台</h2></div>'
        '<nav class="observatory-nav" aria-label="主导航">' + ''.join(links) + '</nav>' + APPEARANCE_PICKER + '</div>'
    )
    styles = Path(__file__).with_name('navigation.css').read_text(encoding='utf-8')
    template = template.replace('<!-- OBSERVATORY_NAV -->', navigation).replace('/* OBSERVATORY_NAV_CSS */', styles)
    template = template.replace('/* STOCK_POOL_SORT */', (ROOT / 'stock-pool-sort.js').read_text(encoding='utf-8'))
    return with_appearance(template) if "</head>" in template else template
