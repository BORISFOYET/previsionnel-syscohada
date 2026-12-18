// Mega menus, mobile menu and contact form.
(function () {
  const header = document.querySelector('.site-header');
  const btns = document.querySelectorAll('.nav-btn');
  const closeAll = (except) => btns.forEach((b) => {
    if (b === except) return;
    b.setAttribute('aria-expanded', 'false');
    document.getElementById(b.getAttribute('aria-controls')).classList.remove('open');
  });
  let hoverTimer;
  const canHover = window.matchMedia('(hover: hover)').matches;
  btns.forEach((b) => {
    const panel = document.getElementById(b.getAttribute('aria-controls'));
    const open = () => { closeAll(b); b.setAttribute('aria-expanded', 'true'); panel.classList.add('open'); };
    const close = () => { b.setAttribute('aria-expanded', 'false'); panel.classList.remove('open'); };
    b.addEventListener('click', () => (b.getAttribute('aria-expanded') === 'true' ? close() : open()));
    if (canHover) {
      const li = b.parentElement;
      li.addEventListener('mouseenter', () => { clearTimeout(hoverTimer); hoverTimer = setTimeout(open, 120); });
      li.addEventListener('mouseleave', () => { clearTimeout(hoverTimer); hoverTimer = setTimeout(close, 180); });
    }
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeAll(); });
  document.addEventListener('click', (e) => { if (!header.contains(e.target)) closeAll(); });

  const burger = document.querySelector('.burger');
  const mnav = document.getElementById('mobile-nav');
  burger.addEventListener('click', () => {
    const on = burger.getAttribute('aria-expanded') !== 'true';
    burger.setAttribute('aria-expanded', String(on));
    mnav.hidden = !on;
    document.body.style.overflow = on ? 'hidden' : '';
  });

  const form = document.getElementById('contact-form');
  if (!form) return;
  const status = form.querySelector('.form-status');
  const btn = form.querySelector('button[type="submit"]');
  const pre = new URLSearchParams(location.search).get('service');
  if (pre && form.service) form.service.value = pre;
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    status.className = 'form-status'; status.textContent = '';
    let ok = true;
    form.querySelectorAll('[required]').forEach((el) => {
      const bad = el.type === 'checkbox' ? !el.checked : !el.value.trim() || (el.type === 'email' && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(el.value));
      el.classList.toggle('invalid', bad);
      if (bad) ok = false;
    });
    if (!ok) { form.querySelector('.invalid').focus(); return; }
    if (form._honey.value) return;
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = form.dataset.sending;
    try {
      const data = Object.fromEntries(new FormData(form).entries());
      data._replyto = data.email;
      const ctl = new AbortController(); const timer = setTimeout(() => ctl.abort(), 20000);
      const res = await fetch(form.action, { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(data), signal: ctl.signal }).finally(() => clearTimeout(timer));
      const json = await res.json().catch(() => ({}));
      if (!res.ok || json.success === 'false' || json.success === false) throw new Error(json.message || res.status);
      form.reset();
      status.classList.add('ok'); status.textContent = form.dataset.ok;
    } catch (err) {
      status.classList.add('err');
      status.innerHTML = `${form.dataset.error} <a href="mailto:${form.dataset.email}">${form.dataset.email}</a>.`;
    } finally {
      btn.disabled = false; btn.textContent = label;
    }
  });
})();
