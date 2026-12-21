import { ChangeDetectionStrategy, Component, input, output } from '@angular/core';

import { Notice } from '../../core/models/config.models';
import { IconComponent, IconName } from '../icon/icon.component';

@Component({
  selector: 'app-notice',
  imports: [IconComponent],
  template: `
    <div class="notice" [class]="'notice notice--' + notice().kind" role="status">
      <span class="notice__icon" aria-hidden="true">
        <app-icon [name]="icon" [size]="14" />
      </span>
      <span class="notice__text">{{ notice().message }}</span>
      <button type="button" class="notice__close" aria-label="Cerrar aviso" (click)="dismiss.emit()">
        <app-icon name="close" [size]="13" />
      </button>
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AppNoticeComponent {
  readonly notice = input.required<Notice>();
  readonly dismiss = output<void>();

  get icon(): IconName {
    const icons: Record<Notice['kind'], IconName> = {
      success: 'check',
      warning: 'alert',
      error: 'alert',
      info: 'info',
    };
    return icons[this.notice().kind];
  }
}
