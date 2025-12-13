import logging
import asyncio
import time
from typing import List

# 引入接口定义
from interfaces import BaseSourceAdapter, UnifiedContentItem, AdapterJobConfig
# 引入 B 站业务逻辑
from bilibili_collecter import TaskController
from bilibili_analyzer import AnalysisPipeline
from bilibili_api import rank

class BilibiliAdapter(BaseSourceAdapter):
    def __init__(self):
        super().__init__()
        self.controller = TaskController()
        self.pipeline = AnalysisPipeline(self.controller.db_file)
        
    # === 原子任务定义 (只管干活，不管时间) ===

    async def _collect_home(self):
        """原子任务：只抓主页"""
        print("📺 [Bili] 正在采集主页推荐...")
        await self.controller.task_fetch_recommend(count=20)
        # 每次抓完主页顺便补全一下数据是很合理的
        await self.controller.maintainer.fix_missing_data()

    async def _collect_hot(self):
        """原子任务：只抓热门和排行"""
        print("🔥 [Bili] 正在采集综合热门与排行榜...")
        await self.controller.task_fetch_hot()
        # 这里还可以加 task_fetch_rank 等
        await self.controller.maintainer.fix_missing_data()

    async def _collect_rank(self):
        """原子任务：只抓排行榜"""
        print("📊 [Bili] 正在采集各分区排行榜...")
        await self.controller.task_fetch_rank(rank.RankType.Technology, "rank_technology")
        asyncio.sleep(60)
        await self.controller.task_fetch_rank(rank.RankType.Knowledge, "rank_knowledge")
        asyncio.sleep(60)
        await self.controller.task_fetch_rank(rank.RankType.Documentary, "rank_Documentary")
        await self.controller.maintainer.fix_missing_data()

    # === 实现注册接口 (告诉调度层该怎么排班) ===

    def get_scheduler_jobs(self) -> List[AdapterJobConfig]:
        return [
            # 任务 1: 主页采集 (每 2 小时)
            AdapterJobConfig(
                id="bili_collect_home",
                func=self._collect_home,
                trigger="interval",
                trigger_args={"hours": 2}
            ),
            # 任务 2: 热门采集 (每 2 天)
            AdapterJobConfig(
                id="bili_collect_hot",
                func=self._collect_hot,
                trigger="interval",
                trigger_args={"days": 2} 
            ),
            # 任务 3: 排行榜采集 (每 2 天)
            AdapterJobConfig(
                id="bili_collect_rank",
                func=self._collect_rank,
                trigger="interval",
                trigger_args={"days": 2} 
            ),
            AdapterJobConfig(
                id="bili_analyze",
                func=self.run_analyze,
                trigger="interval",
                trigger_args={"hours": 3} 
            ),
        ]

    def run_analyze(self):
        """实现分析：调用 Pipeline"""
        print("🧠 [BiliAdapter] 开始分析周期...")
        # 处理待打分视频 (假设一次处理 50 个)
        while True:
            count = self.pipeline.process_pending_batch(batch_size=50)
            if count > 0:
                print(f"   -> 完成打分: {count} 个")
            else:
                print("   -> 无待打分视频")
                break

    def export_to_unified(self) -> List[UnifiedContentItem]:
        """实现导出：私有格式 -> 统一格式"""
        # 1. 从私有 DB 拿高分且未推送的数据
        # (需要在 analyze.py DataLoader 中实现 load_highscore_reportable_videos)
        candidates = self.pipeline.run_external(limit=10)
        
        if not candidates:
            return []

        unified_list = []
        ids_to_mark = []

        for vid in candidates:

            # --- 元数据封装 (JSON Attributes) ---
            meta = {
                "duration": vid.duration,
                "view": vid.view,
                "coin": vid.coin,
                "debug_info": vid.debug_info # 你的推荐理由
            }

            item = UnifiedContentItem(
                uid=f"bili_{vid.bvid}",         # 加前缀，保证全局唯一
                title=vid.title,
                url=f"https://www.bilibili.com/video/{vid.bvid}",
                summary=vid.desc[:150] + "..." if vid.desc else "", # 简介摘要
                publish_time=vid.pubdate,
                source_type="video",            # 第一层分类
                provider="bilibili",            # 第二层分类
                score=vid.score_final,
                tags=[vid.tname],               # 使用分区作为标签
                metadata=meta
            )
            unified_list.append(item)
            ids_to_mark.append(vid.bvid)

        # 2. 回写状态：标记私有库已推送 (防止重复导出)
        if ids_to_mark:
            self.pipeline.loader.mark_as_pushed(ids_to_mark)
        
        return unified_list