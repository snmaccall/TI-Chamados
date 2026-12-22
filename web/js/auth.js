import { $, notify, setMenuOpen } from './ui.js';

export const MIN_PASSWORD_LENGTH = 8;
export let currentUser = '';
export let currentRole = '';
export let currentDepartment = '';

export class AuthExpiredError extends Error {
  constructor() {
    super('Sessão expirada.');
    this.name = 'AuthExpiredError';
  }
}

export function initAuth({ clearWorkspace, startWorkspace }) {
  const loginScreen = $('#login-screen');
  const appShell = $('#app-shell');
  const profileMenu = $('#profile-menu');
  const switchMode = $('#login-switch');
  const password = $('#login-password');
  const department = $('#signup-department');
  const confirmation = $('#signup-confirm');
  let signup = false;
  const inactivityLimit = 30 * 60 * 1000;
  let lastActivity = Date.now();
  let lastActivityUpdate = 0;
  let activityPending = false;
  let sessionId = 0;

  function setSignup(enabled) {
    signup = enabled;
    $('#login-title').textContent = signup ? 'Criar conta' : 'Bem-vindo ao Centro';
    $('#login-subtitle').textContent = signup
      ? 'Crie sua conta de colaborador para abrir e acompanhar chamados.'
      : 'Entre para acessar seus chamados e solicitações.';
    $('#login-name-label').textContent = signup ? 'Nome de usuário' : 'Usuário';
    $('#login-name').placeholder = signup ? 'Ex.: ana.silva' : 'Digite seu usuário';
    $('#signup-department-field').hidden = !signup;
    department.disabled = !signup || password.disabled;
    department.value = '';
    password.autocomplete = signup ? 'new-password' : 'current-password';
    password.placeholder = signup ? 'Crie uma senha' : 'Digite sua senha';
    password.value = confirmation.value = '';
    $('#signup-fields').hidden = !signup;
    confirmation.disabled = !signup || password.disabled;
    $('#login-action').textContent = signup ? 'Criar conta e entrar' : 'Entrar no portal';
    $('#login-question').textContent = signup ? 'Já tem conta?' : 'Ainda não tem conta?';
    switchMode.textContent = signup ? 'Entrar' : 'Criar conta';
    switchMode.setAttribute('aria-expanded', String(signup));
    $('#login-error').textContent = '';
  }

  switchMode.addEventListener('click', () => {
    setSignup(!signup);
    $('#login-name').focus();
  });

  function showLoginScreen(errorMessage = '') {
    sessionId++;
    if (signup) setSignup(false);
    loginScreen.hidden = false;
    $('#profile-name').textContent = '';
    $('#profile-avatar').textContent = '';
    $('#login-name').value = '';
    if (profileMenu) profileMenu.open = false;
    if (appShell) appShell.inert = true;
    $('#login-password').value = '';
    $('#login-error').textContent = errorMessage;
    document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
  }

  function hideLoginScreen() {
    loginScreen.hidden = true;
    if (appShell) appShell.inert = false;
  }

  function enterSession(user, { fresh = false } = {}) {
    clearWorkspace();
    setMenuOpen(false);
    currentUser = user.nome;
    currentRole = user.cargo;
    currentDepartment = user.setor || '';
    $('#nav-admin').hidden = user.cargo !== 'admin';
    $('#profile-role').textContent = user.cargo === 'admin' ? 'Central de suporte' : 'Colaborador';
    $('#profile-name').textContent = user.nome;
    $('#profile-avatar').textContent = user.nome.trim().slice(0, 2).toLocaleUpperCase('pt-BR');
    lastActivity = Date.now();
    lastActivityUpdate = fresh ? lastActivity : 0;
    sessionId++;
    hideLoginScreen();
    startWorkspace();
  }

  function expireSession() {
    const hadSession = Boolean(currentUser);
    clearWorkspace();
    setMenuOpen(false);
    currentUser = '';
    currentRole = '';
    currentDepartment = '';
    $('#nav-admin').hidden = true;
    showLoginScreen(hadSession ? 'Sessão expirada. Entre novamente.' : '');
  }

  async function api(path, body) {
    const requestedSession = sessionId;
    const isUpload = body instanceof FormData;
    const timeoutMs = isUpload ? 60000 : 30000;
    let response;
    try {
      response = await fetch(
        path,
        body === undefined
          ? { cache: 'no-store', signal: AbortSignal.timeout(timeoutMs) }
          : isUpload
            ? { method: 'POST', body, signal: AbortSignal.timeout(timeoutMs) }
            : {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
                signal: AbortSignal.timeout(timeoutMs)
              }
      );
    } catch (error) {
      if (requestedSession !== sessionId) throw new AuthExpiredError();
      if (error?.name === 'TimeoutError' || error?.name === 'AbortError') {
        throw new Error('O servidor demorou para responder. Tente novamente em instantes.');
      }
      throw new Error('Sem conexão com o servidor. Verifique sua internet e tente novamente.');
    }
    if (requestedSession !== sessionId) throw new AuthExpiredError();
    if (response.status === 401) {
      expireSession();
      throw new AuthExpiredError();
    }
    if (!response.headers.get('content-type')?.includes('application/json')) {
      throw new Error('Servidor indisponível. Tente novamente em instantes.');
    }
    const result = await response.json();
    if (requestedSession !== sessionId) throw new AuthExpiredError();
    if (!response.ok) {
      const error = new Error(result.erro || 'Falha na operação.');
      error.status = response.status;
      throw error;
    }
    return result;
  }

  async function restoreSession() {
    try {
      const response = await fetch('/api/sessao', {
        cache: 'no-store',
        signal: AbortSignal.timeout(30000)
      });
      if (!response.headers.get('content-type')?.includes('application/json')) throw new Error();
      const result = await response.json();
      if (response.ok) {
        enterSession(result);
        return;
      }
      if (response.status !== 401) throw new Error();
      showLoginScreen();
      $('#login-name').focus();
    } catch {
      showLoginScreen('Não foi possível conectar ao servidor.');
    }
  }

  $('#logout-button').addEventListener('click', async () => {
    try {
      const response = await fetch('/api/logout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}'
      });
      await response.text();
      if (!response.ok) throw new Error();
      clearWorkspace();
      setMenuOpen(false);
      currentUser = '';
      currentRole = '';
      currentDepartment = '';
      $('#nav-admin').hidden = true;
      showLoginScreen();
      $('#login-name').focus();
    } catch {
      notify('Não foi possível sair. Verifique a conexão com o servidor.');
    }
  });

  async function recordActivity() {
    if (!currentUser) return;
    const now = Date.now();
    if (now - lastActivity >= inactivityLimit) {
      expireSession();
      return;
    }
    lastActivity = now;
    if (activityPending || now - lastActivityUpdate < 60000) return;
    activityPending = true;
    const requestedSession = sessionId;
    try {
      const response = await fetch('/api/atividade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}'
      });
      await response.text();
      if (requestedSession !== sessionId) return;
      if (response.status === 401) expireSession();
      else if (response.ok) lastActivityUpdate = Date.now();
    } catch {
      // Falhas de rede não prolongam a sessão no servidor; a próxima interação tentará novamente.
    } finally {
      activityPending = false;
    }
  }

  ['pointerdown', 'keydown', 'scroll', 'touchstart'].forEach(eventName =>
    document.addEventListener(eventName, recordActivity, { passive: true })
  );

  setInterval(() => {
    if (currentUser && Date.now() - lastActivity >= inactivityLimit) expireSession();
  }, 10000);

  $('#login-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const usuario = $('#login-name').value.trim();
    const setor = department.value.trim();
    const senha = $('#login-password').value;
    const error = $('#login-error');
    error.textContent = '';

    if (!usuario) {
      error.textContent = 'Informe seu usuário.';
      $('#login-name').focus();
      return;
    }
    if (signup && !setor) {
      error.textContent = 'Informe seu setor.';
      department.focus();
      return;
    }
    if (!senha) {
      error.textContent = 'Informe sua senha.';
      $('#login-password').focus();
      return;
    }
    if (signup && (!senha.trim() || [...senha].length < MIN_PASSWORD_LENGTH)) {
      error.textContent = `A senha precisa de pelo menos ${MIN_PASSWORD_LENGTH} caracteres.`;
      password.focus();
      return;
    }
    if (signup && senha !== confirmation.value) {
      error.textContent = 'As senhas não coincidem. Confira a confirmação.';
      confirmation.focus();
      return;
    }

    const button = event.submitter || form.querySelector('button[type="submit"]');
    if (button.disabled) return;
    button.disabled = switchMode.disabled = true;
    try {
      const response = await fetch(signup ? '/api/cadastro' : '/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(signup ? { usuario, setor, senha } : { usuario, senha }),
        signal: AbortSignal.timeout(30000)
      });
      if (!response.headers.get('content-type')?.includes('application/json')) {
        throw new Error('Servidor indisponível.');
      }
      const result = await response.json();
      if (!response.ok) {
        error.textContent = result.erro || (signup ? 'Não foi possível criar a conta.' : 'Não foi possível entrar.');
        return;
      }
      enterSession(result, { fresh: true });
      password.value = confirmation.value = '';
      department.value = '';
      document.querySelector('[data-new]')?.focus();
    } catch {
      error.textContent = 'Não foi possível conectar ao servidor. Tente novamente em instantes.';
    } finally {
      button.disabled = switchMode.disabled = false;
    }
  });

  return { api, restoreSession };
}
