/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { action, makeObservable, observable, runInAction } from "mobx";
import type { IState, TIssue } from "@plane/types";

export type IssueResult = { result_text?: string; result_attachment_id?: string };

export const resultLimit = 4000;

export function makeIssueResult(text: string, attachmentId: string): IssueResult | null {
  const note = /[^\p{C}\p{Z}]/u.test(text) ? text.trim() : "";
  if ((!note && !attachmentId) || note.length > resultLimit) return null;
  return {
    ...(note && { result_text: note }),
    ...(attachmentId && { result_attachment_id: attachmentId }),
  };
}

export function needsIssueResult(
  state: IState | undefined,
  previousId?: string | null
): state is IState & { group: "completed" | "cancelled" } {
  return !!state && state.id !== previousId && (state.group === "completed" || state.group === "cancelled");
}

export class IssueResultCancelled extends Error {}

export type ResultPrompt = {
  title: string;
  stateName: string;
  card?: { workspaceSlug: string; projectId: string; issueId: string };
  submit: (result: IssueResult) => Promise<void>;
  cancel: () => void;
};

export class IssueResultStore {
  prompt: ResultPrompt | null = null;

  constructor() {
    makeObservable(this, { prompt: observable.ref, request: action });
  }

  // No optimistic writes while the dialog is open. On failure the user can correct and retry.
  request<T>(info: Pick<ResultPrompt, "title" | "stateName" | "card">, save: (result: IssueResult) => Promise<T>) {
    return new Promise<T>((resolve, reject) => {
      if (this.prompt) {
        reject(new IssueResultCancelled());
        return;
      }
      let saving = false;
      const prompt: ResultPrompt = {
        ...info,
        submit: async (result) => {
          if (saving || this.prompt !== prompt) return;
          saving = true;
          try {
            const response = await save(result);
            runInAction(() => {
              this.prompt = null;
            });
            resolve(response);
          } finally {
            saving = false;
          }
        },
        cancel: action(() => {
          if (saving || this.prompt !== prompt) return;
          this.prompt = null;
          reject(new IssueResultCancelled());
        }),
      };
      this.prompt = prompt;
    });
  }

  async forCreation(issue: Partial<TIssue>, state: IState | undefined): Promise<IssueResult | null> {
    if (!needsIssueResult(state)) return {};
    try {
      return await this.request({ title: issue.name ?? "", stateName: state.name }, async (result) => result);
    } catch (error) {
      if (error instanceof IssueResultCancelled) return null;
      throw error;
    }
  }
}
