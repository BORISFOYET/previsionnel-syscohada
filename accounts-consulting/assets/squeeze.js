// "Squeeze" carousel for the home services: one open panel, the rest squeezed into slats.
// Vanilla port of a React component (carousel-squeeze). Respects reduced motion.
(function () {
  var SHARES = [-0.06, 0.61, 0.3, 0.15];
  var STRETCHED = [0, 0.71, 0.4, 0.25];
  var SQUEEZED = [-0.12, 0.59, 0.28, 0.13];
  var MIN_WIDTH = 860;

  function init(root) {
    var section = root.parentNode;
    var items = Array.prototype.slice.call(root.querySelectorAll('.sq-data li')).map(function (li) {
      return { img: li.getAttribute('data-img'), title: li.getAttribute('data-title') };
    });
    var count = items.length;
    if (count < 2) return;
    var strip = root.querySelector('.sq-strip');
    var copies = Array.prototype.slice.call(root.querySelectorAll('.sq-copy'));
    var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var ms = reduced ? 0 : 1000;
    root.style.setProperty('--sq-ms', ms + 'ms');

    var slats = Math.max(1, Math.min(3, count - 4));
    var visible = 4 + slats;
    root.style.setProperty('--sq-slats', slats);
    var wrap = function (i) { return ((i % count) + count) % count; };
    var seed = 0;
    var cards = [];
    for (var p = 0; p < visible; p++) cards.push({ key: seed++, slide: wrap(p) });
    var column = 0, slid = 0, still = false, hover = -1, forward = true;
    var timers = [];
    var nodes = {};

    function make(card) {
      var it = items[card.slide];
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'sq-card';
      b.setAttribute('role', 'tab');
      b.setAttribute('aria-label', it.title);
      b.innerHTML = '<img src="' + it.img + '" alt="" draggable="false" loading="lazy"><span class="sq-over" aria-hidden="true"></span>';
      b.querySelector('.sq-over').textContent = it.title;
      b.addEventListener('mousemove', function () { var c = +b.dataset.col; if (hover !== c) { hover = c; render(); } });
      b.addEventListener('click', function () { var c = +b.dataset.col; if (c > 0) step(c); });
      return b;
    }

    function shareOf(col) {
      if (hover < 0 || hover > 3 || reduced) return SHARES[col];
      return hover === col ? STRETCHED[col] : SQUEEZED[col];
    }
    function widthOf(col) {
      if (col < 0 || col > 3) return 'var(--sq-slat)';
      if (col === 0) return 'calc(var(--sq-hero) + var(--sq-room) * ' + shareOf(0) + ')';
      return 'calc(var(--sq-room) * ' + shareOf(col) + ')';
    }

    function render() {
      var keep = {};
      cards.forEach(function (card, place) {
        var n = nodes[card.key] || (nodes[card.key] = make(card));
        keep[card.key] = true;
        var col = place + column;
        n.dataset.col = col;
        var w = widthOf(col);
        n.style.width = w;
        n.style.marginLeft = place === 0 ? '0px' : col < 4 ? 'var(--sq-gap)' : 'var(--sq-slat-gap)';
        n.style.borderRadius = 'min(var(--sq-radius), calc(' + w + ' / 2))';
        n.style.transitionDuration = still ? '0s' : 'var(--sq-ms)';
        n.setAttribute('aria-selected', col === 0 ? 'true' : 'false');
        n.tabIndex = col === 0 ? 0 : -1;
        n.classList.toggle('is-open', col === 0);
        if (strip.children[place] !== n) strip.insertBefore(n, strip.children[place] || null);
      });
      Object.keys(nodes).forEach(function (k) { if (!keep[k]) { nodes[k].remove(); delete nodes[k]; } });
      strip.style.transition = still ? 'none' : 'transform var(--sq-ms) var(--sq-ease)';
      strip.style.transform = 'translateX(calc(' + slid + ' * (var(--sq-slat) + var(--sq-gap))))';
      var open = cards[-column] ? cards[-column].slide : 0;
      copies.forEach(function (c, i) {
        var on = i === open;
        c.classList.toggle('is-on', on);
        c.setAttribute('aria-hidden', on ? 'false' : 'true');
        var a = c.querySelector('a'); if (a) a.tabIndex = on ? 0 : -1;
      });
    }

    function reflowThen(fn) { void strip.offsetWidth; fn(); }

    function settle() {
      cards = forward ? cards.slice(-visible) : cards.slice(0, visible);
      column = 0; slid = 0; still = true; render();
      reflowThen(function () { still = false; render(); });
    }

    function step(by) {
      if (!by) return;
      timers.forEach(clearTimeout); timers = [];
      forward = by > 0;
      if (by > 0) {
        for (var k = 0; k < by; k++) cards.push({ key: seed++, slide: wrap(cards[cards.length - 1].slide + 1) });
        column -= by; slid -= by; render();
      } else {
        var add = [];
        for (var j = 0; j < -by; j++) add.push({ key: seed++, slide: wrap(cards[0].slide - (-by - j)) });
        cards = add.concat(cards);
        slid += by; still = true; render();
        reflowThen(function () { still = false; slid = 0; render(); });
      }
      timers.push(setTimeout(settle, ms + 20));
    }

    root.querySelector('.sq-prev').addEventListener('click', function () { step(-1); });
    root.querySelector('.sq-next').addEventListener('click', function () { step(1); });
    strip.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
      if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
    });
    root.addEventListener('mouseleave', function () { if (hover !== -1) { hover = -1; render(); } });

    function mode() { var cs = getComputedStyle(section); var w = section.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight); section.classList.toggle('sq-on', w >= MIN_WIDTH); }
    mode(); window.addEventListener('resize', mode);
    still = true; render(); reflowThen(function () { still = false; render(); });
  }

  document.querySelectorAll('[data-squeeze]').forEach(init);
})();
