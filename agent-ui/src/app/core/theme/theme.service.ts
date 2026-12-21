import { Injectable, signal } from '@angular/core';

export type Tema = 'claro' | 'oscuro';

const CLAVE_TEMA = 'ethk.tema';

/**
 * Alterna `data-theme` en `<html>`, el único gancho que `_base.scss` reconoce
 * (§comentario junto a `@mixin ethonik-dark`). Deliberadamente sin una opción
 * "automático" que siga `prefers-color-scheme`: ese mismo comentario explica
 * que auto-activar oscuro por preferencia del sistema se probó antes y dejó
 * texto claro sobre superficies claras en cada componente que todavía fija su
 * color con hex literal en vez de `var(--surface)`/`var(--text)` — el cambio
 * de tema tiene que seguir siendo una elección explícita hasta que esa
 * migración termine.
 */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly temaState = signal<Tema>(this.leerGuardado());
  readonly tema = this.temaState.asReadonly();

  constructor() {
    this.aplicar(this.temaState());
  }

  fijar(tema: Tema): void {
    this.temaState.set(tema);
    this.aplicar(tema);
    try {
      localStorage.setItem(CLAVE_TEMA, tema);
    } catch {
      // Sin persistencia entre recargas; el tema elegido sigue activo en esta pestaña.
    }
  }

  alternar(): void {
    this.fijar(this.temaState() === 'oscuro' ? 'claro' : 'oscuro');
  }

  private aplicar(tema: Tema): void {
    if (typeof document === 'undefined') return;
    document.documentElement.setAttribute('data-theme', tema === 'oscuro' ? 'dark' : 'light');
  }

  private leerGuardado(): Tema {
    try {
      const valor = localStorage.getItem(CLAVE_TEMA);
      if (valor === 'claro' || valor === 'oscuro') return valor;
    } catch {
      // Modo privado o almacenamiento bloqueado: se abre en claro.
    }
    return 'claro';
  }
}
