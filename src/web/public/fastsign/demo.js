// Demostraciones por pasos (firma e instalación): cada una avanza sola,
// se puede pausar y cada paso de la lista lleva a su escena.
(function () {
  'use strict';

  // Quien pide menos movimiento ve los pasos sin avance automático.
  var conMovimiento = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  Array.prototype.forEach.call(document.querySelectorAll('.demo'), function (demo) {
    var botones = Array.prototype.slice.call(demo.querySelectorAll('[data-ir]'));
    var pausa = demo.querySelector('.demo__pausa');
    var duracion = Number(demo.getAttribute('data-duracion')) || 4200; // milisegundos por paso
    var paso = 1;
    var temporizador = null;
    var enMarcha = conMovimiento;
    var aLaVista = true;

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
      if (enMarcha && aLaVista && !document.hidden) {
        temporizador = window.setInterval(function () { ir(paso % botones.length + 1); }, duracion);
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
    document.addEventListener('visibilitychange', programar);

    // La guía empieza por el primer paso cuando el lector llega a ella, no a medias.
    if (conMovimiento && 'IntersectionObserver' in window) {
      aLaVista = false;
      new IntersectionObserver(function (entradas) {
        var visible = entradas[entradas.length - 1].isIntersecting;
        if (visible === aLaVista) return;
        aLaVista = visible;
        if (visible && enMarcha) {
          demo.setAttribute('data-paso', '0');
          void demo.offsetWidth; // reinicia la escena desde el principio
          ir(1);
        }
        programar();
      }, { threshold: 0.35 }).observe(demo);
    }

    programar();
  });
})();
