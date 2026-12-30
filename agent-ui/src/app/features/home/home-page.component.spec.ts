import { beforeEach, describe, expect, it } from 'vitest';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Perfil } from '../../core/auth/auth.models';
import { AuthStore } from '../../core/auth/auth.store';
import { HomePageComponent } from './home-page.component';

const perfil = (rol: string, permisos: string[]): Perfil => ({
  usuario_id: 'u1',
  nombre: 'Doris',
  email: 'doris@local.com',
  empresa: { id: 'e1', slug: 'ethk' },
  rol,
  habilitacion: 'interno',
  areas: [],
  permisos,
});

const rutas = (): string[] =>
  TestBed.createComponent(HomePageComponent).componentInstance.atajosVisibles().map((a) => a.path);

describe('HomePageComponent', () => {
  beforeEach(() => {
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
  });

  it('al operador de envío solo le muestra la pantalla simple de envío', () => {
    TestBed.inject(AuthStore).fijarPerfil(perfil('operador', ['envio.ver', 'envio.enviar']));
    expect(rutas()).toEqual(['/enviar']);
  });

  it('a quien ve el detalle le muestra el envío manual completo y no la pantalla simple', () => {
    TestBed.inject(AuthStore).fijarPerfil(
      perfil('aprobador', ['envio.ver', 'envio.enviar', 'envio.detalle', 'envio.operar']),
    );
    expect(rutas()).toContain('/envio');
    expect(rutas()).not.toContain('/enviar');
  });
});
