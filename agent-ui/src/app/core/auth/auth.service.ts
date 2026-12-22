import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { BrandingService } from '../branding/branding.service';
import { RuntimeConfigService } from '../config/runtime-config.service';
import { WorkspaceStore } from '../state/workspace.store';
import { Marca, Perfil, Sesion } from './auth.models';
import { AuthStore } from './auth.store';

/**
 * Inicio de sesión, renovación y cierre contra `/v1/auth` .
 *
 * Ethos Send trabaja con una sola empresa: el login es solo correo y contraseña.
 */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly config = inject(RuntimeConfigService);
  private readonly store = inject(AuthStore);
  private readonly workspace = inject(WorkspaceStore);
  private readonly branding = inject(BrandingService);

  /** Renovación en curso, para que varias peticiones que reciben 401 a la vez
   *  compartan un único canje en vez de disparar uno cada una. Con rotación de
   *  testigos eso sería fatal: el segundo canje llegaría con un testigo ya
   *  revocado y el servidor cortaría la sesión entera por reúso. */
  private renovacionEnCurso: Promise<boolean> | null = null;

  private get base(): string {
    return this.config.config().apiUrl.replace(/\/$/, '');
  }

  /** Marca (nombre y colores). Es lo único que se pide sin sesión. */
  async marca(): Promise<Marca | null> {
    const url = `${this.base}/v1/publico/marca`;
    try {
      return await firstValueFrom(this.http.get<Marca>(url));
    } catch {
      return null;
    }
  }

  /** Pinta la marca antes de que exista sesión, para la pantalla de login. */
  async aplicarMarcaPublica(): Promise<void> {
    this.branding.aplicar(await this.marca());
  }

  /**
   * Confirma contra la red la marca de la empresa de la sesión.
   *
   * Va por la ruta PÚBLICA a propósito: `/v1/organizacion/marca` exige
   * `organizacion.configurar`, así que solo un administrador podía leerla —
   * cualquier otro rol veía siempre la marca de fábrica. Ver la marca de tu
   * propia empresa no es un privilegio; cambiarla, sí.
   *
   * Una vez por empresa y carga de página: `cargarPerfil` corre en cada
   * renovación del testigo, y la marca no cambia cada quince minutos.
   */
  private async confirmarMarcaDeLaSesion(perfil: Perfil): Promise<void> {
    const slug = perfil.empresa?.slug;
    if (!slug || this.branding.confirmada(slug)) return;
    this.branding.aplicar(await this.marca());
  }

  async iniciarSesion(email: string, password: string): Promise<Perfil> {
    const sesion = await firstValueFrom(
      this.http.post<Sesion>(`${this.base}/v1/auth/login`, { email, password }),
    );
    this.workspace.reiniciar();
    this.store.abrirSesion(sesion);
    return this.cargarPerfil();
  }

  /** Perfil y permisos resueltos. Se pide tras entrar y tras cada renovación:
   *  si a alguien le cambian el rol, debe notarlo en minutos, no al día
   *  siguiente. */
  async cargarPerfil(): Promise<Perfil> {
    const perfil = await firstValueFrom(
      this.http.get<Perfil>(`${this.base}/v1/auth/yo`),
    );
    this.store.fijarPerfil(perfil);
    // Sin esperar: la marca recordada ya está pintada, y entrar no debe
    // demorarse por una petición de colores.
    void this.confirmarMarcaDeLaSesion(perfil);
    return perfil;
  }

  /** Canjea el testigo de refresco. Devuelve si lo consiguió. */
  renovar(): Promise<boolean> {
    this.renovacionEnCurso ??= this.hacerRenovacion().finally(() => {
      this.renovacionEnCurso = null;
    });
    return this.renovacionEnCurso;
  }

  private async hacerRenovacion(): Promise<boolean> {
    const refresco = this.store.refresco;
    if (!refresco) {
      return false;
    }
    try {
      const sesion = await firstValueFrom(
        this.http.post<Sesion>(`${this.base}/v1/auth/refresh`, {
          refresh_token: refresco,
        }),
      );
      this.store.renovar(sesion.access_token, sesion.refresh_token);
      await this.cargarPerfil();
      return true;
    } catch {
      // El refresco no sirve: caducó, se revocó, o el servidor detectó reúso.
      // En los tres casos hay que volver a entrar.
      this.store.cerrarSesion();
      return false;
    }
  }

  /** Restaura la sesión al arrancar, si queda un refresco utilizable. */
  async restaurar(): Promise<boolean> {
    return this.store.refresco ? this.renovar() : false;
  }

  async cerrarSesion(): Promise<void> {
    const refresco = this.store.refresco;
    if (refresco) {
      try {
        await firstValueFrom(
          this.http.post(`${this.base}/v1/auth/logout`, {
            refresh_token: refresco,
          }),
        );
      } catch {
        // Que el servidor no responda no debe impedir salir en este navegador.
        // El testigo local se limpia igual; el del servidor caduca solo.
      }
    }
    this.store.cerrarSesion();
  }
}
