import math
import random

THEME = {
    "bg": "#050805",
    "fg": "#7fff9a",
    "fgDim": "#3d8f52",
    "accent": "#00e5ff",
    "border": "#1f5c1f",
    "logBg": "#000000",
    "logFg": "#5dff7a",
}

PHASE_COLORS = {
    "thinking": ("#00d4ff", "#007a8a"),
    "executing": ("#00ff55", "#006622"),
    "analyzing": ("#ffaa00", "#885500"),
    "done": ("#66ff99", "#00aa44"),
    "complete": ("#66ff99", "#00aa44"),
    "error": ("#ff3333", "#880000"),
}


def _bgr_to_data_uri(bgr) -> str:
    import base64
    import cv2

    _, buffer = cv2.imencode(".png", bgr)
    b64_str = base64.b64encode(buffer).decode("utf-8")
    return f"data:image/png;base64,{b64_str}"


def _ease_out_cubic(t: float) -> float:
    u = 1.0 - t
    return 1.0 - u * u * u


def mouse_bezier_move_to(
    page,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    steps: int = 38,
) -> None:
    span = math.hypot(x1 - x0, y1 - y0)
    j = min(22.0, 8.0 + span * 0.04)
    mx = (x0 + x1) * 0.5 + random.uniform(-j, j)
    my = (y0 + y1) * 0.5 + random.uniform(-j, j)
    for i in range(1, steps + 1):
        t = i / steps
        u = _ease_out_cubic(t)
        ox = (1.0 - u) ** 2 * x0 + 2.0 * (1.0 - u) * u * mx + u * u * x1
        oy = (1.0 - u) ** 2 * y0 + 2.0 * (1.0 - u) * u * my + u * u * y1
        ox += random.gauss(0.0, 0.95)
        oy += random.gauss(0.0, 0.8)
        page.mouse.move(ox, oy)
        page.wait_for_timeout(random.randint(5, 22))


def apply_page_stealth(page) -> None:
    page.add_init_script(
        "try{Object.defineProperty(navigator,'webdriver',{get:()=>undefined});}catch(e){}"
    )
    fn = None
    try:
        from playwright_stealth import stealth_sync

        fn = stealth_sync
    except ImportError:
        try:
            from playwright_stealth.stealth import stealth_sync

            fn = stealth_sync
        except ImportError:
            fn = None
    if fn is not None:
        try:
            fn(page)
        except Exception:
            pass


# ── Sidebar ────────────────────────────────────────────────────────


def sidebar_create(page) -> None:
    payload = THEME
    page.evaluate(
        """(p) => {
          const old = document.getElementById('openclaw_sidebar');
          if (old) old.remove();
          const host = document.createElement('div');
          host.id = 'openclaw_sidebar';
          Object.assign(host.style, {
            position: 'fixed',
            right: '6px',
            top: '12px',
            width: '240px',
            maxHeight: '80vh',
            pointerEvents: 'none',
            zIndex: '2147483647',
            fontFamily: 'Consolas, ui-monospace, monospace',
            fontSize: '10px',
            lineHeight: '1.3',
            color: p.fg,
            background: p.bg,
            border: '1px solid ' + p.border,
            borderRadius: '8px',
            boxShadow: '0 4px 24px rgba(0,0,0,0.5)',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            opacity: '0.92'
          });
          const strip = document.createElement('div');
          strip.id = 'openclaw_sidebar_strip';
          Object.assign(strip.style, {
            height: '3px', flexShrink: '0', background: '#00d4ff'
          });
          const title = document.createElement('div');
          title.id = 'openclaw_sidebar_title';
          Object.assign(title.style, {
            padding: '6px 8px 2px', color: p.accent, fontWeight: '700', fontSize: '11px'
          });
          const preview = document.createElement('img');
          preview.id = 'openclaw_sidebar_preview';
          Object.assign(preview.style, {
            display: 'none', width: '100%', maxHeight: '200px',
            objectFit: 'contain', padding: '4px 8px', boxSizing: 'border-box',
            transition: 'opacity 180ms ease'
          });
          const detail = document.createElement('div');
          detail.id = 'openclaw_sidebar_detail';
          Object.assign(detail.style, {
            padding: '2px 8px', color: p.fgDim, fontSize: '9px'
          });
          const log = document.createElement('pre');
          log.id = 'openclaw_sidebar_log';
          Object.assign(log.style, {
            margin: '0', padding: '4px 8px', flex: '1', minHeight: '24px',
            maxHeight: '110px', overflowY: 'auto', background: p.logBg,
            color: p.logFg, fontSize: '8px', whiteSpace: 'pre-wrap', wordBreak: 'break-all'
          });
          host.appendChild(strip);
          host.appendChild(title);
          host.appendChild(preview);
          host.appendChild(detail);
          host.appendChild(log);
          document.body.appendChild(host);
        }""",
        payload,
    )


def sidebar_update(
    page,
    *,
    title: str | None = None,
    preview_bgr=None,
    detail: str | None = None,
    log_line: str | None = None,
    phase: str | None = None,
) -> None:
    payload: dict = {}
    if title is not None:
        payload["title"] = title
    if detail is not None:
        payload["detail"] = detail
    if log_line is not None:
        payload["log_line"] = log_line
    if phase is not None:
        hi, lo = PHASE_COLORS.get(phase.lower(), PHASE_COLORS["thinking"])
        payload["hi"] = hi
        payload["lo"] = lo
    if preview_bgr is not None:
        payload["preview_src"] = _bgr_to_data_uri(preview_bgr)

    if not payload:
        return

    page.evaluate(
        """(p) => {
          const host = document.getElementById('openclaw_sidebar');
          if (!host) return;
          if (p.title !== undefined) {
            const el = document.getElementById('openclaw_sidebar_title');
            if (el) el.textContent = p.title;
          }
          if (p.detail !== undefined) {
            const el = document.getElementById('openclaw_sidebar_detail');
            if (el) el.textContent = p.detail;
          }
          if (p.preview_src !== undefined) {
            const el = document.getElementById('openclaw_sidebar_preview');
            if (el) {
              if (!p.preview_src) {
                el.style.display = 'none';
                el.removeAttribute('src');
              } else {
                el.style.opacity = '0';
                el.src = p.preview_src;
                el.style.display = 'block';
                requestAnimationFrame(() => {
                  requestAnimationFrame(() => { el.style.opacity = '1'; });
                });
              }
            }
          }
          if (p.log_line !== undefined) {
            const el = document.getElementById('openclaw_sidebar_log');
            if (el) {
              const cur = el.textContent || '';
              const rows = cur ? cur.split('\\n').filter(Boolean) : [];
              rows.push(p.log_line);
              while (rows.length > 10) rows.shift();
              el.textContent = rows.join('\\n');
            }
          }
          if (p.hi !== undefined) {
            const el = document.getElementById('openclaw_sidebar_strip');
            if (el) el.style.background = 'linear-gradient(90deg,' + p.hi + ',' + p.lo + ')';
          }
        }""",
        payload,
    )


def sidebar_destroy(page) -> None:
    page.evaluate(
        """() => {
          const el = document.getElementById('openclaw_sidebar');
          if (el) el.remove();
        }"""
    )


# ── Click Plan SVG Overlay ─────────────────────────────────────────


def inject_click_plan_overlay(
    page,
    big_item_selector: str,
    centers: list[tuple[float, float]],
    img_w: int,
    img_h: int,
    *,
    step_lines: list[str] | None = None,
    active_step: int | None = None,
) -> None:
    payload = {
        "sel": big_item_selector,
        "iw": img_w,
        "ih": img_h,
        "points": [{"x": float(x), "y": float(y)} for x, y in centers],
        "lines": list(step_lines) if step_lines else [],
        "active": active_step,
    }
    page.evaluate(
        """(p) => {
          const el = document.querySelector(p.sel);
          if (!el) return;
          const old = document.getElementById('openclaw_click_overlay');
          if (old) old.remove();
          const r = el.getBoundingClientRect();
          const toLX = (x) => (x / p.iw) * r.width;
          const toLY = (y) => (y / p.ih) * r.height;
          const host = document.createElement('div');
          host.id = 'openclaw_click_overlay';
          Object.assign(host.style, {
            position: 'fixed', left: r.left + 'px', top: r.top + 'px',
            width: r.width + 'px', height: r.height + 'px',
            pointerEvents: 'none', zIndex: '2147483646', overflow: 'visible'
          });
          const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
          svg.setAttribute('width', '100%');
          svg.setAttribute('height', '100%');
          svg.setAttribute('viewBox', '0 0 ' + p.iw + ' ' + p.ih);
          svg.style.position = 'absolute';
          svg.style.left = '0';
          svg.style.top = '0';
          svg.style.pointerEvents = 'none';

          const pts = p.points.map((q, i) => ({
            lx: toLX(q.x), ly: toLY(q.y), nx: q.x, ny: q.y, n: i + 1
          }));

          const outline = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
          outline.setAttribute('x', '2');
          outline.setAttribute('y', '2');
          outline.setAttribute('width', String(p.iw - 4));
          outline.setAttribute('height', String(p.ih - 4));
          outline.setAttribute('rx', '8');
          outline.setAttribute('fill', 'rgba(0, 229, 255, 0.06)');
          outline.setAttribute('stroke', 'rgba(0, 229, 255, 0.45)');
          outline.setAttribute('stroke-width', '1');
          outline.setAttribute('stroke-dasharray', '6 5');
          svg.appendChild(outline);

          if (pts.length >= 2) {
            const pl = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
            pl.setAttribute('points', pts.map((q) => q.nx + ',' + q.ny).join(' '));
            pl.setAttribute('fill', 'none');
            pl.setAttribute('stroke', 'rgba(0, 255, 85, 0.7)');
            pl.setAttribute('stroke-width', String(Math.max(1.5, p.iw * 0.004)));
            pl.setAttribute('stroke-dasharray', '8 6');
            pl.setAttribute('stroke-linecap', 'round');
            svg.appendChild(pl);
          }

          const act = p.active;
          for (const q of pts) {
            const pulse = act === q.n;
            const rad = pulse ? 0.09 : 0.055;
            const rr = Math.max(6, p.iw * rad);
            const c = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
            c.setAttribute('cx', String(q.nx));
            c.setAttribute('cy', String(q.ny));
            c.setAttribute('r', String(rr));
            c.setAttribute('fill', pulse ? 'rgba(0, 255, 102, 0.45)' : 'rgba(0, 212, 255, 0.35)');
            c.setAttribute('stroke', '#f8fafc');
            c.setAttribute('stroke-width', pulse ? '2.5' : '1.5');
            if (pulse) {
              c.setAttribute('filter', 'url(#openclawGlow)');
            }
            svg.appendChild(c);
            const t = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            t.setAttribute('x', String(q.nx));
            t.setAttribute('y', String(q.ny + rr * 0.35));
            t.setAttribute('text-anchor', 'middle');
            t.setAttribute('fill', '#f8fafc');
            t.setAttribute('font-size', String(Math.max(11, p.iw * 0.035)));
            t.setAttribute('font-weight', '700');
            t.setAttribute('font-family', 'Consolas, monospace');
            t.textContent = String(q.n);
            svg.appendChild(t);
          }

          const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
          const fil = document.createElementNS('http://www.w3.org/2000/svg', 'filter');
          fil.setAttribute('id', 'openclawGlow');
          fil.setAttribute('x', '-50%');
          fil.setAttribute('y', '-50%');
          fil.setAttribute('width', '200%');
          fil.setAttribute('height', '200%');
          const blur = document.createElementNS('http://www.w3.org/2000/svg', 'feGaussianBlur');
          blur.setAttribute('stdDeviation', '2');
          blur.setAttribute('result', 'blur');
          fil.appendChild(blur);
          defs.appendChild(fil);
          svg.insertBefore(defs, svg.firstChild);

          host.appendChild(svg);
          document.body.appendChild(host);
        }""",
        payload,
    )


def remove_click_overlay(page) -> None:
    page.evaluate(
        """() => {
          const el = document.getElementById('openclaw_click_overlay');
          if (el) el.remove();
        }"""
    )


# ── Cleanup ────────────────────────────────────────────────────────


def bring_page_to_front(page, context, width: int = 1280, height: int = 800) -> None:
    try:
        cdp = context.new_cdp_session(page)
        info = cdp.send("Browser.getWindowForTarget")
        cdp.send("Browser.setWindowBounds", {
            "windowId": info["windowId"],
            "bounds": {"width": width, "height": height, "windowState": "normal"},
        })
    except Exception:
        pass
    page.bring_to_front()


def clear_visual_overlays(page) -> None:
    sidebar_destroy(page)
    remove_click_overlay(page)
