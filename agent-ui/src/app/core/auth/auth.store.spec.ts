import { beforeEach, describe, expect, it } from 'vitest';
import { TestBed } from '@angular/core/testing';

import { Perfil, Sesion } from './auth.models';
import { AuthStore } from './auth.store';

const sesion: Sesion = {
  access_token: 'acceso-1',
  refresh_token: 'refresco-1',
  token_type: 'Bearer',
  expira_en: 900,
  empresa: { id: 'e1', slug: 'ethk' },
  rol: 'aprobador',
  habilitacion: 'interno',
};

const perfil: Perfil = {
  usuario_id: 'u1',
  nombre: 'Ana',
  email: 'ana@local.com',
  empresa: { id: 'e1', slug: 'ethk' },
  rol: 'aprobador',
  habilitacion: 'interno',
  areas: [],
  permisos: ['campanas.ver', 'campanas.aprobar'],
};

describe('AuthStore', () => {
  let store: AuthStore;

  beforeEach(() => {
    localStorage.clear();
    TestBed.resetTestingModule();
    store = TestBed.inject(AuthStore);
  });

  it('guarda el refresco en localStorage pero NUNCA el testigo de acceso', () => {
    store.abrirSesion(sesion);
    expect(store.testigo).toBe('acceso-1');
    expect(store.refresco).toBe('refresco-1');
    const guardado = JSON.stringify(Object.entries(localStorage));
    expect(guardado).toContain('refresco-1');
    expect(guardado).not.toContain('acceso-1');
  });

  it('decide por permiso, no por rol', () => {
    store.abrirSesion(sesion);
    store.fijarPerfil(perfil);
    expect(store.puede('campanas.aprobar')).toBe(true);
    expect(store.puede('usuarios.gestionar')).toBe(false);
    expect(store.puede('usuarios.gestionar', 'campanas.ver')).toBe(true); // cualquiera de la lista
  });

  it('cerrar sesión limpia memoria y almacenamiento', () => {
    store.abrirSesion(sesion);
    store.fijarPerfil(perfil);
    store.cerrarSesion();
    expect(store.autenticado()).toBe(false);
    expect(store.testigo).toBeNull();
    expect(store.refresco).toBeNull();
    expect(store.puede('campanas.ver')).toBe(false);
  });

  it('una respuesta sin refresco no hereda el de una sesión anterior', () => {
    store.abrirSesion(sesion);
    store.abrirSesion({ ...sesion, refresh_token: '' });
    expect(store.refresco).toBeNull();
  });
});
