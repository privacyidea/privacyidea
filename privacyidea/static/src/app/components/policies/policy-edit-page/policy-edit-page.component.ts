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
  afterNextRender,
  afterRenderEffect,
  Component,
  computed,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  Injector,
  OnDestroy,
  signal,
  viewChild
} from "@angular/core";
import { takeUntilDestroyed } from "@angular/core/rxjs-interop";

import { MatButtonModule } from "@angular/material/button";
import { MatIconModule } from "@angular/material/icon";
import { ActivatedRoute, Router } from "@angular/router";
import { ROUTE_PARAMS, ROUTE_PATHS } from "@app/route_paths";
import { CopyPolicyDialogComponent } from "@components/policies/dialogs/copy-policy-dialog/copy-policy-dialog.component";
import { SaveAndExitDialogComponent } from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { HttpErrorResponse } from "@angular/common/http";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import {
  checkAllResolversWithoutResolver,
  hasUnescapedComma,
  PolicyDetail,
  PolicyService,
  PolicyServiceInterface
} from "@services/policies/policies.service";
import { PolicyActionSearchComponent } from "./policy-action-search/policy-action-search.component";
import { PolicyPanelEditComponent, PolicyTab } from "./policy-panels/policy-panel-edit/policy-panel-edit.component";
import { PolicyTemplatePickerComponent } from "./policy-template-picker/policy-template-picker.component";
import { injectRevealInvalid } from "@utils/form-state.utils";

@Component({
  selector: "app-policy-edit-page",
  standalone: true,
  imports: [
    PolicyPanelEditComponent,
    PolicyTemplatePickerComponent,
    MatButtonModule,
    MatIconModule,
    PolicyActionSearchComponent,
    StickyHeaderDirective,
    ScrollToTopDirective
  ],
  templateUrl: "./policy-edit-page.component.html",
  styleUrl: "./policy-edit-page.component.scss"
})
export class PolicyEditPageComponent implements OnDestroy {
  private readonly policyService: PolicyServiceInterface = inject(PolicyService);
  readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly pendingChangesService = inject(PendingChangesService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly injector = inject(Injector);
  private readonly revealInvalid = injectRevealInvalid({ warning: false });

  readonly mode = signal<"create" | "edit">("create");

  readonly activeTab = signal<PolicyTab>("actions");
  readonly actionFilter = signal<string>("");

  private readonly stickyHeader = viewChild.required<ElementRef<HTMLElement>>("stickyHeader");
  private readonly panel = viewChild<PolicyPanelEditComponent>("panel");
  private readonly panelElement = viewChild("panel", { read: ElementRef<HTMLElement> });
  private readonly templatePicker = viewChild("templatePicker", { read: ElementRef<HTMLElement> });
  private readonly headerSearch = viewChild.required(PolicyActionSearchComponent);
  private readonly searchReached = signal(false);

  /**
   * The search field moves into the header once the header touches its top edge, so it is never
   * partly covered; until then the actions tab shows it above the panels it filters.
   */
  readonly searchInHeader = computed(() => this.activeTab() === "actions" && this.searchReached());

  readonly policy = signal<PolicyDetail>(this.policyService.getEmptyPolicy());
  readonly policyEdits = signal<Partial<PolicyDetail>>({});
  private editPolicyName: string | null = null;
  readonly editedPolicy = computed(() => ({ ...this.policy(), ...this.policyEdits() }));
  readonly isPolicyEdited = computed(() => Object.keys(this.policyEdits()).length > 0);
  readonly isDirty = this.isPolicyEdited;

  /**
   * The name being saved, from the save click until the save fails or the page is left. The service lists the
   * saved policy under that name right away, which must not count as a collision.
   */
  protected readonly savingName = signal<string | null>(null);

  /** Another policy already carries the entered name; the policy being edited does not collide with itself. */
  readonly nameTaken = computed(() => {
    const name = this.editedPolicy().name;
    return (
      name !== this.savingName() &&
      this.policyService.isPolicyNameTaken(name, this.mode() === "edit" ? this.policy().name : null)
    );
  });
  readonly checkAllResolversWithoutResolver = computed(() => checkAllResolversWithoutResolver(this.editedPolicy()));
  /**
   * The panel reports whether name, priority, scope and the added actions satisfy their rules, the name collision
   * included. No action value may hold an unescaped comma, since the server would split the value there. A policy
   * that checks all resolvers of a user needs a resolver.
   */
  readonly isValid = computed(
    () =>
      !!this.panel()?.valid() &&
      !Object.values(this.editedPolicy().action ?? {}).some(hasUnescapedComma) &&
      !this.checkAllResolversWithoutResolver()
  );
  /** Whether the edits can be saved now. The pending-changes dialog and the cancel dialog offer their save on it. */
  readonly canSave = computed(() => this.savingName() === null && this.isPolicyEdited() && this.isValid());
  readonly title = computed(() =>
    this.mode() === "edit"
      ? $localize`:@@policy.editPolicy:Edit Policy`
      : $localize`:@@policy.createPolicy:Create Policy`
  );

  constructor() {
    this.route.paramMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      const name = params.get(ROUTE_PARAMS.NAME);
      if (name) {
        this.mode.set("edit");
        this.editPolicyName = name;
        const policy = this.policyService.allPolicies().find((p) => p.name === name);
        if (policy) this.policy.set(policy);
      } else {
        this.mode.set("create");
        this.editPolicyName = null;
        this.policy.set(this.policyService.getEmptyPolicy());
      }
    });

    // Re-initialize once the async list arrives, but only if the user hasn't started editing yet.
    effect(() => {
      const policies = this.policyService.allPolicies();
      if (this.mode() === "edit" && this.editPolicyName && !this.isPolicyEdited()) {
        const found = policies.find((p) => p.name === this.editPolicyName);
        if (found) this.policy.set(found);
      }
    });

    // Layout shifts move the field without a scroll event, and a recreated action tab brings a new
    // anchor. Observing it fires once right away, so a returning tab is checked on arrival.
    afterRenderEffect((onCleanup) => {
      const elements = [
        this.stickyHeader().nativeElement,
        this.templatePicker()?.nativeElement,
        this.panelElement()?.nativeElement,
        this.panel()?.searchAnchor()
      ];
      const observer = new ResizeObserver(() => this.updateSearchReached());
      elements.forEach((element) => element && observer.observe(element));
      onCleanup(() => observer.disconnect());
    });

    this.pendingChangesService.registerHasChanges(() => this.isDirty());
    this.pendingChangesService.registerValidChanges(() => this.canSave());
    this.pendingChangesService.registerSave(() => this.onSave());
  }

  updateSearchReached(): void {
    const anchor = this.panel()?.searchAnchor();
    const headerBottom = this.stickyHeader().nativeElement.getBoundingClientRect().bottom;
    const reached = !!anchor && anchor.getBoundingClientRect().top <= headerBottom;
    if (reached === this.searchReached()) return;

    const focus = this.visibleSearch()?.focusState();
    this.searchReached.set(reached);
    if (focus) {
      afterNextRender(() => this.visibleSearch()?.takeFocus(focus), { injector: this.injector });
    }
  }

  private visibleSearch(): PolicyActionSearchComponent | undefined {
    return this.searchInHeader() ? this.headerSearch() : this.panel()?.searchField();
  }

  ngOnDestroy(): void {
    this.pendingChangesService.clearAllRegistrations();
  }

  addPolicyEdit(edits: Partial<PolicyDetail>): void {
    this.policyEdits.set({ ...this.policyEdits(), ...edits });
  }

  onAction(value: "submit" | null): void {
    if (value !== "submit") return;
    this.onSave();
  }

  /** Why a save is refused: a rule of the panel's fields, an action value with a comma, or a missing resolver. */
  private refusalWarning(): string {
    if (!this.panel()?.valid()) {
      return $localize`:@@token.pleaseFillAll:Please fill in all required fields or correct invalid entries.`;
    }
    return this.checkAllResolversWithoutResolver()
      ? $localize`:@@policy.saveNeedsResolverForCheckAllResolvers:Select a resolver on the Conditions tab, or clear "Check all possible resolvers of a user".`
      : $localize`:@@policy.actionValueCommaEscape:Commas are not allowed in action values. Write a comma as \\,`;
  }

  async onSave(): Promise<boolean> {
    // A second save while one is running is a no-op, not a collision with the policy that is being saved.
    if (this.savingName() !== null) {
      return false;
    }
    // The pending-changes dialog enables its save button on the state from when it opened, so a collision that
    // the policy list revealed since then is caught here.
    if (this.nameTaken()) {
      this.notificationService.error($localize`:@@policy.nameAlreadyExists:A policy with this name already exists.`, {
        persistent: false
      });
      return false;
    }
    if (!this.isValid()) {
      this.notificationService.warning(this.refusalWarning());
      this.revealInvalid(() => this.panel()?.touchAll());
      return false;
    }
    this.savingName.set(this.editedPolicy().name);
    let success = false;
    try {
      success =
        this.mode() === "create"
          ? await this.policyService.saveNewPolicy({ ...this.policy(), ...this.policyEdits() })
          : await this.policyService.savePolicyEdits(this.policy().name, {
              ...this.policy(),
              ...this.policyEdits()
            });
    } finally {
      if (!success) {
        this.savingName.set(null);
      }
    }
    if (success) {
      this._navigateBack();
    }
    return success;
  }

  /**
   * Creates a new policy from the form as it currently is, edits not yet saved included, and leaves the policy being
   * edited as it is stored.
   */
  async onCopy(): Promise<void> {
    if (this.savingName() !== null) {
      return;
    }
    const newName = await this.dialogService.openDialogAsync({
      component: CopyPolicyDialogComponent,
      data: this.policy().name
    });
    if (!newName || this.savingName() !== null) {
      return;
    }
    this.savingName.set(newName);
    const created = await this.policyService.saveNewPolicy({ ...this.editedPolicy(), name: newName });
    if (created) {
      this._navigateBack();
    } else {
      this.savingName.set(null);
    }
  }

  onCancel(): void {
    if (!this.isDirty()) {
      this._navigateBack();
      return;
    }
    this.dialogService
      .openDialog({
        component: SaveAndExitDialogComponent,
        data: {
          title: $localize`:@@common.discardChanges:Discard Changes`,
          allowSaveExit: this.canSave(),
          saveExitDisabled: !this.canSave()
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (result === "save-exit") {
          if (!this.canSave()) return;
          Promise.resolve(this.pendingChangesService.save()).then((success) => {
            if (success) {
              this._navigateBack();
            }
          });
        } else if (result === "discard") {
          this._navigateBack();
        }
      });
  }

  async deletePolicy(): Promise<void> {
    const name = this.editPolicyName;
    if (!name) {
      return;
    }
    const confirmed = await this.dialogService.confirmDelete({
      title: $localize`:@@policy.deletePolicy:Delete Policy`,
      items: [name],
      itemType: $localize`:@@policy.policy:policy`
    });
    if (!confirmed) {
      return;
    }
    try {
      const response = await this.policyService.deletePolicy(name);
      if (response?.result?.error) {
        const message = response.result.error.message;
        this.notificationService.error(
          $localize`:@@policy.failedDeletePolicy:Failed to delete policy. ${message}:MESSAGE:`
        );
        return;
      }
    } catch (error) {
      const message = (error as HttpErrorResponse)?.error?.result?.error?.message || "";
      this.notificationService.error(
        $localize`:@@policy.failedDeletePolicy:Failed to delete policy. ${message}:MESSAGE:`
      );
      return;
    }
    this.notificationService.success($localize`:@@policy.policyDeleted:Policy deleted successfully.`);
    this._navigateBack();
  }

  private _navigateBack(): void {
    this.pendingChangesService.clearAllRegistrations();
    this.router.navigateByUrl(ROUTE_PATHS.POLICIES);
  }
}
