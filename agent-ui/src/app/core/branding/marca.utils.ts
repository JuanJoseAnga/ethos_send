/**
 * Funciones puras para aplicar la marca de una empresa al front.
 *
 * `_base.scss` ya define toda la paleta como variables CSS en `:root`
 * (`--primary`, `--accent`, `--primary-dark`...); cada componente de la app ya
 * lee esas variables en vez de colores fijos. Personalizar la marca de una
 * empresa es, por tanto, sobrescribir esas variables en tiempo de ejecución:
 * no hace falta duplicar hojas de estilo por cliente.
 */

/** Aplica los dos colores de la marca como variables CSS en `:root`.
 *
 * El primario es la acción principal (botones, enlaces, estado activo) y de él
 * se deriva el verde oscuro de la barra lateral; el acento marca el ítem
 * activo del menú y los avisos. El fondo y las superficies NO se tiñen: el
 * diseño de Nexus es blanco de lado a lado para que cualquier logo se lea
 * bien, y los estados (vigente, en revisión, vencido) conservan sus colores
 * para que se lean igual en todas las empresas.
 */
export function aplicarColoresDeMarca(colorPrimario: string, colorAcento: string): void {
  const raiz = document.documentElement.style;
  const barraLateral = oscurecer(colorPrimario, 0.47);
  raiz.setProperty('--primary', colorPrimario);
  raiz.setProperty('--accent', colorAcento);
  raiz.setProperty('--primary-dark', barraLateral);
  raiz.setProperty('--on-primary', colorDeContraste(colorPrimario));
  raiz.setProperty('--on-accent', colorDeContraste(colorAcento));
  raiz.setProperty('--nav-bg-start', barraLateral);
  raiz.setProperty('--nav-bg-end', barraLateral);
  raiz.setProperty('--brand-tint', `color-mix(in srgb, ${colorPrimario} 9%, #ffffff)`);
  raiz.setProperty('--brand-tint-strong', `color-mix(in srgb, ${colorAcento} 12%, #ffffff)`);
  raiz.setProperty('--brand-glow', colorAcento);
  raiz.setProperty('--focus-ring', `color-mix(in srgb, ${colorPrimario} 32%, transparent)`);
}

/** Devuelve negro o blanco según el contraste con el color de fondo. */
export function colorDeContraste(colorHex: string): '#07100c' | '#ffffff' {
  const rgb = aRgb(colorHex);
  if (!rgb) return '#ffffff';
  const [r, g, b] = rgb.map((canal) => {
    const normalizado = canal / 255;
    return normalizado <= 0.04045
      ? normalizado / 12.92
      : Math.pow((normalizado + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.45 ? '#07100c' : '#ffffff';
}

/** Oscurece un color hexadecimal `#rrggbb` en la proporción indicada (0-1). */
export function oscurecer(colorHex: string, cantidad: number): string {
  const rgb = aRgb(colorHex);
  if (!rgb) return colorHex;
  const [r, g, b] = rgb;
  const oscurecerCanal = (canal: number) => Math.round(canal * (1 - cantidad));
  return aHex(oscurecerCanal(r), oscurecerCanal(g), oscurecerCanal(b));
}

function aRgb(colorHex: string): [number, number, number] | null {
  const limpio = colorHex.replace('#', '');
  if (!/^[0-9a-fA-F]{6}$/.test(limpio)) return null;
  return [
    parseInt(limpio.slice(0, 2), 16),
    parseInt(limpio.slice(2, 4), 16),
    parseInt(limpio.slice(4, 6), 16),
  ];
}

function aHex(r: number, g: number, b: number): string {
  const canal = (valor: number) => Math.max(0, Math.min(255, valor)).toString(16).padStart(2, '0');
  return `#${canal(r)}${canal(g)}${canal(b)}`;
}

/** Resuelve `logo_url` contra la URL base de la API.
 *
 * El backend devuelve una ruta relativa (`/v1/publico/marca/logo?...`) cuando
 * el logo se subió como archivo -lo sirve esta misma API, no un host externo-
 * pero sigue aceptando una URL externa completa para quien prefiera pegar un
 * enlace `https://` ya alojado en otro sitio. Las dos formas conviven en el
 * mismo campo, así que hay que distinguirlas aquí.
 */
export function resolverUrlDeLogo(apiUrl: string, logoUrl: string | null): string | null {
  if (!logoUrl) return null;
  if (/^https?:\/\//i.test(logoUrl)) return logoUrl;
  return `${apiUrl.replace(/\/$/, '')}${logoUrl}`;
}
