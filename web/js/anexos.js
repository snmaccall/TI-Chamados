import { $, node } from './ui.js';

const maxFiles = 3;
const maxSize = 5 * 1024 * 1024;
const formats = ['image/png', 'image/jpeg', 'image/webp'];

function sizeLabel(bytes) {
  if (bytes < 1024 * 1024) return Math.ceil(bytes / 1024) + ' KB';
  return (bytes / 1024 / 1024).toLocaleString('pt-BR', { maximumFractionDigits: 2 }) + ' MB';
}

function thumbnail(src, name, size) {
  const img = node('img', '');
  img.loading = 'lazy';
  img.alt = name;
  img.src = src;
  const caption = node('span', name + ' · ' + sizeLabel(size));
  caption.title = name;
  return [img, caption];
}

export function initPicker(container, dialog, message) {
  const input = node('input', '');
  input.type = 'file';
  input.multiple = true;
  input.accept = formats.join(',');
  input.hidden = true;
  const choose = node('button', 'Anexar imagens', 'outline-button');
  choose.type = 'button';
  const hint = node('span', 'Cole com Ctrl+V ou arraste aqui. Até 3 imagens de 5 MB cada (PNG, JPG ou WebP).', 'attachment-hint');
  const warning = node('div', '', 'attachment-error');
  warning.setAttribute('role', 'alert');
  const list = node('div', '', 'attachment-list');
  container.append(input, choose, hint, list, warning);
  let items = [];
  let busy = false;

  function error(text) {
    warning.textContent = text;
    warning.hidden = !text;
  }

  function render() {
    choose.disabled = busy || items.length >= maxFiles;
    choose.textContent = busy ? 'Enviando…' : 'Anexar imagens';
    if (message) message.required = !items.length;
    list.hidden = !items.length;
    list.replaceChildren();
    items.forEach(item => {
      const card = node('div', '', 'attachment-card');
      const remove = node('button', '×', 'attachment-remove');
      remove.type = 'button';
      remove.disabled = busy;
      remove.setAttribute('aria-label', 'Remover ' + item.file.name);
      remove.addEventListener('click', () => {
        URL.revokeObjectURL(item.url);
        items = items.filter(other => other !== item);
        error('');
        render();
        choose.focus();
      });
      card.append(...thumbnail(item.url, item.file.name, item.file.size), remove);
      list.append(card);
    });
  }

  function add(files) {
    if (busy || !files.length) return;
    if (items.length + files.length > maxFiles) return error('Envie até 3 imagens por vez.');
    for (const file of files) {
      if (!formats.includes(file.type) || !/\.(png|jpe?g|webp)$/i.test(file.name)) {
        return error('Selecione apenas imagens PNG, JPG ou WebP.');
      }
      if (!file.size || file.size > maxSize) return error('Cada imagem deve ter conteúdo e até 5 MB.');
    }
    error('');
    for (const file of files) items.push({ file, url: URL.createObjectURL(file) });
    render();
  }

  function clear() {
    items.forEach(item => URL.revokeObjectURL(item.url));
    items = [];
    input.value = '';
    error('');
    render();
  }

  choose.addEventListener('click', () => input.click());
  input.addEventListener('change', () => {
    add(input.files);
    input.value = '';
  });
  dialog.addEventListener('paste', event => {
    const files = event.clipboardData?.files;
    if (!files?.length) return;
    event.preventDefault();
    add(files);
  });
  dialog.addEventListener('dragover', event => {
    if (!event.dataTransfer.types.includes('Files')) return;
    event.preventDefault();
    container.classList.add('dragging');
  });
  dialog.addEventListener('dragleave', event => {
    if (!dialog.contains(event.relatedTarget)) container.classList.remove('dragging');
  });
  dialog.addEventListener('drop', event => {
    container.classList.remove('dragging');
    if (!event.dataTransfer.files.length) return;
    event.preventDefault();
    add(event.dataTransfer.files);
  });
  clear();
  return {
    clear, error,
    setBusy(value) {
      busy = value;
      if (value) error('');
      render();
    },
    body(data) {
      if (!items.length) return data;
      const form = new FormData();
      form.set('data', JSON.stringify(data));
      items.forEach(({ file }) => form.append('images', file));
      return form;
    }
  };
}

export function initViewer() {
  const dialog = $('#image-dialog');
  const original = $('#image-original');
  const download = $('#image-download');
  const title = $('#image-title');
  original.addEventListener('error', () => {
    if (dialog.open) $('#image-error').hidden = false;
  });
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    original.removeAttribute('src');
    download.removeAttribute('href');
    title.textContent = original.alt = download.download = '';
  });
}

export function appendImages(parent, images) {
  if (!images?.length) return;
  const gallery = node('div', '', 'attachment-list');
  for (const { id, name, size } of images) {
    const url = '/api/anexos/' + encodeURIComponent(id);
    const button = node('button', '', 'attachment-card');
    button.type = 'button';
    button.setAttribute('aria-label', 'Ampliar ' + name);
    button.append(...thumbnail(url + '/miniatura', name, size));
    button.addEventListener('click', () => {
      $('#image-title').textContent = name + ' · ' + sizeLabel(size);
      $('#image-error').hidden = true;
      $('#image-original').alt = name;
      $('#image-original').src = url;
      $('#image-download').href = url + '?download=1';
      $('#image-download').download = name;
      $('#image-dialog').showModal();
    });
    gallery.append(button);
  }
  parent.append(gallery);
}
