import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { AuthStore } from '../../core/auth/auth.store';
import { ETIQUETA_ROL_EMPRESA } from '../../core/models/config.models';
import { IconComponent, IconName } from '../../shared/icon/icon.component';

interface Atajo {
  readonly path: string;
  readonly titulo: string;
  readonly texto: string;
  readonly icono: IconName;
  readonly permiso: string;
  /** Se oculta a quien ya tiene este permiso (ve un atajo más completo). */
  readonly salvoPermiso?: string;
}

@Component({
  selector: 'app-home-page',
  imports: [IconComponent, RouterLink],
  template: `
    <section class="inicio">
      <header>
        <h1>Hola, {{ primerNombre() }}</h1>
        <p class="inicio__rol">Entraste como <strong>{{ rol() }}</strong>.</p>
      </header>

      <div class="inicio__atajos">
        @for (atajo of atajosVisibles(); track atajo.path) {
          <a class="inicio__atajo" [routerLink]="atajo.path">
            <span class="inicio__icono"><app-icon [name]="atajo.icono" [size]="20" /></span>
            <strong>{{ atajo.titulo }}</strong>
            <small>{{ atajo.texto }}</small>
          </a>
        }
      </div>
    </section>
  `,
  styles: `
    .inicio { display: grid; gap: 28px; max-width: 920px; padding: 8px 4px 32px; }
    h1 { margin: 4px 0 6px; font-size: 28px; letter-spacing: -0.02em; }
    .inicio__antetitulo { margin: 0; color: var(--accent); font-size: 12px; font-weight: 700; letter-spacing: 0.13em; text-transform: uppercase; }
    .inicio__rol { margin: 0; color: var(--text-soft); font-size: 14px; }
    .inicio__atajos { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 16px; }
    .inicio__atajo { display: grid; gap: 6px; padding: 18px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); color: var(--text); text-decoration: none; }
    .inicio__atajo:hover { border-color: var(--primary); box-shadow: 0 0 0 3px var(--focus-ring); }
    .inicio__atajo small { color: var(--text-soft); font-size: 13px; line-height: 1.45; }
    .inicio__icono { display: grid; place-items: center; width: 38px; height: 38px; border-radius: 10px; background: var(--brand-tint); color: var(--primary); }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HomePageComponent {
  private readonly auth = inject(AuthStore);

  readonly primerNombre = computed(() => (this.auth.perfil()?.nombre ?? '').split(/\s+/)[0] || 'bienvenido');
  readonly rol = computed(() => ETIQUETA_ROL_EMPRESA[this.auth.rol() ?? ''] ?? this.auth.rol() ?? '');

  /** Cada atajo se ve solo con su permiso; la API vuelve a exigirlo. */
  readonly atajos: readonly Atajo[] = [
    { path: '/campanas', titulo: 'Campañas', texto: 'Crea una campaña desde un correo, revisa el mensaje y sigue su aprobación.', icono: 'send', permiso: 'campanas.ver' },
    { path: '/campanas/nueva', titulo: 'Nueva campaña', texto: 'Pega el correo del cliente y la IA arma el brief y pide lo que falte.', icono: 'plus', permiso: 'campanas.crear' },
    { path: '/envio', titulo: 'Envío manual', texto: 'Cuentas de WhatsApp, lista de contactos, exclusiones e historial de reportes.', icono: 'upload', permiso: 'envio.detalle' },
    { path: '/enviar', titulo: 'Enviar mensajes', texto: 'Carga los contactos y el mensaje, lanza el envío y sigue su avance.', icono: 'send', permiso: 'envio.enviar', salvoPermiso: 'envio.detalle' },
    { path: '/estandarizacion', titulo: 'Estandarización', texto: 'Plantillas y reglas que la IA propone aprender de campañas cerradas.', icono: 'sparkles', permiso: 'aprendizajes.resolver' },
    { path: '/configuracion', titulo: 'Configuración', texto: 'Proveedor de IA, correo de entrada y reglas de aprobación.', icono: 'settings', permiso: 'config.ver' },
    { path: '/usuarios', titulo: 'Usuarios', texto: 'Quién puede entrar, con qué rol, y contraseñas.', icono: 'users', permiso: 'usuarios.gestionar' },
  ];

  /** Lo que decide qué se ve es el permiso, nunca el rol. */
  readonly atajosVisibles = computed(() =>
    this.atajos.filter(
      (a) => this.auth.puede(a.permiso) && !(a.salvoPermiso && this.auth.puede(a.salvoPermiso)),
    ),
  );
}
