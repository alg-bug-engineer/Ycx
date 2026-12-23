/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { useParams, Link } from "react-router";
import useSWR from "swr";
import { API_BASE_URL } from "@plane/constants";
import { APIService } from "@/services/api.service";

type Person = { id: string; name: string };
type Log = Person & { minutes: number; day: string };
type Change = {
  id: string;
  at: string;
  before: string | null;
  after: string | null;
  days: number;
  actor: string | null;
  owners: string[];
  reason?: string;
  editor?: string;
};
type Card = {
  id: string;
  project: string;
  code: string;
  card: string;
  title: string;
  owners: Person[];
  logs: Log[];
  estimate: number | null;
  first: string | null;
  due: string | null;
  done: string | null;
  late: number | null;
  original_late: number | null;
  delays: number | null;
  days: number | null;
  events: Change[] | null;
};
type Report = { rows: Card[]; today: string; user: string };
class Reports extends APIService {
  async read(path: string): Promise<Report> {
    return (await this.get(path)).data;
  }
  async record(path: string, body: Record<string, unknown>) {
    await this.post(path, body);
  }
}
const service = new Reports(API_BASE_URL);
const hours = (minutes: number | null) => (minutes === null ? "—" : Number((minutes / 60).toFixed(2)) + " h");
function total(values: (number | null)[]) {
  const known = values.filter((x): x is number => x !== null);
  return known.length ? known.reduce((a, b) => a + b, 0) : null;
}
const field = "rounded border border-subtle bg-surface-1 px-2 py-1.5";
const action = "rounded bg-layer-2 px-3 py-1.5 font-medium hover:bg-layer-3";
const owned = (r: Card, id: string) => !id || r.owners.some((p) => p.id === id);
const recorded = (r: Card, id: string) => r.logs.filter((l) => !id || l.id === id);
export function Delivery() {
  const { workspaceSlug } = useParams();
  const path = `/api/workspaces/${workspaceSlug}/delivery/`;
  const { data, error, mutate } = useSWR(path, (url: string) => service.read(url));
  const [project, setProject] = useState("");
  const [member, setMember] = useState("");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState("");
  const [day, setDay] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  if (error) return <p className="p-6">无法读取研发效能，请检查工作区成员权限或服务版本。</p>;
  if (!data) return <p className="p-6">正在读取工时和截止日期记录…</p>;
  const projects = new Set(data.rows.map((r) => r.code));
  const scope = data.rows.filter((r) => !project || r.code === project);
  const people = new Map(scope.flatMap((r) => [...r.owners, ...r.logs]).map((p) => [p.id, p.name]));
  const rows = scope.filter((r) => (r.card + " " + r.title).toLowerCase().includes(query.trim().toLowerCase()));
  const visible = rows.filter((r) => owned(r, member) || recorded(r, member).length);
  const cards = visible.filter((r) =>
    filter === "delay"
      ? owned(r, member) && r.delays
      : filter === "late"
        ? owned(r, member) && !r.done && r.late
        : filter === "unknown"
          ? owned(r, member) && r.events === null
          : true
  );
  const item = cards.find((r) => r.id === selected);
  const date = day || data.today;
  async function save(body: Record<string, unknown>) {
    if (!item || saving) return;
    setSaving(true);
    setMessage("");
    try {
      await service.record(path, { issue: item.id, ...body });
      setMessage("已保存");
      await mutate();
    } catch {
      setMessage("请检查日期、分钟数和权限，刷新确认保存结果。");
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="text-sm space-y-5 px-page-x py-5 text-primary">
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="项目"
          className={field}
          value={project}
          onChange={(e) => {
            setProject(e.target.value);
            setMember("");
            setSelected("");
          }}
        >
          <option value="">全部项目</option>
          {[...projects].map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
        <input
          className={field}
          aria-label="搜索卡片"
          placeholder="搜索卡号或标题"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button className={action} onClick={() => void mutate()}>
          刷新
        </button>
        <span className="text-xs text-secondary">截至 {data.today} · 全部历史 · 不含已归档、取消和草稿</span>
      </div>
      <div className="overflow-x-auto rounded-lg border border-subtle">
        <table className="w-full text-right whitespace-nowrap tabular-nums [&_td]:p-3 [&_th]:p-3">
          <thead className="bg-layer-2 text-secondary">
            <tr>
              {[
                "成员",
                "负责卡片",
                "已完成",
                "延期卡片",
                "延期次数",
                "累计顺延",
                "当前逾期",
                "按期完成率",
                "预估工时",
                "登记工时",
              ].map((h, i) => (
                <th key={h} className={i === 0 ? "text-left" : ""}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {[["", "团队合计"], ...people.entries()].map(([id, name]) => {
              const mine = rows.filter((r) => owned(r, id));
              const done = mine.filter((r) => r.done && r.first);
              const count = mine.filter((r) => r.delays !== null);
              return (
                <tr key={id} className={"border-t border-subtle " + (id === member ? "bg-layer-2 font-semibold" : "")}>
                  <td className="text-left">
                    <button
                      className="text-accent-primary"
                      onClick={() => {
                        setMember(id);
                        setFilter("");
                        setSelected("");
                      }}
                    >
                      {name}
                    </button>
                  </td>
                  <td>{mine.length}</td>
                  <td>{mine.filter((r) => r.done).length}</td>
                  <td>{count.length ? count.filter((r) => r.delays).length : "—"}</td>
                  <td>{total(mine.map((r) => r.delays)) ?? "—"}</td>
                  <td>{total(mine.map((r) => r.days)) ?? "—"} 天</td>
                  <td>{mine.filter((r) => !r.done && r.late).length}</td>
                  <td>
                    {done.length
                      ? Math.round((100 * done.filter((r) => !r.original_late).length) / done.length) + "%"
                      : "—"}
                  </td>
                  <td>{hours(total(mine.map((r) => r.estimate)))}</td>
                  <td>{hours(total(rows.flatMap((r) => recorded(r, id).map((l) => l.minutes))))}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-secondary">
        点击成员查看明细。卡片与预估按当前负责人统计，多人负责时团队只计一次。登记工时按填报人统计。按期率仅计算有首次承诺记录的已完成卡片。合计只计已知值，—
        表示无记录。
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="mr-3 font-semibold">
          {people.get(member) || "团队"} · {cards.length} 张卡片
        </h3>
        {[
          ["", "全部相关"],
          ["delay", "有延期"],
          ["late", "当前逾期"],
          ["unknown", "缺少日期历史"],
        ].map(([v, label]) => (
          <button
            key={v}
            className={action + " aria-pressed:text-accent-primary"}
            aria-pressed={filter === v}
            onClick={() => {
              setFilter(v);
              setSelected("");
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {!cards.length && <p>没有符合条件的卡片。</p>}
      {cards.map((r) => (
        <div key={r.id} className="rounded-lg border border-subtle">
          <button
            aria-expanded={item === r}
            className="flex w-full flex-wrap items-center gap-3 p-3 text-left hover:bg-layer-2"
            onClick={() => {
              setSelected(item === r ? "" : r.id);
              setDay("");
              setMessage("");
            }}
          >
            <span className="text-secondary">
              {item === r ? "−" : "+"} {r.card}
            </span>
            <strong className="min-w-48 flex-1">{r.title}</strong>
            <span>{r.owners.map((o) => o.name).join("、") || "未分配"}</span>
            <span>{r.done ? "完成 " + r.done : "截止 " + (r.due || "未排期")}</span>
            <span>{r.delays === null ? "日期历史不足" : `延期 ${r.delays} 次 · ${r.days} 天`}</span>
            {!!r.late && <strong className="text-danger-primary">逾期 {r.late} 天</strong>}
            <span>登记 {hours(total(recorded(r, member).map((l) => l.minutes)))}</span>
          </button>
          {item === r && (
            <div className="space-y-3 border-t border-subtle p-4">
              <Link className="text-accent-primary" to={`/${workspaceSlug}/projects/${r.project}/issues/${r.id}`}>
                打开 {r.card} ↗
              </Link>
              <p>
                首次承诺 {r.first || "未知"}　最终截止 {r.due || "未排期"}　相对首次承诺逾期 {r.original_late ?? "—"} 天
              </p>
              {r.events?.map((e) => (
                <form
                  key={e.id}
                  className="flex flex-wrap items-center gap-2"
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    void save({ kind: "reason", activity: e.id, note: new FormData(ev.currentTarget).get("note") });
                  }}
                >
                  <span>
                    {e.at.slice(0, 10)}　操作人 {e.actor || "未知"}　当时负责人（推算）{" "}
                    {e.owners.join("、") || "未分配或未知"}　{e.before || "未排期"} → {e.after || "未排期"}
                  </span>
                  {e.days > 0 && (
                    <>
                      顺延 {e.days} 天
                      <input
                        name="note"
                        className={field}
                        required
                        maxLength={500}
                        placeholder="延期原因"
                        defaultValue={e.reason}
                      />
                      <button disabled={saving} className={action}>
                        保存原因
                      </button>
                      {e.editor && <span>记录人 {e.editor}</span>}
                    </>
                  )}
                </form>
              ))}
              {(["estimate", "actual"] as const).map((kind) => (
                <form
                  key={kind}
                  className="flex flex-wrap items-center gap-2"
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    void save({ kind, day: date, minutes: Number(new FormData(ev.currentTarget).get("minutes")) });
                  }}
                >
                  {kind === "actual" ? (
                    <>
                      我的当日总工时
                      <input
                        type="date"
                        required
                        max={data.today}
                        className={field}
                        value={date}
                        onChange={(e) => {
                          setDay(e.target.value);
                          setMessage("");
                        }}
                      />
                    </>
                  ) : (
                    "卡片预估总工时"
                  )}
                  <input
                    key={kind + date}
                    name="minutes"
                    className={field + " w-28"}
                    type="number"
                    min={0}
                    max={kind === "actual" ? 1440 : 600000}
                    required
                    defaultValue={
                      kind === "estimate"
                        ? (r.estimate ?? "")
                        : (r.logs.find((l) => l.day === date && l.id === data.user)?.minutes ?? "")
                    }
                  />{" "}
                  分钟
                  <button className={action} disabled={saving}>
                    保存总量
                  </button>
                </form>
              ))}
              <p role="status">{message}</p>
              {r.logs.map((l) => (
                <p key={l.id + l.day}>
                  {l.day}　{l.name}　{l.minutes} 分钟
                </p>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
