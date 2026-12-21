import { Injectable, signal } from '@angular/core';

import { Notice, NoticeKind } from '../models/config.models';

/**
 * Estado transversal del espacio de trabajo: por ahora, los avisos (toasts).
 * `reiniciar()` lo deja limpio al cambiar de persona o de empresa, para que
 * nada de la sesión anterior se vea en la siguiente.
 */
@Injectable({ providedIn: 'root' })
export class WorkspaceStore {
  private readonly avisoState = signal<Notice | null>(null);
  readonly aviso = this.avisoState.asReadonly();

  private temporizador: ReturnType<typeof setTimeout> | null = null;

  avisar(kind: NoticeKind, message: string): void {
    this.avisoState.set({ kind, message });
    if (this.temporizador) clearTimeout(this.temporizador);
    this.temporizador = setTimeout(() => this.avisoState.set(null), 6000);
  }

  descartarAviso(): void {
    this.avisoState.set(null);
  }

  reiniciar(): void {
    if (this.temporizador) clearTimeout(this.temporizador);
    this.avisoState.set(null);
  }
}
