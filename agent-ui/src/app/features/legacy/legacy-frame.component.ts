import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  viewChild,
} from '@angular/core';
import { DomSanitizer, SafeResourceUrl } from '@angular/platform-browser';
import { ActivatedRoute, Router } from '@angular/router';

import { AuthService } from '../../core/auth/auth.service';
import { AuthStore } from '../../core/auth/auth.store';
import { ThemeService } from '../../core/theme/theme.service';

/**
 * Aloja una pantalla HTML del sistema anterior (campañas, envío manual) dentro
 * de la carcasa de Nexus.
 *
 * ## Cómo recibe la sesión
 *
 * El testigo de acceso vive SOLO en memoria de esta pestaña (ver `AuthStore`).
 * La página embebida no lo lee de ningún almacenamiento: se lo pide a esta
 * carcasa por `postMessage` (ver `static/puente-auth.js`), y cuando recibe un
 * 401 pide que se renueve. Así hay UN solo punto que canjea el refresco, y la
 * rotación no se rompe: dos páginas canjeando el mismo refresco a la vez se
 * leerían como robo y cerrarían la sesión.
 *
 * También le dice si la carcasa está en claro u oscuro (el modo oscuro del
 * sistema operativo no cuenta dentro de la carcasa).
 *
 * Solo se atienden mensajes del propio iframe y del mismo origen.
 */
@Component({
  selector: 'app-legacy-frame',
  template: `
    <iframe
      #marco
      class="legacy-frame"
      [src]="src"
      [title]="titulo"
    ></iframe>
  `,
  styles: `
    /* Ocupa toda la zona de contenido: pantalla menos barra superior y el relleno de .console-content. */
    :host { display: block; height: calc(var(--alto-pantalla-d, 100dvh) - var(--shell-top, 64px) - 2 * var(--content-pad-y, 24px)); min-height: 480px; }
    .legacy-frame { display: block; width: 100%; height: 100%; border: 0; background: transparent; }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LegacyFrameComponent {
  private readonly auth = inject(AuthService);
  private readonly store = inject(AuthStore);
  private readonly router = inject(Router);
  private readonly theme = inject(ThemeService);
  private readonly marco = viewChild.required<ElementRef<HTMLIFrameElement>>('marco');

  readonly src: SafeResourceUrl;
  readonly titulo: string;

  constructor() {
    const datos = inject(ActivatedRoute).snapshot.data as { pagina: string; hash?: string; titulo?: string };
    // `pagina` viene de la definición de rutas (código nuestro), nunca de la URL.
    this.src = inject(DomSanitizer).bypassSecurityTrustResourceUrl(
      `${datos.pagina}?embebido=1${datos.hash ?? ''}`,
    );
    this.titulo = datos.titulo ?? 'Pantalla';

    // Si la persona cambia claro/oscuro con la pantalla abierta, el iframe lo sigue.
    effect(() => {
      const tema = this.theme.tema();
      this.marco().nativeElement.contentWindow?.postMessage({ tipo: 'nexus:tema', tema }, location.origin);
    });

    const alMensaje = (evento: MessageEvent) => void this.atender(evento);
    window.addEventListener('message', alMensaje);
    inject(DestroyRef).onDestroy(() => window.removeEventListener('message', alMensaje));
  }

  private async atender(evento: MessageEvent): Promise<void> {
    const ventana = this.marco().nativeElement.contentWindow;
    if (evento.origin !== location.origin || evento.source !== ventana) return;
    const mensaje = evento.data as { tipo?: string; id?: number } | null;
    if (!mensaje || typeof mensaje.tipo !== 'string') return;

    if (mensaje.tipo === 'nexus:pedir-token') {
      this.responder(ventana, mensaje.id, this.store.testigo);
    } else if (mensaje.tipo === 'nexus:renovar') {
      const renovado = await this.auth.renovar();
      if (!renovado) {
        void this.router.navigate(['/entrar']);
      }
      this.responder(ventana, mensaje.id, renovado ? this.store.testigo : null);
    }
  }

  private responder(ventana: Window | null, id: number | undefined, token: string | null): void {
    ventana?.postMessage({ tipo: 'nexus:token', id, token, tema: this.theme.tema() }, location.origin);
  }
}
