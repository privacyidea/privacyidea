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

import { HttpClient, HttpErrorResponse, httpResource, HttpResourceRef } from "@angular/common/http";
import { computed, effect, inject, Injectable, linkedSignal, Signal, WritableSignal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContainerService, ContainerServiceInterface, ContainerTemplate } from "@services/container/container.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { reloadOnNavigation } from "@utils/reload-on-navigation.utils";
import { catchError, lastValueFrom, throwError } from "rxjs";

export interface TemplateTokenType {
  description: string;
  token_types: string[];
}

export type TemplateTokenTypes = Record<string, TemplateTokenType>;

export interface ContainerTemplateServiceInterface {
  containerTemplateBaseUrl: string;
  emptyContainerTemplate: ContainerTemplate;
  templates: WritableSignal<ContainerTemplate[]>;
  templatesResource: HttpResourceRef<PiResponse<{ templates: ContainerTemplate[] }, unknown> | undefined>;
  templateTokenTypes: Signal<TemplateTokenTypes>;
  templateTokenTypesResource: HttpResourceRef<PiResponse<TemplateTokenTypes, unknown> | undefined>;
  availableContainerTypes: Signal<string[]>;

  copyTemplate(template: ContainerTemplate, newName: string): Promise<boolean>;

  deleteTemplate(name: string): Promise<void>;

  deleteTemplates(name: string[]): Promise<void>;

  getTokenTypesForContainerType(containerType: string): string[];

  postTemplateEdits(template: ContainerTemplate): Promise<boolean>;
}

@Injectable()
export class ContainerTemplateService implements ContainerTemplateServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly containerService: ContainerServiceInterface = inject(ContainerService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly http = inject(HttpClient);

  // --- Constants & Data ---
  readonly containerTemplateBaseUrl = environment.proxyUrl + "/container/templates";
  readonly emptyContainerTemplate: ContainerTemplate = {
    container_type: "",
    default: false,
    name: "",
    template_options: {
      tokens: []
    }
  };

  // --- Resources ---

  constructor() {
    reloadOnNavigation(this.templatesResource);
    effect(() => {
      this.notificationService.handleResourceError(this.templatesResource.error(), "container templates");
    });
    effect(() => {
      this.notificationService.handleResourceError(this.templateTokenTypesResource.error(), "template token types");
    });
  }

  // --- Private Methods ---
  private _performDeleteRequest(name: string) {
    return this.http
      .delete<PiResponse<boolean>>(`${environment.proxyUrl}/container/template/${encodeURIComponent(name)}`, {
        headers: this.authService.getHeaders()
      })
      .pipe(
        catchError((error) => {
          console.warn("Failed to delete template:", error);
          return throwError(() => error);
        })
      );
  }

  readonly templatesResource = httpResource<PiResponse<{ templates: ContainerTemplate[] }>>(() => {
    if (!this.authService.actionAllowed("container_template_list")) return undefined;
    if (
      !this.contentService.onContainers() &&
      !this.contentService.onContainersCreate() &&
      !this.contentService.onAnyContainerTemplatesRoute()
    ) {
      return undefined;
    }

    let params: Record<string, string> = {};
    // The template pages need every template, since a template name is unique across the container types.
    // The container list compares containers of every type, so it needs every template too.
    if (
      !this.contentService.onAnyContainerTemplatesRoute() &&
      !this.contentService.onContainers() &&
      this.containerService.selectedContainerType()
    ) {
      params = { container_type: this.containerService.selectedContainerType()!.containerType };
    }

    return {
      url: `${this.containerTemplateBaseUrl}`,
      method: "GET",
      params: params,
      headers: this.authService.getHeaders()
    };
  });

  readonly templateTokenTypesResource = httpResource<PiResponse<TemplateTokenTypes>>(() => {
    if (!this.authService.actionAllowed("container_template_list")) return undefined;
    if (
      !this.contentService.onContainersCreate() &&
      !this.contentService.onContainersTemplates() &&
      !this.contentService.onContainersTemplatesCreate() &&
      !this.contentService.onContainersTemplatesDetails()
    ) {
      return undefined;
    }

    return {
      url: environment.proxyUrl + `/container/template/tokentypes`,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  // --- Signals & Computed ---
  readonly templates: WritableSignal<ContainerTemplate[]> = linkedSignal({
    source: () => ({
      value: this.templatesResource.hasValue() ? this.templatesResource.value() : undefined,
      isLoading: this.templatesResource.isLoading(),
      error: this.templatesResource.error()
    }),
    computation: (source, previous) => {
      if (source.error) return [];
      const templates = source.value?.result?.value?.templates;
      if (!templates) return source.isLoading ? (previous?.value ?? []) : [];
      return templates;
    }
  });

  readonly templateTokenTypes = computed<TemplateTokenTypes>(() => {
    if (!this.templateTokenTypesResource.hasValue()) return {};
    return this.templateTokenTypesResource.value()?.result?.value ?? {};
  });

  readonly availableContainerTypes = computed(() => {
    return Object.keys(this.templateTokenTypes());
  });

  // --- Public Methods ---
  copyTemplate(template: ContainerTemplate, newName: string): Promise<boolean> {
    const newTemplate: ContainerTemplate = {
      ...template,
      name: newName,
      default: false
    };
    return this.postTemplateEdits(newTemplate);
  }

  async deleteTemplate(name: string) {
    if (!this.authService.actionAllowed("container_template_delete")) {
      this.notificationService.error(
        $localize`:@@containerTemplate.youAreNotAllowedTo:You are not allowed to delete container templates.`
      );
      throw new Error("Permission denied");
    }

    try {
      await lastValueFrom(this._performDeleteRequest(name));
      this.templatesResource.reload();
      this.notificationService.success(
        $localize`:@@containerTemplate.successfullyDeletedTemplate:Successfully deleted template.`
      );
    } catch (error: unknown) {
      const message = error instanceof HttpErrorResponse ? error.error?.result?.error?.message || "" : "";
      this.notificationService.error(
        $localize`:@@containerTemplate.failedToDeleteTemplate:Failed to delete template. ${message}:MESSAGE:`
      );
      throw error;
    }
  }

  async deleteTemplates(names: string[]) {
    if (!this.authService.actionAllowed("container_template_delete")) {
      this.notificationService.error(
        $localize`:@@containerTemplate.youAreNotAllowedTo:You are not allowed to delete container templates.`
      );
      throw new Error("Permission denied");
    }

    try {
      for (const n of names) {
        await lastValueFrom(this._performDeleteRequest(n));
      }
      this.templatesResource.reload();
      this.notificationService.success(
        $localize`:@@containerTemplate.successfullyDeletedTemplates:Successfully deleted templates.`
      );
    } catch (error: unknown) {
      const message = error instanceof HttpErrorResponse ? error.error?.result?.error?.message || "" : "";
      this.notificationService.error(
        $localize`:@@containerTemplate.failedToDeleteTemplates:Failed to delete templates. ${message}:MESSAGE:`
      );
      throw error;
    }
  }

  getTokenTypesForContainerType(containerType: string): string[] {
    const tokenTypeEntry = this.templateTokenTypes()[containerType];
    return tokenTypeEntry ? tokenTypeEntry.token_types : [];
  }

  async postTemplateEdits(template: ContainerTemplate): Promise<boolean> {
    const url =
      environment.proxyUrl +
      `/container/${encodeURIComponent(template.container_type)}/template/${encodeURIComponent(template.name)}`;
    try {
      await lastValueFrom(
        this.http.post<PiResponse<{ template_id: number }>>(url, template, { headers: this.authService.getHeaders() })
      );
      this.templatesResource.reload();
      this.notificationService.success(
        $localize`:@@containerTemplate.successfullySavedTemplateEdits:Successfully saved template edits.`
      );
      return true;
    } catch (error: unknown) {
      console.warn("Failed to save template edits:", error);
      const message = error instanceof HttpErrorResponse ? error.error?.result?.error?.message || "" : "";
      this.notificationService.error(
        $localize`:@@containerTemplate.failedToSaveTemplateEdits:Failed to save template edits. ${message}:MESSAGE:`
      );
      return false;
    }
  }
}
