/**
 * (c) NetKnights GmbH 2026,  https://netknights.it
 *
 * This code is free software; you can redistribute it and/or
 * modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
 * as published by the Free Software Foundation; either
 * version 3 of the License, or any later version.
 *
 * This code is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU AFFERO GENERAL PUBLIC LICENSE for more details.
 *
 * You should have received a copy of the GNU Affero General Public
 * License along with this program.  If not, see <http://www.gnu.org/licenses/>.
 *
 * SPDX-License-Identifier: AGPL-3.0-or-later
 **/

import {
  Component,
  computed,
  effect,
  inject,
  linkedSignal,
  OnDestroy,
  signal,
  untracked,
  WritableSignal
} from "@angular/core";
import { takeUntilDestroyed } from "@angular/core/rxjs-interop";
import { applyEach, disabled, form, FormField, required, validate } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckbox } from "@angular/material/checkbox";
import { MatSlideToggle } from "@angular/material/slide-toggle";
import { MatExpansionPanel, MatExpansionPanelHeader, MatExpansionPanelTitle } from "@angular/material/expansion";
import { MatError, MatFormField, MatHint, MatLabel } from "@angular/material/form-field";
import { MatIcon, MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatOption, MatSelect } from "@angular/material/select";
import { MatTooltip, MatTooltipModule } from "@angular/material/tooltip";
import { ActivatedRoute, Router } from "@angular/router";
import { ROUTE_PARAMS, ROUTE_PATHS } from "@app/route_paths";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyButtonComponent } from "@components/shared/copy-button/copy-button.component";
import {
  SaveAndExitDialogComponent
} from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";
import { LocalDateTimePipe } from "@components/shared/pipes/local-date-time.pipe";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import {
  EMPTY_PERIODIC_TASK,
  PERIODIC_TASK_MODULE_MAPPING,
  PeriodicTaskEdit,
  PeriodicTaskModule,
  PeriodicTaskOption,
  PeriodicTaskService,
  PeriodicTaskServiceInterface
} from "@services/periodic-task/periodic-task.service";
import { SystemService } from "@services/system/system.service";
import { deepCopy } from "@utils/deep-copy.utils";
import { ERR, identifierName, requiredNonEmptyArray } from "@utils/form-rules.utils";
import { clearField, hasError, injectRevealInvalid } from "@utils/form-state.utils";
import { isTrue } from "@utils/parse-boolean-value";
import { firstValueFrom } from "rxjs";

/** The edited task. `ordering` is `null` while the number input is empty. */
type PeriodicTaskFormModel = Omit<PeriodicTaskEdit, "ordering"> & { ordering: number | null };

@Component({
  selector: "app-periodic-task-edit",
  standalone: true,
  imports: [
    ScrollToTopDirective,
    StickyHeaderDirective,
    MatButtonModule,
    MatIconModule,
    MatTooltipModule,
    MatFormField,
    MatInput,
    MatOption,
    MatSelect,
    MatLabel,
    MatCheckbox,
    MatSlideToggle,
    MatHint,
    MatError,
    MatIcon,
    MatTooltip,
    MatExpansionPanel,
    MatExpansionPanelTitle,
    MatExpansionPanelHeader,
    FormField,
    ClearableInputComponent,
    CopyButtonComponent,
    LocalDateTimePipe
  ],
  templateUrl: "./periodic-task-edit.component.html",
  styleUrl: "./periodic-task-edit.component.scss"
})
export class PeriodicTaskEditComponent implements OnDestroy {
  protected readonly periodicTaskService: PeriodicTaskServiceInterface = inject(PeriodicTaskService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly systemService = inject(SystemService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly pendingChangesService = inject(PendingChangesService);
  private readonly revealInvalid = injectRevealInvalid();

  protected readonly Object = Object;
  protected readonly hasError = hasError;
  protected readonly clearField = clearField;
  protected readonly ERR = ERR;

  isNewTask = signal<boolean>(false);
  editTask = signal<PeriodicTaskFormModel>({ ...EMPTY_PERIODIC_TASK });

  readonly title = computed(() =>
    this.isNewTask()
      ? $localize`:@@common.createPeriodic:Create Periodic Task`
      : $localize`:@@periodicTask.editPeriodicTask:Edit Periodic Task`
  );

  private originalTask: PeriodicTaskEdit = { ...EMPTY_PERIODIC_TASK };
  private editName = signal<string | null>(null);

  readonly taskExists = computed(() => {
    const name = this.editName();
    if (this.isNewTask() || !name) return false;
    return this.findTaskByName(name) !== undefined;
  });

  editTaskForm = form(this.editTask, (f) => {
    identifierName(f.name);
    required(f.taskmodule);
    required(f.interval);
    requiredNonEmptyArray(f.nodes);
    required(f.ordering);
    disabled(f.active, () => !this.authService.actionAllowed("periodictask_write"));
    // The options map must hold an entry, and every option the module requires must be present and non-empty.
    validate(f.options, (ctx) => {
      const options = ctx.value();
      const missingRequired = Object.keys(this.requiredOptions()).some((key) => !options[key]);
      return Object.keys(options).length === 0 || missingRequired ? [{ kind: ERR.required }] : [];
    });
    // Each required option reports its own error so its value input can show a message.
    applyEach(f.options, (option) =>
      required(option, { when: (ctx) => this.requiredOptions()[ctx.key()] !== undefined })
    );
  });

  taskModules: WritableSignal<PeriodicTaskModule[]> = linkedSignal({
    source: this.periodicTaskService.periodicTaskModuleResource.value,
    computation: (moduleResource) => moduleResource?.result?.value ?? []
  });

  taskModuleOptions = computed(() => this.periodicTaskService.moduleOptions()[this.editTask().taskmodule]);

  requiredOptions = computed(() => {
    const options = this.taskModuleOptions() || {};
    return Object.fromEntries(Object.entries(options).filter(([, opt]) => opt.required));
  });

  constructor() {
    this.pendingChangesService.registerHasChanges(() => this.hasChanges());
    this.pendingChangesService.registerSave(() => this.save());
    this.pendingChangesService.registerValidChanges(() => this.canSave());

    this.route.paramMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      const name = params.get(ROUTE_PARAMS.NAME);
      if (name) {
        this.isNewTask.set(false);
        this.editName.set(name);
        const found = this.findTaskByName(name);
        if (found) {
          this.loadTask(found);
        }
      } else {
        this.isNewTask.set(true);
        this.editName.set(null);
        this.loadTask({ ...EMPTY_PERIODIC_TASK });
      }
    });

    // Re-bind once the resource arrives (deep-link case).
    effect(() => {
      const resource = this.periodicTaskService.periodicTasksResource;
      if (resource.hasValue && !resource.hasValue()) return;
      const editName = this.editName();
      if (this.isNewTask() || !editName) return;
      const found = this.findTaskByName(editName);
      if (found) {
        untracked(() => {
          if (!this.hasChanges()) this.loadTask(found);
        });
      }
    });

    this.periodicTaskService.fetchAllModuleOptions();
  }

  isOptionSet(key: string): boolean {
    return Object.prototype.hasOwnProperty.call(this.editTask().options, key);
  }

  /** A bool option is on when its stored value reads as true, any other option is on while its key is present. */
  isOptionChecked(key: string, opt: PeriodicTaskOption): boolean {
    if (!this.isOptionSet(key)) return false;
    return opt.type === "bool" ? isTrue(this.editTask().options[key]) : true;
  }

  isDateValue(value: string): boolean {
    if (value === "") return false;
    return !Number.isNaN(Date.parse(value));
  }

  toggleOption(key: string, opt: PeriodicTaskOption, checked: boolean): void {
    if (opt.required) return;
    const options = { ...this.editTask().options };
    if (checked) {
      options[key] = opt.type === "bool" ? "true" : (opt.value ?? "");
    } else {
      delete options[key];
    }
    this.editTask.update((task) => ({ ...task, options }));
  }

  readonly canSave = computed(() => this.editTaskForm().valid());

  ngOnDestroy(): void {
    this.pendingChangesService.clearAllRegistrations();
  }

  hasChanges(): boolean {
    if (this.isNewTask()) {
      return JSON.stringify(this.editTask()) !== JSON.stringify(EMPTY_PERIODIC_TASK);
    }
    return JSON.stringify(this.editTask()) !== JSON.stringify(this.originalTask);
  }

  private loadTask(task: PeriodicTaskEdit): void {
    this.originalTask = task;
    this.editTask.set(deepCopy(task));
    this.editTaskForm().reset();
  }

  private findTaskByName(name: string): PeriodicTaskEdit | undefined {
    const resource = this.periodicTaskService.periodicTasksResource;
    if (resource.hasValue && !resource.hasValue()) return undefined;
    const tasks = resource.value()?.result?.value ?? [];
    return tasks.find((t) => t.name === name);
  }

  async save(): Promise<boolean> {
    if (!this.canSave()) {
      this.revealInvalid(this.editTaskForm);
      return false;
    }
    try {
      const task = this.editTask();
      const response = await firstValueFrom(
        this.periodicTaskService.savePeriodicTask({ ...task, ordering: Number(task.ordering) })
      );
      if (response?.result?.value !== undefined) {
        this.periodicTaskService.periodicTasksResource.reload();
        this.pendingChangesService.clearAllRegistrations();
        this.router.navigateByUrl(ROUTE_PATHS.CONFIGURATION_PERIODIC_TASKS);
        return true;
      }
      return false;
    } catch {
      return false;
    }
  }

  async deleteTask(): Promise<void> {
    const name = this.editName();
    const task = name ? this.findTaskByName(name) : undefined;
    if (!task || task.id === null) {
      return;
    }
    const result = await this.periodicTaskService.deleteWithConfirmDialog({ ...task, id: task.id });
    if (!result) {
      return;
    }
    this.periodicTaskService.periodicTasksResource.reload();
    this.pendingChangesService.clearAllRegistrations();
    await this.router.navigateByUrl(ROUTE_PATHS.CONFIGURATION_PERIODIC_TASKS);
  }

  onCancel(): void {
    if (!this.hasChanges()) {
      this.pendingChangesService.clearAllRegistrations();
      this.router.navigateByUrl(ROUTE_PATHS.CONFIGURATION_PERIODIC_TASKS);
      return;
    }
    this.dialogService
      .openDialog({
        component: SaveAndExitDialogComponent,
        data: {
          title: $localize`:@@common.discardChanges:Discard Changes`,
          allowSaveExit: true,
          saveExitDisabled: !this.canSave()
        }
      })
      .afterClosed()
      .subscribe(async (result) => {
        if (result === "discard") {
          this.pendingChangesService.clearAllRegistrations();
          this.router.navigateByUrl(ROUTE_PATHS.CONFIGURATION_PERIODIC_TASKS);
        } else if (result === "save-exit") {
          if (!this.canSave()) return;
          await this.save();
        }
      });
  }

  // Form actions

  onTaskModuleChange(module: string): void {
    const requiredDefaults: Record<string, string> = {};
    Object.entries(this.periodicTaskService.moduleOptions()[module] ?? {}).forEach(([key, opt]) => {
      if (opt.required) requiredDefaults[key] = opt.value ?? "";
    });
    this.editTask.update((task) => ({ ...task, options: requiredDefaults }));
  }

  getModuleLabel(module: string): string {
    return PERIODIC_TASK_MODULE_MAPPING[module as PeriodicTaskModule] ?? module;
  }
}
