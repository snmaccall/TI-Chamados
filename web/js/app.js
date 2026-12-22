import { $, initUI, updateTodayLabel } from './ui.js';
import { AuthExpiredError, currentRole, currentUser, initAuth } from './auth.js';
import { initTickets } from './chamados.js';
import { initNotifications } from './notificacoes.js';
import { initAdmin } from './admin.js';

initUI();
const { api, restoreSession } = initAuth({ clearWorkspace, startWorkspace });
const tickets = initTickets({ api, refreshTickets });
const notifications = initNotifications({ api, refreshTickets, openDetail: tickets.openDetail });
const admin = initAdmin(api, refreshTickets);
let sync;

function clearWorkspace() {
  sync = { pending: null, repeat: false, noticeRevision: '' };
  $('#sync-warning').hidden = true;
  tickets.clear();
  notifications.clear();
  admin.clear();
}

function startWorkspace() {
  notifications.enableAlertAudio();
  tickets.setView('active');
}

function refreshTickets(afterWrite = true) {
  if (!currentUser) return;
  const state = sync;
  if (state.pending) {
    // Agrupa as mudanças de página, filtros e gravações feitas durante a consulta.
    if (afterWrite) state.repeat = true;
    return state.pending;
  }
  state.pending = loadTickets(state).finally(() => { state.pending = null; });
  return state.pending;
}

function currentPanel() {
  // Um aviso pode abrir a conversa mesmo enquanto a TI consulta o histórico.
  return admin.history.active() && !$('#detail-dialog').open ? admin.history : tickets;
}

async function loadTickets(state) {
  updateTodayLabel();
  do {
    state.repeat = false;
    const panel = currentPanel();
    const query = panel.query();
    const params = new URLSearchParams(query);
    if (state.noticeRevision) params.set('noticeRevision', state.noticeRevision);
    try {
      const result = await api('/api/chamados?' + params);
      if (state !== sync) return;
      if (currentUser !== result.nome || currentRole !== result.cargo) {
        location.reload();
        return;
      }
      if (result.notifications) notifications.update(result.notifications);
      state.noticeRevision = result.noticeRevision;
      if (panel !== currentPanel() || query !== panel.query()) continue;
      panel.update(result);
      $('#sync-warning').hidden = true;
    } catch (error) {
      if (error instanceof AuthExpiredError || state !== sync) return;
      if (panel !== currentPanel() || query !== panel.query()) continue;
      panel.failed();
      $('#sync-warning').hidden = false;
    }
  } while (state === sync && state.repeat);
}

setInterval(() => {
  if (!document.hidden || notifications.canRefreshInBackground()) refreshTickets(false);
}, 15000);
window.addEventListener('focus', () => refreshTickets(false));
window.addEventListener('online', () => refreshTickets(false));
$('#sync-retry').addEventListener('click', () => refreshTickets(false));

updateTodayLabel();
clearWorkspace();
restoreSession();

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
