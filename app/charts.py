"""Server-side SVG charts — no external chart library needed."""
from markupsafe import Markup, escape


def line_chart(values, labels, width=720, height=260, color="#2dd4bf", locale="en"):
    """Area line chart. values: list of floats, labels: list of str."""
    if not values:
        return Markup(f'<svg width="{width}" height="{height}"></svg>')
    pad_l, pad_r, pad_t, pad_b = 56, 16, 20, 36
    iw, ih = width - pad_l - pad_r, height - pad_t - pad_b
    vmax = max(values) or 1
    vmin = min(0, min(values))
    span = (vmax - vmin) or 1
    n = len(values)

    def x(i):
        return pad_l + (iw * i / max(n - 1, 1))

    def y(v):
        return pad_t + ih - (ih * (v - vmin) / span)

    pts = [(x(i), y(v)) for i, v in enumerate(values)]
    path = " ".join(f"{'M' if i == 0 else 'L'}{px:.1f},{py:.1f}"
                    for i, (px, py) in enumerate(pts))
    area = path + f" L{pts[-1][0]:.1f},{y(vmin):.1f} L{pts[0][0]:.1f},{y(vmin):.1f} Z"

    # gridlines + y labels (4 steps)
    grid = []
    for k in range(5):
        v = vmin + span * k / 4
        gy = y(v)
        grid.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width-pad_r}" y2="{gy:.1f}" '
                    f'stroke="#1e293b" stroke-width="1"/>')
        grid.append(f'<text x="{pad_l-8}" y="{gy+4:.1f}" fill="#64748b" font-size="11" '
                    f'text-anchor="end">{_fmt(v, locale)}</text>')

    # x labels (thin out if many)
    xl = []
    step = max(1, n // 8)
    for i, lab in enumerate(labels):
        if i % step == 0 or i == n - 1:
            xl.append(f'<text x="{x(i):.1f}" y="{height-12}" fill="#64748b" font-size="11" '
                      f'text-anchor="middle">{escape(lab)}</text>')

    dots = "".join(
        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.5" fill="{color}"/>'
        for px, py in pts
    )
    return Markup(f"""
<svg viewBox="0 0 {width} {height}" width="100%" height="{height}"
     xmlns="http://www.w3.org/2000/svg" role="img">
  <defs>
    <linearGradient id="lg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{color}" stop-opacity="0.35"/>
      <stop offset="100%" stop-color="{color}" stop-opacity="0.02"/>
    </linearGradient>
  </defs>
  {''.join(grid)}
  <path d="{area}" fill="url(#lg)"/>
  <path d="{path}" fill="none" stroke="{color}" stroke-width="2.5"
        stroke-linejoin="round" stroke-linecap="round"/>
  {dots}
  {''.join(xl)}
</svg>""")


def donut(value_pct, label, color="#22c55e", size=120, sub="", locale="en"):
    """Circular gauge."""
    value_pct = max(0, min(100, value_pct))
    r = 44
    c = 2 * 3.14159 * r
    dash = c * value_pct / 100
    label = escape(label)
    return Markup(f"""
<svg viewBox="0 0 120 120" width="{size}" height="{size}"
     xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{label}">
  <circle cx="60" cy="60" r="{r}" fill="none" stroke="#1e293b" stroke-width="10"/>
  <circle cx="60" cy="60" r="{r}" fill="none" stroke="{color}" stroke-width="10"
          stroke-linecap="round" stroke-dasharray="{dash:.1f} {c-dash:.1f}"
          transform="rotate(-90 60 60)"/>
  <text x="60" y="57" text-anchor="middle" fill="#e2e8f0" font-size="20"
        font-weight="700">{value_pct:.0f} {' %' if locale == 'sl' else '%'}</text>
  <text x="60" y="76" text-anchor="middle" fill="#94a3b8" font-size="10">{label}</text>
  {f'<text x="60" y="92" text-anchor="middle" fill="#64748b" font-size="9">{sub}</text>' if sub else ''}
</svg>""")


def bar_chart(rows, width=720, height=240, color="#38bdf8"):
    """rows: list of (label, value, display). Horizontal margins bar."""
    if not rows:
        return Markup(f'<svg width="{width}" height="{height}"></svg>')
    pad_l, pad_t = 150, 12
    bar_h, gap = 26, 12
    max_abs = max(abs(v) for _, v, _ in rows) or 1
    iw = width - pad_l - 70
    parts = []
    for i, (label, val, disp) in enumerate(rows):
        y = pad_t + i * (bar_h + gap)
        bw = iw * abs(val) / max_abs
        col = color if val >= 0 else "#f87171"
        parts.append(
            f'<text x="{pad_l-8}" y="{y+bar_h*0.65:.1f}" fill="#94a3b8" font-size="12" '
            f'text-anchor="end">{_esc(label)}</text>'
            f'<rect x="{pad_l}" y="{y}" width="{bw:.1f}" height="{bar_h}" rx="6" '
            f'fill="{col}" opacity="0.85"/>'
            f'<text x="{pad_l+bw+8:.1f}" y="{y+bar_h*0.65:.1f}" fill="#e2e8f0" '
            f'font-size="12">{_esc(disp)}</text>'
        )
    h = pad_t + len(rows) * (bar_h + gap)
    return Markup(f'<svg viewBox="0 0 {width} {h}" width="100%" height="{h}" '
                  f'xmlns="http://www.w3.org/2000/svg" role="img">{"".join(parts)}</svg>')


def stacked_costs(labor, materials, expenses, width=720, labels=None, locale="en"):
    """Simple stacked horizontal bar for cost breakdown."""
    total = labor + materials + expenses
    if total <= 0:
        return Markup('<div class="muted">No data</div>')
    labels = labels or ("Labor", "Materials", "Expenses")
    segs = [(labor, "#38bdf8", labels[0]), (materials, "#22c55e", labels[1]),
            (expenses, "#f59e0b", labels[2])]
    bars, legend = [], []
    x = 0
    for val, col, lab in segs:
        pct = 100 * val / total
        label = escape(lab)
        bars.append(
            f'<div style="width:{pct:.2f}%;background:{col}" '
            f'title="{label}: {_fmt_number(val, 2, locale)} €"></div>'
        )
        percent_suffix = " %" if locale == "sl" else "%"
        legend.append(
            f'<span class="legend-item"><i style="background:{col}"></i>'
            f'{label} {_fmt_number(val, 2, locale)} € ({_fmt_number(pct, 1, locale)}{percent_suffix})</span>'
        )
        x += pct
    return Markup(f'<div class="stacked"> {"".join(bars)} </div>'
                  f'<div class="stacked-legend">{"".join(legend)}</div>')


def _fmt_number(value, decimals, locale="en"):
    rendered = f"{value:,.{decimals}f}"
    if locale == "sl":
        return rendered.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return rendered


def _fmt(v, locale="en"):
    suffixes = ((" mio.", 1_000_000), (" tis.", 1_000)) if locale == "sl" else (("M", 1_000_000), ("k", 1_000))
    for suffix, divisor in suffixes:
        if abs(v) >= divisor:
            return _fmt_number(v / divisor, 1, locale) + suffix
    return _fmt_number(v, 0, locale)


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
