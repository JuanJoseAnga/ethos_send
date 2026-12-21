import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { Router } from '@angular/router';

import { AuthService } from '../../core/auth/auth.service';
import { mensajeDeError } from '../../core/auth/mensaje-error';
import { BrandingService } from '../../core/branding/branding.service';
import { IconComponent } from '../../shared/icon/icon.component';
import {
  LoginLayoutComponent,
  PuntoDeMarca,
} from '../../shared/login-layout/login-layout.component';

@Component({
  selector: 'app-login-page',
  imports: [IconComponent, LoginLayoutComponent, ReactiveFormsModule],
  template: `
    <app-login-layout
      antetitulo="Mensajería masiva con control"
      titulo="Tus campañas, revisadas y listas para enviar."
      descripcion="Del correo al reporte: la IA propone el mensaje, una persona lo aprueba y cada envío queda registrado con su historial."
      [puntos]="puntos"
    >
      <header class="login-header">
        <h2>Iniciar sesión</h2>
        <p>Usa tu correo institucional.</p>
      </header>

      @if (authService.empresaDelHost(); as empresa) {
        <div class="login-company">
          <div class="login-company__logo">
            @if (branding.logoUrl(); as logo) {
              <img [src]="logo" [alt]="branding.nombre() ?? empresa" />
            } @else {
              <strong>{{ branding.nombre() ?? empresa }}</strong>
            }
          </div>
          <span class="login-company__host">
            <app-icon name="globe" [size]="13" />
            {{ host }}
          </span>
        </div>
      }

      @if (errorMessage()) {
        <div class="login-error" role="alert">
          <app-icon name="alert" [size]="16" />
          <span>{{ errorMessage() }}</span>
        </div>
      }

      <form [formGroup]="loginForm" (ngSubmit)="submit()">
        @if (!authService.empresaDelHost()) {
          <div class="form-group">
            <label for="login-empresa">Empresa</label>
            <div class="login-input">
              <app-icon name="globe" [size]="16" />
              <input
                id="login-empresa"
                type="text"
                formControlName="empresa"
                placeholder="Identificador de la empresa, por ejemplo ethk"
                autocomplete="organization"
              />
            </div>
          </div>
        }

        <div class="form-group">
          <label for="login-email">Correo institucional</label>
          <div class="login-input">
            <app-icon name="mail" [size]="16" />
            <input
              id="login-email"
              type="email"
              formControlName="email"
              placeholder="nombre@empresa.com"
              autocomplete="email"
            />
          </div>
          @if (loginForm.controls.email.invalid && loginForm.controls.email.touched) {
            <small class="field-error">Ingresa un correo electrónico válido.</small>
          }
        </div>

        <div class="form-group">
          <label for="login-password">Contraseña</label>
          <div class="login-input">
            <app-icon name="lock" [size]="16" />
            <input
              id="login-password"
              [type]="showPassword() ? 'text' : 'password'"
              formControlName="password"
              placeholder="••••••••"
              autocomplete="current-password"
            />
            <button
              type="button"
              class="password-toggle"
              [attr.aria-label]="showPassword() ? 'Ocultar contraseña' : 'Mostrar contraseña'"
              [attr.aria-pressed]="showPassword()"
              (click)="showPassword.set(!showPassword())"
            >
              <app-icon [name]="showPassword() ? 'eye-off' : 'eye'" [size]="16" />
            </button>
          </div>
          @if (loginForm.controls.password.invalid && loginForm.controls.password.touched) {
            <small class="field-error">La contraseña es requerida.</small>
          }
        </div>

        <button type="submit" class="login-button" [disabled]="loginForm.invalid || loading()">
          {{ loading() ? 'Iniciando sesión…' : 'Iniciar sesión' }}
          <app-icon name="arrow-right" [size]="16" />
        </button>
      </form>

      <p class="login-security">
        <app-icon name="shield-check" [size]="14" />
        Conexión cifrada · sesión de 15 minutos renovable
      </p>
    </app-login-layout>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LoginPageComponent {
  readonly authService = inject(AuthService);
  readonly branding = inject(BrandingService);
  private readonly router = inject(Router);

  readonly loading = signal(false);
  readonly errorMessage = signal<string | null>(null);
  readonly showPassword = signal(false);
  readonly puntos: readonly PuntoDeMarca[] = [
    { icono: 'send', texto: 'Campañas de WhatsApp con límites y horarios' },
    { icono: 'badge-check', texto: 'Revisión y aprobación por otra persona' },
    { icono: 'sparkles', texto: 'Mensajes validados contra el correo original' },
  ];
  readonly host = typeof location !== 'undefined' ? location.hostname : '';

  readonly loginForm = new FormGroup({
    email: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.email],
    }),
    password: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required],
    }),
    empresa: new FormControl('ethk', {
      nonNullable: true,
    }),
  });

  async submit(): Promise<void> {
    if (this.loginForm.invalid) {
      this.loginForm.markAllAsTouched();
      return;
    }

    this.loading.set(true);
    this.errorMessage.set(null);
    const { email, password, empresa } = this.loginForm.getRawValue();

    try {
      await this.authService.iniciarSesion(email, password, empresa || 'ethk');
      await this.router.navigate(['/inicio']);
    } catch (err) {
      this.errorMessage.set(
        mensajeDeError(err, 'Credenciales incorrectas o empresa no encontrada.'),
      );
    } finally {
      this.loading.set(false);
    }
  }
}
