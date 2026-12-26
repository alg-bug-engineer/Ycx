/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { action, makeObservable, observable } from "mobx";
import type { CollaborationState } from "@plane/editor";

export function sessionKey(slug: string, project: string, page: string, user: string) {
  return JSON.stringify(["wiki-unconfirmed", slug, project, page, user]);
}

export function documentChanged(path: string, next: string) {
  return path.replace(/\/$/, "") !== next.replace(/\/$/, "");
}

type MarkerStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;

// Yjs already persists the editable room in IndexedDB. Keep only a pointer in
// sessionStorage. The plain-text copy is held in memory until this route ends.
export class WikiEditSession {
  private key: string;
  private storage?: MarkerStore;
  pendingRevision: string | null = null;
  private dirtyRoom?: string;
  private readText?: () => string;
  private detachedText = "";
  constructor(key: string, storage?: MarkerStore) {
    this.key = key;
    this.storage = storage;
    try {
      this.pendingRevision = storage?.getItem(key) ?? null;
    } catch {
      this.storage = undefined;
    }
    makeObservable(this, { pendingRevision: observable.ref, update: action, clear: action });
  }
  changed(revision: string) {
    return this.pendingRevision !== null && this.pendingRevision !== revision;
  }
  update(revision: string, state: Pick<CollaborationState, "pendingChanges" | "isServerSynced">) {
    if (this.changed(revision)) return;
    if (state.pendingChanges) {
      this.dirtyRoom = revision;
      if (this.pendingRevision === revision) return;
      this.pendingRevision = revision;
      try {
        this.storage?.setItem(this.key, revision);
      } catch {
        this.storage = undefined;
      }
    } else if (state.pendingChanges === false && state.isServerSynced && this.dirtyRoom === revision) {
      this.clear();
    }
  }
  bind(revision: string, readText: () => string) {
    this.readText = readText;
    return () => {
      if (this.readText !== readText) return;
      if (this.pendingRevision === revision) this.detachedText = this.text();
      this.readText = undefined;
      this.dirtyRoom = undefined;
    };
  }
  text() {
    try {
      return this.dirtyRoom !== undefined ? this.readText?.() || this.detachedText : this.detachedText;
    } catch {
      return this.detachedText;
    }
  }
  clear() {
    this.pendingRevision = null;
    this.dirtyRoom = undefined;
    this.detachedText = "";
    try {
      this.storage?.removeItem(this.key);
    } catch {
      this.storage = undefined;
    }
  }
}

export function createSession(key: string) {
  try {
    return new WikiEditSession(key, window.sessionStorage);
  } catch {
    return new WikiEditSession(key);
  }
}
