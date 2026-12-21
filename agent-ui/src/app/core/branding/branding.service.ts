import { inject, Injectable, signal } from '@angular/core';

import { RuntimeConfigService } from '../config/runtime-config.service';
import { aplicarColoresDeMarca, resolverUrlDeLogo } from './marca.utils';

/** Lo mínimo que hace falta de una marca (pública o de la propia empresa)
 *  para pintarla: da igual si viene de `/v1/publico/marca` (antes de entrar)
 *  o de `/v1/organizacion/marca` (ya con sesión), la aplicación es la misma. */
export interface MarcaAplicable {
  /** Slug de la empresa. Las dos rutas de la API lo devuelven. */
  readonly empresa?: string;
  readonly nombre: string;
  readonly logo_url: string | null;
  readonly color_primario: string;
  readonly color_acento: string;
}

/** Lo que se guarda entre recargas: ya resuelto, para poder pintarlo antes de
 *  que exista configuración, sesión o red. */
interface MarcaRecordada {
  readonly empresa: string | null;
  readonly nombre: string;
  readonly logoUrl: string | null;
  readonly colorPrimario: string;
  readonly colorAcento: string;
}

const CLAVE_MARCA = 'ethk.marca';

/**
 * Punto único donde la marca de una empresa se vuelve visible en el front.
 *
 * Existe aparte de `AuthStore`/`RagWorkspaceStore` porque la misma marca
 * llega por dos caminos distintos según haya sesión o no (pública antes de
 * entrar, autenticada ya dentro), y los dos deben terminar aplicando
 * exactamente lo mismo: las variables CSS y el logo que ve el login o el
 * encabezado del espacio de trabajo.
 *
 * ## Por qué recuerda la última marca
 *
 * Al recargar, la marca se pedía a la red y mientras tanto se veía la de
 * fábrica. Peor: en `localhost` o en `rag.ethonik.com` el subdominio no dice
 * de qué empresa se trata, así que la petición pública salía sin empresa, la
 * API respondía 400 y no se aplicaba nada — la marca real solo aparecía al
 * entrar al Centro de administración, que era el único lugar que la pedía.
 *
 * Ahora la última marca aplicada se guarda, se pinta al instante al arrancar y
 * aporta el slug que el subdominio no da. La red la confirma después.
 */
@Injectable({ providedIn: 'root' })
export class BrandingService {
  private readonly config = inject(RuntimeConfigService);

  private readonly logoUrlState = signal<string | null>(null);
  private readonly nombreState = signal<string | null>(null);

  /** Slug cuya marca ya llegó de la red EN ESTA carga de página. La recordada
   *  no cuenta: puede estar vieja si alguien la cambió desde otro equipo. */
  private slugConfirmado: string | null = null;

  readonly logoUrl = this.logoUrlState.asReadonly();
  readonly nombre = this.nombreState.asReadonly();

  aplicar(marca: MarcaAplicable | null): void {
    if (!marca) return;
    const logoUrl = resolverUrlDeLogo(this.config.config().apiUrl, marca.logo_url);
    this.pintar(marca.nombre, logoUrl, marca.color_primario, marca.color_acento);

    const empresa = marca.empresa ?? this.leer()?.empresa ?? null;
    if (marca.empresa) this.slugConfirmado = marca.empresa;
    this.guardar({
      empresa,
      nombre: marca.nombre,
      logoUrl,
      colorPrimario: marca.color_primario,
      colorAcento: marca.color_acento,
    });
  }

  /** Pinta la última marca aplicada, sin red ni configuración. Se llama lo
   *  primero al arrancar, para que no se vea la de fábrica ni un instante. */
  aplicarRecordada(): void {
    const recordada = this.leer();
    if (!recordada) return;
    this.pintar(
      recordada.nombre,
      recordada.logoUrl,
      recordada.colorPrimario,
      recordada.colorAcento,
    );
  }

  /** Empresa de la última marca aplicada: sustituye al subdominio cuando este
   *  no la trae. */
  slugRecordado(): string | null {
    return this.leer()?.empresa ?? null;
  }

  /** Si la marca de esta empresa ya se confirmó contra la red en esta carga. */
  confirmada(slug: string): boolean {
    return this.slugConfirmado === slug;
  }

  private pintar(
    nombre: string,
    logoUrl: string | null,
    colorPrimario: string,
    colorAcento: string,
  ): void {
    aplicarColoresDeMarca(colorPrimario, colorAcento);
    this.logoUrlState.set(logoUrl);
    this.nombreState.set(nombre);
  }

  // El almacenamiento puede no existir o estar bloqueado (modo privado,
  // política del navegador). Sin él la app funciona igual: solo vuelve a
  // pedir la marca a la red, como antes.
  private leer(): MarcaRecordada | null {
    try {
      const crudo = localStorage.getItem(CLAVE_MARCA);
      return crudo ? (JSON.parse(crudo) as MarcaRecordada) : null;
    } catch {
      return null;
    }
  }

  private guardar(marca: MarcaRecordada): void {
    try {
      localStorage.setItem(CLAVE_MARCA, JSON.stringify(marca));
    } catch {
      // Sin almacenamiento disponible: la marca ya está pintada igual.
    }
  }
}
