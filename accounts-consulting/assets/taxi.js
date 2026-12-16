// "Our approach": seen from above, a jet taxis past each step, then takes off.
// Ported from a React component to plain JS. Respects reduced motion.
(function () {
  const sec = document.querySelector('[data-taxi]');
  if (!sec) return;
  const stage = sec.querySelector('.taxi-stage');
  const ground = sec.querySelector('.taxi-ground');
  const jet = sec.querySelector('.taxi-jet:not(.taxi-jet--shadow)');
  const shadow = sec.querySelector('.taxi-jet--shadow');
  const items = [...sec.querySelectorAll('.taxi-steps li')];
  const n = items.length;
  const G = 620, JET_Y = 40, RUNWAY = 372, LIFT = [452, 520];
  const STATIONS = Array.from({ length: n }, (_, i) => 104 + (i * 216) / Math.max(1, n - 1));
  const clamp = (v, lo = 0, hi = 1) => (v < lo ? lo : v > hi ? hi : v);
  const smooth = (u) => u * u * (3 - 2 * u);
  const mq = window.matchMedia('(max-width: 640px), (max-aspect-ratio: 4/5)');
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let narrow = mq.matches;
  const taxiX = (y) => {
    const sm = (a, b) => smooth(clamp((y - a) / (b - a)));
    const base = narrow ? 50 : 63, bend = narrow ? 9 : 8;
    return base - bend * sm(140, 190) + bend * 1.25 * sm(236, 290);
  };
  const taxiY = (p) => 28 + 500 * (0.76 * p + 0.24 * p * p * p * p);
  const at = (y) => `${((y / G) * 100).toFixed(4)}%`;

  function paint() {
    const line = [];
    for (let y = 0; y <= RUNWAY + 4; y += 2) line.push(`${taxiX(y).toFixed(3)},${y}`);
    const rx = taxiX(RUNWAY), half = narrow ? 34 : 17, off = narrow ? 30 : 13;
    let h = `<div class="taxi-runway" style="top:${at(RUNWAY)};left:${rx - half}%;right:${100 - rx - half}%"><div class="taxi-threshold">${'<span></span>'.repeat(8)}</div><span class="taxi-designator">27</span><span class="taxi-centre"></span></div>`;
    h += `<svg class="taxi-paint" viewBox="0 0 100 ${G}" preserveAspectRatio="none"><polyline class="taxi-tyres" points="${line.join(' ')}"/><polyline class="taxi-line" points="${line.join(' ')}"/></svg>`;
    for (let y = 8; y < RUNWAY - 6; y += 22) {
      const x = taxiX(y);
      h += `<span class="taxi-light" style="top:${at(y)};left:calc(${x}% - ${off}vmin)"></span><span class="taxi-light" style="top:${at(y)};left:calc(${x}% + ${off}vmin)"></span>`;
    }
    STATIONS.forEach((y, i) => { h += `<span class="taxi-mark" style="top:${at(y)};left:calc(${taxiX(y)}% + ${narrow ? 6 : 4}vmin)">${String(i + 1).padStart(2, '0')}</span>`; });
    ground.innerHTML = h;
  }

  const cache = new WeakMap();
  const put = (el, k, v) => { let c = cache.get(el); if (!c) cache.set(el, (c = {})); if (c[k] !== v) { c[k] = v; el.style.setProperty(k, v); } };

  function draw(p, w, hgt) {
    const y = taxiY(p), x = taxiX(y);
    const dx = ((taxiX(y + 2) - taxiX(y - 2)) / 100) * w, dy = (4 / 100) * hgt;
    const angle = 180 - (Math.atan2(dx, dy) * 180) / Math.PI;
    const up = smooth(clamp((y - LIFT[0]) / (LIFT[1] - LIFT[0])));
    put(ground, 'transform', `translate3d(0, ${((-(y - JET_Y) / G) * 100).toFixed(3)}%, 0)`);
    const place = `translate3d(${x.toFixed(3)}vw, 0, 0)`;
    put(jet, 'transform', `${place} translate(-50%, -50%) rotate(${angle.toFixed(2)}deg) scale(${(1 + up * 0.32).toFixed(4)})`);
    const o = hgt * (0.05 + up * 0.16);
    put(shadow, 'transform', `${place} translate(-50%, -50%) translate(${(-o * 0.9).toFixed(1)}px, ${(o * 0.8).toFixed(1)}px) rotate(${angle.toFixed(2)}deg) scale(${(1 - up * 0.08).toFixed(4)})`);
    put(shadow, 'opacity', (0.62 * (1 - up * 0.85)).toFixed(3));
    put(shadow, 'filter', `blur(${(2 + up * 12).toFixed(1)}px)`);
    const active = Math.max(0, STATIONS.reduce((k, s) => (y >= s - 6 ? k + 1 : k), 0) - 1);
    items.forEach((li, i) => { li.classList.toggle('is-on', i === active || (!narrow && i < active)); li.classList.toggle('is-now', i === active); });
  }

  paint();
  if (reduce) { sec.classList.add('taxi--still'); draw(0.42, sec.clientWidth, window.innerHeight); items.forEach((li) => li.classList.add('is-on')); return; }

  let cur = -1, raf = 0, last = 0, active = false;
  const target = () => { const r = sec.getBoundingClientRect(); return clamp(-r.top / Math.max(1, r.height - stage.offsetHeight)); };
  function tick(now) {
    raf = 0;
    const dt = last ? Math.min(0.1, (now - last) / 1000) : 1 / 60; last = now;
    const t = target();
    cur = cur < 0 ? t : cur + (t - cur) * (1 - Math.exp(-dt / 0.09));
    if (Math.abs(t - cur) < 2e-5) cur = t;
    draw(cur, sec.clientWidth, stage.offsetHeight);
    if (cur !== t) raf = requestAnimationFrame(tick); else last = 0;
  }
  const wake = () => { if (active && !raf) raf = requestAnimationFrame(tick); };
  new IntersectionObserver(([e]) => { active = e.isIntersecting; wake(); }, { rootMargin: '50% 0px' }).observe(sec);
  addEventListener('scroll', wake, { passive: true });
  addEventListener('resize', wake);
  mq.addEventListener('change', () => { narrow = mq.matches; paint(); cur = -1; wake(); });
  draw(0, sec.clientWidth, stage.offsetHeight);
})();
