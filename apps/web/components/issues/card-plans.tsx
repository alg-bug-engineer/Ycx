/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { useState, useRef } from "react";
import { CardMarkers, cardEdge, useCardAppearance } from "./card-markers";
import { cardStyle } from "@/helpers/card-style";
import useSWR, { mutate as refresh } from "swr";
import { ProjectService } from "@/services/project/project.service";
import { setToast } from "@plane/blocks/toast";

const api = new ProjectService();
type Card = {
  owners?: string[];
  parent_id?: string;
  id: string;
  sequence_id: number;
  name: string;
  state__group: string;
  card_plan__category: string | null;
  blocked: boolean;
  blocking: boolean;
};
type Rule = {
  starts: string;
  ends: string;
  frequency: string;
  generate: string;
  deadline: string;
  target: number;
  skip: string[];
};
type Data = {
  actual?: number;
  target?: number;
  due?: string;
  plan?: Rule;
  starts: string;
  ends: string;
  history: { day: string; number: number; actual: number; target: number; status: string }[];
};
type Props = { workspaceSlug: string; projectId: string; identifier: string; issueId?: string };
const field = "rounded-md border border-subtle bg-surface-1 px-3 py-2 text-body-sm-regular text-primary";
const fetcher = async (key: string) => (await api.get(key)).data;

function Board({ url, link, identifier }: { url: string; link: string; identifier: string }) {
  const meta = useCardAppearance(url);
  const { data, error, mutate } = useSWR<Card[]>(url, fetcher);
  const [custom, setCustom] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [scope, setScope] = useState("backlog");
  const [busy, setBusy] = useState(false);
  if (error) return <p>无法加载，请确认项目成员权限。</p>;
  if (!data) return <p>加载中…</p>;
  const categories = [
    ...new Set([
      "数据",
      "系统",
      "日常",
      ...custom,
      ...data.map((c) => c.card_plan__category).filter((x): x is string => !!x),
      "",
    ]),
  ];
  const rows = data.filter(
    (c) =>
      (scope === "all" ||
        (scope === "backlog" ? c.state__group === "backlog" : scope === "blocking" ? c.blocking : c.blocked)) &&
      (identifier + "-" + c.sequence_id + " " + c.name).toLowerCase().includes(search.trim().toLowerCase())
  );
  async function move(id: string, category: string) {
    setBusy(true);
    try {
      await api.put(url + id + "/", { category });
      await Promise.all([mutate(), refresh(url + "?appearance=1")]);
    } catch {
      setToast({ type: "error", title: "分类保存失败" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="flex flex-wrap gap-2">
        <button
          className={field}
          type="button"
          onClick={() => {
            const title = window.prompt("新分类名称（最多 32 字），分配卡片后自动保留")?.trim();
            if (title && title.length <= 32 && !categories.includes(title)) setCustom([...custom, title]);
          }}
        >
          ＋ 分类
        </button>
        <select className={field} aria-label="范围" value={scope} onChange={(e) => setScope(e.target.value)}>
          <option value="backlog">Backlog</option>
          <option value="blocking">阻塞其他卡片</option>
          <option value="blocked">被阻塞</option>
          <option value="all">所有未关闭</option>
        </select>
        <input
          type="search"
          className={field + " grow"}
          placeholder="搜索卡号或标题"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      <div className="flex gap-3 overflow-x-auto pb-3">
        {categories.map((cat) => {
          const matches = rows.filter((c) => (c.card_plan__category || "") === cat);
          return (
            <section key={cat} className="w-64 shrink-0 rounded-lg bg-layer-2 p-3">
              <h3 className="mb-3 font-medium">
                {cat || "未分类"} · {matches.length}
              </h3>
              <div className="max-h-[55vh] space-y-2 overflow-auto">
                {matches.map((c) => {
                  const style = cardStyle(
                    {
                      ...meta?.[c.id],
                      category: cat,
                      frequency: meta?.[c.id]?.frequency ?? "",
                      run: meta?.[c.id]?.run ?? false,
                    },
                    !!c.parent_id
                  );
                  return (
                    <article
                      style={cardEdge(style.accent)}
                      key={c.id}
                      className="space-y-2 rounded-md border border-subtle bg-surface-1 p-3"
                    >
                      <CardMarkers style={style} owners={c.owners} />
                      <a
                        className="block hover:text-accent-primary"
                        href={link + c.sequence_id + "/"}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <span className="block text-secondary">
                          {identifier}-{c.sequence_id}
                        </span>
                        {c.name}
                      </a>
                      <select
                        aria-label={"移动分类 " + c.sequence_id}
                        className="w-full text-secondary"
                        disabled={busy}
                        value={cat}
                        onChange={(e) => void move(c.id, e.target.value)}
                      >
                        {categories.map((x) => (
                          <option key={x} value={x}>
                            {x || "未分类"}
                          </option>
                        ))}
                      </select>
                    </article>
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>
    </>
  );
}

function Plan({ url, link }: { url: string; link: string }) {
  const { data, error, mutate } = useSWR<Data>(url, fetcher, { revalidateOnFocus: false });
  const [busy, setBusy] = useState(false);
  if (error) return <p>无法加载，请确认项目成员权限。</p>;
  if (!data) return <p>加载中…</p>;
  const plan = data.plan;
  const history = data.history ?? [];
  const passed = history.filter((r) => r.status === "达标").length;
  let streak = 0;
  for (const r of history) {
    if (r.status === "待验收") continue;
    if (r.status !== "达标") break;
    streak++;
  }
  return (
    <form
      className="space-y-4"
      onSubmit={async (e) => {
        e.preventDefault();
        const values = Object.fromEntries(new FormData(e.currentTarget));
        const payload =
          data.actual !== undefined
            ? values
            : {
                ...values,
                starts: values.starts || null,
                ends: values.ends || null,
                skip: String(values.skip)
                  .split(/[,，\s]+/)
                  .filter(Boolean),
              };
        setBusy(true);
        try {
          await api.put(url, payload);
          await Promise.all([mutate(), refresh(url.replace(/[^/]+\/$/, "") + "?appearance=1")]);
          setToast({ type: "success", title: "已保存" });
        } catch {
          setToast({ type: "error", title: "保存失败，请检查时间、日期和权限" });
        } finally {
          setBusy(false);
        }
      }}
    >
      {data.actual !== undefined ? (
        <>
          <p>
            本期目标 {data.target} · 北京时间{" "}
            {new Date(data.due!).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })} 截止
          </p>
          <label>
            实际完成量{" "}
            <input name="actual" className={field} type="number" min={0} required defaultValue={data.actual} />
          </label>
          <p>达标后仍需关单并提交结果。</p>
        </>
      ) : (
        <>
          <p className="text-secondary">
            项目管理员可设置。按北京时间生成独立子卡，继承负责人和分类。关闭父卡后停止生成。
          </p>
          <div className="grid grid-cols-2 gap-3">
            <label>
              重复频率
              <select className={field + " w-full"} name="frequency" defaultValue={plan?.frequency ?? ""}>
                <option value="">关闭重复</option>
                <option value="daily">每天</option>
                <option value="weekdays">周一至周五</option>
                <option value="weekly">每周同一天</option>
                <option value="monthly">每月同日，短月取月底</option>
              </select>
            </label>
            <label>
              每期目标
              <input
                className={field + " w-full"}
                name="target"
                type="number"
                min={1}
                required
                defaultValue={plan?.target ?? 3}
              />
            </label>
            <label>
              首次日期
              <input
                className={field + " w-full"}
                name="starts"
                type="date"
                defaultValue={plan?.starts ?? data.starts}
              />
            </label>
            <label>
              截至日期
              <input
                className={field + " w-full"}
                name="ends"
                type="date"
                defaultValue={plan?.ends ?? data.ends ?? ""}
              />
            </label>
            <label>
              生成时间
              <input
                className={field + " w-full"}
                name="generate"
                type="time"
                required
                defaultValue={plan?.generate?.slice(0, 5) ?? "08:00"}
              />
            </label>
            <label>
              当日截止
              <input
                className={field + " w-full"}
                name="deadline"
                type="time"
                required
                defaultValue={plan?.deadline?.slice(0, 5) ?? "18:00"}
              />
            </label>
          </div>
          <label className="block">
            跳过日期
            <input
              className={field + " w-full"}
              name="skip"
              placeholder="YYYY-MM-DD，多个用逗号分隔"
              defaultValue={plan?.skip.join(", ")}
            />
          </label>
        </>
      )}
      <button type="submit" disabled={busy} className={field}>
        {busy ? "保存中…" : "保存"}
      </button>
      {history.length > 0 && (
        <div className="space-y-2 border-t border-subtle pt-4">
          <p>
            累计完成 {history.reduce((sum, r) => sum + r.actual, 0)} · 按时达标 {passed}/{history.length}（
            {Math.round((100 * passed) / history.length)}%） · 连续 {streak} 期 · 逾期未完成{" "}
            {history.filter((r) => r.status === "逾期").length}
          </p>
          {history.map((r) => (
            <a
              key={r.day}
              className="flex justify-between hover:text-accent-primary"
              href={link + r.number + "/"}
              target="_blank"
              rel="noreferrer"
            >
              <span>{r.day}</span>
              <span>
                {r.actual}/{r.target}
              </span>
              <span>{r.status}</span>
            </a>
          ))}
        </div>
      )}
    </form>
  );
}

export function CardPlans({ workspaceSlug, projectId, identifier, issueId }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const title = issueId ? "周期任务" : "分类看板";
  const url = "/api/workspaces/" + workspaceSlug + "/projects/" + projectId + "/card-plans/";
  const link = "/" + workspaceSlug + "/browse/" + identifier + "-";
  return (
    <>
      <button
        type="button"
        className="shrink-0 rounded-md border border-subtle px-2 py-1 text-body-sm-medium hover:bg-layer-2"
        onClick={() => {
          setOpen(true);
          ref.current?.showModal();
        }}
      >
        {title}
      </button>
      <dialog
        ref={ref}
        aria-label={title}
        onClose={() => setOpen(false)}
        className={
          "shadow-xl m-auto max-h-[88vh] max-w-[96vw] space-y-4 overflow-auto rounded-xl bg-surface-1 p-5 text-left text-body-sm-regular text-primary backdrop:bg-black/30 " +
          (issueId ? "w-[540px]" : "w-[1150px]")
        }
      >
        <div className="flex items-center justify-between">
          <h2 className="text-h6-medium">{title}</h2>
          <button type="button" onClick={() => ref.current?.close()}>
            关闭
          </button>
        </div>
        {open &&
          (issueId ? (
            <Plan key={issueId} url={url + issueId + "/"} link={link} />
          ) : (
            <Board url={url} link={link} identifier={identifier} />
          ))}
      </dialog>
    </>
  );
}
