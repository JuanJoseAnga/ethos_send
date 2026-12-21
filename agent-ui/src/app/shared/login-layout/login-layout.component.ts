import { ChangeDetectionStrategy, Component, input } from '@angular/core';

import { IconComponent, IconName } from '../icon/icon.component';

export interface PuntoDeMarca {
  readonly icono: IconName;
  readonly texto: string;
}

/**
 * Estructura común de los inicios de sesión de Nexus: el panel verde de marca
 * a la izquierda, con «Nexus by Ethonik», el mensaje y tres puntos, y a la
 * derecha el formulario que cada pantalla proyecta. Lo usan el login de
 * empresa y el de la consola de plataforma, que solo cambian el mensaje y el
 * formulario. Los estilos viven en `styles/_login.scss`.
 */
@Component({
  selector: 'app-login-layout',
  imports: [IconComponent],
  template: `
    <div class="login-shell">
      <aside class="login-brand">
        <p class="login-brand__mark">Ethos Send <span>by Ethonik</span></p>

        <div class="login-brand__pitch">
          <p class="login-brand__eyebrow">{{ antetitulo() }}</p>
          <h1>{{ titulo() }}</h1>
          <p>{{ descripcion() }}</p>
          <ul class="login-brand__points">
            @for (punto of puntos(); track punto.texto) {
              <li>
                <span><app-icon [name]="punto.icono" [size]="15" /></span>
                {{ punto.texto }}
              </li>
            }
          </ul>
        </div>

        <small class="login-brand__foot">
          © {{ anio }} Ethos Send by Ethonik · Todos los derechos reservados
        </small>
      </aside>

      <main class="login-card">
        <div class="login-card__box">
          <ng-content />
        </div>
      </main>
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LoginLayoutComponent {
  readonly antetitulo = input.required<string>();
  readonly titulo = input.required<string>();
  readonly descripcion = input.required<string>();
  readonly puntos = input.required<readonly PuntoDeMarca[]>();

  readonly anio = new Date().getFullYear();
}
