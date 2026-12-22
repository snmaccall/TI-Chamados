import { $, node, notify, setMenuOpen, setNavActive } from './ui.js';
import { AuthExpiredError, MIN_PASSWORD_LENGTH, currentUser } from './auth.js';
import { initHistory } from './historico.js';

function plural(count, singular, pluralWord) {
  return `${count} ${count === 1 ? singular : pluralWord}`;
}

function renderAdminLogs(entries) {
  const logs = $('#admin-logs');
  logs.replaceChildren();
  if (!entries.length) {
    logs.append(node('p', 'Nenhuma atividade registrada.', 'admin-note'));
    return;
  }
  entries.forEach(entry => {
    const row = node('div', '', 'admin-log');
    row.append(
      node('strong', entry.acao),
      node('span', `${entry.usuario}${entry.detalhe ? ' · ' + entry.detalhe : ''}`),
      node('time', new Date(entry.data).toLocaleString('pt-BR'))
    );
    logs.append(row);
  });
}

export function initAdmin(api, refreshTickets) {
  const history = initHistory(refreshTickets, api);

  function clear() {
    history.clear();
    $('#admin-users').replaceChildren();
    $('#admin-logs').replaceChildren();
    $('#admin-summary').textContent = '';
    $('#admin-error').textContent = '';
    $('#admin-page').hidden = true;
    $('#admin-create-user').reset();
  }

  async function refreshAdminLogs() {
    const error = $('#admin-error');
    try {
      const logData = await api('/api/logs');
      renderAdminLogs(logData.logs);
    } catch (err) {
      if (!(err instanceof AuthExpiredError)) {
        error.textContent = err.message || 'Não foi possível carregar os logs de atividade.';
      }
    }
  }

  async function loadAdminPanel() {
    const container = $('#admin-users');
    const error = $('#admin-error');
    const logs = $('#admin-logs');
    container.replaceChildren();
    logs.replaceChildren();
    $('#admin-summary').textContent = 'Carregando...';
    error.textContent = '';
    try {
      const [userData, logData] = await Promise.all([api('/api/usuarios'), api('/api/logs')]);
      const updateSummary = () => {
        const total = userData.usuarios.length;
        const admins = userData.usuarios.filter(user => user.cargo === 'admin').length;
        const collabs = total - admins;
        $('#admin-summary').textContent = `${plural(total, 'usuário', 'usuários')} · ${plural(admins, 'administrador', 'administradores')} · ${plural(collabs, 'colaborador', 'colaboradores')}`;
      };
      updateSummary();

      userData.usuarios.forEach(user => {
        const row = node('div', '', 'admin-user');
        const identity = node('div');
        identity.append(node('strong', user.nome));
        if (user.setor) identity.append(node('small', user.setor, 'field-hint'));
        const select = document.createElement('select');
        select.setAttribute('aria-label', `Cargo de ${user.nome}`);
        [
          ['colaborador', 'Colaborador'],
          ['admin', 'Administrador']
        ].forEach(([value, label]) => {
          const option = node('option', label);
          option.value = value;
          select.append(option);
        });
        select.value = user.cargo;
        select.disabled = user.nome === currentUser;
        select.addEventListener('change', async () => {
          select.disabled = true;
          error.textContent = '';
          try {
            await api('/api/cargo', { usuario: user.nome, cargo: select.value });
            user.cargo = select.value;
            updateSummary();
            notify('Cargo atualizado.');
            refreshAdminLogs();
          } catch (err) {
            select.value = user.cargo;
            if (!(err instanceof AuthExpiredError)) {
              error.textContent = err.message || 'Não foi possível atualizar o cargo.';
            }
          } finally {
            select.disabled = user.nome === currentUser;
          }
        });
        row.append(identity, select);
        container.append(row);
      });

      renderAdminLogs(logData.logs);
    } catch (err) {
      $('#admin-summary').textContent = '';
      if (!(err instanceof AuthExpiredError)) {
        error.textContent = err.message || 'Não foi possível carregar o painel administrativo.';
      }
    }
  }

  $('#nav-admin').addEventListener('click', async () => {
    $('#workspace-content').hidden = true;
    $('#admin-page').hidden = false;
    setNavActive('#nav-admin');
    setMenuOpen(false);
    if (history.active()) history.load();
    await loadAdminPanel();
  });

  $('#admin-create-user').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const error = $('#admin-error');
    const button = event.submitter || form.querySelector('button[type="submit"]');
    const data = Object.fromEntries(new FormData(form));
    const usuario = (data.usuario || '').trim();
    const setor = (data.setor || '').trim();
    const senha = data.senha || '';
    const confirmacao = data.confirmacao || '';
    const cargo = data.cargo || 'colaborador';
    error.textContent = '';

    if (!usuario) {
      error.textContent = 'Informe um nome de usuário.';
      return;
    }
    if (!setor) {
      error.textContent = 'Informe o setor do usuário.';
      return;
    }
    if (senha.length < MIN_PASSWORD_LENGTH || !senha.trim()) {
      error.textContent = `A senha deve ter pelo menos ${MIN_PASSWORD_LENGTH} caracteres.`;
      return;
    }
    if (senha !== confirmacao) {
      error.textContent = 'As senhas não coincidem.';
      return;
    }

    button.disabled = true;
    try {
      await api('/api/usuarios', { usuario, setor, senha, cargo });
      form.reset();
      await loadAdminPanel();
      notify(`Usuário "${usuario}" criado com sucesso.`);
    } catch (err) {
      if (!(err instanceof AuthExpiredError)) {
        error.textContent = err.message || 'Não foi possível criar o usuário.';
      }
    } finally {
      button.disabled = false;
    }
  });

  document.querySelectorAll('[data-admin-tab]').forEach(button =>
    button.addEventListener('click', () => {
      const tab = button.dataset.adminTab;
      document.querySelectorAll('[data-admin-tab]').forEach(item => {
        const selected = item.dataset.adminTab === tab;
        item.classList.toggle('active', selected);
        item.setAttribute('aria-selected', String(selected));
      });
      document.querySelectorAll('[data-admin-section]').forEach(section => {
        section.hidden = section.dataset.adminSection !== tab;
      });
      if (tab === 'logs') refreshAdminLogs();
      if (tab === 'history') history.load();
    })
  );

  return { clear, history };
}
