import asyncio
import json
import sqlite3
import time
import os
from typing import List, Dict, Optional
import logging

# Bilibili API 相关导入
from bilibili_api import Credential, hot, rank
from bilibili_api.exceptions.ResponseCodeException import ResponseCodeException
from bilibili_api.utils.network import Api

DB_PATH = "./data/bilibili_archive.db"
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(lineno)d - %(message)s')
logger = logging.getLogger(__name__)
# ================= 1. 数据存储层 (Storage Layer) =================
class VideoStorage:
    """
    负责数据的清洗、标准化存储。
    使用 SQLite + JSON 混合存储模式，既保证关键字段查询快，又保证原始数据不丢失。
    """

    def __init__(self, db_path="bili_data.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        """初始化数据库表结构"""
        conn = sqlite3.connect(self.db_path)
        conn.execute('PRAGMA journal_mode=WAL;') # 解决读写冲突问题
        cursor = conn.cursor()
        # 创建视频表
        # bvid: 主键
        # core_json: 关键字段的结构化数据 (用于应用层快速读取)
        # raw_data: API 返回的完整原始数据 (用于未来分析，防备字段缺失)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS videos (
                bvid TEXT PRIMARY KEY,
                title TEXT,
                owner_name TEXT,
                tname TEXT,
                pubdate INTEGER,
                view_count INTEGER,
                coin_count INTEGER,
                duration INTEGER,
                collect_time INTEGER,
                source_tag TEXT,
                raw_data JSON
            )
        """
        )

        # 自动检查并添加新字段 (Schema Migration)
        # 获取当前数据库里实际有哪些列
        cursor.execute("PRAGMA table_info(videos)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        
        # 定义你需要的新字段和类型
        columns_to_add = {
            "tid": "INTEGER",
            "desc": "TEXT",
            "has_subtitle": "INTEGER",
            "detail_json": "JSON",
            "detail_sync_time": "INTEGER",
            # "like_count": "INTEGER",
            "score_final": "REAL",
            "score_quality": "REAL",
            "score_relevance": "REAL",
            # "analysis_time": "INTEGER",
            "user_feedback": "REAL",
            "push_status": "REAL",
        }
        
        # 循环检查，缺啥补啥
        for col_name, col_type in columns_to_add.items():
            if col_name not in existing_columns:
                logger.info(f"🔧 [DB] 正在为旧表添加新字段: {col_name}...")
                try:
                    cursor.execute(f'ALTER TABLE videos ADD COLUMN {col_name} {col_type}')
                except Exception as e:
                    logger.error(f"⚠️ 添加字段 {col_name} 失败: {e}")

        conn.commit()
        conn.close()

    def _normalize_data(self, item: Dict) -> Dict:
        """
        数据清洗工厂：将不同接口（热门、推荐、排行榜）返回的异构数据
        清洗为统一的字典格式。
        """
        # 基础字段提取
        bvid = item.get("bvid", "")
        title = item.get("title", "").strip()
        tname = item.get("tname", "未知分区")
        duration = item.get("duration", 0)
        pubdate = item.get("pubdate", 0) or item.get("ctime", 0)

        # 作者信息 (不同接口结构不一样)
        owner_name = "未知"
        if "owner" in item and isinstance(item["owner"], dict):
            owner_name = item["owner"].get("name", "未知")
        elif "author" in item:
            owner_name = item.get("author", "未知")

        # 统计数据 (不同接口结构不一样)
        stat = item.get("stat", {})
        # 很多推荐流直接把 stat 平铺在 item 里，或者在 stat 字典里
        view = stat.get("view", 0) if stat else item.get("view", 0)
        coin = stat.get("coin", 0) if stat else item.get("coin", 0)

        # 弹幕数
        danmaku = stat.get("danmaku", 0) if stat else item.get("danmaku", 0)

        return {
            "bvid": bvid,
            "title": title,
            "owner_name": owner_name,
            "tname": tname,
            "pubdate": pubdate,
            "view_count": view,
            "coin_count": coin,
            "danmaku_count": danmaku,
            "duration": duration,
        }
    
    def _get_conn(self):
        """[内部辅助] 获取数据库连接并配置 Row Factory"""
        conn = sqlite3.connect(self.db_path)
        # 核心魔法：让 fetchone/fetchall 返回的对象既可以用 index 访问，也可以用 key 访问
        conn.row_factory = sqlite3.Row 
        return conn

    def save_batch(self, raw_items: List[Dict], source_tag: str):
        """
        批量保存数据
        :param raw_items: API 返回的原始列表
        :param source_tag: 数据来源标记 (如 'home_feed', 'hot_ranking')
        """
        if not raw_items:
            return

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        current_time = int(time.time())
        count = 0

        for item in raw_items:
            # 过滤无效数据 (广告通常没有 bvid)
            if "bvid" not in item:
                continue

            # 1. 清洗数据
            clean_data = self._normalize_data(item)

            # 2. 入库 (使用 REPLACE INTO，如果视频已存在则更新信息)
            try:
                cursor.execute(
                    """
                    REPLACE INTO videos 
                    (bvid, title, owner_name, tname, pubdate, view_count, coin_count, duration, collect_time, source_tag, raw_data)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        clean_data["bvid"],
                        clean_data["title"],
                        clean_data["owner_name"],
                        clean_data["tname"],
                        clean_data["pubdate"],
                        clean_data["view_count"],
                        clean_data["coin_count"],
                        clean_data["duration"],
                        current_time,
                        source_tag,
                        json.dumps(item, ensure_ascii=False),  # 存入原始 JSON 以备后用
                    ),
                )
                count += 1
            except Exception as e:
                logger.error(f"⚠️ 存储单条失败: {clean_data['bvid']} - {e}")

        conn.commit()
        conn.close()
        logger.info(f"💾 [{source_tag}] 入库成功: 更新了 {count} 条视频数据")

    # --- 基础 CRUD (Create/Update, Read, Delete) ---

    def find_videos(self, field: str, value) -> List[Dict]:
        """
        [通用查询] 获取某字段等于某值的所有视频
        例如: find_videos("tname", "计算机技术")
        """
        conn = self._get_conn()
        cursor = conn.cursor()
        
        try:
            # 注意：字段名(field)不能用 ? 占位，只能用 f-string 拼接
            # 值(value) 必须用 ? 占位，防止 SQL 注入
            # 这里的 field 必须是可信的（你自己写的代码调用），不要直接接受用户输入
            sql = f"SELECT * FROM videos WHERE {field} = ?"
            cursor.execute(sql, (value,))
            
            rows = cursor.fetchall()
            
            # 魔法时刻：直接把 sqlite3.Row 转成 Python Dict
            return [dict(row) for row in rows]
            
        except Exception as e:
            logger.error(f"❌ 查询失败 ({field}={value}): {e}")
            return []
        finally:
            conn.close()

    def get_video_by_bvid(self, bvid: str) -> Optional[Dict]:
        """
        [特例查询] 查单条 (依然保留这个方法，因为查主键只需要返回一个对象，而不是列表)
        """
        conn = self._get_conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM videos WHERE bvid = ?", (bvid,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return dict(row) # 自动转字典，不用手动写 key 了！
        return None

    def delete_video(self, bvid: str):
        """(Delete) 删除单条"""
        conn = sqlite3.connect(self.db_path)
        conn.execute("DELETE FROM videos WHERE bvid = ?", (bvid,))
        conn.commit()
        conn.close()
        logger.info(f"🗑️ 已删除视频: {bvid}")

    def update_field(self, bvid: str, field: str, value):
        """通用的单字段更新方法"""
        conn = sqlite3.connect(self.db_path)
        try:
            # 注意：表名和字段名不能参数化，只有值可以
            # 这里为了安全，可以加一个白名单判断 field 是否合法
            sql = f"UPDATE videos SET {field} = ?"
            conn.execute(sql, (value,))
            # sql = f"UPDATE videos SET {field} = ? WHERE bvid = ?"
            # conn.execute(sql, (value, bvid))
            conn.commit()
        except Exception as e:
            logger.error(f"⚠️ DB更新失败 {bvid}: {e}")
        finally:
            conn.close()

    # --- 特殊查询与更新 (供 Maintainer 使用) ---

    # def get_incomplete_ids(self) -> List[str]:
    #     """获取缺失 tname 的视频 ID 列表"""
    #     conn = sqlite3.connect(self.db_path)
    #     cursor = conn.cursor()
    #     # 这是一个纯 SQL 逻辑，必须放在 Storage 类里
    #     cursor.execute("SELECT bvid FROM videos WHERE tname IS '未知分区' OR tname IS NULL")
    #     results = [row[0] for row in cursor.fetchall()]
    #     conn.close()
    #     return results
    
    def mark_invalid_video(self, bvid: str):
        """标记视频为无效"""
        self.update_field(bvid, "detail_sync_time", -1)

    def update_video_detail(self, bvid: str, data: Dict, detail_data: Dict):
        """
        [核心方法] 将 API 返回的详细数据更新到数据库
        这里定义了 'API 字段' 到 '数据库列' 的映射逻辑
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            # 1. 提取核心字段 (映射逻辑在这里维护)
            # 你的需求：tid, tname, desc, stat, subtitle
            
            # 基础信息
            tid = detail_data.get('tid_v2', 0)
            # tname = detail_data.get('tname', '未知')
            desc = detail_data.get('desc', '')
            pic = detail_data.get('pic', '')
            
            # 统计数据 (注意：详情页的 stat 往往比列表页更实时)
            stat = detail_data.get('stat', {})
            view = stat.get('view', 0)
            coin = stat.get('coin', 0)
            like = stat.get('like', 0) # 详情页才有准确的点赞数
            
            # 字幕信息 (解析 subtitle 对象)
            # 根据 info.md: subtitle -> list 数组不为空则代表有字幕
            subtitle_obj = detail_data.get('subtitle', {})
            subtitle_list = subtitle_obj.get('list', [])
            has_subtitle = 1 if subtitle_list else 0
            
            current_time = int(time.time())

            # 2. 构造更新 SQL
            # 我们同时更新：
            # A. 核心列 (方便查询)
            # B. detail_json (完整备份)
            # C. detail_sync_time (标记已维护)
            
            sql = '''
                UPDATE videos SET 
                    tid = ?,
                    -- like_count = ?,
                    desc = ?,
                    view_count = ?,
                    coin_count = ?,
                    has_subtitle = ?,
                    detail_json = ?,
                    detail_sync_time = ?
                WHERE bvid = ?
            '''
            
            cursor.execute(sql, (
                tid, 
                # like,
                desc, 
                view, 
                coin, 
                has_subtitle,
                json.dumps(data, ensure_ascii=False), # 存入完整 JSON
                current_time,
                bvid
            ))
            conn.commit()
            
        except Exception as e:
            logger.error(f"⚠️ 更新详情失败 {bvid}: {e}")
        finally:
            conn.close()

    def get_videos_needing_detail(self, limit=50, moment=-2) -> List[str]:
        """
        获取需要补全详情的视频
        逻辑：detail_sync_time 为空，或者 source_tag 是列表页来的且没补全过
        moment: 时间戳阈值，早于此时间的都需要更新 (默认为-2 即不考虑时间)
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        # 查找从未同步过详情的视频
        cursor.execute("SELECT bvid FROM videos WHERE detail_sync_time < ? OR detail_sync_time IS NULL LIMIT ?", (moment, limit))
        results = [row[0] for row in cursor.fetchall()]
        conn.close()
        return results
    
    def videos_fix_detail(self, moment=0) -> List[str]:
        """
        获取需要补全详情的视频
        逻辑：detail_sync_time 为空，或者 source_tag 是列表页来的且没补全过
        moment: 时间戳阈值，早于此时间的都需要更新 (默认为-2 即不考虑时间)
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        # 查找从未同步过详情的视频
        cursor.execute("SELECT bvid FROM videos WHERE detail_sync_time < ? AND detail_json IS NOT NULL", (moment,))
        results = [row[0] for row in cursor.fetchall()]
        for i in results:
            self.update_field(i, "detail_sync_time", int(time.time()))
        conn.close()
        return results


# ================= 2. 采集层 (Collector Layer) =================
class BiliCollector:
    """
    负责与 Bilibili API 交互。
    不处理数据存储，只负责把数据拿回来。
    """

    def __init__(
        self,
        cookie_path: str,
        recommend_api_url: str = "https://api.bilibili.com/x/web-interface/wbi/index/top/feed/rcmd",
    ):
        self.cookie_path = cookie_path
        self.recommend_api_url = recommend_api_url  # 主页推荐视频接口
        self.credential = self._init_credential()

    def _init_credential(self) -> Optional[Credential]:
        """从 Netscape 文件加载 Cookie"""
        if not os.path.exists(self.cookie_path):
            logger.error(f"❌ 错误: 找不到 Cookie 文件 {self.cookie_path}")
            return None

        cookies = {}
        try:
            with open(self.cookie_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#") or not line.strip():
                        continue
                    parts = line.strip().split("\t")
                    if len(parts) >= 7:
                        cookies[parts[5]] = parts[6]

            logger.info(f"🍪 Cookie 加载成功 ({len(cookies)} 字段)")
            return Credential(
                sessdata=cookies.get("SESSDATA"),
                bili_jct=cookies.get("bili_jct"),
                buvid3=cookies.get("buvid3"),
            )
        except Exception as e:
            logger.error(f"❌ Cookie 解析异常: {e}")
            return None

    # --- 1. 首页推荐 ---
    async def fetch_home_recommend(self, count: int = 12) -> List[Dict]:
        """
        获取首页推荐流 (Feed Rcmd)
        :param count: 期望获取的数量
        """
        if not self.credential:
            return []

        logger.info(f"📡 [API] 请求首页推荐，目标 {count} 条...")
        url = self.recommend_api_url
        all_items = []

        # 简单分页逻辑：每次请求拿 10-15 条，循环直到满足 count
        # 注意：refresh_idx 应该递增以模拟刷新
        loops = (count // 10) + 1

        for i in range(loops):
            try:
                # 使用你验证过的正确调用方式
                api = Api(url=url, method="GET", credential=self.credential, wbi=True)
                api.update_params(
                    feed_version="V8", ps=12, fresh_idx=i + 1, web_location=1430650
                )

                # 获取结果
                data = await api.result
                items = data.get("item", [])

                # 过滤掉非视频内容(如只有图片无bvid的广告)
                video_items = [
                    x
                    for x in items
                    if x.get("bvid", "") is not None and x.get("bvid", "") != ""
                ]
                all_items.extend(video_items)

                if len(all_items) >= count:
                    break

                # 礼貌性延迟
                await asyncio.sleep(1)

            except Exception as e:
                logger.error(f"❌ 推荐流请求中断: {e}")
                break

        return all_items[:count]

    # --- 2. 综合热门 ---
    async def fetch_hot_ranking(self) -> List[Dict]:
        """获取综合热门"""
        if not self.credential:
            return []
        logger.info(f"🔥 [API] 请求综合热门列表...")
        try:
            # 热门接口比较稳定，直接用库封装
            res = await hot.get_hot_videos()
            return res.get("list", [])
        except Exception as e:
            logger.error(f"❌ 热门请求失败: {e}")
            return []

    # --- 3. 每周必看 ---
    async def fetch_weekly_must_watch(self, week_number: Optional[int] = None) -> List[Dict]:
        """
        [修改后的方法] 获取每周必看视频
        :param week_number: 
            - 传入具体的数字 (如 248) 获取指定期数
            - 传入 None 则自动获取最新一期
        """
        if not self.credential: return []

        target_week = week_number
        
        # 1. 如果没传期数，自动去查最新的一期
        if target_week is None:
            logger.info("📅 [API] 正在自动查询最新一期 Week Number...")
            series_list = await self._fetch_series_list()
            
            if series_list:
                latest = series_list[0]
                target_week = latest.get('number') # 获取期数 ID
                subject = latest.get('subject', '')
                logger.info(f"✅ 检测到最新一期: 第 {target_week} 期 [{subject}]")
            else:
                logger.error("❌ 无法获取期数信息，跳过任务")
                return []

        # 2. 根据期数 ID 获取视频列表
        logger.info(f"📅 [API] 请求每周必看列表 (Week {target_week})...")
        try:
            # 这里的 week 参数对应 API 里的 number 参数
            data = await hot.get_weekly_hot_videos(week=target_week)
            return data.get("list", [])
        except Exception as e:
            logger.error(f"❌ 每周必看请求失败: {e}")
            return []

    # --- 4. 分区排行榜 ---
    async def fetch_rank_videos(self, rank_type: rank.RankType = rank.RankType.Knowledge) -> List[Dict]:
        """
        获取指定类型的排行榜
        :param rank_type: 使用 bilibili_api.rank.RankType 枚举
        """
        if not self.credential: return []
        
        # 获取枚举对应的名称（为了打日志好看）
        type_name = rank_type.name
        logger.info(f"🏆 [API] 请求排行榜: [{type_name}] ...")
        
        try:
            # 根据源码，函数名是 get_rank，参数名是 type_
            # 返回的数据通常在 'list' 字段里
            res = await rank.get_rank(type_=rank_type)
            return res.get("list", [])
        except Exception as e:
            logger.error(f"❌ 排行榜[{type_name}]请求失败: {e}")
            return []
        
    # --- 5. 获取视频详情 ---
    async def fetch_video_detail(self, bvid: str) -> Optional[Dict]:
        """
        [新增] 获取视频超详细信息
        API: https://api.bilibili.com/x/web-interface/wbi/view
        """
        if not self.credential: return [None, None]
        
        # 这是一个查看详情的操作，日志级别可以设低一点
        # logger.info(f"🔍 [API] 获取详情: {bvid} ...") 
        
        url = "https://api.bilibili.com/x/web-interface/wbi/view/detail"
        try:
            # 根据 info.md，这个接口推荐使用 Wbi 签名
            api = Api(url=url, method="GET", credential=self.credential, wbi=True)
            api.update_params(bvid=bvid)
            
            # 返回整个 data 对象
            data = await api.result
            data_detail = data.get("View", {})
            return [data, data_detail]
        except Exception as e:
            logger.error(f"❌ 获取详情失败 {bvid}: {e}")
            return [e, None]
    
    # --- 获取每周必看期数列表 ---
    async def _fetch_series_list(self) -> List[Dict]:
        """
        [新增内部方法] 获取每周必看的期数列表
        用于查询当前最新是第几期 (如第 250 期)
        """
        if not self.credential: return []
        
        # B站查询往期列表的接口 (不需要 Wbi 签名)
        url = "https://api.bilibili.com/x/web-interface/popular/series/list"
        try:
            api = Api(url=url, method="GET", credential=self.credential)
            data = await api.result
            # 返回 list，第0个元素即为最新一期
            if data.get("list") is None:
                raise ValueError("返回数据中缺少 'list' 字段")
            return data.get("list", [])
        except Exception as e:
            logger.error(f"❌ 获取每周必看期数列表失败: {e}")
            logger.info("返回数据:", data)
            return []

    # --- 扩展接口示例 ---
    async def fetch_weekly_series(self, week: Optional[int] = None) -> List[Dict]:
        """获取每周必看 (示例扩展接口)"""
        if not self.credential:
            return []
        logger.info(f"📅 [API] 请求每周必看...")
        try:
            url = "https://api.bilibili.com/x/web-interface/popular/series/one"
            api = Api(url=url, method="GET", credential=self.credential)
            if week:
                api.update_params(number=week)
            data = await api.result
            return data.get("list", [])
        except Exception as e:
            logger.error(f"❌ 每周必看失败: {e}")
            return []


# ================= 3. 控制层 (TaskController) =================
class TaskController:
    """
    系统的入口。
    实现了任务的原子化拆分与错误隔离。
    """
    def __init__(self, cookie_file="bili_cookies.txt", db_file=DB_PATH):
        self.cookie_file = cookie_file
        self.db_file = db_file
        # 初始化组件
        self.storage = VideoStorage(self.db_file)
        self.collector = BiliCollector(self.cookie_file)
        self.maintainer = DBMaintainer(self.storage, self.collector)

    # ================= 原子任务 (Atomic Tasks) =================
    # 每个任务独立运行，互不影响，自带异常捕获

    async def task_fetch_hot(self):
        """原子任务：抓取综合热门"""
        logger.info("🔥 [Task] 启动: 综合热门采集...")
        try:
            hot_videos = await self.collector.fetch_hot_ranking()
            if hot_videos:
                self.storage.save_batch(hot_videos, source_tag="hot_ranking")
            else:
                logger.warning("⚠️ [Task] 综合热门未获取到数据")
        except Exception as e:
            logger.error(f"❌ [Task] 综合热门任务挂了: {e}")

    async def task_fetch_recommend(self, count=15):
        """原子任务：抓取首页推荐"""
        logger.info(f"📡 [Task] 启动: 首页推荐采集 (目标 {count} 条)...")
        try:
            rec_videos = await self.collector.fetch_home_recommend(count=count)
            if rec_videos:
                self.storage.save_batch(rec_videos, source_tag="home_feed")
            else:
                logger.warning("⚠️ [Task] 首页推荐未获取到数据")
        except Exception as e:
            logger.error(f"❌ [Task] 首页推荐任务挂了: {e}")

    async def task_fetch_weekly(self, week_number=None):
        """原子任务：抓取每周必看"""
        # 如果 week_number 为 None，则由 collector 内部自动获取最新一期
        status_str = f"第{week_number}期" if week_number else "最新一期"
        logger.info(f"📅 [Task] 启动: 每周必看采集 ({status_str})...")
        try:
            weekly_videos = await self.collector.fetch_weekly_must_watch(week_number=week_number)
            if weekly_videos:
                # 动态生成 tag，如果是最新一期就标记为 latest
                tag = f"weekly_{week_number}" if week_number else "weekly_must_watch"
                self.storage.save_batch(weekly_videos, source_tag=tag)
            else:
                logger.warning("⚠️ [Task] 每周必看未获取到数据")
        except Exception as e:
            logger.error(f"❌ [Task] 每周必看任务挂了: {e}")

    async def task_fetch_rank(self, rank_type, source_tag):
        """原子任务：抓取指定分区的排行榜"""
        # 获取枚举名称用于日志，例如 'Technology'
        rank_name = rank_type.name 
        logger.info(f"🏆 [Task] 启动: 排行榜采集 [{rank_name}]...")
        try:
            rank_videos = await self.collector.fetch_rank_videos(rank_type)
            if rank_videos:
                self.storage.save_batch(rank_videos, source_tag=source_tag)
            else:
                logger.warning(f"⚠️ [Task] 排行榜[{rank_name}]未获取到数据")
        except Exception as e:
            logger.error(f"❌ [Task] 排行榜[{rank_name}]任务挂了: {e}")

    # ================= 组合流程 (Workflows) =================
    # 通过组合原子任务来构建复杂的业务流程

    async def run_daily_job(self):
        """示例流程：每日轻量级更新"""
        logger.info("\n🤖 === [流程] 开始每日轻量任务 ===")
        
        # 即使热门挂了，也不影响推荐的抓取
        await self.task_fetch_hot()
        await self.task_fetch_recommend(count=20)
        
        logger.info("🤖 === [流程] 每日轻量任务结束 ===\n")

    async def run_comprehensive_scan(self):
        """示例流程：全系统深度扫描"""
        logger.info("\n🤖 === [流程] 开始全量深度扫描 ===")

        # 1. 基础流量池
        await self.task_fetch_hot()
        
        # 2. 个性化推荐 (多抓一点)
        await self.task_fetch_recommend(count=30)
        
        # 3. 官方精选 (自动获取最新一期)
        await self.task_fetch_weekly(week_number=None)
        
        # 4. 垂直领域排行榜 (ICD 人的重点关注)
        # 使用 bilibili_api.rank.RankType 枚举
        await self.task_fetch_rank(rank.RankType.Technology, "rank_technology")
        await self.task_fetch_rank(rank.RankType.Knowledge, "rank_knowledge")

        logger.info("🤖 === [流程] 全量深度扫描结束 ===\n")

    # ================= 维护任务 =================
    async def run_maintenance(self, moment=-2):
        """数据库维护任务: 获取详细数据"""
        logger.info("\n🛠️ === [流程] 开始数据库维护任务 ===")
        
        # 1. 补全缺失数据
        await self.maintainer.fix_missing_data(moment=moment)
        
        # 2. 清理无效数据 (示例)
        # self.maintainer.clean_invalid_videos()
        
        logger.info("🛠️ === [流程] 数据库维护任务结束 ===\n")

    async def run_backfill_job(self, target_column: str, json_source_col: str, json_path: str):
        """数据回填任务"""
        self.maintainer.backfill_column_from_json(
            target_column = target_column, 
            json_source_col = json_source_col, 
            json_path = json_path
        )


# ================= 4. 维护层 (Maintainer) =================
class DBMaintainer:
    """
    数据库维护者
    职责：逻辑调度。调用 Storage 查数据，调用 Collector 拿数据，再调用 Storage 存数据。
    """
    def __init__(self, storage: VideoStorage, collector: BiliCollector):
        self.storage = storage
        self.collector = collector

    def _get_value_by_path(self, json_data: Dict, path: str):
        """
        通过 "stat.coin" 这种路径字符串，从嵌套字典中取值
        """
        keys = path.split('.')
        value = json_data
        try:
            for key in keys:
                # 如果遇到列表，比如 'tags.0.name'，尝试转整型索引
                if isinstance(value, list) and key.isdigit():
                    key = int(key)
                value = value[key]
            return value
        except (KeyError, IndexError, TypeError):
            return None # 路径不对或数据不存在

    async def fix_missing_data(self, moment=-2):
        """
        核心任务：扫描并补全缺失数据
        moment: 时间戳阈值，早于此时间的都需要更新 (默认为-2 即不考虑时间)
        """
        
        logger.info("🔧 [Maintainer] 开始扫描未同步详情的视频...")
        
        while True:
            # 1. 每次取 50 个，避免一次性查出太多内存爆炸
            todo_list = self.storage.get_videos_needing_detail(limit=50, moment=moment)
            
            if not todo_list:
                logger.info("✅ [Maintainer] 所有视频详情已同步完成！")
                break
                
            logger.info(f"🔧 [Maintainer] 本批次将处理 {len(todo_list)} 个视频...")
            
            for bvid in todo_list:
                # 2. 调用 API
                data, detail = await self.collector.fetch_video_detail(bvid)
                
                if detail:
                    # 3. 存入数据库 (由 Storage 处理映射)
                    self.storage.update_video_detail(bvid, data, detail)
                    logger.info(f"   -> 已补全: {bvid} ({detail.get('tname')})")
                elif isinstance(data, ResponseCodeException):
                    # 如果获取失败（如视频已失效），也要标记一下，防止死循环
                    # 这里简单处理：记录一个空的 detail_json 或错误标记
                    
                    if data.code == -404:
                        logger.info(f"   -> 无法补全（可能失效）: {bvid} {data}")
                        self.storage.mark_invalid_video(bvid)
                
                # 4. 关键：API限速控制
                # 详情接口风控较严，建议 1.5秒 - 3秒 一次
                await asyncio.sleep(10)

    def clean_invalid_videos(self):
        """
        示例任务：清理无效数据 (比如失效的视频)
        """
        # 逻辑：也许你会有一个规则，比如 "删除所有标题为空的视频"
        # 这里演示如何调用 Storage 的 CRUD
        # self.storage.delete_video("BVxxxxxx")
        pass

    # 添加到 DBMaintainer 类中

    def backfill_column_from_json(self, target_column: str, json_source_col: str, json_path: str):
        """
        [数据回填] 从已存储的 JSON 中提取数据填入新列
        :param target_column: 数据库中要填充的列名 (如 'copyright')
        :param json_source_col: 来源列名 ('raw_data' 或 'detail_json')
        :param json_path: JSON 内部路径 (如 'copyright' 或 'stat.share')
        """
        logger.info(f"🔧 [Maintainer] 开始回填: {json_source_col}.{json_path} -> {target_column}")
        
        conn = sqlite3.connect(self.storage.db_path)
        # 开启 Row 工厂以便通过列名访问
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        try:
            # 1. 查出所有有 JSON 数据的行
            # 只查 bvid 和 对应的 json 列，减少内存消耗
            cursor.execute(f"SELECT bvid, {json_source_col} FROM videos WHERE {json_source_col} IS NOT NULL")
            rows = cursor.fetchall()
            
            updates = []
            
            # 2. 遍历处理（在 Python 内存中处理，比写复杂 SQL 容易）
            for row in rows:
                bvid = row['bvid']
                json_str = row[json_source_col]
                
                if not json_str: continue
                
                try:
                    data = json.loads(json_str)
                    # 使用上面的工具方法提取值
                    value = self._get_value_by_path(data, json_path)
                    
                    if value is not None:
                        updates.append((value, bvid))
                        
                except json.JSONDecodeError:
                    continue

            # 3. 批量更新 (Batch Update)
            if updates:
                logger.info(f"   -> 准备更新 {len(updates)} 条数据...")
                # executemany 性能极高
                cursor.executemany(f"UPDATE videos SET {target_column} = ? WHERE bvid = ?", updates)
                conn.commit()
                logger.info(f"✅ 回填完成！")
            else:
                logger.warning("⚠️ 没有提取到任何有效数据，未执行更新。")
                
        except Exception as e:
            logger.error(f"❌ 回填失败: {e}")
        finally:
            conn.close()


# ================= 程序入口测试 =================
if __name__ == "__main__":
    controller = TaskController()
    # controller.storage.update_field("BV19XmbBxEtv", "push_status", 0)
    controller.storage.videos_fix_detail()
    # 运行全量扫描
    # asyncio.run(controller.run_comprehensive_scan())
    # asyncio.run(controller.run_maintenance(moment=int(time.time())))
    # asyncio.run(controller.run_backfill_job("tname", "raw_data", "tname"))
    # asyncio.run(controller.run_daily_job())
