import { currentRole, currentUser, AuthExpiredError } from './auth.js';

// As páginas anteriores não alteram a revisão ou o cursor das atualizações automáticas.
export function initOlderPages(api, view, button, error, render) {
  const label = button.textContent;
  let page;

  function reset(ticket) {
    page = ticket?.olderCursor ? { id: ticket.id, before: ticket.olderCursor } : null;
    button.hidden = !page;
    button.disabled = false;
    button.textContent = label;
    error.hidden = true;
    error.textContent = '';
  }

  button.addEventListener('click', async () => {
    if (!page || button.disabled) return;
    const request = page;
    button.disabled = true;
    button.textContent = 'Carregando…';
    error.hidden = true;
    try {
      const query = new URLSearchParams({ view, detail: request.id, before: request.before });
      const result = await api('/api/chamados?' + query);
      if (page !== request) return;
      if (currentUser !== result.nome || currentRole !== result.cargo) {
        location.reload();
        return;
      }
      if (result.detail?.id !== request.id) throw new Error('Chamado indisponível.');
      render(result.detail);
      reset(result.detail);
    } catch (err) {
      if (page !== request || err instanceof AuthExpiredError) return;
      button.disabled = false;
      button.textContent = label;
      error.textContent = 'Não foi possível carregar a página anterior. Tente novamente.';
      error.hidden = false;
    }
  });
  return reset;
}
