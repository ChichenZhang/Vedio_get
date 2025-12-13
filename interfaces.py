from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Any, Dict, List, Optional
import sqlite3
import time
import json

@dataclass
class UnifiedContentItem:
    """标准流通货币：所有来源最后必须吐出这个格式"""
    uid: str
    title: str
    url: str
    publish_time: int
    source_type: str # 'video', 'article'
    provider: str    # 'bilibili', 'youtube', etc.
    score: float
    tags: List[str]

    summary: Optional[str] = None
    metadata: Optional[dict] = None

@dataclass
class AdapterJobConfig:
    """描述一个具体的调度任务"""
    id: str                     # 任务唯一标识 (如 'bili_home_feed')
    func: Callable              # 要执行的函数对象
    trigger: str                # 'interval' 或 'cron'
    trigger_args: Dict[str, Any]# 触发参数 (如 {'hours': 2})

class BaseSourceAdapter(ABC):
    """所有插件必须实现的接口"""
    
    @abstractmethod
    def get_scheduler_jobs(self) -> List[AdapterJobConfig]:
        """
        【核心】向调度层通过‘菜单’
        返回该适配器需要注册的所有任务及其频率
        """
        pass

    @abstractmethod
    def export_to_unified(self) -> List[UnifiedContentItem]:
        """【关键】将私有高分数据转化为标准格式"""
        pass

class UnifiedStorage:
    """调度层与日报生成层的共享接口"""
    def __init__(self, db_path="./data/unified_storage.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS unified_feed (
                uid TEXT PRIMARY KEY,
                title TEXT,
                url TEXT,
                summary TEXT,
                publish_time INTEGER,
                source_type TEXT,
                provider TEXT,
                score REAL,
                tags TEXT,
                metadata TEXT,
                created_at INTEGER,
                is_reported INTEGER DEFAULT 0
            )
        """)
        conn.commit()
        conn.close()

    def save_batch(self, items: List[UnifiedContentItem]):
        if not items: return
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            data = []
            now = int(time.time())
            for item in items:
                data.append((
                    item.uid, item.title, item.url, item.summary,
                    item.publish_time, item.source_type, item.provider,
                    item.score,
                    json.dumps(item.tags, ensure_ascii=False),
                    json.dumps(item.metadata, ensure_ascii=False),
                    now
                ))
            
            # 使用 REPLACE INTO 确保同样的 UID 会更新分数而不是报错
            cursor.executemany("""
                INSERT OR REPLACE INTO unified_feed 
                (uid, title, url, summary, publish_time, source_type, provider, score, tags, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, data)
            conn.commit()
            print(f"📦 [UnifiedStorage] 已汇聚 {len(items)} 条内容")
        except Exception as e:
            print(f"❌ [UnifiedStorage] 存储失败: {e}")
        finally:
            conn.close()

    def get_unreported_items(self) -> List[UnifiedContentItem]:
        """供日报生成器调用：获取未推送的高分内容"""
        # (这里预留读取逻辑，用于后续生成日报)
        pass

    def get_unreported_items(self) -> List[UnifiedContentItem]:
        """
        [新增] 获取所有尚未推送(is_reported=0)的内容
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # 按分数降序排列
        cursor.execute("""
            SELECT * FROM unified_feed 
            WHERE is_reported = 0 
            ORDER BY score DESC
        """)
        rows = cursor.fetchall()
        
        items = []
        for row in rows:
            # 还原对象
            item = UnifiedContentItem(
                uid=row['uid'],
                title=row['title'],
                url=row['url'],
                summary=row['summary'],
                publish_time=row['publish_time'],
                source_type=row['source_type'],
                provider=row['provider'],
                score=row['score'],
                tags=json.loads(row['tags']),
                metadata=json.loads(row['metadata']) if row['metadata'] else {}
            )
            items.append(item)
        
        conn.close()
        return items

    def mark_as_reported(self, uids: List[str]):
        """
        [新增] 将指定内容标记为已推送
        """
        if not uids: return
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            # 批量更新
            cursor.executemany(
                "UPDATE unified_feed SET is_reported = 1 WHERE uid = ?", 
                [(uid,) for uid in uids]
            )
            conn.commit()
            print(f"✅ [UnifiedStorage] 已标记 {len(uids)} 条内容为已推送")
        except Exception as e:
            print(f"❌ 标记失败: {e}")
        finally:
            conn.close()