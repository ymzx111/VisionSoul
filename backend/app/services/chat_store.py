"""SQLite 只保存文字、图片编号与已完成请求，不保存密钥或图片内容。"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChatConflict(Exception):
    pass


def media_row(row) -> dict:
    result = dict(row)
    result["image_ids"] = json.loads(result["image_ids"]) if result.get("image_ids") else (
        [result["image_id"]] if result.get("image_id") else [])
    if "experience_hits" in result:
        result["experience_hits"] = json.loads(result["experience_hits"]) if result["experience_hits"] else []
    return result


class ChatStore:
    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, image_id TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL, image_id TEXT, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id, id);
                CREATE TABLE IF NOT EXISTS completed_requests (
                    request_id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    fingerprint TEXT NOT NULL, response_json TEXT NOT NULL
                );
            """)
            # 兼容已有 SQLite；不重建或清空原表。写锁保护并发首次迁移。
            conn.execute("BEGIN IMMEDIATE")
            for table, columns in {"conversations": ["video_id", "video_context", "image_ids", "task_anchor"],
                                   "messages": ["video_id", "image_ids", "experience_hits"]}.items():
                present = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
                for column in columns:
                    if column not in present:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
            present = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
            if "space" not in present:
                conn.execute("ALTER TABLE conversations ADD COLUMN space TEXT NOT NULL DEFAULT 'legacy'")
            if "row_check_required" not in present:
                conn.execute("ALTER TABLE conversations ADD COLUMN row_check_required INTEGER NOT NULL DEFAULT 0")

    def companion_ids(self) -> set[str]:
        with self.connection() as conn:
            return {row[0] for row in conn.execute("SELECT id FROM conversations WHERE space='companion'")}

    def classify(self, conversation_id: str, space: str) -> dict:
        if space not in {"work", "companion"}:
            raise ChatConflict("请选择工作解析或角色对话。")
        with self.connection() as conn:
            changed = conn.execute("UPDATE conversations SET space=?,revision=revision+1 WHERE id=? AND space='legacy'",
                                   (space, conversation_id)).rowcount
            if not changed:
                raise ChatConflict("话题不存在或已分类，请刷新；已分类话题不能跨空间移动。")
        return self.get(conversation_id)

    def cached(self, request_id: str) -> dict | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM completed_requests WHERE request_id=?", (request_id,)).fetchone()
            return dict(row) if row else None

    def save_explanation_result(self, request_id: str, result: dict, *, content: str | None = None) -> None:
        with self.connection() as conn:
            conn.execute("UPDATE completed_requests SET response_json=json_set(response_json, '$.local_source', json(?)) "
                         "WHERE request_id=?", (json.dumps(result, ensure_ascii=False), request_id))
            if content is not None:
                conn.execute("UPDATE messages SET content=? WHERE id=(SELECT json_extract(response_json, '$.assistant_message.id') "
                             "FROM completed_requests WHERE request_id=?) AND role='assistant'", (content, request_id))
                conn.execute("UPDATE completed_requests SET response_json=json_set(response_json, '$.assistant_message.content', ?) "
                             "WHERE request_id=?", (content, request_id))

    def explanation_results(self, conversation_id: str) -> dict[int, dict]:
        with self.connection() as conn:
            return {message_id: json.loads(result) for message_id, result in conn.execute(
                "SELECT json_extract(response_json, '$.assistant_message.id'), json_extract(response_json, '$.local_source') "
                "FROM completed_requests WHERE conversation_id=? AND json_type(response_json, '$.local_source')='object'",
                (conversation_id,),
            )}

    def get(self, conversation_id: str) -> dict | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM conversations WHERE id=?", (conversation_id,)).fetchone()
            return media_row(row) if row else None

    def messages(self, conversation_id: str, limit: int = 200) -> list[dict]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?", (conversation_id, limit)
            ).fetchall()
            return [media_row(row) for row in reversed(rows)]

    def recent_image_turns(self, conversation_id: str) -> list[dict]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT content, image_id, image_ids FROM messages WHERE conversation_id=? AND role='user' "
                "AND (image_ids IS NOT NULL OR image_id IS NOT NULL) ORDER BY id DESC LIMIT 12",
                (conversation_id,),
            ).fetchall()
            return [media_row(row) for row in rows]

    def task_history(self, conversation_id: str) -> tuple[str, list[str]]:
        with self.connection() as conn:
            opening = conn.execute(
                "SELECT content FROM messages WHERE conversation_id=? AND role='user' ORDER BY id LIMIT 1",
                (conversation_id,),
            ).fetchone()
            replies = conn.execute(
                "SELECT content FROM messages WHERE conversation_id=? AND role='assistant' "
                "AND instr(content, ?) > 0 ORDER BY id DESC LIMIT 12",
                (conversation_id, "```"),
            ).fetchall()
            return opening["content"] if opening else "", [row["content"] for row in replies]

    def recent(self, kind: str | None = None, space: str | None = None, *, limit: int = 20) -> list[dict]:
        filters = ["c.video_id IS NOT NULL"] if kind == "video" else ["c.video_id IS NULL"] if kind == "image" else []
        if space is not None:
            filters.append("c.space=?")
        condition = "WHERE " + " AND ".join(filters) if filters else ""
        params = (space, limit) if space is not None else (limit,)
        with self.connection() as conn:
            return [media_row(row) for row in conn.execute(
                "SELECT c.*, (SELECT count(*) FROM messages m WHERE m.conversation_id=c.id) AS message_count "
                f"FROM conversations c {condition} ORDER BY updated_at DESC LIMIT ?", params
            ).fetchall()]

    def save_task_anchor(self, conversation: dict, anchor: str) -> dict:
        """先保存用户明确修订，模型失败时仍不写入半轮消息。"""
        with self.connection() as conn:
            changed = conn.execute(
                "UPDATE conversations SET task_anchor=?,revision=revision+1 WHERE id=? AND revision=?",
                (anchor, conversation["id"], conversation["revision"]),
            ).rowcount
            if not changed:
                raise ChatConflict("对话已发生变化，请刷新后重试。")
        return {**conversation, "task_anchor": anchor, "revision": conversation["revision"] + 1}

    def finish_turn(self, *, conversation: dict | None, conversation_id: str, image_id: str | None,
                    message: str, model_reply: dict, request_id: str, fingerprint: str,
                    persona_id: str, video_id: str | None = None, video_context: dict | None = None, space: str = "companion",
                    image_ids: list[str] | None = None, task_anchor: dict[str, str] | None = None,
                    row_check_required: bool = False, reset_row_check: bool = False,
                    experience_hits: list[dict[str, str]] | None = None) -> dict:
        timestamp = now_iso()
        encoded_context = json.dumps(video_context, ensure_ascii=False) if video_context else None
        new_attachment = image_id if image_id and not (conversation or {}).get("image_id") else None
        turn_images = image_ids or ([new_attachment] if new_attachment else [])
        primary_images = turn_images if new_attachment else (conversation or {}).get("image_ids") or []
        encoded_images = json.dumps(primary_images) if primary_images else None
        encoded_anchor = json.dumps(task_anchor, ensure_ascii=False) if task_anchor else None
        encoded_hits = json.dumps(experience_hits, ensure_ascii=False) if experience_hits else None
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conversation is None:
                conn.execute(
                    "INSERT INTO conversations(id,title,image_id,created_at,updated_at,revision,video_id,video_context,space,image_ids,task_anchor,row_check_required) VALUES(?,?,?,?,?,1,?,?,?,?,?,?)",
                    (conversation_id, message[:24], image_id, timestamp, timestamp, video_id, encoded_context, space,
                     encoded_images, encoded_anchor, row_check_required),
                )
            else:
                changed = conn.execute(
                    "UPDATE conversations SET image_id=?,updated_at=?,video_id=?,video_context=?,image_ids=?,"
                    "task_anchor=COALESCE(?, task_anchor),row_check_required=CASE WHEN ? THEN 0 ELSE MAX(row_check_required, ?) END,"
                    "revision=revision+1 WHERE id=? AND revision=?",
                    (image_id, timestamp, video_id, encoded_context, encoded_images, encoded_anchor, reset_row_check, row_check_required,
                     conversation_id, conversation["revision"]),
                ).rowcount
                if not changed:
                    raise ChatConflict("对话已发生变化，请刷新后重试。")
            new_video = video_id if video_id and not (conversation or {}).get("video_id") else None
            cursor = conn.execute(
                "INSERT INTO messages(conversation_id,role,content,image_id,created_at,video_id,image_ids) VALUES(?,?,?,?,?,?,?)",
                (conversation_id, "user", message, new_attachment, timestamp, new_video, json.dumps(turn_images) if turn_images else None),
            )
            user = {"id": cursor.lastrowid, "role": "user", "content": message,
                    "image_id": new_attachment, "image_ids": turn_images, "video_id": new_video, "created_at": timestamp}
            cursor = conn.execute(
                "INSERT INTO messages(conversation_id,role,content,image_id,created_at,experience_hits) VALUES(?,?,?,?,?,?)",
                (conversation_id, "assistant", model_reply["answer"], None, timestamp, encoded_hits),
            )
            assistant = {"id": cursor.lastrowid, "role": "assistant", "content": model_reply["answer"],
                         "image_id": None, "created_at": timestamp, "experience_hits": experience_hits or []}
            response = {"space": space, "conversation_id": conversation_id, "image_id": image_id, "image_ids": primary_images,
                        "video_id": video_id, "video_context": video_context,
                        "user_message": user, "assistant_message": assistant,
                        "model": model_reply["model"], "usage": model_reply.get("usage"),
                        "truncated": model_reply.get("truncated", False), "persona_id": persona_id, "replayed": False}
            conn.execute("INSERT INTO completed_requests VALUES(?,?,?,?)",
                         (request_id, conversation_id, fingerprint, json.dumps(response, ensure_ascii=False)))
            return response

    def delete(self, conversation_id: str) -> None:
        """供本机数据管理及隔离测试清理使用；外部请求不能指定磁盘路径。"""
        with self.connection() as conn:
            conn.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
