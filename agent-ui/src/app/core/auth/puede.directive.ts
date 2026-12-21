import {
  Directive,
  effect,
  inject,
  input,
  TemplateRef,
  ViewContainerRef,
} from '@angular/core';

import { AuthStore } from './auth.store';

/**
 * Muestra un elemento solo si el usuario tiene el permiso.
 *
 *     <button *appPuede="'eliminacion.aprobar'" (click)="aprobar()">
 *       Aprobar eliminación
 *     </button>
 *
 * Pregunta siempre por el **permiso**, nunca por el rol: con siete roles
 * previstos, esparcir `rol === 'org_admin'` por los componentes significa que
 * añadir el octavo obliga a tocar cuarenta archivos en vez de uno (§4.3).
 */
@Directive({ selector: '[appPuede]', standalone: true })
export class PuedeDirective {
  private readonly store = inject(AuthStore);
  private readonly vista = inject(ViewContainerRef);
  private readonly plantilla = inject(TemplateRef<unknown>);

  readonly appPuede = input.required<string | string[]>();

  constructor() {
    // Un efecto y no un setter: los permisos llegan de forma asíncrona al
    // cargar el perfil, y con un setter el control quedaría oculto para siempre
    // por haberse evaluado antes de que existiera la respuesta.
    effect(() => {
      const requeridos = this.appPuede();
      const permisos = Array.isArray(requeridos) ? requeridos : [requeridos];
      this.vista.clear();
      if (this.store.puede(...permisos)) {
        this.vista.createEmbeddedView(this.plantilla);
      }
    });
  }
}
