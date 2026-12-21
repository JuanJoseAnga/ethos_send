import { computed, Injectable, signal } from '@angular/core';

import { Perfil, Sesion } from './auth.models';

/**
 * Estado de sesión, con signals como el resto de la aplicación.
 *
 * ## Dónde vive el testigo, y por qué
 *
 * El **testigo de acceso vive solo en memoria**. Guardarlo en `localStorage` lo
 * dejaría legible por cualquier script inyectado en la página, y como dura
 * quince minutos y se renueva solo, no hay nada que ganar persistiéndolo.
 *
 * El **de refresco sí se persiste**, porque sin él recargar la página obligaría
 * a escribir la contraseña otra vez. Es el compromiso habitual: se acepta ese
 * riesgo a cambio de una sesión utilizable, y se compensa con rotación en cada
 * canje y detección de reúso en el servidor . Si alguien copia un testigo
 * de refresco, en cuanto el legítimo lo canjee, la familia entera se revoca.
 */
@Injectable({ providedIn: 'root' })
export class AuthStore {
  private static readonly CLAVE_REFRESCO = 'ethk.refresco';

  private readonly accessToken = signal<string | null>(null);
  private readonly perfilState = signal<Perfil | null>(null);

  readonly perfil = this.perfilState.asReadonly();
  readonly autenticado = computed(() => this.accessToken() !== null);
  readonly empresa = computed(() => this.perfilState()?.empresa ?? null);
  readonly rol = computed(() => this.perfilState()?.rol ?? null);
  readonly habilitacion = computed(() => this.perfilState()?.habilitacion ?? null);

  private readonly permisos = computed(
    () => new Set(this.perfilState()?.permisos ?? []),
  );

  get testigo(): string | null {
    return this.accessToken();
  }

  get refresco(): string | null {
    try {
      return localStorage.getItem(AuthStore.CLAVE_REFRESCO);
    } catch {
      // Modo privado, o almacenamiento bloqueado por el navegador. No es un
      // error: significa que la sesión no sobrevive a una recarga.
      return null;
    }
  }

  /**
   * Único modo válido de decidir qué se muestra.
   *
   * Y solo eso: ocultar un control es comodidad, no seguridad. Cualquiera puede
   * llamar a la API con curl sin pasar por el navegador, así que la API vuelve
   * a comprobar el permiso siempre .
   */
  puede(...permisos: string[]): boolean {
    const mios = this.permisos();
    return permisos.some((permiso) => mios.has(permiso));
  }

  /** Si su habilitación alcanza un nivel de confidencialidad. */
  alcanza(clasificacion: string): boolean {
    const niveles = ['publico', 'interno', 'confidencial', 'restringido'];
    const techo = niveles.indexOf(this.habilitacion() ?? '');
    const piso = niveles.indexOf(clasificacion);
    return techo >= 0 && piso >= 0 && techo >= piso;
  }

  abrirSesion(sesion: Sesion): void {
    this.accessToken.set(sesion.access_token);
    if (sesion.refresh_token) {
      this.guardarRefresco(sesion.refresh_token);
    } else {
      // Una respuesta sin refresco no debe heredar el de una sesión anterior.
      try {
        localStorage.removeItem(AuthStore.CLAVE_REFRESCO);
      } catch {
        // Nada que limpiar si el almacenamiento no está disponible.
      }
    }
  }

  fijarPerfil(perfil: Perfil): void {
    this.perfilState.set(perfil);
  }

  renovar(testigo: string, refresco: string): void {
    this.accessToken.set(testigo);
    this.guardarRefresco(refresco);
  }

  cerrarSesion(): void {
    this.accessToken.set(null);
    this.perfilState.set(null);
    try {
      localStorage.removeItem(AuthStore.CLAVE_REFRESCO);
    } catch {
      // Nada que hacer: el testigo en memoria ya se limpió, que es lo que
      // corta el acceso de verdad.
    }
  }

  private guardarRefresco(valor: string): void {
    try {
      localStorage.setItem(AuthStore.CLAVE_REFRESCO, valor);
    } catch {
      // La sesión sigue viva en memoria; solo no sobrevivirá a una recarga.
    }
  }
}
