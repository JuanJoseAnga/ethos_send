/** Dominios de túneles/pruebas cuyo subdominio es aleatorio y nunca es un
 *  slug de empresa real — sin esto, `algo-random.trycloudflare.com` se
 *  interpretaría como la empresa "algo-random". */
const DOMINIOS_SIN_EMPRESA = ['trycloudflare.com', 'ngrok-free.app', 'ngrok.app', 'loca.lt'];

/** Nombres de subdominio del PRODUCTO, no del cliente que lo usa. */
const SUBDOMINIOS_DEL_PRODUCTO = ['www', 'api', 'app', 'rag', 'localhost'];

/**
 * Slug de empresa deducido del subdominio: `acme.ethk.ec` -> `acme`.
 * Sin subdominio (localhost, una IP, un túnel) devuelve `null` y el login pide
 * la empresa en el formulario. Debe coincidir con `empresa_del_host` del servidor.
 */
export function empresaDeHost(host: string): string | null {
  host = host.toLowerCase();
  if (!host || DOMINIOS_SIN_EMPRESA.some((dominio) => host.endsWith(dominio))) {
    return null;
  }
  const partes = host.split('.');
  // Una IPv4 (`127.0.0.1`) también tiene puntos: sin esto se leería como el
  // subdominio «127» y el login iría a una empresa que no existe.
  if (partes.every((parte) => /^\d+$/.test(parte))) {
    return null;
  }
  if (partes.length < 3 || SUBDOMINIOS_DEL_PRODUCTO.includes(partes[0])) {
    return null;
  }
  return partes[0];
}
