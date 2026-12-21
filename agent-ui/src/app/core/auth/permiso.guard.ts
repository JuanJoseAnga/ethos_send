import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';

import { AuthStore } from './auth.store';

/**
 * Guarda de ruta por permiso (PLAN_MVP.md §7.2).
 *
 * Uso: `canActivate: [exigir('organizacion.configurar')]`
 *
 * Decide **qué se muestra**, no qué se permite. La API vuelve a comprobar el
 * mismo permiso en cada endpoint, porque cualquiera puede llamarla con curl sin
 * pasar por este guard (§7.4).
 */
export const exigir =
  (...permisos: string[]): CanActivateFn =>
  () => {
    const store = inject(AuthStore);
    const router = inject(Router);

    if (!store.autenticado()) {
      return router.createUrlTree(['/entrar']);
    }
    return store.puede(...permisos) || router.createUrlTree(['/sin-permiso']);
  };

/** Solo exige sesión, sin permiso concreto. */
export const exigirSesion: CanActivateFn = () => {
  const store = inject(AuthStore);
  return store.autenticado() || inject(Router).createUrlTree(['/entrar']);
};

/** Para /entrar: quien ya tiene sesión no vuelve a ver el formulario. */
export const soloSinSesion: CanActivateFn = () => {
  const store = inject(AuthStore);
  return !store.autenticado() || inject(Router).createUrlTree(['/inicio']);
};
