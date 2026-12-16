// Scroll animations: reveal, counters, parallax, "Our approach" steps. Respects reduced motion.
(function () {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const io = 'IntersectionObserver' in window;
  const sel = '.page-head .wrap > *, .sec-head, .card, .steps li, .value, .member, .prose > *, .side-box, .ind-list li, .cta-in > *, .hero-text > *, .contact-form, .team-grid';
  document.querySelectorAll(sel).forEach((el) => {
    if (el.closest('.mega, .mobile-nav') || el.hasAttribute('data-rv')) return;
    el.setAttribute('data-rv', '');
    const sibs = Array.prototype.filter.call(el.parentElement.children, (c) => c.matches(sel));
    el.style.setProperty('--d', `${Math.min(sibs.indexOf(el), 6) * 90}ms`);
  });
  const items = document.querySelectorAll('[data-rv]');
  if (reduce || !io) { items.forEach((el) => el.classList.add('in')); }
  else {
    const ob = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('in'); ob.unobserve(e.target); } }), { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
    items.forEach((el) => ob.observe(el));
  }

  // Counters: animate real figures such as "15+" or "17".
  const counters = document.querySelectorAll('[data-count]');
  const run = (el) => {
    const m = el.dataset.count.match(/^(\D*)(\d+)(.*)$/);
    if (!m || reduce) return;
    const end = +m[2], t0 = performance.now(), dur = 1600;
    const step = (now) => { const p = Math.min((now - t0) / dur, 1); el.textContent = m[1] + Math.round(end * (1 - Math.pow(1 - p, 3))) + m[3]; if (p < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  };
  if (io) {
    const oc = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { run(e.target); oc.unobserve(e.target); } }), { threshold: 0.6 });
    counters.forEach((el) => { const m = el.dataset.count.match(/^(\D*)(\d+)(.*)$/); if (m && !reduce) el.textContent = m[1] + '0' + m[3]; oc.observe(el); });
  }

  // Parallax: pictures move a little slower than the page.
  const par = Array.prototype.slice.call(document.querySelectorAll('[data-parallax]'));
  if (par.length && !reduce) {
    let ticking = false;
    const update = () => {
      const vh = window.innerHeight;
      par.forEach((el) => {
        const box = el.parentElement.getBoundingClientRect();
        if (box.bottom < -100 || box.top > vh + 100) return;
        const f = parseFloat(el.dataset.parallax) || 0.15;
        const lim = box.height * 0.12;
        const y = Math.max(-lim, Math.min(lim, (vh / 2 - (box.top + box.height / 2)) * f));
        el.style.transform = `translate3d(0, ${y.toFixed(1)}px, 0)`;
      });
      ticking = false;
    };
    const onScroll = () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } };
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    update();
  }

  // Our approach: the sticky picture follows the step in view.
  const steps = document.querySelectorAll('.method-steps li');
  if (steps.length && io) {
    const imgs = document.querySelectorAll('.method-media img');
    const om = new IntersectionObserver((es) => es.forEach((e) => {
      if (!e.isIntersecting) return;
      const n = e.target.dataset.step;
      steps.forEach((s) => s.classList.toggle('on', s.dataset.step === n));
      imgs.forEach((i) => i.classList.toggle('on', i.dataset.step === n));
    }), { rootMargin: '-45% 0px -45% 0px' });
    steps.forEach((s) => om.observe(s));
  }
})();
