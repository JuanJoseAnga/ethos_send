/** Configuración que el front lee en runtime de `assets/config.json`. */
export interface UiSettings {
  apiUrl: string;
  requestTimeoutSeconds: number;
}

export type RuntimeConfig = Partial<UiSettings>;

export type NoticeKind = 'success' | 'warning' | 'error' | 'info';

export interface Notice {
  kind: NoticeKind;
  message: string;
}

/** Etiqueta legible de cada rol de empresa (los roles los define el servidor en identidad/permisos.py). */
export const ETIQUETA_ROL_EMPRESA: Record<string, string> = {
  admin: 'Administrador',
  aprobador: 'Aprobador',
  solicitante: 'Solicitante',
  operador: 'Operador de envío',
};
