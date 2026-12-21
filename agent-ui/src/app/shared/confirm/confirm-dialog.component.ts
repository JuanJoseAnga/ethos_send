import {
  ChangeDetectionStrategy,
  Component,
  HostListener,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';

import { ConfirmService } from './confirm.service';

@Component({
  selector: 'app-confirm-dialog',
  template: `
    @if (confirm.pending(); as request) {
      <div class="dialog-backdrop" role="presentation" (click)="cancelar()">
        <div
          class="dialog"
          role="alertdialog"
          aria-modal="true"
          aria-labelledby="dialog-title"
          aria-describedby="dialog-message"
          (click)="$event.stopPropagation()"
        >
          <h2 id="dialog-title">{{ request.title }}</h2>
          <p id="dialog-message">{{ request.message }}</p>

          @if (request.prompt; as prompt) {
            <label class="dialog__field">
              <span>
                {{ prompt.label }}
                @if (!prompt.required) {
                  <em>(opcional)</em>
                }
              </span>
              @if (prompt.multiline) {
                <textarea
                  rows="3"
                  autofocus
                  [placeholder]="prompt.placeholder ?? ''"
                  [value]="texto()"
                  (input)="texto.set(valor($event))"
                  (keydown.control.enter)="aceptar()"
                ></textarea>
              } @else {
                <input
                  type="text"
                  autofocus
                  [placeholder]="prompt.placeholder ?? ''"
                  [value]="texto()"
                  (input)="texto.set(valor($event))"
                  (keydown.enter)="aceptar()"
                />
              }
            </label>
          }

          <div class="dialog__actions">
            <button type="button" class="button button--secondary" (click)="cancelar()">
              {{ request.cancelLabel ?? 'Cancelar' }}
            </button>
            <button
              type="button"
              class="button"
              [class.button--danger]="request.danger"
              [class.button--primary]="!request.danger"
              [disabled]="!puedeAceptar()"
              [attr.autofocus]="request.prompt ? null : ''"
              (click)="aceptar()"
            >
              {{ request.confirmLabel ?? 'Confirmar' }}
            </button>
          </div>
        </div>
      </div>
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ConfirmDialogComponent {
  readonly confirm = inject(ConfirmService);
  readonly texto = signal('');

  /** Un motivo obligatorio vacío no habilita el botón: el servidor lo
   *  rechazaría igual, y es mejor decirlo antes que después. */
  readonly puedeAceptar = computed(() => {
    const prompt = this.confirm.pending()?.prompt;
    return !prompt?.required || this.texto().trim().length > 0;
  });

  constructor() {
    // Cada diálogo arranca con su propio valor inicial: sin esto, el texto del
    // anterior reaparecería en el siguiente.
    effect(() => {
      const pending = this.confirm.pending();
      this.texto.set(pending?.prompt?.initial ?? '');
    });
  }

  valor(event: Event): string {
    return (event.target as HTMLInputElement | HTMLTextAreaElement).value;
  }

  aceptar(): void {
    if (!this.puedeAceptar()) return;
    this.confirm.respond(this.texto().trim());
  }

  cancelar(): void {
    this.confirm.respond(null);
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (this.confirm.pending()) {
      this.cancelar();
    }
  }
}
