import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-sin-permiso',
  imports: [RouterLink],
  template: `
    <section class="sin-permiso" aria-labelledby="sp-titulo">
      <h1 id="sp-titulo">No tienes permiso para ver esta pantalla</h1>
      <p>Si crees que es un error, pide a un administrador que revise tu rol.</p>
      <a routerLink="/inicio" class="button button--primary">Volver al inicio</a>
    </section>
  `,
  styles: `
    .sin-permiso { display: grid; gap: 12px; justify-items: start; max-width: 520px; margin: 12vh auto; padding: 0 20px; }
    h1 { margin: 0; font-size: 22px; }
    p { margin: 0; color: var(--text-soft); }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SinPermisoComponent {}
