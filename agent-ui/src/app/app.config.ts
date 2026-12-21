import { registerLocaleData } from '@angular/common';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import localeEsCo from '@angular/common/locales/es-CO';
import {
  ApplicationConfig,
  inject,
  LOCALE_ID,
  provideAppInitializer,
  provideBrowserGlobalErrorListeners,
} from '@angular/core';
import { provideRouter } from '@angular/router';

import { routes } from './app.routes';
import { authInterceptor } from './core/auth/auth.interceptor';
import { AuthService } from './core/auth/auth.service';
import { BrandingService } from './core/branding/branding.service';
import { RuntimeConfigService } from './core/config/runtime-config.service';

registerLocaleData(localeEsCo);

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideHttpClient(withInterceptors([authInterceptor])),
    provideRouter(routes),
    provideAppInitializer(async () => {
      // Inyectar primero de forma síncrona dentro del contexto de inyección.
      const configService = inject(RuntimeConfigService);
      const authService = inject(AuthService);
      const branding = inject(BrandingService);
      // Lo primero, sin red: la última marca usada en este navegador. Evita ver
      // la de fábrica unos segundos en cada recarga.
      branding.aplicarRecordada();
      await configService.load();
      // Con sesión, la marca la confirma el perfil (ver `cargarPerfil`) y vale
      // para cualquier rol. Sin sesión hace falta para el login.
      const conSesion = await authService.restaurar();
      if (!conSesion) {
        await authService.aplicarMarcaPublica();
      }
    }),
    { provide: LOCALE_ID, useValue: 'es-CO' },
  ],
};
