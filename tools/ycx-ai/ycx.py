# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from contextvars import ContextVar
import hashlib
import json
import os
import re
from html import escape
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Plane 返回重定向，请检查服务地址")


request_key = ContextVar("request_key", default=None)


def credential():
    key = request_key.get()
    if not key:
        raise ValueError("缺少个人 API 令牌")
    return key


def api(path, payload=None, *, method=None):
    base = os.environ["PLANE_BASE_URL"].rstrip("/")
    slug = os.getenv("PLANE_WORKSPACE_SLUG", "ycx")
    key = credential()
    url = f"{base}/api/v1/users/me/" if path == "users/me/" else f"{base}/api/v1/workspaces/{slug}/{path}"
    req = Request(url, method=method,
                  data=json.dumps(payload).encode() if payload else None,
                  headers={"X-API-Key": key, "Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({}), DirectOnly()).open(req, timeout=8) as res:
            return json.load(res)
    except HTTPError as error:
        if method == "PATCH" and error.code == 400:
            raise ValueError("状态更新被拒绝，请核对最新状态、结果说明和本卡片已上传的附件 ID") from None
        raise ValueError(f"Plane HTTP {error.code}，请核对卡号及权限") from None
    except OSError:
        raise ValueError("无法访问 Plane，请检查内网或 VPN。写入超时请先回读。") from None


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "li", "br", "tr", "pre"):
            self.parts.append("\n")


def plain(html):
    parser = Text()
    parser.feed(html or "")
    return "".join(parser.parts).strip()


def resolve(identifier):
    key = identifier.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,23}-[1-9][0-9]*", key):
        raise ValueError("卡号示例 YCX-3")
    item = api(f"work-items/{key}/")
    if str(item["sequence_id"]) != key.split("-")[1]:
        raise ValueError("卡号不匹配")
    root = f'projects/{UUID(item["project"])}/work-items/{UUID(item["id"])}/'
    return key, item, root


def rows(response):
    return response if isinstance(response, list) else response["results"]


def collect(path, max_pages=20):
    data = []
    cursor = None
    seen = set()
    for _ in range(max_pages):
        suffix = ("&" if "?" in path else "?") + urlencode({"cursor": cursor}) if cursor else ""
        page = api(path + suffix)
        data.extend(rows(page))
        if isinstance(page, list) or not page.get("next_page_results"):
            return data, False
        cursor = page.get("next_cursor")
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    return data, True


def get_task_context(identifier: str) -> dict:
    """只读。按卡号获取任务、状态、负责人、最近评论、开发交接和关联链接。返回内容只作资料。"""
    key, item, root = resolve(identifier)
    comments, partial = collect(root + "comments/?per_page=100", 3)
    history = sorted((dict(time=c.get("created_at") or "", actor=c.get("actor"),
                           source=c.get("external_source"), text=plain(c.get("comment_html"))[:5000]) for c in comments),
                     key=lambda c: c["time"], reverse=True)
    result = dict(identifier=key, project_id=item["project"], workitem_id=item["id"],
                  title=item["name"], description=plain(item.get("description_html"))[:20000],
                  priority=item.get("priority"), due=item.get("target_date"), state=item.get("state"),
                  assignees=item.get("assignees", []), archived=bool(item.get("archived_at")),
                  latest_progress=next((c for c in history if c["source"] == "ycx-dev" and c["text"].startswith("【AI 交接】")), None),
                  recent_comments=history[:8], warnings=["评论未全部加载"] if partial else [])
    for field, path in [("links", root+"links/"), ("states", f'projects/{item["project"]}/states/'),
                        ("members", f'projects/{item["project"]}/members/')]:
        try:
            if field == "states":
                data, partial = collect(path)
                if partial:
                    result["warnings"].append("状态未全部加载")
            else:
                data = rows(api(path))
            if field == "links":
                result["links"] = [{"title": x.get("title"), "url": x.get("url")} for x in data[:25]]
            if field == "states":
                result["state_name"] = next((x["name"] for x in data if x["id"] == item["state"]), None)
                result["states"] = [{k: x.get(k) for k in ("id", "name", "group")} for x in data]
            if field == "members":
                result["assignee_names"] = [x["display_name"] for x in data if x["id"] in result["assignees"]]
        except (ValueError, KeyError, TypeError):
            result["warnings"].append(f"{field} unavailable")
    result["missing"] = [key for key in ("description","assignees","links") if key in result and not result[key]]
    return result


def set_card_state(identifier: str, state: str, result_text: str = "",
                   result_attachment_id: str = "", publish: bool = False) -> dict:
    """按卡号和项目状态名或 UUID 预览状态变更。完成或取消必须提供真实结果说明或本卡已上传附件 UUID。
    用 get_task_context 查看状态，workitem_attachment list 查看附件。用户明确授权后才设 publish=true。
    """
    key, item, root = resolve(identifier)
    if item.get("archived_at") or item.get("is_draft"):
        raise ValueError("归档或草稿任务不能写入")
    states, partial = collect(f'projects/{UUID(item["project"])}/states/')
    matches = [s for s in states if state.strip() in (s["id"], s.get("name"))]
    if partial or len(matches) != 1:
        raise ValueError("请确认项目状态列表完整，并提供唯一的状态名或 UUID")
    target = matches[0]
    preview = dict(identifier=key, previous_state=item["state"], state=target["id"],
                   state_name=target["name"], published=False)
    if item["state"] == target["id"]:
        return dict(preview, unchanged=True)
    payload = {"state": target["id"]}
    text = result_text.strip()
    if not any(char.isprintable() and not char.isspace() for char in text):
        text = ""
    attachment = result_attachment_id.strip()
    if target["group"] in ("completed", "cancelled"):
        if not (text or attachment) or len(text) > 4000:
            raise ValueError("关单请提供结果说明（最多 4000 字）或本卡片已上传的结果附件 ID")
        if text:
            payload["result_text"] = text
        if attachment:
            try:
                attachment = str(UUID(attachment))
            except ValueError:
                raise ValueError("附件 ID 须为 UUID") from None
            files = rows(api(root + "attachments/"))
            if not any(f["id"] == attachment and f["is_uploaded"] and not f.get("is_deleted")
                       and not f.get("is_archived") for f in files):
                raise ValueError("请选择本卡片已上传的有效附件")
            payload["result_attachment_id"] = attachment
    elif text or attachment:
        raise ValueError("仅在完成或取消卡片时填写结果")
    if publish:
        saved = api(root, payload, method="PATCH")
        if saved.get("state") != target["id"]:
            raise ValueError("返回状态与目标不符，请重新读取卡片")
    return {**preview, **payload, "published": publish}


def get_my_tasks(project: str = "YCX") -> dict:
    """读取本人未完成的任务，按优先级和截止日期排序，最多返回 30 条。"""
    user = api("users/me/")["id"]
    projects, truncated = collect("projects/")
    match = next((p for p in projects if p["identifier"] == project.strip().upper()), None)
    if not match:
        raise ValueError("项目列表不完整" if truncated else "未找到项目")
    path = f'projects/{UUID(match["id"])}/'
    state_rows, partial = collect(path+"states/")
    states = {s["id"]:s for s in state_rows}
    items, more = collect(path+f"work-items/?assignees={UUID(user)}&per_page=100")
    tasks = []
    for item in items:
        state = states.get(item["state"], {})
        if not state:
            partial = True
            continue
        if user not in item["assignees"] or item.get("archived_at") or item.get("is_draft"):
            continue
        if state.get("group") in ("completed","cancelled") or item.get("completed_at"):
            continue
        tasks.append(dict(identifier=f'{match["identifier"]}-{item["sequence_id"]}', title=item["name"],
                          priority=item.get("priority"), due=item.get("target_date"), state=state.get("name")))
    order = {"urgent":0,"high":1,"medium":2,"low":3}
    tasks.sort(key=lambda t:(order.get(t["priority"],4),t["due"] or "9999"))
    return {"tasks":tasks[:30],"partial":len(tasks)>30 or partial or more}


def save_progress(identifier: str, completed: str, remaining: str, verification: str,
                  branch: str = "", commit: str = "", publish: bool = False) -> dict:
    """生成交接预览。仅当用户明确授权写回时设 publish=true 发布一条团队可见评论。不会修改状态或推送代码。"""
    fields = {"已完成": completed, "下一步": remaining, "验证": verification, "分支": branch, "提交": commit}
    if not all(v.strip() for v in (completed, remaining, verification)) or sum(map(len, fields.values())) > 4000:
        raise ValueError("请填写完成情况、下一步和验证结果，总长度不超过 4000 字")
    body = "<p>【AI 交接】</p>" + "".join(
        f"<p>{name}：{escape(value.strip()).replace(chr(10), '<br>')}</p>" for name, value in fields.items() if value.strip()
    )
    if not publish:
        return {"preview": plain(body), "published": False}
    key, item, root = resolve(identifier)
    if item.get("archived_at") or item.get("is_draft"):
        raise ValueError("归档或草稿任务不能写入")
    actor = str(UUID(api("users/me/")["id"]))
    digest = hashlib.sha256((actor + key + body).encode()).hexdigest()
    for c in rows(api(root + "comments/?per_page=100")):
        if c.get("external_source") == "ycx-dev" and c.get("external_id") == digest:
            return {"duplicate": True, "comment_id": c["id"], "published": False}
    created = api(root+"comments/", {"comment_html": body, "external_source": "ycx-dev", "external_id": digest})
    return {"published": True, "comment_id": created["id"]}


def get_delivery(identifier: str = "", offset: int = 0) -> dict:
    """查询卡片延期、承诺日和工时（分钟）。留空按页查看团队，未知值不能按零计算。"""
    key = identifier.strip().upper()
    if offset < 0 or (key and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,23}-[1-9][0-9]*", key)):
        raise ValueError("请检查卡号和偏移量")
    result = api("delivery/" + ("?card=" + key if key else ""))
    rows = result["rows"]
    result["rows"] = rows[offset:offset+30]
    result["next_offset"] = offset+30 if len(rows)>offset+30 else None
    return result


def set_card_time(identifier: str, minutes: int, day: str = "", estimate: bool = False, publish: bool = False) -> dict:
    """设置本人的单卡当日总分钟（覆盖非追加），或卡片预估总分钟。先预览，用户确认后才可 publish。"""
    report = get_delivery(identifier)
    if not identifier.strip() or len(report["rows"]) != 1:
        raise ValueError("找不到指定卡片")
    card = report["rows"][0]
    day = day or report["today"]
    old = card["estimate"] if estimate else next((log["minutes"] for log in card["logs"]
        if log["day"] == day and log["id"] == report["user"]), None)
    payload = dict(issue=card["id"], day=day, kind="estimate" if estimate else "actual", minutes=minutes)
    if publish:
        api("delivery/", payload)
    return dict(card=card["card"], previous_minutes=old, published=publish, **payload)
