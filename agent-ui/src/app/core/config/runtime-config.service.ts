import { Injectable, signal } from '@angular/core';

import { RuntimeConfig, UiSettings } from '../models/config.models';

const DEFAULT_CONFIG: UiSettings = {
  apiUrl: '/api',
  requestTimeoutSeconds: 120,
};

@Injectable({ providedIn: 'root' })
export class RuntimeConfigService {
  private readonly configState = signal<UiSettings>(DEFAULT_CONFIG);

  readonly config = this.configState.asReadonly();

  async load(): Promise<void> {
    try {
      const configUrl = new URL('assets/config.json', document.baseURI);
      const response = await fetch(configUrl, { cache: 'no-store' });
      if (!response.ok) {
        return;
      }

      const runtimeConfig = (await response.json()) as RuntimeConfig;
      this.configState.set(this.normalize(runtimeConfig));
    } catch {
      this.configState.set(DEFAULT_CONFIG);
    }
  }

  private normalize(config: RuntimeConfig): UiSettings {
    const timeout = Number(config.requestTimeoutSeconds);
    return {
      apiUrl: config.apiUrl?.trim() || DEFAULT_CONFIG.apiUrl,
      requestTimeoutSeconds:
        Number.isFinite(timeout) && timeout >= 10 && timeout <= 600
          ? timeout
          : DEFAULT_CONFIG.requestTimeoutSeconds,
    };
  }
}
