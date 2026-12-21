import { Injectable, signal } from '@angular/core';

/** Campo de texto dentro del diálogo, cuando la decisión necesita un motivo. */
export interface ConfirmPrompt {
  label: string;
  placeholder?: string;
  /** Con `true`, confirmar queda deshabilitado mientras el texto esté vacío.
   *  Es lo que exige el servidor en una devolución o una retención: sin motivo
   *  escrito, quien subió el documento no sabe qué corregir y el rechazo no
   *  sirve como evidencia en una auditoría. */
  required?: boolean;
  /** Un motivo se escribe en varias líneas; un valor corto, en una. */
  multiline?: boolean;
  initial?: string;
}

export interface ConfirmRequest {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  prompt?: ConfirmPrompt;
}

/** `null` = se canceló. Con `prompt`, la cadena es lo que se escribió; sin él,
 *  una cadena vacía significa simplemente «confirmado». */
export type ConfirmResult = string | null;

interface PendingConfirm extends ConfirmRequest {
  resolve: (resultado: ConfirmResult) => void;
}

/**
 * In-app confirmation dialog.
 *
 * Replaces the browser's native `confirm()` and `prompt()`, which show the
 * page origin, cannot be styled, and break the visual language mid-demo. El
 * `prompt()` nativo además no puede marcar un campo como obligatorio ni
 * explicar para qué sirve el texto: solo tiene una línea y dos botones.
 */
@Injectable({ providedIn: 'root' })
export class ConfirmService {
  private readonly pendingState = signal<PendingConfirm | null>(null);
  readonly pending = this.pendingState.asReadonly();

  /** Sí o no. */
  ask(request: ConfirmRequest): Promise<boolean> {
    return this.abrir(request).then((resultado) => resultado !== null);
  }

  /** Sí con un texto, o no. Devuelve `null` si se canceló. */
  askText(request: ConfirmRequest & { prompt: ConfirmPrompt }): Promise<ConfirmResult> {
    return this.abrir(request);
  }

  private abrir(request: ConfirmRequest): Promise<ConfirmResult> {
    return new Promise<ConfirmResult>((resolve) => {
      this.pendingState.set({ ...request, resolve });
    });
  }

  respond(resultado: ConfirmResult): void {
    const pending = this.pendingState();
    this.pendingState.set(null);
    pending?.resolve(resultado);
  }
}
