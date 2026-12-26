"""Sync Sleepbox Compass individuals to a Notion data source.

Token is read from ``NOTION_TOKEN`` or macOS Keychain (service
``sleepbox-compass-notion``). Database ID and column mapping live in
``config/notion.local.json`` (gitignored; see ``config/notion.example.json``).
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from uuid import UUID

from .core import connect, load_archived, load_dashboard

KEYCHAIN_SERVICE = "sleepbox-compass-notion"
DEFAULT_CONFIG_PATH = Path("config/notion.local.json")
NOTION_BASE_URL = "https://api.notion.com/v1"
NOTION_VERSION = "2026-03-11"

VERDICT_LABELS = {
    "keep": "育成",
    "send": "整理",
    "protected": "保護",
}

ROLE_LABELS = {
    "berry": "きのみ",
    "ingredient": "食材",
    "skill": "スキル",
}

DEFAULT_PROPERTIES = {
    "name": "名前",
    "uid": "個体ID",
    "species": "種族",
    "status": "状態",
    "verdict": "判定",
    "reason": "判定理由",
    "role": "得意な役割",
    "seed_candidate": "タネ候補",
    "shiny": "色違い",
    "training_rank": "育成優先度",
    "training_note": "育成メモ",
    "level": "Lv",
    "sp": "SP",
    "score": "総合点",
    "energy_score": "エナジー点",
    "nature": "性格",
    "main_skill": "メインスキル",
    "skill_level": "スキルLv",
    "subskills": "サブスキル",
    "ingredients": "食材",
    "berry": "きのみ",
    "box_index": "BOX番号",
    "updated_at": "更新日",
}

RequestFn = Callable[[str, str, Optional[Dict[str, Any]]], Dict[str, Any]]


class NotionError(Exception):
    """Raised when Notion configuration, auth, or API calls fail."""


def notion_token() -> str:
    """Read the Notion integration token from env or macOS Keychain."""
    env_token = (os.environ.get("NOTION_TOKEN") or "").strip()
    if env_token:
        return env_token
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, text=True, check=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        raise NotionError(
            f"Notion トークンが見つかりません。macOS キーチェーン（サービス名: {KEYCHAIN_SERVICE}）"
            "または環境変数 NOTION_TOKEN を設定してください。"
        ) from None
    token = result.stdout.strip()
    if not token:
        raise NotionError("キーチェーンの Notion トークンが空です。")
    return token


def read_notion_config(path: Path = DEFAULT_CONFIG_PATH) -> Tuple[str, Dict[str, str]]:
    """Load data_source_id and property mapping from `notion.local.json`."""
    if not path.exists():
        raise NotionError(
            f"Notion 設定ファイルがありません: {path}\n"
            "config/notion.example.json をコピーして data_source_id を設定してください。"
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise NotionError(f"Notion 設定ファイルを読み込めませんでした: {exc}") from None
    if not isinstance(raw, dict):
        raise NotionError("Notion 設定ファイルの形式が不正です。")
    ds_id = str(raw.get("data_source_id") or "").strip()
    try:
        ds_id = str(UUID(ds_id))
    except ValueError:
        raise NotionError("data_source_id に有効な UUID を指定してください。") from None
    if ds_id == "00000000-0000-0000-0000-000000000000":
        raise NotionError("data_source_id がサンプル値のままです。実際のデータソース ID に書き換えてください。")
    props = dict(DEFAULT_PROPERTIES)
    if isinstance(raw.get("properties"), dict):
        for key, value in raw["properties"].items():
            if isinstance(value, str) and value.strip():
                props[key] = value.strip()
    return ds_id, props


def make_requester(token: Optional[str] = None) -> RequestFn:
    """Create a stdlib HTTP requester for the Notion REST API."""
    resolved = token or notion_token()

    def request(method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{NOTION_BASE_URL}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {resolved}",
                "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                raise NotionError(
                    f"Notion API エラー ({exc.code}): トークン・接続権限・data_source_id を確認してください。"
                ) from None
            if exc.code == 429:
                raise NotionError("Notion の利用制限 (429) に達しました。少し待ってから再試行してください。") from None
            detail = exc.read().decode("utf-8", errors="ignore")[:200]
            raise NotionError(f"Notion API エラー ({exc.code}): {detail}") from None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise NotionError(f"Notion に接続できませんでした: {exc}") from None

    return request


def _text_prop(kind: str, value: str) -> Dict[str, Any]:
    return {kind: [{"type": "text", "text": {"content": value[:2000]}}]}


def _format_subskills(raw_json: Any) -> str:
    try:
        items = json.loads(raw_json or "[]") if isinstance(raw_json, str) else (raw_json or [])
    except json.JSONDecodeError:
        return ""
    return " / ".join(f"Lv{unlock}:{name}" for name, unlock in items if isinstance(name, str))


def _format_ingredients(raw_json: Any) -> str:
    try:
        items = json.loads(raw_json or "[]") if isinstance(raw_json, str) else (raw_json or [])
    except json.JSONDecodeError:
        return ""
    levels = (1, 30, 60)
    parts = []
    for idx, entry in enumerate(items):
        if isinstance(entry, (list, tuple)) and len(entry) >= 2:
            lv = levels[idx] if idx < len(levels) else idx
            parts.append(f"Lv{lv}:{entry[0]}×{entry[1]}")
    return " / ".join(parts)


def _load_training_index(path: Path = Path("data/private/training_plans.json")) -> Dict[str, Tuple[int, str]]:
    """Return ``uid -> (1-based rank, short Japanese summary)`` if training plans exist."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    entries = data.get("entries") or []
    index: Dict[str, Tuple[int, str]] = {}
    for rank, entry in enumerate(entries, start=1):
        uid = str(entry.get("uid") or "")
        if not uid:
            continue
        best = entry.get("best") or {}
        island = best.get("island") or ""
        target = best.get("target")
        gain = best.get("gain_per_week")
        note = f"Lv{target}で{island}へ：週+{round(gain):,}" if island and target and gain else ""
        index[uid] = (rank, note)
    return index


def _load_seed_index(
    sub_path: Path = Path("data/private/seed_plans.json"),
    main_path: Path = Path("data/private/main_seed_plans.json"),
) -> Dict[str, str]:
    """Return ``uid -> short seed advice`` from stored subskill/main-skill seed plans."""
    notes: Dict[str, List[str]] = {}
    if sub_path.exists():
        try:
            for plan in json.loads(sub_path.read_text(encoding="utf-8")).get("plans") or []:
                uid = str(plan.get("uid") or "")
                if uid and uid not in notes:
                    notes.setdefault(uid, []).append(
                        f"サブ: {plan.get('from', '')}→{plan.get('to', '')} ({plan.get('score', '-')})"
                    )
        except (OSError, json.JSONDecodeError):
            pass
    if main_path.exists():
        try:
            for plan in json.loads(main_path.read_text(encoding="utf-8")).get("plans") or []:
                uid = str(plan.get("uid") or "")
                if uid:
                    notes.setdefault(uid, []).append(
                        f"メイン: Lv{plan.get('from_level', '?')}→{plan.get('to_level', '?')} ({plan.get('score', '-')})"
                    )
        except (OSError, json.JSONDecodeError):
            pass
    return {uid: " / ".join(parts) for uid, parts in notes.items()}


def _best_role_label(row: Mapping[str, Any]) -> str:
    by_role = row.get("absolute_by_role") or {}
    if not isinstance(by_role, dict) or not by_role:
        return ""
    best = max(by_role.items(), key=lambda kv: float(kv[1] or 0))[0]
    return ROLE_LABELS.get(str(best), "")


def build_notion_properties(row: Mapping[str, Any], archived: bool,
                            schema: Mapping[str, Any],
                            columns: Mapping[str, str],
                            synced_date: str,
                            training_info: Optional[Tuple[int, str]] = None,
                            seed_note: str = "") -> Dict[str, Any]:
    """Build Notion properties dict, setting only columns present in `schema`."""
    name = str(row.get("display_name") or row.get("species_ja") or row.get("species") or "不明")
    species = str(row.get("species_ja") or row.get("species") or "")
    status = "送った" if archived else ("手持ち" if row.get("verified") else "要確認")
    verdict = "送った" if archived else VERDICT_LABELS.get(str(row.get("verdict") or ""), "保護")
    training_rank = None if archived or not training_info else training_info[0]
    training_note = "" if archived or not training_info else training_info[1]

    values: Dict[str, Any] = {
        "name": name,
        "uid": str(row.get("uid") or ""),
        "species": species,
        "status": status,
        "verdict": verdict,
        "reason": "" if archived else str(row.get("reason") or ""),
        "role": "" if archived else _best_role_label(row),
        "seed_candidate": "" if archived else seed_note,
        "shiny": bool(row.get("shiny")),
        "training_rank": training_rank,
        "training_note": training_note,
        "level": row.get("level"),
        "sp": row.get("sp"),
        "score": row.get("absolute_score"),
        "energy_score": row.get("energy_score"),
        "nature": str(row.get("nature_ja") or row.get("nature") or ""),
        "main_skill": str(row.get("main_skill") or ""),
        "skill_level": row.get("skill_level"),
        "subskills": _format_subskills(row.get("subskills_json")),
        "ingredients": _format_ingredients(row.get("ingredients_json")),
        "berry": str(row.get("berry") or ""),
        "box_index": row.get("box_index"),
        "updated_at": synced_date,
    }

    props: Dict[str, Any] = {}
    for field, col in columns.items():
        if col not in schema:
            continue
        kind = schema[col].get("type")
        val = values.get(field)
        if kind == "title":
            props[col] = _text_prop("title", str(val or name))
        elif kind == "rich_text":
            props[col] = _text_prop("rich_text", "" if val is None else str(val))
        elif kind == "number":
            props[col] = {"number": float(val) if val is not None else None}
        elif kind == "select":
            props[col] = {"select": {"name": str(val)} if val else None}
        elif kind == "status":
            props[col] = {"status": {"name": str(val)} if val else None}
        elif kind == "date":
            props[col] = {"date": {"start": str(val)} if val else None}
        elif kind == "checkbox":
            props[col] = {"checkbox": bool(val)}
    return props


def _extract_uid(page: Mapping[str, Any], uid_column: str) -> str:
    prop = (page.get("properties") or {}).get(uid_column) or {}
    kind = prop.get("type")
    if kind in ("rich_text", "title"):
        return "".join(part.get("plain_text", "") for part in prop.get(kind) or []).strip()
    return ""


def _existing_pages_by_uid(request: RequestFn, data_source_id: str,
                           uid_column: str) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    cursor: Optional[str] = None
    while True:
        body: Dict[str, Any] = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        resp = request("POST", f"/data_sources/{data_source_id}/query", body)
        for page in resp.get("results") or []:
            uid = _extract_uid(page, uid_column)
            if uid and page.get("id"):
                mapping[uid] = str(page["id"])
        if not resp.get("has_more") or not resp.get("next_cursor"):
            break
        cursor = str(resp["next_cursor"])
    return mapping


def check_notion(config_path: Path = DEFAULT_CONFIG_PATH,
                 request_fn: Optional[RequestFn] = None) -> Dict[str, Any]:
    """Validate Notion config, token, and data source schema without writing."""
    ds_id, columns = read_notion_config(config_path)
    request = request_fn or make_requester()
    schema = request("GET", f"/data_sources/{ds_id}").get("properties") or {}
    for required in ("name", "uid"):
        col = columns[required]
        if col not in schema:
            raise NotionError(f"Notion DB に必須の列「{col}」が見つかりません。")
    present = [col for col in columns.values() if col in schema]
    missing = [col for col in columns.values() if col not in schema]
    return {"data_source_id": ds_id, "present": present, "missing": missing}


def sync_to_notion(db_path: Path, config_path: Path = DEFAULT_CONFIG_PATH,
                   include_archived: bool = True, dry_run: bool = False,
                   request_fn: Optional[RequestFn] = None) -> Dict[str, Any]:
    """Upsert active (and optionally archived) individuals into Notion."""
    ds_id, columns = read_notion_config(config_path)
    request = request_fn or make_requester()
    schema = request("GET", f"/data_sources/{ds_id}").get("properties") or {}
    for required in ("name", "uid"):
        col = columns[required]
        if col not in schema:
            raise NotionError(f"Notion DB に必須の列「{col}」が見つかりません。")

    db = connect(db_path)
    try:
        active = load_dashboard(db)
        archived = load_archived(db) if include_archived else []
    finally:
        db.close()

    existing = _existing_pages_by_uid(request, ds_id, columns["uid"])
    training_index = _load_training_index()
    seed_index = _load_seed_index()
    today = datetime.now(timezone.utc).astimezone().date().isoformat()
    created = 0
    updated = 0

    rows: List[Tuple[Mapping[str, Any], bool]] = [(r, False) for r in active] + [(r, True) for r in archived]
    for row, is_archived in rows:
        uid = str(row.get("uid") or "")
        if not uid:
            continue
        props = build_notion_properties(row, is_archived, schema, columns, today,
                                        training_info=training_index.get(uid),
                                        seed_note=seed_index.get(uid, ""))
        if uid in existing:
            if not dry_run:
                request("PATCH", f"/pages/{existing[uid]}", {"properties": props})
            updated += 1
        else:
            if not dry_run:
                request("POST", "/pages", {
                    "parent": {"type": "data_source_id", "data_source_id": ds_id},
                    "properties": props,
                })
            created += 1

    return {
        "created": created,
        "updated": updated,
        "total": created + updated,
        "dry_run": dry_run,
    }
