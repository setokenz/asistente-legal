// Demostración del proceso de firma: avanza sola por los cuatro pasos,
// se puede pausar y cada paso de la lista lleva a su escena.
(function () {
  'use strict';

  var demo = document.querySelector('.demo');
  if (!demo) return;

  var botones = Array.prototype.slice.call(demo.querySelectorAll('[data-ir]'));
  var pausa = demo.querySelector('.demo__pausa');
  var DURACION = 4200; // milisegundos por paso
  var paso = 1;
  var temporizador = null;
  // Quien pide menos movimiento ve los pasos sin avance automático.
  var enMarcha = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function ir(n) {
    paso = n;
    demo.setAttribute('data-paso', String(n));
    botones.forEach(function (boton) {
      if (Number(boton.getAttribute('data-ir')) === n) boton.setAttribute('aria-current', 'step');
      else boton.removeAttribute('aria-current');
    });
  }

  function programar() {
    window.clearInterval(temporizador);
    if (enMarcha) {
      temporizador = window.setInterval(function () { ir(paso % 4 + 1); }, DURACION);
    }
  }

  botones.forEach(function (boton) {
    boton.addEventListener('click', function () {
      ir(Number(boton.getAttribute('data-ir')));
      programar(); // el paso elegido se ve entero antes de seguir
    });
  });

  pausa.addEventListener('click', function () {
    enMarcha = !enMarcha;
    pausa.setAttribute('aria-pressed', String(!enMarcha));
    pausa.textContent = enMarcha ? 'Pausar la animación' : 'Reanudar la animación';
    programar();
  });

  // No gastar ciclos con la pestaña en segundo plano.
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) window.clearInterval(temporizador);
    else programar();
  });

  programar();
})();
