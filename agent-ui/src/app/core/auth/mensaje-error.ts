/**
 * Extrae el mensaje legible de un error de la API.
 *
 * La API (Flask) responde los errores de autenticación como
 * `{"error": {"codigo", "mensaje", "detalle"}}`; `HttpErrorResponse.error` trae
 * ese cuerpo. También se acepta la forma anidada en `detail` por si algún día
 * se coloca delante un proxy o framework que envuelva el cuerpo.
 */
export function mensajeDeError(error: unknown, porDefecto: string): string {
  const cuerpo = (error as { error?: unknown } | null)?.error as
    | { error?: { mensaje?: unknown }; detail?: { error?: { mensaje?: unknown } } }
    | undefined;
  const mensaje = cuerpo?.error?.mensaje ?? cuerpo?.detail?.error?.mensaje;
  if (typeof mensaje === 'string' && mensaje) return mensaje;
  // Sin respuesta del servidor (apagado, red caída) el mensaje por defecto de
  // quien llama es poco útil: decir la verdad ayuda más.
  if ((error as { status?: number } | null)?.status === 0) {
    return 'No se pudo contactar con el servidor. Comprueba que la aplicación esté en marcha.';
  }
  return porDefecto;
}
