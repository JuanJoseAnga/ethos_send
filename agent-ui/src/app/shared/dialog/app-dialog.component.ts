import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  HostListener,
  input,
  output,
  viewChild,
} from '@angular/core';

import { IconComponent } from '../icon/icon.component';

let siguienteId = 0;

/**
 * Diálogo de Nexus (diseno-gestor.pen, diálogos «Nueva serie», «Exportar
 * expediente»…): velo oscuro, caja blanca con cabecera, cuerpo y pie.
 *
 * Proyecciones: el contenido va al cuerpo y `[dialogFooter]` al pie. Se cierra
 * con Escape, con la X o haciendo clic en el velo; quien lo usa decide qué
 * hacer al cerrar con `(cerrar)`.
 */
@Component({
  selector: 'app-dialog',
  imports: [IconComponent],
  template: `
    <div class="nx-dialog-backdrop" role="presentation" (click)="cerrar.emit()">
      <section
        #caja
        class="nx-dialog"
        tabindex="-1"
        role="dialog"
        aria-modal="true"
        [attr.aria-labelledby]="idTitulo"
        [style.width.px]="ancho()"
        (click)="$event.stopPropagation()"
      >
        <header class="nx-dialog__head">
          <div>
            <h2 [id]="idTitulo">{{ titulo() }}</h2>
            @if (subtitulo()) {
              <p>{{ subtitulo() }}</p>
            }
          </div>
          <button type="button" class="nx-icon-btn" aria-label="Cerrar" (click)="cerrar.emit()">
            <app-icon name="close" [size]="16" />
          </button>
        </header>
        <div class="nx-dialog__body">
          <ng-content />
        </div>
        <footer class="nx-dialog__foot">
          <ng-content select="[dialogFooter]" />
        </footer>
      </section>
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AppDialogComponent implements AfterViewInit {
  readonly titulo = input.required<string>();
  readonly subtitulo = input<string | null>(null);
  readonly ancho = input(560);
  readonly cerrar = output<void>();

  readonly idTitulo = `nx-dialog-${++siguienteId}`;
  private readonly caja = viewChild.required<ElementRef<HTMLElement>>('caja');

  /** Lleva el foco al primer campo; si no hay, a la caja, para que el lector
   *  de pantalla anuncie el diálogo y Escape funcione de inmediato. */
  ngAfterViewInit(): void {
    const caja = this.caja().nativeElement;
    const campo = caja.querySelector<HTMLElement>(
      '.nx-dialog__body input, .nx-dialog__body select, .nx-dialog__body textarea',
    );
    (campo ?? caja).focus();
  }

  @HostListener('document:keydown.escape')
  alEscape(): void {
    this.cerrar.emit();
  }
}
