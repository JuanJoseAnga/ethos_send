import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, from, switchMap, throwError } from 'rxjs';

import { AuthService } from './auth.service';
import { AuthStore } from './auth.store';

/** Rutas que no llevan testigo: son las de antes de tener sesión. */
const SIN_TESTIGO = [
  '/v1/auth/login',
  '/v1/auth/refresh',
  '/v1/publico/',
  '/health/',
];

/**
 * Pega el testigo en cada llamada y renueva una sola vez ante un 401.
 */
export const authInterceptor: HttpInterceptorFn = (peticion, siguiente) => {
  const store = inject(AuthStore);
  const auth = inject(AuthService);
  const router = inject(Router);

  if (SIN_TESTIGO.some((ruta) => peticion.url.includes(ruta))) {
    return siguiente(peticion);
  }

  const conTestigo = (testigo: string | null) =>
    testigo
      ? peticion.clone({ setHeaders: { Authorization: `Bearer ${testigo}` } })
      : peticion;

  return siguiente(conTestigo(store.testigo)).pipe(
    catchError((error: unknown) => {
      const es401 = error instanceof HttpErrorResponse && error.status === 401;

      if (!es401) {
        return throwError(() => error);
      }

      if (!store.refresco) {
        store.cerrarSesion();
        void router.navigate(['/entrar']);
        return throwError(() => error);
      }

      return from(auth.renovar()).pipe(
        switchMap((renovado) => {
          if (renovado) {
            return siguiente(conTestigo(store.testigo));
          }
          store.cerrarSesion();
          void router.navigate(['/entrar']);
          return throwError(() => error);
        }),
      );
    }),
  );
};
