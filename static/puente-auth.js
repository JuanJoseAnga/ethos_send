/* Puente de sesion para las pantallas HTML (campanas, envio manual).
 *
 * Estas paginas viven DENTRO de la carcasa de Nexus (un iframe del mismo origen). El testigo de
 * acceso solo existe en memoria de la carcasa; aqui se le pide por postMessage y se pega a cada
 * fetch como `Authorization: Bearer`. Ante un 401 se pide UNA renovacion (la hace la carcasa: es el
 * unico sitio que canjea el refresco, y la rotacion no tolera dos canjes a la vez) y se reintenta.
 *
 * Abierta fuera de la carcasa (alguien escribe /static/campanas.html), no hay sesion que usar:
 * se lleva a /entrar.
 *
 * Debe cargarse ANTES que el resto de scripts de la pagina.
 */
(function () {
  'use strict';
  var origen = window.location.origin;
  var embebida = window.parent !== window;

  if (!embebida) {
    window.location.replace('/entrar');
    return;
  }

  document.documentElement.classList.add('embebido'); // para ocultar el menu propio (ver el CSS de cada pagina)

  // La carcasa decide claro/oscuro; el modo oscuro del sistema operativo no cuenta aqui.
  function aplicarTema(tema) { document.documentElement.classList.toggle('oscuro', tema === 'oscuro'); }

  var token = null;
  var siguiente = 1;
  var pendientes = {};

  window.addEventListener('message', function (e) {
    if (e.origin !== origen || e.source !== window.parent) return;
    var m = e.data;
    if (m && m.tipo === 'nexus:tema') return aplicarTema(m.tema);
    if (m && m.tipo === 'nexus:token' && m.tema) aplicarTema(m.tema);
    if (!m || m.tipo !== 'nexus:token' || !pendientes[m.id]) return;
    pendientes[m.id](m.token || null);
    delete pendientes[m.id];
  });

  function preguntar(tipo) {
    return new Promise(function (resolver) {
      var id = siguiente++;
      var plazo = setTimeout(function () { delete pendientes[id]; resolver(null); }, 15000);
      pendientes[id] = function (t) { clearTimeout(plazo); resolver(t); };
      window.parent.postMessage({ tipo: tipo, id: id }, origen);
    });
  }

  var obteniendo = null;   // una sola peticion de token a la vez
  function tokenActual() {
    if (token) return Promise.resolve(token);
    if (!obteniendo) obteniendo = preguntar('nexus:pedir-token').then(function (t) { token = t; obteniendo = null; return t; });
    return obteniendo;
  }

  var renovando = null;    // una sola renovacion a la vez, igual que en la carcasa
  function renovar() {
    if (!renovando) renovando = preguntar('nexus:renovar').then(function (t) { token = t; renovando = null; return t; });
    return renovando;
  }

  var fetchOriginal = window.fetch.bind(window);

  function conToken(entrada, opciones, t) {
    var req = new Request(entrada, opciones);
    if (t) req.headers.set('Authorization', 'Bearer ' + t);
    return req;
  }

  function esDeLaApi(entrada) {
    var url = new URL(typeof entrada === 'string' ? entrada : entrada.url, origen);
    return url.origin === origen && url.pathname.indexOf('/api/') === 0;
  }

  window.fetch = function (entrada, opciones) {
    if (!esDeLaApi(entrada)) return fetchOriginal(entrada, opciones);
    // Se clona antes de enviar: un cuerpo (FormData, archivos) solo se puede leer una vez, y un
    // reintento tras renovar lo necesita de nuevo.
    var base = new Request(entrada, opciones);
    return tokenActual().then(function (t) {
      return fetchOriginal(conToken(base.clone(), undefined, t));
    }).then(function (r) {
      if (r.status !== 401) return r;
      return renovar().then(function (nuevo) {
        if (!nuevo) return r;
        return fetchOriginal(conToken(base.clone(), undefined, nuevo));
      });
    });
  };

  /* Descargas protegidas: un <a href> no puede mandar cabeceras, asi que se baja con fetch y se
   * entrega como blob. Uso: nexusDescargar('/api/reporte/x.xlsx', 'x.xlsx'). */
  window.nexusDescargar = function (url, nombre) {
    return window.fetch(url).then(function (r) {
      if (!r.ok) throw new Error('No se pudo descargar (HTTP ' + r.status + ')');
      return r.blob();
    }).then(function (blob) {
      var enlace = document.createElement('a');
      enlace.href = URL.createObjectURL(blob);
      enlace.download = nombre || '';
      document.body.appendChild(enlace);
      enlace.click();
      enlace.remove();
      setTimeout(function () { URL.revokeObjectURL(enlace.href); }, 10000);
    });
  };
})();
