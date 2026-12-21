import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { beforeEach, describe, expect, it } from 'vitest';

import { authInterceptor } from './auth.interceptor';
import { AuthService } from './auth.service';
import { AuthStore } from './auth.store';
import { Perfil, Sesion } from './auth.models';

const sesion = (n: number): Sesion => ({
  access_token: `acceso-${n}`,
  refresh_token: `refresco-${n}`,
  token_type: 'Bearer',
  expira_en: 900,
  empresa: { id: 'e1', slug: 'ethk' },
  rol: 'admin',
  habilitacion: 'interno',
});

const perfil: Perfil = {
  usuario_id: 'u1', nombre: 'Ana', email: 'ana@local.com', empresa: { id: 'e1', slug: 'ethk' },
  rol: 'admin', habilitacion: 'interno', areas: [], permisos: ['campanas.ver'],
};

describe('AuthService + interceptor', () => {
  let http: HttpTestingController;
  let auth: AuthService;
  let store: AuthStore;

  beforeEach(() => {
    localStorage.clear();
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(withInterceptors([authInterceptor])), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    auth = TestBed.inject(AuthService);
    store = TestBed.inject(AuthStore);
  });

  const atenderYo = () => http.expectOne('/api/v1/auth/yo').flush(perfil);

  it('inicia sesión: login, luego perfil, y manda la empresa del formulario', async () => {
    const entrada = auth.iniciarSesion('ana@local.com', 'clave', 'ethk');
    const login = http.expectOne('/api/v1/auth/login');
    expect(login.request.body).toEqual({ email: 'ana@local.com', password: 'clave', empresa: 'ethk' });
    expect(login.request.headers.has('Authorization')).toBe(false);
    login.flush(sesion(1));
    await Promise.resolve();
    await Promise.resolve();
    const yo = http.expectOne('/api/v1/auth/yo');
    expect(yo.request.headers.get('Authorization')).toBe('Bearer acceso-1');
    yo.flush(perfil);
    expect((await entrada).email).toBe('ana@local.com');
    expect(store.puede('campanas.ver')).toBe(true);
  });

  it('varias renovaciones a la vez hacen UN solo canje (la rotación lo exige)', async () => {
    localStorage.setItem('ethk.refresco', 'refresco-1');
    const a = auth.renovar(), b = auth.renovar(), c = auth.renovar();
    const canje = http.expectOne('/api/v1/auth/refresh');
    expect(canje.request.body).toEqual({ refresh_token: 'refresco-1' });
    canje.flush(sesion(2));
    await Promise.resolve();
    await Promise.resolve();
    atenderYo();
    expect(await Promise.all([a, b, c])).toEqual([true, true, true]);
    expect(store.testigo).toBe('acceso-2');
    expect(store.refresco).toBe('refresco-2');
    http.expectNone('/api/v1/auth/refresh');
  });

  it('si el refresco ya no sirve, cierra la sesión', async () => {
    localStorage.setItem('ethk.refresco', 'robado');
    const r = auth.renovar();
    http.expectOne('/api/v1/auth/refresh').flush({ error: {} }, { status: 401, statusText: 'No' });
    expect(await r).toBe(false);
    expect(store.refresco).toBeNull();
    expect(store.autenticado()).toBe(false);
  });

  it('sin refresco guardado no llama al servidor', async () => {
    expect(await auth.restaurar()).toBe(false);
    http.expectNone('/api/v1/auth/refresh');
  });

  it('ante un 401 renueva una vez y reintenta con el testigo nuevo', async () => {
    store.abrirSesion(sesion(1));
    let respuesta: unknown;
    TestBed.inject(HttpTestingController);
    const cliente = (await import('@angular/common/http')).HttpClient;
    void TestBed.inject(cliente).get('/api/campanas').subscribe((r) => (respuesta = r));

    const primera = http.expectOne('/api/campanas');
    expect(primera.request.headers.get('Authorization')).toBe('Bearer acceso-1');
    primera.flush({}, { status: 401, statusText: 'No autorizado' });
    await Promise.resolve();

    http.expectOne('/api/v1/auth/refresh').flush(sesion(2));
    await new Promise((r) => setTimeout(r));
    atenderYo();
    await new Promise((r) => setTimeout(r));

    const reintento = http.expectOne('/api/campanas');
    expect(reintento.request.headers.get('Authorization')).toBe('Bearer acceso-2');
    reintento.flush({ ok: true });
    expect(respuesta).toEqual({ ok: true });
  });
});
