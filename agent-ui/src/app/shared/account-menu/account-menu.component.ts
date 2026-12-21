import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  HostListener,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';

import { ThemeService } from '../../core/theme/theme.service';
import { IconComponent } from '../icon/icon.component';

/**
 * Menú de cuenta: el chip de usuario del extremo derecho de la barra superior
 * (avatar, nombre y rol) con su desplegable de perfil, apariencia y cerrar
 * sesión. Lo usan el espacio de trabajo y la consola de plataforma.
 *
 * Notificaciones, atajos de teclado y cambio de contraseña se muestran como
 * próximamente: no hay endpoint ni pantalla detrás todavía, y un botón que
 * no hace nada es peor que uno marcado como pendiente.
 */
@Component({
  selector: 'app-account-menu',
  imports: [IconComponent],
  template: `
    <div class="account-menu">
      <button
        type="button"
        class="account-menu__trigger"
        [attr.aria-expanded]="open()"
        aria-haspopup="true"
        (click)="toggle()"
      >
        <span class="account-menu__avatar" aria-hidden="true">{{ iniciales() }}</span>
        <span class="account-menu__identity">
          <strong>{{ nombre() || rolLabel() }}</strong>
          <small>{{ nombre() ? rolLabel() : (connected() ? 'Conectado' : 'Sin conexión') }}</small>
        </span>
        <app-icon name="chevron-down" [size]="16" />
      </button>

      @if (open()) {
        <div class="account-menu__panel" role="menu">
          <div class="account-menu__panel-head">
            <span class="account-menu__avatar account-menu__avatar--lg" aria-hidden="true">{{ iniciales() }}</span>
            <div>
              <strong>{{ nombre() || rolLabel() }}</strong>
              @if (email()) {
                <small>{{ email() }}</small>
              }
              @if (empresaSlug()) {
                <span class="account-menu__badge">{{ empresaSlug() }}</span>
              }
            </div>
          </div>

          <div class="account-menu__row">
            <span><app-icon name="moon" [size]="15" /> Apariencia</span>
            <span class="account-menu__switch" role="group" aria-label="Apariencia">
              <button
                type="button"
                [class.is-active]="theme.tema() === 'claro'"
                [attr.aria-pressed]="theme.tema() === 'claro'"
                (click)="theme.fijar('claro')"
              >
                <app-icon name="sun" [size]="12" /> Claro
              </button>
              <button
                type="button"
                [class.is-active]="theme.tema() === 'oscuro'"
                [attr.aria-pressed]="theme.tema() === 'oscuro'"
                (click)="theme.fijar('oscuro')"
              >
                <app-icon name="moon" [size]="12" /> Oscuro
              </button>
            </span>
          </div>

          <button type="button" role="menuitem" class="account-menu__item" disabled>
            <app-icon name="bell" [size]="15" />
            Notificaciones
            <em>Próximamente</em>
          </button>
          <button type="button" role="menuitem" class="account-menu__item" disabled>
            <app-icon name="keyboard" [size]="15" />
            Atajos de teclado
            <em>Próximamente</em>
          </button>
          <button type="button" role="menuitem" class="account-menu__item" disabled>
            <app-icon name="key" [size]="15" />
            Cambiar contraseña
            <em>Próximamente</em>
          </button>

          <div class="account-menu__divider"></div>

          <button
            type="button"
            role="menuitem"
            class="account-menu__item account-menu__item--danger"
            (click)="logout.emit(); open.set(false)"
          >
            <app-icon name="log-out" [size]="15" />
            Cerrar sesión
          </button>
        </div>
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AccountMenuComponent {
  private readonly host = inject(ElementRef<HTMLElement>);
  protected readonly theme = inject(ThemeService);

  readonly nombre = input<string | null>(null);
  readonly email = input<string | null>(null);
  readonly empresaSlug = input<string | null>(null);
  readonly rolLabel = input('Cuenta');
  readonly connected = input(true);

  readonly logout = output<void>();

  readonly open = signal(false);

  /** Dos iniciales del nombre («Adrián Villacrés» → «AV»); sin nombre, las
   *  del rol, para que el avatar nunca quede vacío. */
  readonly iniciales = computed(() => {
    const fuente = (this.nombre() || this.rolLabel()).trim();
    const palabras = fuente.split(/\s+/).filter(Boolean);
    const letras =
      palabras.length > 1 ? [palabras[0][0], palabras[palabras.length - 1][0]] : [fuente[0]];
    return letras.join('').toLocaleUpperCase() || '·';
  });

  toggle(): void {
    this.open.update((valor) => !valor);
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: MouseEvent): void {
    if (this.open() && !this.host.nativeElement.contains(event.target as Node)) {
      this.open.set(false);
    }
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    this.open.set(false);
  }
}
