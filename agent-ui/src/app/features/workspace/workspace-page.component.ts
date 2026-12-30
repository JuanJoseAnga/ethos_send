import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { Router, RouterLink, RouterOutlet } from '@angular/router';

import { AuthService } from '../../core/auth/auth.service';
import { AuthStore } from '../../core/auth/auth.store';
import { BrandingService } from '../../core/branding/branding.service';
import { ETIQUETA_ROL_EMPRESA } from '../../core/models/config.models';
import { WorkspaceStore } from '../../core/state/workspace.store';
import { AccountMenuComponent } from '../../shared/account-menu/account-menu.component';
import { ConfirmDialogComponent } from '../../shared/confirm/confirm-dialog.component';
import { AppNoticeComponent } from '../../shared/notice/app-notice.component';
import {
  AppShellComponent,
  ShellNavGroup,
  ShellNavItem,
} from '../../shared/shell/app-shell.component';

/** Entrada del menú con el permiso que la muestra. Es el mismo que exige el
 *  guardia de su ruta en app.routes.ts; la comprobación que vale es la de la API. */
interface EntradaMenu extends ShellNavItem {
  readonly permiso?: string;
  /** Se oculta a quien ya tiene este permiso (tiene una entrada más completa). */
  readonly salvoPermiso?: string;
}

interface GrupoMenu {
  readonly label?: string;
  readonly items: readonly EntradaMenu[];
}

@Component({
  selector: 'app-workspace-page',
  imports: [
    AccountMenuComponent,
    AppNoticeComponent,
    AppShellComponent,
    ConfirmDialogComponent,
    RouterLink,
    RouterOutlet,
  ],
  template: `
    <app-shell #shell [grupos]="grupos()">
      <a shellBrand class="shell-brand" routerLink="/inicio" [attr.aria-label]="nombreEmpresa() + ', ir a Inicio'">
        @if (branding.logoUrl(); as logo) {
          <img [src]="logo" [alt]="nombreEmpresa()" />
        } @else {
          <span class="shell-brand__initials" aria-hidden="true">{{ inicialesEmpresa() }}</span>
          <span class="shell-brand__name">{{ nombreEmpresa() }}</span>
        }
      </a>

      <ng-container shellTop>
        <span class="console-topbar__spacer"></span>
        <app-account-menu
          [nombre]="auth.perfil()?.nombre ?? null"
          [email]="auth.perfil()?.email ?? null"
          [rolLabel]="auth.perfil() ? etiquetaRol(auth.perfil()!.rol) : 'Cuenta'"
          (logout)="cerrarSesion()"
        />
      </ng-container>

      <router-outlet (activate)="shell.enfocarContenido()" />
    </app-shell>

    @if (store.aviso(); as notice) {
      <div class="toast-layer">
        <app-notice [notice]="notice" (dismiss)="store.descartarAviso()" />
      </div>
    }

    <app-confirm-dialog />
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class WorkspacePageComponent {
  readonly store = inject(WorkspaceStore);
  readonly auth = inject(AuthStore);
  readonly branding = inject(BrandingService);
  private readonly authService = inject(AuthService);
  private readonly router = inject(Router);

  readonly nombreEmpresa = computed(
    () => this.branding.nombre() ?? 'Ethos Send',
  );

  /** Sin logo, las iniciales de la empresa sobre blanco. */
  readonly inicialesEmpresa = computed(() => {
    const palabras = this.nombreEmpresa().split(/\s+/).filter(Boolean);
    const letras =
      palabras.length > 1 ? palabras[0][0] + palabras[1][0] : palabras[0]?.slice(0, 2) ?? 'N';
    return letras.toLocaleUpperCase();
  });

  private readonly menu: readonly GrupoMenu[] = [
    {
      items: [
        { path: '/inicio', label: 'Inicio', icon: 'layout-dashboard' },
        { path: '/campanas', label: 'Campañas', icon: 'send', permiso: 'campanas.ver', exact: true },
        { path: '/campanas/nueva', label: 'Nueva campaña', icon: 'plus', permiso: 'campanas.crear' },
        { path: '/envio', label: 'Envío manual', icon: 'upload', permiso: 'envio.detalle' },
        { path: '/enviar', label: 'Enviar mensajes', icon: 'send', permiso: 'envio.enviar', salvoPermiso: 'envio.detalle' },
      ],
    },
    {
      label: 'Administración',
      items: [
        { path: '/estandarizacion', label: 'Estandarización', icon: 'sparkles', permiso: 'aprendizajes.resolver' },
        { path: '/configuracion', label: 'Configuración', icon: 'settings', permiso: 'config.ver' },
        { path: '/usuarios', label: 'Usuarios', icon: 'users', permiso: 'usuarios.gestionar' },
      ],
    },
  ];

  /** Lo que decide qué se muestra es el permiso, nunca el rol. Un grupo sin
   *  entradas visibles no muestra su rótulo. */
  readonly grupos = computed<ShellNavGroup[]>(() =>
    this.menu
      .map((grupo) => ({
        ...grupo,
        items: grupo.items.filter(
          (item) =>
            (!item.permiso || this.auth.puede(item.permiso)) &&
            !(item.salvoPermiso && this.auth.puede(item.salvoPermiso)),
        ),
      }))
      .filter((grupo) => grupo.items.length > 0),
  );

  async cerrarSesion(): Promise<void> {
    await this.authService.cerrarSesion();
    this.store.reiniciar();
    await this.router.navigate(['/entrar']);
  }

  etiquetaRol(rol: string): string {
    return ETIQUETA_ROL_EMPRESA[rol] ?? rol;
  }
}
