export const $ = selector => document.querySelector(selector);

const sidebar = $('#sidebar');
const sidebarBackdrop = $('#sidebar-backdrop');
const menuToggle = $('#menu-toggle');
const profileMenu = $('#profile-menu');

export function setMenuOpen(open) {
  sidebar?.classList.toggle('open', open);
  if (sidebarBackdrop) sidebarBackdrop.hidden = !open;
  menuToggle?.setAttribute('aria-expanded', String(open));
}

export function setNavActive(activeId) {
  ['#nav-overview', '#nav-tickets', '#nav-admin'].forEach(selector => {
    const btn = $(selector);
    if (!btn) return;
    const isCurrent = selector === activeId;
    btn.classList.toggle('active', isCurrent);
    if (isCurrent) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });
}

export function updateTodayLabel() {
  const now = new Date();
  const todayEl = $('#today');
  if (todayEl) {
    todayEl.textContent = new Intl.DateTimeFormat('pt-BR', {
      day: 'numeric',
      month: 'long',
      year: 'numeric'
    }).format(now);
  }
  const yearEl = $('#copyright-year');
  if (yearEl) yearEl.textContent = String(now.getFullYear());
}

export function node(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

export function notify(message) {
  const toast = $('#toast');
  toast.textContent = message;
  toast.classList.add('show');
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => toast.classList.remove('show'), 3200);
}

export function confirmCancellation(title, message) {
  return new Promise(resolve => {
    const dialog = $('#confirm-dialog');
    $('#confirm-title').textContent = title;
    $('#confirm-message').textContent = message;
    const reason = $('#cancel-reason');
    reason.value = '';

    const acceptBtn = $('#confirm-accept');
    const cancelBtn = $('#confirm-cancel');
    const closeBtn = $('#confirm-close');

    const finish = value => {
      acceptBtn.removeEventListener('click', onAccept);
      cancelBtn.removeEventListener('click', onCancel);
      closeBtn.removeEventListener('click', onCancel);
      dialog.removeEventListener('cancel', onCancel);
      dialog.removeEventListener('close', onClose);
      if (dialog.open) dialog.close();
      reason.value = '';
      resolve(value);
    };
    const onAccept = () => finish(reason.value.trim());
    const onCancel = () => finish(null);
    const onClose = () => { if (!dialog.open) finish(null); };

    acceptBtn.addEventListener('click', onAccept);
    cancelBtn.addEventListener('click', onCancel);
    closeBtn.addEventListener('click', onCancel);
    dialog.addEventListener('cancel', onCancel);
    dialog.addEventListener('close', onClose);
    dialog.showModal();
    reason.focus();
  });
}

export function initUI() {
  menuToggle?.addEventListener('click', () => setMenuOpen(!sidebar.classList.contains('open')));
  $('#sidebar-close')?.addEventListener('click', () => setMenuOpen(false));
  sidebarBackdrop?.addEventListener('click', () => setMenuOpen(false));

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      setMenuOpen(false);
      if (profileMenu) profileMenu.open = false;
    }
  });

  document.addEventListener('click', event => {
    if (profileMenu?.open && !profileMenu.contains(event.target)) {
      profileMenu.open = false;
    }
  });

  document.querySelectorAll('[data-close]').forEach(button =>
    button.addEventListener('click', () => button.closest('dialog')?.close())
  );

  document.querySelectorAll('dialog').forEach(dialog => {
    dialog.addEventListener('click', event => {
      if (event.target === dialog) dialog.close();
    });
  });

  const themeButtons = ['#theme-toggle']
    .map(selector => $(selector))
    .filter(Boolean);
  function setTheme(dark) {
    document.documentElement.classList.toggle('dark', dark);
    themeButtons.forEach(button => {
      button.setAttribute('aria-pressed', String(dark));
      button.setAttribute('aria-label', dark ? 'Ativar tema claro' : 'Ativar tema escuro');
      const icon = node('span', dark ? '☀' : '☾', 'theme-icon');
      icon.setAttribute('aria-hidden', 'true');
      const label = node('span', dark ? 'Modo claro' : 'Modo escuro', 'theme-label');
      button.replaceChildren(icon, label);
    });
    const navy = getComputedStyle(document.documentElement).getPropertyValue('--navy').trim();
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', navy);
    try {
      localStorage.setItem('centralti-theme', dark ? 'dark' : 'light');
    } catch {
      // Ignora indisponibilidade de localStorage.
    }
  }
  try {
    setTheme(localStorage.getItem('centralti-theme') === 'dark');
  } catch {
    setTheme(false);
  }
  themeButtons.forEach(button =>
    button.addEventListener('click', () =>
      setTheme(!document.documentElement.classList.contains('dark'))
    )
  );
}
