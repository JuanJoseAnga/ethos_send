import { describe, expect, it } from 'vitest';

import { empresaDeHost } from './empresa-host';

describe('empresaDeHost', () => {
  it('toma el subdominio como empresa', () => {
    expect(empresaDeHost('acme.ethk.ec')).toBe('acme');
  });

  it('no inventa empresa en localhost, IPs ni subdominios del producto', () => {
    for (const host of ['localhost', '127.0.0.1', '3.87.142.201', 'www.ethk.ec', 'rag.ethk.ec', 'ethk.ec', '']) {
      expect(empresaDeHost(host), host).toBeNull();
    }
  });

  it('ignora túneles de desarrollo', () => {
    expect(empresaDeHost('azul-rojo-12.trycloudflare.com')).toBeNull();
    expect(empresaDeHost('algo.ngrok-free.app')).toBeNull();
  });
});
