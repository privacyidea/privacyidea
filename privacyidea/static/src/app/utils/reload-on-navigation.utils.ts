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
import { HttpResourceRef } from "@angular/common/http";
import { effect, inject, untracked } from "@angular/core";
import { ContentService } from "@services/content/content.service";

/**
 * Reloads the given resources whenever the user moves to another page. A resource whose request does not change
 * between the pages that show its data would otherwise keep the first response until a full page load, so changes
 * made in another tab or by another administrator never appear. reload() keeps the shown value while it loads and
 * does nothing while the resource is idle (off its pages) or already loading. Call it in an injection context.
 */
export function reloadOnNavigation(...resources: Pick<HttpResourceRef<unknown>, "reload">[]): void {
  const contentService = inject(ContentService);
  effect(() => {
    contentService.routePath();
    untracked(() => resources.forEach((resource) => resource.reload()));
  });
}
