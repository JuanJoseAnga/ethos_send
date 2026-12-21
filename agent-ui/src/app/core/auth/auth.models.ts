/**
 * Contrato de sesión con la API (PLAN_MVP.md §4.2 y §6.1).
 *
 * El testigo lleva el rol, no la lista de permisos: esta llega aparte en
 * `/v1/auth/yo`. Así el testigo queda pequeño y un cambio en el mapa de
 * permisos surte efecto sin obligar a nadie a volver a entrar.
 */

export interface Empresa {
  readonly id: string;
  readonly slug: string;
  /** Nombre de la empresa (solo viene en `/v1/auth/yo`). */
  readonly nombre?: string;
}

/** Respuesta de `/v1/auth/login` y `/v1/auth/refresh`. */
export interface Sesion {
  readonly access_token: string;
  readonly refresh_token: string;
  readonly token_type: string;
  readonly expira_en: number;
  readonly empresa: Empresa;
  readonly rol: string;
  readonly habilitacion: string;
}

/** Respuesta de `/v1/auth/yo`: quién soy y qué puedo hacer. */
export interface Perfil {
  readonly usuario_id: string;
  /** Nombre y correo de la persona, para el chip de usuario. */
  readonly nombre: string;
  readonly email: string;
  readonly empresa: Empresa;
  readonly rol: string;
  readonly habilitacion: string;
  readonly areas: readonly string[];
  /** Resueltos en el servidor desde el rol. La UI los usa para decidir qué
   *  muestra — nunca qué permite: eso lo decide la API otra vez. */
  readonly permisos: readonly string[];
}

/** Marca de la organización, servida sin sesión para pintar el login. */
export interface Marca {
  readonly empresa: string;
  readonly nombre: string;
  readonly logo_url: string | null;
  readonly color_primario: string;
  readonly color_acento: string;
}

export interface ErrorApi {
  readonly error: {
    readonly codigo: string;
    readonly mensaje: string;
    readonly detalle: Record<string, unknown>;
  };
}
