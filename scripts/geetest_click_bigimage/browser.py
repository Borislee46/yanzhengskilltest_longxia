import math
import random
from typing import Any

try:
    from openclaw_core.utils.floating_progress_constants import PHASE_COLORS
    from openclaw_core.utils import hitl_theme as _ht
except ImportError:
    PHASE_COLORS = {
        "thinking": ("#00d4ff", "#007a8a"),
        "executing": ("#00ff55", "#006622"),
        "analyzing": ("#ffaa00", "#885500"),
        "complete": ("#66ff99", "#00aa44"),
        "error": ("#ff3333", "#880000"),
        "done": ("#66ff99", "#00aa44"),
    }

    class _Ht:
        SHELL_BG_FLOAT = "#050805"
        SHELL_LOG_BG = "#000000"
        SHELL_LOG_FG = "#5dff7a"
        SHELL_BORDER_FRAME = "#1f5c1f"
        SHELL_FG = "#7fff9a"
        SHELL_FG_DIM = "#3d8f52"
        SHELL_ACCENT_BLUE = "#00e5ff"

    _ht = _Ht()

def _phase_strip_colors(phase: str | None) -> tuple[str, str]:
    p = (phase or "thinking").lower()
    if p in ("done", "complete"):
        p = "complete"
    if p == "error":
        p = "error"
    return PHASE_COLORS.get(p, PHASE_COLORS["thinking"])


def _theme_dict() -> dict[str, Any]:
    return {
        "bg": _ht.SHELL_BG_FLOAT,
        "logBg": _ht.SHELL_LOG_BG,
        "logFg": _ht.SHELL_LOG_FG,
        "border": _ht.SHELL_BORDER_FRAME,
        "fg": _ht.SHELL_FG,
        "fgDim": _ht.SHELL_FG_DIM,
        "accent": getattr(_ht, "SHELL_ACCENT_BLUE", "#00e5ff"),
    }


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


def clear_visual_overlays(page, keep_fade: bool = False) -> None:
    page.evaluate(
        """(p) => {
          const ids = ['openclaw_cv_overlay', 'openclaw_captcha_hud', 'openclaw_local_click_overlay'];
          ids.forEach((id) => { const el = document.getElementById(id); if (el) el.remove(); });
          if (!p.keepFade) {
            document.querySelectorAll('.openclaw_fade_overlay').forEach((el) => el.remove());
          }
        }""",
        {"keepFade": keep_fade},
    )


def remove_captcha_hud(page) -> None:
    page.evaluate(
        """() => {
          const h = document.getElementById('openclaw_captcha_hud');
          if (h) h.remove();
        }"""
    )


def ensure_captcha_hud(page, anchor_selector: str, *, title: str = "OpenClaw") -> None:
    th = _theme_dict()
    payload = {"sel": anchor_selector, "title": title, **th}
    page.evaluate(
        """(p) => {
          const old = document.getElementById('openclaw_captcha_hud');
          if (old) old.remove();
          const el = document.querySelector(p.sel);
          if (!el) return;
          const r = el.getBoundingClientRect();
          const vw = window.innerWidth, vh = window.innerHeight;
          const w = Math.min(300, vw * 0.22);
          const dockLeft = (r.left + r.width * 0.5) > vw * 0.5;
          const top = Math.max(8, Math.min(vh - 320, r.top));
          const host = document.createElement('div');
          host.id = 'openclaw_captcha_hud';
          Object.assign(host.style, {
            position: 'fixed',
            zIndex: '2147483647',
            width: w + 'px',
            maxHeight: 'min(320px, 78vh)',
            pointerEvents: 'none',
            fontFamily: 'Consolas, ui-monospace, monospace',
            fontSize: '11px',
            lineHeight: '1.35',
            color: p.fg,
            background: p.bg,
            border: '1px solid ' + p.border,
            borderRadius: '6px',
            boxShadow: '0 4px 18px rgba(0,0,0,0.45)',
            opacity: '0.92',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            transition: 'left 220ms ease, right 220ms ease, top 220ms ease'
          });
          if (dockLeft) {
            host.style.left = '10px';
            host.style.right = 'auto';
          } else {
            host.style.right = '10px';
            host.style.left = 'auto';
          }
          host.style.top = top + 'px';
          const strip = document.createElement('div');
          strip.id = 'openclaw_hud_strip';
          strip.style.height = '3px';
          strip.style.background = '#00d4ff';
          const head = document.createElement('div');
          head.id = 'openclaw_hud_badge';
          head.style.padding = '6px 8px';
          head.style.borderBottom = '1px solid ' + p.border;
          head.style.color = p.accent;
          head.style.fontWeight = '700';
          head.textContent = p.title;
          const sub = document.createElement('div');
          sub.id = 'openclaw_hud_title';
          sub.style.padding = '6px 8px 2px';
          sub.style.color = p.fg;
          sub.style.fontWeight = '600';
          sub.textContent = '';
          const det = document.createElement('div');
          det.id = 'openclaw_hud_detail';
          det.style.padding = '0 8px 6px';
          det.style.color = p.fgDim;
          det.style.fontSize = '10px';
          det.textContent = '';
          const log = document.createElement('pre');
          log.id = 'openclaw_hud_log';
          log.style.margin = '0';
          log.style.padding = '6px 8px';
          log.style.flex = '1';
          log.style.minHeight = '48px';
          log.style.maxHeight = '120px';
          log.style.overflowY = 'auto';
          log.style.background = p.logBg;
          log.style.color = p.logFg;
          log.style.fontSize = '10px';
          log.textContent = '';
          const thumbWrap = document.createElement('div');
          thumbWrap.id = 'openclaw_hud_thumb_wrap';
          thumbWrap.style.display = 'none';
          thumbWrap.style.padding = '4px 8px 6px';
          thumbWrap.style.borderTop = '1px solid ' + p.border;
          const im = document.createElement('img');
          im.id = 'openclaw_hud_thumb';
          im.style.maxWidth = '100%';
          im.style.maxHeight = '72px';
          im.style.objectFit = 'contain';
          im.style.opacity = '0.92';
          const lbl = document.createElement('div');
          lbl.id = 'openclaw_hud_thumb_lbl';
          lbl.style.fontSize = '9px';
          lbl.style.color = p.fgDim;
          lbl.style.marginTop = '4px';
          lbl.style.textAlign = 'center';
          thumbWrap.appendChild(im);
          thumbWrap.appendChild(lbl);
          host.appendChild(strip);
          host.appendChild(head);
          host.appendChild(sub);
          host.appendChild(det);
          host.appendChild(log);
          host.appendChild(thumbWrap);
          document.body.appendChild(host);
        }""",
        payload,
    )


def captcha_hud_update(
    page,
    *,
    title: str | None = None,
    detail: str | None = None,
    phase: str | None = "thinking",
    badge: str | None = None,
) -> None:
    hi, lo = _phase_strip_colors(phase)
    payload = {
        "title": title or "",
        "detail": detail or "",
        "badge": badge or "",
        "hi": hi,
        "lo": lo,
    }
    page.evaluate(
        """(p) => {
          const host = document.getElementById('openclaw_captcha_hud');
          if (!host) return;
          const strip = document.getElementById('openclaw_hud_strip');
          if (strip) {
            strip.style.background = 'linear-gradient(90deg,' + p.hi + ',' + p.lo + ')';
          }
          const b = document.getElementById('openclaw_hud_badge');
          if (b && p.badge) b.textContent = p.badge;
          const t = document.getElementById('openclaw_hud_title');
          if (t && p.title) t.textContent = p.title;
          const d = document.getElementById('openclaw_hud_detail');
          if (d) d.textContent = p.detail || '';
        }""",
        payload,
    )


def captcha_hud_log_append(page, line: str, *, max_lines: int = 14) -> None:
    payload = {"line": line, "max": max_lines}
    page.evaluate(
        """(p) => {
          const log = document.getElementById('openclaw_hud_log');
          if (!log) return;
          const cur = log.textContent || '';
          const rows = cur ? cur.split('\\n').filter(Boolean) : [];
          rows.push(p.line);
          while (rows.length > p.max) rows.shift();
          log.textContent = rows.join('\\n');
        }""",
        payload,
    )


def captcha_hud_set_thumb(page, data_uri: str | None, label: str = "") -> None:
    payload = {"src": data_uri or "", "label": label}
    page.evaluate(
        """(p) => {
          const wrap = document.getElementById('openclaw_hud_thumb_wrap');
          const im = document.getElementById('openclaw_hud_thumb');
          const lb = document.getElementById('openclaw_hud_thumb_lbl');
          if (!wrap || !im) return;
          if (!p.src) {
            wrap.style.display = 'none';
            im.removeAttribute('src');
            if (lb) lb.textContent = '';
            return;
          }
          wrap.style.display = 'block';
          im.src = p.src;
          if (lb) lb.textContent = p.label || '';
        }""",
        payload,
    )


def reposition_captcha_hud(page, anchor_selector: str) -> None:
    payload = {"sel": anchor_selector}
    page.evaluate(
        """(p) => {
          const host = document.getElementById('openclaw_captcha_hud');
          const el = document.querySelector(p.sel);
          if (!host || !el) return;
          const r = el.getBoundingClientRect();
          const vw = window.innerWidth, vh = window.innerHeight;
          const dockLeft = (r.left + r.width * 0.5) > vw * 0.5;
          const top = Math.max(8, Math.min(vh - 320, r.top));
          if (dockLeft) {
            host.style.left = '10px';
            host.style.right = 'auto';
          } else {
            host.style.right = '10px';
            host.style.left = 'auto';
          }
          host.style.top = top + 'px';
        }""",
        payload,
    )


def inject_local_click_plan_overlay(
    page,
    big_item_selector: str,
    centers_rel: list[tuple[float, float]],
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
        "points": [{"x": float(x), "y": float(y)} for x, y in centers_rel],
        "lines": list(step_lines) if step_lines else [],
        "active": active_step,
    }
    page.evaluate(
        """(p) => {
          const el = document.querySelector(p.sel);
          if (!el) return;
          const old = document.getElementById('openclaw_local_click_overlay');
          if (old) old.remove();
          const r = el.getBoundingClientRect();
          const toLX = (x) => (x / p.iw) * r.width;
          const toLY = (y) => (y / p.ih) * r.height;
          const host = document.createElement('div');
          host.id = 'openclaw_local_click_overlay';
          Object.assign(host.style, {
            position: 'fixed',
            left: r.left + 'px',
            top: r.top + 'px',
            width: r.width + 'px',
            height: r.height + 'px',
            pointerEvents: 'none',
            zIndex: '2147483646',
            overflow: 'visible'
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
          outline.setAttribute('stroke', 'rgba(0, 229, 255, 0.55)');
          outline.setAttribute('stroke-width', '1.2');
          outline.setAttribute('stroke-dasharray', '6 5');
          svg.appendChild(outline);
          if (pts.length >= 2) {
            const pl = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
            pl.setAttribute('points', pts.map((q) => q.nx + ',' + q.ny).join(' '));
            pl.setAttribute('fill', 'none');
            pl.setAttribute('stroke', 'rgba(0, 255, 85, 0.85)');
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


def inject_click_plan_overlay(
    page,
    big_item_selector: str,
    centers_rel: list[tuple[float, float]],
    img_w: int,
    img_h: int,
    *,
    step_lines: list[str] | None = None,
) -> None:
    inject_local_click_plan_overlay(
        page,
        big_item_selector,
        centers_rel,
        img_w,
        img_h,
        step_lines=step_lines,
        active_step=None,
    )


def _bgr_to_data_uri(bgr) -> str:
    import base64
    import cv2

    _, buffer = cv2.imencode(".png", bgr)
    b64_str = base64.b64encode(buffer).decode("utf-8")
    return f"data:image/png;base64,{b64_str}"


def inject_fade_image_overlay(
    page,
    selector: str,
    bgr,
    label: str,
    fade_ms: int = 2000,
    opacity: float = 0.85,
    *,
    sidecar: bool = True,
    prefer_hud: bool = True,
) -> None:
    if bgr is None:
        return
    data_uri = _bgr_to_data_uri(bgr)
    if prefer_hud:
        has = page.evaluate("() => !!document.getElementById('openclaw_captcha_hud')")
        if has:
            captcha_hud_set_thumb(page, data_uri, label)
            captcha_hud_log_append(page, "[cv] " + (label or "frame"))
            return
    pad = 8
    payload = {
        "sel": selector,
        "src": data_uri,
        "label": label,
        "fade_ms": fade_ms,
        "opacity": opacity,
        "sidecar": sidecar,
        "pad": pad,
    }
    page.evaluate(
        """(p) => {
          const el = document.querySelector(p.sel);
          if (!el) return;
          document.querySelectorAll('.openclaw_fade_overlay').forEach((node) => node.remove());
          const r = el.getBoundingClientRect();
          const host = document.createElement('div');
          host.className = 'openclaw_fade_overlay';
          const side = p.sidecar === true;
          const pad = p.pad || 8;
          const miniW = Math.min(140, window.innerWidth * 0.12);
          const box = side ? {
            position: 'fixed',
            right: pad + 'px',
            bottom: pad + 'px',
            left: 'auto',
            top: 'auto',
            transform: 'none',
            width: miniW + 'px',
            maxHeight: Math.min(120, window.innerHeight * 0.18) + 'px',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'stretch',
            justifyContent: 'flex-start',
            background: 'rgba(5,8,5,0.88)',
            borderRadius: '6px',
            border: '1px solid #1f5c1f',
            boxShadow: '0 4px 16px rgba(0,0,0,0.35)',
            overflow: 'hidden',
            padding: '4px'
          } : {
            position: 'fixed',
            left: r.left + 'px',
            top: r.top + 'px',
            width: r.width + 'px',
            height: r.height + 'px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: `rgba(5,8,5,${Math.min(0.22, p.opacity * 0.12)})`,
            borderRadius: '10px',
            overflow: 'hidden'
          };
          Object.assign(host.style, {
            ...box,
            pointerEvents: 'none',
            zIndex: '2147483647',
            transition: `opacity ${p.fade_ms}ms ease-out`,
            opacity: '0'
          });
          const img = document.createElement('img');
          img.src = p.src;
          Object.assign(img.style, {
            position: 'relative',
            width: side ? '100%' : 'calc(100% - 16px)',
            maxHeight: side ? '72px' : 'calc(100% - 40px)',
            objectFit: 'contain',
            opacity: String(p.opacity),
            pointerEvents: 'none'
          });
          const text = document.createElement('div');
          text.textContent = p.label || '';
          Object.assign(text.style, {
            fontSize: '9px',
            color: '#5dff7a',
            fontFamily: 'Consolas, monospace',
            textAlign: 'center',
            padding: '2px',
            pointerEvents: 'none'
          });
          host.appendChild(img);
          if (p.label) host.appendChild(text);
          document.body.appendChild(host);
          void host.offsetWidth;
          host.style.opacity = '1';
          setTimeout(() => {
            host.style.opacity = '0';
            setTimeout(() => host.remove(), p.fade_ms);
          }, 600);
        }""",
        payload,
    )


def inject_cv_preview_for_slider(
    page,
    selector: str,
    bgr,
    label: str,
    *,
    use_hud: bool,
) -> None:
    if bgr is None:
        return
    data_uri = _bgr_to_data_uri(bgr)
    if use_hud:
        has = page.evaluate("() => !!document.getElementById('openclaw_captcha_hud')")
        if has:
            captcha_hud_set_thumb(page, data_uri, label)
            captcha_hud_log_append(page, "[cv] " + label)
            return
    inject_fade_image_overlay(
        page, selector, bgr, label, fade_ms=1800, prefer_hud=False, sidecar=True
    )
