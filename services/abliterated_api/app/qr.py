"""QR code do pagamento (URI bitcoin:/monero: com valor), em SVG, com o logo da rede no centro.

Correção de erro H (até 30% do código pode faltar), então o logo no meio não atrapalha a leitura.
Sai como data URI: a página mostra num <img>, sem script nem fonte externa.
"""

from __future__ import annotations

import base64
import io

import segno

# Logos simples, desenhados aqui (viewBox 0 0 100 100).
LOGOS = {
    "bitcoin": (
        '<circle cx="50" cy="50" r="50" fill="#F7931A"/>'
        '<g transform="rotate(14 50 50)" fill="#fff">'
        '<path d="M37 24h6v-8h6v8h4v-8h6v8.6c7 1.6 11 5.6 11 11.4 0 4-2 7-5.4 8.6 4.6 1.4 7.4 5 7.4 9.8 0 7.6-5.8 12.6-15 12.6v8h-6v-8h-4v8h-6v-8h-9v-6h5V30h-5v-6h5zm6 6v14h9c4.4 0 7-2.6 7-7s-2.6-7-7-7zm0 20v16h11c5 0 8-3 8-8s-3-8-8-8z"/>'
        "</g>"
    ),
    "monero": (
        '<circle cx="50" cy="50" r="50" fill="#FF6600"/>'
        '<path d="M8 70a50 50 0 0 0 84 0H74V34L50 58 26 34v36z" fill="#4C4C4C"/>'
        '<path d="M18 70V22l32 32 32-32v48h-10V46L50 68 28 46v24z" fill="#fff"/>'
    ),
}


def qr_data_uri(uri: str, network: str, scale: int = 8) -> str:
    q = segno.make(uri, error="h", micro=False)
    buf = io.BytesIO()
    q.save(buf, kind="svg", scale=scale, border=2, dark="#111", light="#fff", xmldecl=False, svgns=True)
    svg = buf.getvalue().decode()
    logo = LOGOS.get(network)
    if logo:
        w, _ = q.symbol_size(scale=scale, border=2)
        box = w * 0.22  # ~5% da área: bem abaixo dos 30% que a correção H recupera
        x = (w - box) / 2
        pad = box * 0.12
        overlay = (f'<rect x="{x - pad:.1f}" y="{x - pad:.1f}" width="{box + 2 * pad:.1f}" height="{box + 2 * pad:.1f}" '
                   f'rx="{pad * 1.5:.1f}" fill="#fff"/>'
                   f'<svg x="{x:.1f}" y="{x:.1f}" width="{box:.1f}" height="{box:.1f}" viewBox="0 0 100 100">{logo}</svg>')
        svg = svg.replace("</svg>", overlay + "</svg>")
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
