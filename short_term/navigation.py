from pathlib import Path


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
        '<div><h2>短线观察台</h2><span class="observatory-sub">MARKET OBSERVATORY</span></div></div>'
        '<nav class="observatory-nav" aria-label="主导航">' + ''.join(links) + '</nav></div>'
    )
    styles = Path(__file__).with_name('navigation.css').read_text(encoding='utf-8')
    return template.replace('<!-- OBSERVATORY_NAV -->', navigation).replace('/* OBSERVATORY_NAV_CSS */', styles)
