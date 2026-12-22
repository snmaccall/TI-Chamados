import { $, node, notify } from './ui.js';
import { AuthExpiredError, currentRole, currentUser } from './auth.js';

function noticeKey(item) {
  return `${item.id}:${item.type}:${item.version}`;
}

export function initNotifications({ api, refreshTickets, openDetail }) {
  let notifications = [];
  let knownOpenings = null;
  let alertAudio;
  let channel;
  const sharedAlerts = new Map();
  let recentlyUnreadKeys = new Set();
  let reading = null;
  const readError = $('#notices-error');

  // O navegador pode exigir uma interação antes de liberar o áudio.
  function enableAlertAudio() {
    if (currentRole !== 'admin' || alertAudio?.state === 'running') return;
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!AudioContext) return;
      alertAudio ??= new AudioContext();
      if (alertAudio.state !== 'running') alertAudio.resume().catch(() => {});
    } catch {
      // Os avisos visuais continuam disponíveis mesmo sem dispositivo de áudio.
    }
  }

  document.addEventListener('click', enableAlertAudio);
  document.addEventListener('keydown', enableAlertAudio);

  function playTicketChime() {
    if (alertAudio?.state !== 'running') return;
    const now = alertAudio.currentTime;
    for (const [frequency, delay] of [[523.25, 0], [659.25, 0.13]]) {
      const start = now + delay;
      const tone = alertAudio.createOscillator();
      const volume = alertAudio.createGain();
      tone.type = 'sine';
      tone.frequency.value = frequency;
      volume.gain.setValueAtTime(0, start);
      volume.gain.linearRampToValueAtTime(0.045, start + 0.018);
      volume.gain.exponentialRampToValueAtTime(0.0001, start + 0.55);
      tone.connect(volume).connect(alertAudio.destination);
      tone.start(start);
      tone.stop(start + 0.56);
    }
  }

  // As abas da mesma conta combinam qual delas toca, sem gravar avisos no navegador.
  function connectAlerts() {
    if (channel || !window.BroadcastChannel) return;
    try {
      channel = new window.BroadcastChannel('centro-avisos-' + currentUser);
    } catch {
      return;
    }
    channel.onmessage = ({ data }) => {
      if (!Array.isArray(data?.keys) || !Number.isFinite(data.rank)) return;
      for (const key of data.keys) {
        const entry = sharedAlerts.get(key);
        if (!entry || entry.rank < data.rank) {
          sharedAlerts.set(key, { rank: data.rank, time: Date.now() });
        }
      }
    };
  }

  function announce(keys) {
    if (!channel) return playTicketChime();
    const candidates = keys.filter(key => !sharedAlerts.has(key));
    if (!candidates.length) return;
    const rank = (document.hasFocus() ? 2 : 1) + Math.random();
    for (const key of candidates) sharedAlerts.set(key, { rank, time: Date.now() });
    channel.postMessage({ keys: candidates, rank });
    setTimeout(() => {
      if (candidates.some(key => sharedAlerts.get(key)?.rank === rank)) playTicketChime();
    }, 100);
  }

  function checkNewTickets() {
    if (currentRole !== 'admin') return;
    connectAlerts();
    for (const [key, entry] of sharedAlerts) {
      if (Date.now() - entry.time > 120000) sharedAlerts.delete(key);
    }
    const openings = notifications.filter(item => item.type === 'opened');
    // A primeira consulta da sessão estabelece a referência sem tocar avisos antigos.
    const fresh = openings.filter(item => knownOpenings && !item.read && !knownOpenings.has(noticeKey(item)));
    knownOpenings = new Set(openings.map(noticeKey));
    if (fresh.length && alertAudio?.state === 'running') announce(fresh.map(noticeKey));
  }

  function canRefreshInBackground() {
    return currentRole === 'admin' && alertAudio?.state === 'running';
  }

  function clear() {
    channel?.close();
    channel = null;
    sharedAlerts.clear();
    reading = null;
    readError.hidden = true;
    notifications = [];
    knownOpenings = null;
    recentlyUnreadKeys = new Set();
    renderNotifications();
  }

  function update(items) {
    notifications = items;
    renderNotifications();
    checkNewTickets();
  }

  function renderNotifications() {
    const visible = notifications;
    const unread = visible.filter(item => !item.read).length;
    const count = $('#notification-count');
    count.hidden = unread === 0;
    count.textContent = unread > 99 ? '99+' : String(unread);
    $('#notification-button').setAttribute('aria-label', `Notificações: ${unread} não lidas`);

    const list = $('#notifications-list');
    list.replaceChildren();
    if (!$('#notifications-dialog').open) return;
    if (!visible.length) {
      list.append(node('p', 'Nenhuma notificação por enquanto.', 'notification-empty'));
      return;
    }
    visible.forEach(item => {
      const isFresh = !item.read || recentlyUnreadKeys.has(noticeKey(item));
      const button = node(
        'button',
        '',
        isFresh ? 'notification-item unread' : 'notification-item'
      );
      button.type = 'button';
      const labels = { accepted: 'Chamado aceito', assigned: 'Atribuído a você', opened: 'Novo chamado' };
      const description = item.type === 'accepted'
        ? (item.assignee ? 'Responsável · ' + item.assignee + ' · ' : '') + item.title
        : item.requester + ' · ' + item.title;
      button.append(
        node('strong', labels[item.type] + ' ' + item.id),
        node('span', description)
      );
      button.addEventListener('click', () => {
        $('#notifications-dialog').close();
        if (!openDetail(item.id)) {
          notify('Este chamado não está mais disponível.');
        }
      });
      list.append(button);
    });
  }

  $('#notification-button').addEventListener('click', async () => {
    const dialog = $('#notifications-dialog');
    if (dialog.open || !currentUser) return;
    const pending = notifications.filter(item => !item.read)
      .map(({ id, type, version }) => ({ id, type, version }));
    recentlyUnreadKeys = new Set(pending.map(noticeKey));
    readError.hidden = true;
    dialog.showModal();
    renderNotifications();
    if (!pending.length) return;
    // A lista é uma cópia do que foi exibido. Avisos posteriores ficam pendentes.
    reading = pending;
    try {
      for (let offset = 0; offset < pending.length; offset += 100) {
        await api('/api/avisos/lidos', { items: pending.slice(offset, offset + 100) });
        if (reading !== pending) return;
      }
      await refreshTickets();
    } catch (error) {
      if (reading !== pending || error instanceof AuthExpiredError) return;
      readError.textContent = 'Não foi possível confirmar a leitura. Abra o sino de novo para tentar.';
      readError.hidden = false;
    } finally {
      if (reading === pending) reading = null;
    }
  });

  return { clear, update, enableAlertAudio, canRefreshInBackground };
}
