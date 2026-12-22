import { $, confirmCancellation, node, notify, setMenuOpen, setNavActive } from './ui.js';
import { AuthExpiredError, currentDepartment, currentRole, currentUser } from './auth.js';
import { appendImages, initPicker, initViewer } from './anexos.js';
import { initAssignment } from './atribuicao.js';
import { initOlderPages } from './paginacao.js';

function statusClassFor(status) {
  if (status === 'Aberto') return 'aberto';
  if (status === 'Em andamento') return 'andamento';
  if (status === 'Cancelado') return 'cancelado';
  return 'concluido';
}

function renderChat(messages, initial, older = false) {
  const container = $('#chat-messages');
  if (!initial && !messages.length) return;
  const wasNearBottom =
    container.scrollHeight - container.scrollTop - container.clientHeight < 24;
  if (initial || container.dataset.empty === 'true') container.replaceChildren();
  container.dataset.empty = String(!messages.length);
  if (!messages.length) {
    container.append(node('p', 'Nenhuma mensagem registrada.', 'chat-empty'));
    return;
  }
  const rows = messages.map(message => {
    const item = node('div', '', 'chat-message');
    const header = node('div', '', 'chat-message-head');
    const when = new Date(message.createdAt).toLocaleString('pt-BR', {
      dateStyle: 'short',
      timeStyle: 'short'
    });
    header.append(node('strong', message.author), node('time', when));
    item.append(header);
    if (message.text) item.append(node('p', message.text));
    appendImages(item, message.attachments);
    return item;
  });

  if (older) {
    const height = container.scrollHeight;
    container.prepend(...rows);
    container.scrollTop += container.scrollHeight - height;
    return;
  }
  container.append(...rows);
  if (initial || wasNearBottom) container.scrollTop = container.scrollHeight;
}

export function initTickets({ api, refreshTickets }) {
  let page = 1;
  let revision = '';
  let searchTimer;
  let selectedId = '';
  let lastMessage = '0';
  let currentTicket = null;
  let detail = null; // Versão que estava na tela ao iniciar a edição.
  const dialog = $('#detail-dialog');
  const ticketDialog = $('#ticket-dialog');
  const ticketPicker = initPicker($('#ticket-picker'), ticketDialog);
  const chatPicker = initPicker($('#chat-picker'), dialog, $('#chat-message'));
  const attachments = $('#detail-attachments');
  const resetOlder = initOlderPages(api, 'active', $('#chat-more'), $('#chat-more-error'),
    ticket => renderChat(ticket.messages, false, true));
  initViewer();
  ticketDialog.addEventListener('close', () => {
    if (!ticketDialog.open) ticketPicker.clear();
  });
  const pageSize = $('#page-size');
  let view = 'active';
  const statusSelect = $('#detail-status');
  const saveStatus = $('#save-status');
  const conflict = node('span', '', 'field-hint');
  conflict.id = 'status-conflict';
  conflict.hidden = true;
  conflict.setAttribute('role', 'alert');
  $('#status-control').append(conflict);
  const assignment = initAssignment({
    api,
    getEdit: () => detail,
    async saved(edit, result) {
      if (detail === edit && !edit.stale) {
        currentTicket = { ...currentTicket, ...result };
        syncDetailDialog(currentTicket);
        $('#assignment-feedback').textContent = result.assignee
          ? 'Responsável atualizado.' : 'Atribuição removida.';
      }
      await refreshTickets();
    },
    async conflict() {
      showConflict(null);
      await refreshTickets();
    }
  });

  function setHistoryVisible(visible) {
    $('#nav-tickets').hidden = !visible;
    $('#collab-history-btn').hidden = !visible;
    $('#collab-history-hint').hidden = !visible;
  }

  function clear() {
    clearTimeout(searchTimer);
    setHistoryVisible(false);
    page = 1;
    revision = '';
    pageSize.value = '10';
    clearDetail();
    $('#search').value = '';
    $('#category-filter').value = '';
    $('#assignment-filter').value = '';
    $('#assignment-filter-wrap').hidden = true;
    $('#status-filter').value = '';
    for (const selector of [
      '#detail-id', '#detail-title', '#detail-status-badge', '#detail-assignee',
      '#detail-meta', '#detail-description', '#chat-messages', '#confirm-title', '#confirm-message'
    ]) {
      $(selector).textContent = '';
    }
    statusSelect.value = '';
    conflict.hidden = true;
    conflict.textContent = '';
    $('#workspace-content').hidden = false;
    $('#stats-title').hidden = true;
    $('#stats-panel').hidden = true;
    $('#collab-home').hidden = true;
    $('#tickets').hidden = true;
    $('#ticket-form').reset();
    ticketPicker.clear();
    $('#chat-form').reset();
    $('#ticket-list').replaceChildren();
    for (const selector of ['#total', '#open', '#progress', '#done', '#canceled', '#count']) {
      $(selector).textContent = '0';
    }
    $('#empty').hidden = true;
    $('#showing').textContent = 'Carregando chamados…';
    $('#page-current').textContent = '1 de 1';
    $('#page-prev').disabled = $('#page-next').disabled = true;
  }

  function query() {
    const params = new URLSearchParams({ view, page, pageSize: pageSize.value });
    if (currentRole === 'admin' && view === 'active' && $('#assignment-filter').value) {
      params.set('assignment', $('#assignment-filter').value);
    }
    const search = $('#search').value.trim();
    if (search) params.set('q', search);
    if ($('#status-filter').value) params.set('status', $('#status-filter').value);
    if ($('#category-filter').value) params.set('category', $('#category-filter').value);
    if (revision) params.set('listRevision', revision);
    if (selectedId && dialog.open) {
      params.set('detail', selectedId);
      if (currentTicket) params.set('after', lastMessage);
    }
    return params.toString();
  }

  function update(result) {
    if (result.hasTickets) setHistoryVisible(true);
    if (result.tickets) render(result);
    revision = result.listRevision;
    if (!dialog.open || !selectedId || !('detail' in result)) return;
    const ticket = result.detail;
    if (!ticket || ticket.id !== selectedId ||
        (currentRole !== 'admin' && ticket.owner !== currentUser)) {
      dialog.close();
      clearDetail();
      notify('Este chamado não está mais disponível.');
      return;
    }
    const initial = !currentTicket;
    if (!initial && ticket.version < currentTicket.version) return;
    currentTicket = ticket;
    $('#detail-loading').hidden = true;
    syncDetailDialog(ticket, { preserveSelect: !initial });
    const messages = ticket.messages || [];
    renderChat(messages, initial);
    if (initial || lastMessage === '0') resetOlder(ticket);
    if (messages.length) lastMessage = messages.at(-1).id;
    if (ticket.hasNewer && messages.length) refreshTickets();
    if (initial) {
      dialog.setAttribute('aria-labelledby', 'detail-title');
      attachments.hidden = !ticket.attachments?.length;
      appendImages(attachments, ticket.attachments);
    }
  }

  function failed() {
    if (!revision) $('#showing').textContent = 'Não foi possível atualizar a lista.';
    if (selectedId && !currentTicket) {
      dialog.close();
      clearDetail();
    }
  }

  function syncStatusFilter() {
    const wrap = $('#status-filter-wrap');
    const select = $('#status-filter');
    const isAdmin = currentRole === 'admin';
    const isHistory = view === 'history';

    wrap.hidden = false;
    const active = ['Aberto', 'Em andamento'];
    const archived = ['Concluído', 'Cancelado'];
    const statuses = isAdmin ? (isHistory ? archived : active) : [...active, ...archived];
    const options = [['', 'Todos os status'], ...statuses.map(status => [status, status])];
    const currentVal = select.value;
    select.replaceChildren();
    options.forEach(([value, label]) => {
      const opt = node('option', label);
      opt.value = value;
      select.append(opt);
    });
    select.value = options.some(([value]) => value === currentVal) ? currentVal : '';
  }

  function render({ tickets, stats, pagination }) {
    for (const key of ['total', 'open', 'progress', 'done', 'canceled']) {
      $('#' + key).textContent = String(stats[key]);
    }
    page = pagination.page;
    const { total, viewTotal, pages } = pagination;
    const start = (page - 1) * pagination.pageSize;
    $('#count').textContent = String(viewTotal);
    const unit = total === 1 ? 'chamado' : 'chamados';
    $('#showing').textContent = total
      ? `${start + 1}–${start + tickets.length} de ${total} ${unit}`
      : '0 chamados';
    $('#page-current').textContent = `${page} de ${pages}`;
    $('#page-prev').disabled = page <= 1;
    $('#page-next').disabled = page >= pages;
    $('#empty').hidden = tickets.length > 0;

    const list = $('#ticket-list');
    list.replaceChildren();
    for (const ticket of tickets) {
      const tr = document.createElement('tr');
      tr.className = 'ticket-row';
      tr.addEventListener('click', event => {
        if (event.target.closest('button, a, select, input')) return;
        openDetail(ticket.id);
      });

      const title = document.createElement('td');
      title.append(node('strong', ticket.title), node('small', ticket.id, 'ticket-id'));

      const requester = document.createElement('td');
      requester.append(node('strong', ticket.requester), node('small', ticket.department));

      const categoryCell = node('td', ticket.category);

      const priority = document.createElement('td');
      priority.append(node('span', ticket.priority, `priority ${ticket.priority.toLowerCase()}`));

      const statusCell = document.createElement('td');
      const statusWrap = node('div', '', 'status-cell-content');
      statusWrap.append(node('span', ticket.status, `badge ${statusClassFor(ticket.status)}`));
      if (ticket.assignee) {
        const label = ticket.status === 'Aberto' ? 'Atribuído a ' : 'Responsável · ';
        statusWrap.append(node('small', label + ticket.assignee, 'assignee-tag'));
      }
      statusCell.append(statusWrap);

      const createdAt = new Date(ticket.createdAt);
      const date = node(
        'td',
        `${createdAt.toLocaleDateString('pt-BR')} ${createdAt.toLocaleTimeString('pt-BR', {
          hour: '2-digit',
          minute: '2-digit'
        })}`,
        'tabular'
      );

      const action = document.createElement('td');
      [title, requester, categoryCell, priority, statusCell, date, action].forEach(
        (cell, index) => {
          cell.dataset.label = [
            'Chamado',
            'Solicitante',
            'Categoria',
            'Prioridade',
            'Status',
            'Data',
            'Ações'
          ][index];
        }
      );

      const viewButton = node('button', '↗', 'view');
      viewButton.type = 'button';
      viewButton.setAttribute('aria-label', `Ver chamado ${ticket.id}: ${ticket.title}`);
      viewButton.addEventListener('click', () => openDetail(ticket.id));
      action.append(viewButton);

      tr.append(title, requester, categoryCell, priority, statusCell, date, action);
      list.append(tr);
    }
  }

  function beginEdit(ticket) {
    detail = { id: ticket.id, status: ticket.status, version: ticket.version, assignee: ticket.assignee, stale: false };
    statusSelect.value = ticket.status;
    statusSelect.disabled = false;
    saveStatus.textContent = 'Salvar alteração';
    conflict.hidden = true;
    conflict.textContent = '';
  }

  function showConflict(ticket) {
    if (!detail) return;
    detail.stale = true;
    assignment.clear();
    $('#assignment-control').hidden = true;
    $('#status-control').hidden = saveStatus.hidden = false;
    statusSelect.disabled = true;
    saveStatus.textContent = 'Revisar status';
    $('#accept-ticket').hidden = true;
    $('#resolve-ticket').hidden = true;
    $('#cancel-ticket').hidden = true;
    const message = ticket
      ? 'O chamado mudou. Clique em “Revisar status” para conferir o responsável e o status atuais.'
      : 'O chamado mudou. Clique em “Revisar status” para buscar a versão atual.';
    conflict.hidden = false;
    if (conflict.textContent !== message) conflict.textContent = message;
  }

  function syncDetailDialog(ticket, { preserveSelect = false } = {}) {
    $('#detail-id').textContent = ticket.id;
    const badge = $('#detail-status-badge');
    badge.textContent = ticket.status;
    badge.className = `badge ${statusClassFor(ticket.status)}`;
    const assigneeBadge = $('#detail-assignee');
    const canceled = ticket.status === 'Cancelado';
    const canAssign = currentRole === 'admin' && !canceled && ticket.status !== 'Concluído';
    const reserved = ticket.status === 'Aberto' && ticket.assignee && ticket.assignee !== currentUser;
    assigneeBadge.hidden = !ticket.assignee || canAssign;
    assigneeBadge.textContent = ticket.assignee
      ? (ticket.status === 'Aberto' ? 'Atribuído a ' : 'Responsável · ') + ticket.assignee : '';
    $('#assignment-control').hidden = !canAssign;
    $('#assignment-current').textContent = ticket.assignee || 'Sem responsável';
    $('#assign-ticket').textContent = ticket.assignee ? 'Transferir chamado' : 'Atribuir técnico';
    $('#detail-title').textContent = ticket.title;
    $('#detail-meta').textContent = `${ticket.requester} · ${ticket.department} · ${ticket.category} · Prioridade ${ticket.priority.toLowerCase()}`;
    $('#detail-description').textContent = ticket.description;

    $('#status-control').hidden = canceled || currentRole !== 'admin' || Boolean(reserved);
    $('#save-status').hidden = canceled || currentRole !== 'admin' || Boolean(reserved);
    $('#accept-ticket').hidden = currentRole !== 'admin' || ticket.status !== 'Aberto' || Boolean(reserved);
    $('#resolve-ticket').hidden = currentRole !== 'admin' || ticket.status !== 'Em andamento';
    $('#cancel-ticket').hidden = !(canAssign || (ticket.owner === currentUser && ticket.status === 'Aberto'));
    $('#chat-form').hidden = canceled;
    const notice = $('#detail-cancellation');
    notice.hidden = !canceled;
    if (canceled) {
      const info = ticket.cancellation;
      const when = info ? new Date(info.createdAt).toLocaleString('pt-BR') : '';
      notice.textContent = (info ? `Cancelado por ${info.author} em ${when}.` : 'Chamado cancelado.') +
        (info?.reason ? '\nMotivo · ' + info.reason : '') + '\nDisponível apenas para consulta.';
      if ($('#confirm-dialog').open) $('#confirm-dialog').close();
      assignment.clear();
      chatPicker.clear();
      $('#chat-message').value = '';
      detail = null;
      return;
    }
    // A sincronização atualiza a ficha, mas nunca a versão de uma edição em curso.
    if (!preserveSelect || currentRole !== 'admin') {
      beginEdit(ticket);
    } else if (ticket.version !== detail.version || detail.stale) {
      showConflict(ticket.version !== detail.version ? ticket : null);
    }
  }

  function clearDetail() {
    resetOlder();
    if ($('#confirm-dialog').open) $('#confirm-dialog').close();
    $('#detail-cancellation').textContent = '';
    assignment.clear();
    $('#assignment-control').hidden = true;
    $('#assignment-current').textContent = $('#assignment-feedback').textContent = '';
    selectedId = '';
    currentTicket = detail = null;
    lastMessage = '0';
    $('#chat-messages').replaceChildren();
    if ($('#image-dialog').open) $('#image-dialog').close();
    attachments.replaceChildren();
    attachments.hidden = true;
    chatPicker.clear();
    $('#chat-message').value = '';
  }

  dialog.addEventListener('close', () => {
    if (!dialog.open) clearDetail();
  });

  function openDetail(id) {
    if (!currentUser) return false;
    clearDetail();
    selectedId = id;
    $('#detail-loading').hidden = false;
    dialog.setAttribute('aria-labelledby', 'detail-loading');
    if (!dialog.open) dialog.showModal();
    refreshTickets();
    return true;
  }

  $('#chat-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!detail) return;
    const id = detail.id;
    const form = event.currentTarget;
    const button = event.submitter || form.querySelector('button[type="submit"]');
    if (button.disabled) return;
    button.disabled = true;
    chatPicker.setBusy(true);
    $('#chat-message').readOnly = true;
    try {
      await api('/api/mensagens', chatPicker.body({ id, text: $('#chat-message').value }));
      if (selectedId !== id) return;
      chatPicker.clear();
      $('#chat-message').value = '';
      await refreshTickets();
      const chatContainer = $('#chat-messages');
      chatContainer.scrollTop = chatContainer.scrollHeight;
    } catch (error) {
      if (selectedId === id && !(error instanceof AuthExpiredError)) chatPicker.error(error.message);
    } finally {
      $('#chat-message').readOnly = false;
      chatPicker.setBusy(false);
      button.disabled = false;
    }
  });

  document.querySelectorAll('[data-new]').forEach(button =>
    button.addEventListener('click', () => {
      const dialog = $('#ticket-dialog');
      const requester = dialog.querySelector('input[name="requester"]');
      const department = dialog.querySelector('input[name="department"]');
      if (!requester.value) requester.value = currentUser;
      if (!department.value) department.value = currentDepartment;
      if (!dialog.open) dialog.showModal();
      dialog.querySelector('input[name="title"]').focus();
    })
  );

  $('#ticket-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = event.submitter || form.querySelector('button[type="submit"]');
    if (button.disabled) return;
    button.disabled = true;
    ticketPicker.setBusy(true);
    try {
      const data = Object.fromEntries(new FormData(form));
      const result = await api('/api/chamados', ticketPicker.body(data));
      setHistoryVisible(true);
      ticketPicker.clear();
      form.reset();
      $('#ticket-dialog').close();
      await refreshTickets();
      notify(`Chamado ${result.id} aberto com sucesso!`);
    } catch (error) {
      if (!(error instanceof AuthExpiredError)) ticketPicker.error(error.message);
    } finally {
      ticketPicker.setBusy(false);
      button.disabled = false;
    }
  });

  const statusButtons = ['#save-status', '#accept-ticket', '#resolve-ticket', '#assign-ticket'];
  async function changeStatus(status) {
    const edit = detail;
    if (!edit || edit.stale || saveStatus.disabled) return;
    statusButtons.forEach(selector => {
      $(selector).disabled = true;
    });
    try {
      await api('/api/status', { id: edit.id, status, previous: edit.status, version: edit.version });
      if (detail === edit) {
        $('#detail-dialog').close();
        detail = null;
      }
      notify('Status atualizado.');
      await refreshTickets();
    } catch (error) {
      if (!(error instanceof AuthExpiredError)) {
        if (error.status === 409 && detail === edit) showConflict(null);
        else notify(error.message);
        await refreshTickets();
      }
    } finally {
      statusButtons.forEach(selector => {
        $(selector).disabled = false;
      });
    }
  }

  saveStatus.addEventListener('click', async () => {
    if (!detail?.stale) return changeStatus(statusSelect.value);
    const edit = detail;
    let ticket = currentTicket;
    if (ticket?.version === edit.version) {
      await refreshTickets();
      if (detail !== edit) return;
      ticket = currentTicket;
    }
    if (!ticket || ticket.version === edit.version) return;
    beginEdit(ticket);
    syncDetailDialog(ticket, { preserveSelect: true });
    statusSelect.focus();
  });
  $('#accept-ticket').addEventListener('click', () => changeStatus('Em andamento'));
  $('#resolve-ticket').addEventListener('click', () => changeStatus('Concluído'));

  $('#cancel-ticket').addEventListener('click', async event => {
    const button = event.currentTarget || $('#cancel-ticket');
    const ticket = currentTicket;
    if (!ticket || !detail || detail.stale || button.disabled || button.hidden) return;
    const reason = await confirmCancellation(
      `Cancelar ${ticket.id}?`,
      'O cancelamento é definitivo. O chamado, a conversa e os anexos ficarão disponíveis no histórico para consulta.'
    );
    if (reason === null || detail?.id !== ticket.id) return;
    if (detail.stale || detail.version !== ticket.version) {
      notify('O chamado mudou. Confira os dados antes de cancelar.');
      return;
    }

    button.disabled = true;
    try {
      await api('/api/chamados/cancelar', { id: ticket.id, version: ticket.version, reason });
      if (detail?.id === ticket.id) {
        $('#detail-dialog').close();
        detail = null;
      }
      notify(`Chamado ${ticket.id} cancelado.`);
      await refreshTickets();
    } catch (error) {
      if (!(error instanceof AuthExpiredError)) {
        notify(error.message);
        await refreshTickets();
      }
    } finally {
      button.disabled = false;
    }
  });

  function preparePage(next) {
    clearTimeout(searchTimer);
    page = Math.max(1, next);
    revision = '';
    $('#page-prev').disabled = $('#page-next').disabled = true;
    $('#showing').textContent = 'Carregando chamados…';
  }

  function requestPage(next = 1) {
    preparePage(next);
    return refreshTickets();
  }

  $('#search').addEventListener('input', () => {
    preparePage(1);
    searchTimer = setTimeout(() => refreshTickets(), 300);
  });
  for (const select of [$('#status-filter'), $('#category-filter'), $('#assignment-filter'), pageSize]) {
    select.addEventListener('change', () => requestPage());
  }
  async function turnPage(step) {
    await requestPage(page + step);
    if (revision) $('#tickets').scrollIntoView({ block: 'start' });
  }
  $('#page-prev').addEventListener('click', () => turnPage(-1));
  $('#page-next').addEventListener('click', () => turnPage(1));

  function updateWorkspaceVisibility() {
    const isAdmin = currentRole === 'admin';
    const isHistory = view === 'history';
    if (isAdmin) setHistoryVisible(true);
    $('#stats-title').hidden = !isAdmin || isHistory;
    $('#stats-panel').hidden = !isAdmin || isHistory;
    $('#collab-home').hidden = isAdmin || isHistory;
    $('#tickets').hidden = !isAdmin && !isHistory;
    $('#search').placeholder = isAdmin
      ? 'Buscar por título, nome, técnico ou protocolo...'
      : 'Buscar por título ou protocolo...';
  }

  function setView(next) {
    if (view !== next) {
      $('#ticket-list').replaceChildren();
      $('#count').textContent = '…';
      $('#page-current').textContent = '…';
      $('#empty').hidden = true;
    }
    view = next;
    $('#workspace-content').hidden = false;
    $('#admin-page').hidden = true;
    setNavActive(view === 'history' ? '#nav-tickets' : '#nav-overview');
    setMenuOpen(false);
    updateWorkspaceVisibility();
    syncStatusFilter();
    $('#tickets-title').textContent = view === 'history' ? 'Histórico de chamados' : 'Chamados ativos';
    $('#tickets-description').textContent =
      view === 'history'
        ? currentRole === 'admin'
          ? 'Consulte os chamados concluídos e cancelados.'
          : 'Consulte e acompanhe seus chamados.'
        : 'Gerencie e acompanhe suas solicitações.';
    $('#status-filter').value = '';
    $('#assignment-filter-wrap').hidden = currentRole !== 'admin' || view !== 'active';
    $('#assignment-filter').value = '';
    requestPage();
    if (view === 'history') $('#tickets').scrollIntoView({ behavior: 'smooth' });
    else window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  $('#nav-tickets').addEventListener('click', () => setView('history'));
  $('#nav-overview').addEventListener('click', () => setView('active'));
  $('#collab-history-btn').addEventListener('click', () => setView('history'));

  return { clear, query, update, failed, setView, openDetail };
}
