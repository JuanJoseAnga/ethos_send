import { Routes } from '@angular/router';

import { exigir, exigirSesion, soloSinSesion } from './core/auth/permiso.guard';

/**
 * Rutas de la aplicación.
 *
 * Cada una declara el permiso que necesita. El guardia decide **qué se
 * muestra**, no qué se permite: la API vuelve a comprobar el mismo permiso en
 * cada endpoint, porque cualquiera puede llamarla con curl sin pasar por aquí.
 */
const pantalla = (pagina: string, titulo: string, hash = '') => ({ pagina, titulo, hash });

const marco = () =>
  import('./features/legacy/legacy-frame.component').then((m) => m.LegacyFrameComponent);

export const routes: Routes = [
  {
    path: 'entrar',
    canActivate: [soloSinSesion],
    loadComponent: () =>
      import('./features/auth/login-page.component').then((m) => m.LoginPageComponent),
    title: 'Iniciar sesión | Ethos Send',
  },
  {
    path: '',
    canActivate: [exigirSesion],
    loadComponent: () =>
      import('./features/workspace/workspace-page.component').then((m) => m.WorkspacePageComponent),
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'inicio' },
      {
        path: 'inicio',
        loadComponent: () =>
          import('./features/home/home-page.component').then((m) => m.HomePageComponent),
        title: 'Inicio | Ethos Send',
      },
      {
        path: 'campanas',
        canActivate: [exigir('campanas.ver')],
        loadComponent: marco,
        data: pantalla('/static/campanas.html', 'Campañas'),
        title: 'Campañas | Ethos Send',
      },
      {
        path: 'campanas/nueva',
        canActivate: [exigir('campanas.crear')],
        loadComponent: marco,
        data: pantalla('/static/campanas.html', 'Nueva campaña', '#nueva'),
        title: 'Nueva campaña | Ethos Send',
      },
      {
        // Pantalla completa: cuentas, pausas y resultado número por número.
        path: 'envio',
        canActivate: [exigir('envio.detalle')],
        loadComponent: marco,
        data: pantalla('/static/index.html', 'Envío manual'),
        title: 'Envío manual | Ethos Send',
      },
      {
        // Operador: carga y lanza; solo ve el porcentaje. WhatsApp se abre en el equipo de la app, no aquí.
        path: 'enviar',
        canActivate: [exigir('envio.enviar')],
        loadComponent: marco,
        data: pantalla('/static/enviar.html', 'Enviar mensajes'),
        title: 'Enviar mensajes | Ethos Send',
      },
      {
        path: 'estandarizacion',
        canActivate: [exigir('aprendizajes.resolver')],
        loadComponent: marco,
        data: pantalla('/static/campanas.html', 'Estandarización', '#aprendizaje'),
        title: 'Estandarización | Ethos Send',
      },
      {
        path: 'configuracion',
        canActivate: [exigir('config.ver')],
        loadComponent: marco,
        data: pantalla('/static/campanas.html', 'Configuración', '#config'),
        title: 'Configuración | Ethos Send',
      },
      {
        path: 'usuarios',
        canActivate: [exigir('usuarios.gestionar')],
        loadComponent: marco,
        data: pantalla('/static/campanas.html', 'Usuarios', '#usuarios'),
        title: 'Usuarios | Ethos Send',
      },
      {
        path: 'sin-permiso',
        loadComponent: () =>
          import('./features/sin-permiso/sin-permiso.component').then((m) => m.SinPermisoComponent),
        title: 'Sin permiso | Ethos Send',
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
