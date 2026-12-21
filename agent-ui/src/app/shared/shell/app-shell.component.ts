import { NgTemplateOutlet } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  ElementRef,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import { RouterLink, RouterLinkActive } from '@angular/router';

import { IconComponent, IconName } from '../icon/icon.component';

export interface ShellNavItem {
  readonly path: string;
  readonly label: string;
  readonly icon: IconName;
  /** Contador opcional a la derecha (por ejemplo, revisiones pendientes). */
  readonly badge?: number | null;
  /** Activo solo con la ruta exacta, para las raíces como `/plataforma`. */
  readonly exact?: boolean;
  /** Subítems que cuelgan debajo, como «Expedientes» y «Controlados» dentro
   *  de «Documentos». Con ellos, el ítem padre no se marca activo. */
  readonly hijos?: readonly ShellNavItem[];
}

export interface ShellNavGroup {
  /** Sin rótulo, el grupo va arriba de todo, como «General» en el diseño. */
  readonly label?: string;
  readonly items: readonly ShellNavItem[];
}

const CLAVE_COLAPSADA = 'nexus.menu-colapsado';

/**
 * Carcasa común de Nexus (diseno-gestor.pen, «DS · Barra superior» y
 * «DS · Barra lateral»): barra superior blanca de lado a lado con el logo de
 * la empresa a la izquierda, y debajo la barra lateral verde con el menú por
 * grupos, la entrada del pie y los créditos.
 *
 * La usan el espacio de trabajo de una empresa y la consola de plataforma.
 * Cada uno decide su menú y lo que va en la barra superior; aquí solo vive la
 * estructura, el colapso en escritorio y el cajón en pantallas angostas.
 *
 * Proyecciones:
 *  - `[shellBrand]`: el logo o el nombre de la empresa.
 *  - `[shellTop]`: búsqueda y acciones de la barra superior.
 *  - el resto: el contenido de la pantalla.
 */
@Component({
  selector: 'app-shell',
  imports: [IconComponent, NgTemplateOutlet, RouterLink, RouterLinkActive],
  template: `
    <a class="skip-link" href="#main-content">Saltar al contenido</a>

    <div
      class="console-shell"
      [class.console-shell--nav-open]="abierta()"
      [class.console-shell--nav-collapsed]="colapsada()"
    >
      <header class="console-topbar">
        <button
          type="button"
          class="console-menu-toggle"
          aria-label="Abrir menú"
          #botonMenu
          (click)="abierta.set(true)"
        >
          <app-icon name="menu" [size]="18" />
        </button>
        <div class="console-topbar__brand">
          <ng-content select="[shellBrand]" />
        </div>
        <div class="console-topbar__tools">
          <ng-content select="[shellTop]" />
        </div>
      </header>

      <aside
        class="console-nav"
        [attr.aria-label]="etiqueta()"
        [attr.inert]="inerte() ? '' : null"
        (keydown.escape)="cerrar(true)"
      >
        <nav class="console-menu">
          @for (grupo of grupos(); track $index) {
            @if (grupo.label) {
              <p class="console-menu__label" [class.visually-hidden]="colapsada()">
                {{ grupo.label }}
              </p>
            }
            @for (item of grupo.items; track item.path) {
              <ng-container
                [ngTemplateOutlet]="enlace"
                [ngTemplateOutletContext]="{ $implicit: item }"
              />
              @if (item.hijos?.length && !colapsada()) {
                @for (hijo of item.hijos; track hijo.path) {
                  <a
                    class="console-nav__sub"
                    [routerLink]="hijo.path"
                    routerLinkActive="is-active"
                    [routerLinkActiveOptions]="{ exact: !!hijo.exact }"
                    (click)="cerrar()"
                  >
                    <span>{{ hijo.label }}</span>
                    @if (hijo.badge) {
                      <em [attr.aria-label]="hijo.badge + ' pendientes'">{{ hijo.badge }}</em>
                    }
                  </a>
                }
              }
            }
          }
        </nav>

        @if (pie(); as item) {
          <div class="console-nav__foot">
            <ng-container
              [ngTemplateOutlet]="enlace"
              [ngTemplateOutletContext]="{ $implicit: item }"
            />
          </div>
        }

        <div class="console-nav__credits">
          <p [class.visually-hidden]="colapsada()">
            <span>© {{ anio }} Ethos Send by Ethonik</span>
            <small>Todos los derechos reservados</small>
          </p>
          <button
            type="button"
            class="console-nav__collapse-toggle"
            [attr.aria-label]="colapsada() ? 'Expandir menú' : 'Contraer menú'"
            [title]="colapsada() ? 'Expandir menú' : 'Contraer menú'"
            [attr.aria-expanded]="!colapsada()"
            (click)="alternarColapso()"
          >
            <app-icon [name]="colapsada() ? 'panel-left-open' : 'panel-left-close'" [size]="17" />
          </button>
        </div>
      </aside>

      @if (abierta()) {
        <button
          type="button"
          class="console-backdrop"
          aria-label="Cerrar menú"
          (click)="cerrar(true)"
        ></button>
      }

      <div class="console-workspace">
        <ng-content select="[shellBanner]" />
        <main id="main-content" class="console-content" tabindex="-1" #contenido>
          <ng-content />
        </main>
      </div>
    </div>

    <ng-template #enlace let-item>
      <a
        [routerLink]="item.path"
        [routerLinkActive]="item.hijos?.length && !colapsada() ? [] : 'is-active'"
        [routerLinkActiveOptions]="{ exact: !!item.exact }"
        [title]="colapsada() ? item.label : ''"
        (click)="cerrar()"
      >
        <app-icon [name]="item.icon" [size]="18" />
        <span [class.visually-hidden]="colapsada()">{{ item.label }}</span>
        @if (item.badge) {
          <em [attr.aria-label]="item.badge + ' pendientes'">{{ item.badge }}</em>
        }
      </a>
    </ng-template>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'app-shell' },
})
export class AppShellComponent {
  readonly grupos = input.required<readonly ShellNavGroup[]>();
  /** La entrada fija al pie del menú, sobre la línea: «Administración». */
  readonly pie = input<ShellNavItem | null>(null);
  readonly etiqueta = input('Navegación principal');

  readonly anio = new Date().getFullYear();

  /** Cajón abierto, solo en pantallas angostas (≤ 900 px). */
  readonly abierta = signal(false);
  /** Menú de solo íconos en escritorio, para dar ancho a tablas como Documentos. */
  readonly colapsada = signal(leerColapsada());

  private readonly angosta = signal(
    typeof window !== 'undefined' && window.matchMedia('(width <= 900px)').matches,
  );
  /** En el cajón cerrado el menú solo está desplazado con CSS: `inert` evita
   *  que siga recibiendo el foco del teclado. En escritorio nunca aplica. */
  readonly inerte = computed(() => this.angosta() && !this.abierta());

  private readonly botonMenu = viewChild<ElementRef<HTMLButtonElement>>('botonMenu');
  private readonly contenido = viewChild<ElementRef<HTMLElement>>('contenido');

  constructor() {
    if (typeof window === 'undefined') return;
    const consulta = window.matchMedia('(width <= 900px)');
    const alCambiar = (evento: MediaQueryListEvent) => {
      this.angosta.set(evento.matches);
      if (!evento.matches) this.abierta.set(false);
    };
    consulta.addEventListener('change', alCambiar);
    inject(DestroyRef).onDestroy(() => consulta.removeEventListener('change', alCambiar));
  }

  alternarColapso(): void {
    const valor = !this.colapsada();
    this.colapsada.set(valor);
    try {
      localStorage.setItem(CLAVE_COLAPSADA, valor ? '1' : '0');
    } catch {
      // Sin almacenamiento (modo privado): el menú vuelve a abrirse al recargar.
    }
  }

  /** `devolverFoco` solo cuando se cierra sin navegar (Escape, fondo): al
   *  seguir un enlace, el foco lo toma el contenido nuevo. */
  cerrar(devolverFoco = false): void {
    this.abierta.set(false);
    if (devolverFoco) this.botonMenu()?.nativeElement.focus();
  }

  /** Lleva el foco al contenido tras cambiar de pantalla, para que un lector
   *  de pantalla anuncie la página nueva. */
  enfocarContenido(): void {
    this.contenido()?.nativeElement.focus({ preventScroll: true });
  }
}

function leerColapsada(): boolean {
  try {
    return typeof localStorage !== 'undefined' && localStorage.getItem(CLAVE_COLAPSADA) === '1';
  } catch {
    return false;
  }
}
