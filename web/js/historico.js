import { $, node } from './ui.js';
import { currentRole } from './auth.js';
import { initOlderPages } from './paginacao.js';

const formatDate = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'medium' });

function withImages(label, count) {
  return count ? `${label} · ${count} ${count === 1 ? 'imagem' : 'imagens'}` : label;
}

function describeChange({ previous, status, previousAssignee, assignee }) {
  if (previous === status) {
    if (!assignee) return 'Atribuição removida';
    return previousAssignee ? 'Chamado transferido' : 'Técnico atribuído';
  }
  if (previous === 'Concluído') return 'Chamado reaberto';
  if (status === 'Cancelado') return 'Chamado cancelado';
  if (status === 'Concluído') return 'Chamado concluído';
  if (status === 'Em andamento') return 'Atendimento aceito';
  return 'Chamado devolvido à fila';
}

function eventRow(event) {
  const row = node('li', '', 'history-event');
  const heading = node('div', '', 'history-heading');
  const time = node('time', formatDate.format(new Date(event.createdAt)));
  time.dateTime = event.createdAt;
  let label;
  if (event.key === 'opening') label = withImages('Chamado aberto', event.attachmentCount);
  else if (event.key.startsWith('m:')) label = withImages('Mensagem enviada', event.attachmentCount);
  else label = describeChange(event);
  heading.append(node('strong', label), time);
  row.append(heading, node('span', event.author || 'Autor não registrado'));
  if (event.previous && event.previous === event.status) {
    const transition = node('div', '', 'history-transition');
    transition.append(node('span', event.previousAssignee || 'Sem responsável'),
      node('span', '→'), node('span', event.assignee || 'Sem responsável'));
    row.append(transition);
  } else if (event.previous) {
    const transition = node('div', '', 'history-transition');
    transition.append(node('span', event.previous), node('span', '→'), node('span', event.status));
    row.append(transition);
    if (event.assignee && event.assignee !== event.author) {
      row.append(node('span', 'Responsável pelo atendimento · ' + event.assignee));
    }
  }
  if (event.reason) row.append(node('span', 'Motivo · ' + event.reason));
  return row;
}

export function initHistory(refreshTickets, api) {
  const browser = $('#history-browser');
  const results = $('#history-tickets');
  const search = $('#history-search');
  const panel = $('#ticket-history');
  const title = $('#history-title');
  const meta = $('#history-meta');
  const error = $('#history-error');
  let page = 1;
  let revision = '';
  let selectedId = '';
  let lastMessage = '0';
  let searchTimer;
  const list = $('#history-events');
  const partial = $('#history-partial');
  let newestKey = '';
  const resetOlder = initOlderPages(api, 'events', $('#history-more'), $('#history-more-error'),
    ticket => list.append(...ticket.events.map(eventRow)));

  function active() {
    return currentRole === 'admin' && !$('#admin-page').hidden && !$('#panel-history').hidden;
  }

  function clearDetail() {
    selectedId = '';
    lastMessage = '0';
    panel.hidden = true;
    browser.hidden = false;
    title.textContent = meta.textContent = '';
    error.hidden = true;
    newestKey = '';
    resetOlder();
    list.replaceChildren();
    partial.hidden = true;
  }

  function clear() {
    clearTimeout(searchTimer);
    clearDetail();
    page = 1;
    revision = search.value = '';
    results.replaceChildren();
    $('#history-results').textContent = $('#history-page').textContent = '';
    $('#history-prev').disabled = $('#history-next').disabled = true;
  }

  function query() {
    const params = new URLSearchParams({ view: 'events', page });
    if (search.value.trim()) params.set('q', search.value.trim());
    if (revision) params.set('listRevision', revision);
    if (selectedId) {
      params.set('detail', selectedId);
      if (newestKey) params.set('after', lastMessage);
    }
    return params.toString();
  }

  function load() {
    clearTimeout(searchTimer);
    if (!active()) return;
    if (!revision) $('#history-results').textContent = 'Carregando chamados…';
    return refreshTickets();
  }

  function showPage(next) {
    page = next;
    revision = '';
    $('#history-prev').disabled = $('#history-next').disabled = true;
    return load();
  }

  function selectTicket(ticket) {
    clearDetail();
    selectedId = ticket.id;
    browser.hidden = true;
    panel.hidden = false;
    title.textContent = ticket.id + ' · ' + ticket.title;
    meta.textContent = 'Carregando eventos…';
    title.focus();
    return load();
  }

  function renderTickets(tickets, pagination) {
    page = pagination.page;
    results.replaceChildren();
    for (const ticket of tickets) {
      const button = node('button', '', 'history-ticket');
      button.type = 'button';
      const subject = node('span');
      subject.append(node('strong', ticket.title), node('small', ticket.requester));
      const arrow = node('span', '›', 'history-arrow');
      arrow.setAttribute('aria-hidden', 'true');
      button.append(node('span', ticket.id, 'ticket-id'), subject, node('span', ticket.status), arrow);
      button.addEventListener('click', () => selectTicket(ticket));
      results.append(button);
    }
    const start = (page - 1) * pagination.pageSize;
    $('#history-results').textContent = tickets.length
      ? `${start + 1}–${start + tickets.length} de ${pagination.total} ${pagination.total === 1 ? 'chamado' : 'chamados'}`
      : 'Nenhum chamado encontrado.';
    $('#history-page').textContent = `${page} de ${pagination.pages}`;
    $('#history-prev').disabled = page === 1;
    $('#history-next').disabled = page === pagination.pages;
  }

  function update(result) {
    error.hidden = true;
    if (result.tickets) renderTickets(result.tickets, result.pagination);
    revision = result.listRevision;
    if (!selectedId || !('detail' in result)) return;
    const ticket = result.detail;
    if (!ticket || ticket.id !== selectedId) {
      clearDetail();
      error.textContent = 'Este chamado não está mais disponível.';
      error.hidden = false;
      return;
    }
    // Uma atualização sobreposta preserva todas as páginas já consultadas.
    const overlap = ticket.events.findIndex(event => event.key === newestKey);
    if (overlap < 0) {
      list.replaceChildren(...ticket.events.map(eventRow));
      resetOlder(ticket);
    } else if (overlap > 0) {
      list.prepend(...ticket.events.slice(0, overlap).map(eventRow));
    }
    newestKey = ticket.events[0].key;
    lastMessage = ticket.lastMessage;
    partial.hidden = !ticket.historyPartial;
    const count = ticket.eventCount;
    meta.textContent = `${ticket.requester} · ${ticket.status} · ${count} ${count === 1 ? 'evento' : 'eventos'}`;
  }

  function failed() {
    if (!revision) $('#history-results').textContent = '';
    if (selectedId && !newestKey) meta.textContent = '';
    error.textContent = 'Falha ao consultar o histórico. Use Atualizar agora para tentar novamente.';
    error.hidden = false;
  }

  search.addEventListener('input', () => {
    clearTimeout(searchTimer);
    page = 1;
    revision = '';
    results.replaceChildren();
    $('#history-results').textContent = 'Buscando…';
    $('#history-prev').disabled = $('#history-next').disabled = true;
    searchTimer = setTimeout(load, 300);
  });
  $('#history-prev').addEventListener('click', () => showPage(page - 1));
  $('#history-next').addEventListener('click', () => showPage(page + 1));
  $('#history-back').addEventListener('click', () => {
    clearDetail();
    search.focus();
  });
  return { active, load, query, update, failed, clear };
}
