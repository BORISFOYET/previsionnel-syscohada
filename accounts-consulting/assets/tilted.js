// Curved scrolling wall of images ("tilted grid"), ported from a React component to plain JS.
// One row of tiles streams right to left around the inside of a cylinder: flat in the centre,
// curving toward the viewer at the ends, fading out at the edges. Each tile is cut into vertical
// strips, each strip a facet of the cylinder; the whole tile moves with a single CSS animation.
(function () {
  const SLICES = 16;
  const CAMERA = 1.6;
  const MAX_WIDTH = 55;
  const arc = (bend) => (CAMERA - 1 + Math.cos(bend)) / (2 * CAMERA * Math.sin(bend));
  const deg = (rad) => (rad * 180) / Math.PI;
  const round = (n) => +n.toFixed(4);

  function measure(width, height, tile, aspect, gap, bend) {
    const h = Math.min((tile / 100) * height, ((MAX_WIDTH / 100) * width) / aspect);
    const radius = width * arc(bend);
    if (!(h > 0) || !(radius > 0)) return { columns: 2, sweep: 0, unit: 0, limit: 0 };
    const unit = deg(h / radius);
    const pitch = (aspect + gap / 100) * unit;
    const limit = deg(bend) + (aspect * unit) / 2;
    const columns = Math.min(60, Math.max(2, Math.ceil((2 * limit) / pitch)));
    const sweep = round((columns * pitch) / 2);
    return { columns, sweep, unit: round(unit), limit: round(Math.min(sweep, limit)) };
  }

  let count = 0;
  function init(root) {
    const images = JSON.parse(root.dataset.images || '[]');
    if (!images.length) return;
    const num = (k, d) => (root.dataset[k] !== undefined ? +root.dataset[k] : d);
    const speed = num('speed', 4), tileHeight = num('tile', 30), aspect = num('aspect', 16 / 9);
    const gap = num('gap', 6), axis = num('axis', 50), fade = num('fade', 12);
    const bend = (Math.min(85, Math.max(5, num('curve', 80))) * Math.PI) / 180;
    const id = ++count, orbit = `tgo${id}`, tileCls = `tgt${id}`;

    images.forEach((im) => { new Image().src = im.src; });

    const style = document.createElement('style');
    const band = document.createElement('div');
    band.className = 'tg-band';
    band.setAttribute('aria-hidden', 'true');
    const r = 100 * arc(bend);
    const radius = `${+r.toFixed(3)}cqw`;
    const mask = `linear-gradient(90deg,transparent,#000 ${fade}%,#000 ${100 - fade}%,transparent)`;
    Object.assign(band.style, { perspective: `${+(r * CAMERA).toFixed(3)}cqw`, perspectiveOrigin: `50% ${axis}%`, maskImage: mask, webkitMaskImage: mask });
    root.prepend(band);
    root.prepend(style);

    const u = (n) => `calc(${+n.toFixed(4)} * min(${tileHeight}cqh, ${+(MAX_WIDTH / aspect).toFixed(4)}cqw))`;
    const turn = (d) => `translateZ(${radius}) rotateY(${+d.toFixed(4)}deg) translateZ(-${radius})`;
    const share = aspect / SLICES;
    let layout = null;

    function render(L) {
      const { columns, sweep, unit, limit } = L;
      const hide = +(((sweep - limit) / (2 * sweep || 1)) * 100).toFixed(4);
      style.textContent =
        `@keyframes ${orbit}{from{transform:${turn(-sweep)}}to{transform:${turn(sweep)}}` +
        `0%,${hide}%,${100 - hide}%,100%{visibility:hidden}` +
        `${hide + 0.001}%,${100 - hide - 0.001}%{visibility:visible}}` +
        `@media(prefers-reduced-motion:reduce){.${tileCls}{animation-play-state:paused}}`;
      const duration = columns * speed;
      band.textContent = '';
      for (let t = 0; t < columns; t++) {
        const first = columns - 1 - t;
        const tile = document.createElement('div');
        tile.className = `tg-tile ${tileCls}`;
        Object.assign(tile.style, {
          left: `calc(50% - ${u(aspect / 2)})`, top: `calc(${axis}% - ${u(0.5)})`,
          width: u(aspect), height: u(1),
          animation: `${orbit} ${duration}s linear ${-t * speed}s infinite`,
        });
        const faces = [];
        for (let k = 0; k < SLICES; k++) {
          const s = document.createElement('div');
          s.className = 'tg-slice' + (k === 0 ? ' first' : '') + (k === SLICES - 1 ? ' last' : '');
          // Neighbouring strips overlap by 2px on each inner side so that the antialiased
          // edges of the 3D facets never let the page show through as a thin white line.
          const padL = k === 0 ? 0 : 2, padR = k === SLICES - 1 ? 0 : 2;
          Object.assign(s.style, {
            left: `calc(${u((aspect - share) / 2)} - ${padL}px)`,
            width: `calc(${u(share)} + ${padL + padR}px)`,
            height: u(1),
            transform: turn((aspect / 2 - (k + 0.5) * share) * unit),
          });
          const face = document.createElement('div');
          face.className = 'tg-face';
          Object.assign(face.style, { left: `calc(${u(-k * share)} + ${padL}px)`, width: u(aspect), height: u(1), fontSize: u(0.068) });
          face.innerHTML = '<img alt="" draggable="false"><span class="tg-label"></span>';
          s.appendChild(face);
          tile.appendChild(s);
          faces.push(face);
        }
        const show = (n) => {
          const im = images[n % images.length];
          faces.forEach((f) => {
            const img = f.firstChild;
            if (img.getAttribute('src') !== im.src) img.src = im.src;
            f.lastChild.textContent = im.label || '';
          });
        };
        show(first);
        tile.addEventListener('animationiteration', (e) => {
          const lap = Math.round(e.elapsedTime / duration);
          show(lap * columns + first);
        });
        band.appendChild(tile);
      }
      band.classList.add('ready');
    }

    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      const next = measure(width, height, tileHeight, aspect, gap, bend);
      if (layout && layout.columns === next.columns && layout.sweep === next.sweep && layout.unit === next.unit) return;
      layout = next;
      render(next);
    });
    ro.observe(root);
  }

  document.querySelectorAll('[data-tilted]').forEach(init);
})();
