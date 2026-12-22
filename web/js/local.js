// Um HTML aberto por duplo clique não tem acesso à API ou aos módulos HTTP.
if (location.protocol === 'file:') {
  const serverUrl = 'http://127.0.0.1:8765/';
  const panel = document.querySelector('#login-form');
  const help = document.createElement('p');
  help.textContent = 'Na pasta do projeto, execute “python servidor.py” e acesse o portal pelo endereço HTTP.';
  const link = document.createElement('a');
  link.className = 'submit-button login-submit';
  link.textContent = 'Abrir portal local';
  link.href = serverUrl;
  panel.replaceChildren(panel.querySelector('.login-brand'), help, link);
  document.querySelector('#login-screen').hidden = false;
}
