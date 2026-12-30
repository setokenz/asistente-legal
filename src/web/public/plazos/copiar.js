// Botón «Copiar» de la dirección. Sin JavaScript, la dirección se puede seleccionar a mano.
const boton = document.querySelector('[data-copiar]');
boton.hidden = false;
boton.addEventListener('click', async () => {
  const direccion = document.getElementById(boton.dataset.copiar);
  try {
    await navigator.clipboard.writeText(direccion.textContent);
    boton.textContent = 'Copiada';
  } catch {
    getSelection().selectAllChildren(direccion);
    boton.textContent = 'Seleccionada';
  }
  setTimeout(() => { boton.textContent = 'Copiar'; }, 2000);
});
