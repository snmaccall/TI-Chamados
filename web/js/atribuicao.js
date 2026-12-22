import { $, node } from './ui.js';
import { AuthExpiredError, currentRole, currentUser } from './auth.js';

export function initAssignment({ api, getEdit, saved, conflict }) {
  const dialog = $('#assignment-dialog');
  const select = $('#assignment-select');
  const reason = $('#assignment-reason');
  const submit = $('#assignment-submit');
  const message = $('#assignment-message');
  const button = $('#assign-ticket');
  let request = 0;

  function clear() {
    request++;
    if (dialog.open) dialog.close();
    select.replaceChildren();
    reason.value = message.textContent = $('#assignment-id').textContent = '';
    $('#assignment-help').textContent = '';
    submit.textContent = 'Confirmar';
    submit.disabled = true;
  }

  function option(label, value) {
    const item = node('option', label);
    item.value = value;
    select.append(item);
    return item;
  }

  dialog.addEventListener('close', () => {
    if (!dialog.open) clear();
  });

  button.addEventListener('click', async () => {
    const edit = getEdit();
    if (!edit || edit.stale || edit.status === 'Concluído' || currentRole !== 'admin' || button.disabled) return;
    clear();
    const id = request;
    $('#assignment-id').textContent = edit.id;
    $('#assignment-title').textContent = button.textContent;
    const from = edit.assignee ? 'Responsável atual · ' + edit.assignee + '. ' : '';
    $('#assignment-help').textContent = from + (edit.status === 'Aberto'
      ? 'O chamado continua aberto até o técnico aceitar o atendimento.'
      : 'A transferência mantém o atendimento em andamento com o novo responsável.');
    select.disabled = true;
    message.textContent = 'Carregando técnicos…';
    dialog.showModal();
    try {
      const { tecnicos } = await api('/api/tecnicos');
      if (request !== id || !dialog.open || getEdit() !== edit) return;
      option('Selecione um técnico', '').disabled = true;
      let available = false;
      for (const { nome, ativos } of tecnicos) {
        if (nome === edit.assignee) continue;
        const name = nome === currentUser ? nome + ' (você)' : nome;
        option(name + ' · ' + ativos + (ativos === 1 ? ' ativo' : ' ativos'), 'user:' + nome);
        available = true;
      }
      if (edit.assignee && edit.status === 'Aberto') {
        option('Remover atribuição e deixar na fila', 'free');
        available = true;
      }
      select.value = '';
      select.disabled = !available;
      message.textContent = !available ? 'Não há outro administrador disponível.' : '';
      if (available) select.focus();
    } catch (err) {
      if (request === id && !(err instanceof AuthExpiredError)) message.textContent = err.message;
    }
  });

  select.addEventListener('change', () => {
    submit.disabled = !select.value;
    submit.textContent = select.value === 'free' ? 'Remover atribuição' : 'Confirmar';
  });

  $('#assignment-form').addEventListener('submit', async event => {
    event.preventDefault();
    const edit = getEdit();
    if (submit.disabled || !edit || edit.stale || !dialog.open || !select.value) return;
    const id = request;
    const target = select.value === 'free' ? null : select.value.slice(5);
    const data = { id: edit.id, version: edit.version, assignee: target, reason: reason.value.trim() };
    submit.disabled = select.disabled = reason.disabled = button.disabled = true;
    message.textContent = 'Salvando…';
    try {
      const result = await api('/api/atribuicao', data);
      if (request === id) clear();
      await saved(edit, result);
    } catch (err) {
      if (err instanceof AuthExpiredError || getEdit() !== edit) return;
      if (err.status === 409) {
        clear();
        await conflict();
      } else if (request === id) {
        message.textContent = err.message;
      }
    } finally {
      button.disabled = reason.disabled = false;
      if (request === id) submit.disabled = select.disabled = false;
    }
  });

  return { clear };
}
