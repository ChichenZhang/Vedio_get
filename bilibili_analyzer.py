import sqlite3
import json
import math
import logging
import os
import math
import time
from datetime import datetime
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from utils import get_value_by_path

REPORT_FILE_PATH = "./data/"
ZONE_CONFIG_PATH = "./config/zone_config.json"
# 关键词词典配置, 要注意**避免**和 zone_config.json 中的分区名重合 或者 为其子集
KEY_WORD_CONFIG = {
            "TIER_1": {
                "keywords": ["数学", "物理", "算法", "Paper", "源码", "深度学习", "强化学习", "github", "FPGA", "Linux"],
                "weight": 1.2
            },
            "TIER_2": {
                "keywords": ["ICD", "Verilog", "嵌入式", "Kernel", "内核", "芯片", "架构"],
                "weight": 0.8
            },
            "TIER_3": {
                "keywords": ["教程", "硬核", "解析", "实战", "笔记"],
                "weight": 0.6
            },
            "TIER_4": {
                "keywords": ["鬼畜", "二次元", "双12", "双11", "配置推荐", "考研"],
                "weight": -0.3
            },
        }
DB_PATH = "./data/bilibili_archive.db"

# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(lineno)d - %(message)s')

# ================= 1. 数据定义层 (Data Definition) =================

@dataclass
class VideoFeature:
    """
    视频特征对象
    用于解耦 DB 原始数据与算法所需的特征
    """
    bvid: str
    title: str
    desc: str
    tname: str
    duration: int
    pubdate: int # 暂时没用到

    tid_v2: int # 分区 ID (v2)
    up_subscribe: Optional[int] = None # 预留字段，UP 主粉丝数（如果需要的话）
    danmaku: Optional[int] = None    # 预留字段，弹幕数（如果需要的话）
    reply: Optional[int] = None     # 预留字段，评论数（如果需要的话）
    tags: Optional[List[str]] = field(default_factory=list)  # 预留字段，视频标签列表
    
    # 统计数据
    view: int = 0
    coin: int = 0
    fav: int = 0
    share: int = 0
    like: int = 0
    
    # 算法打分 (初始为 0)
    score_quality: float = 0.0    # 质量分 (硬核指数)
    score_relevance: float = 0.0  # 相关分 (关键词/语义)
    score_final: float = 0.0      # 最终加权分
    
    # 调试信息 (告诉用户为什么推荐这个)
    debug_info: List[str] = field(default_factory=list)

class AnalyzerConfig:
    """
    全局配置类
    存放权重、阈值、关键词词典，方便后续调整
    """
    def __init__(self, zone_config_path=ZONE_CONFIG_PATH):
        # 硬核指数权重
        self.WEIGHT_COIN = 0.4
        self.WEIGHT_FAV = 0.4
        self.WEIGHT_SHARE = 0.2

        # 关键词词典
        self.KEYWORD_CONFIG = KEY_WORD_CONFIG

        # 相关性评分权重
        self.WEIGHT_TITLE = 1.5  # 标题权重最高
        self.WEIGHT_DESC = 0.3   # 简介权重较低(噪音多)
        self.WEIGHT_TAG = 0.8    # 标签权重中等
        
        self.MIN_DURATION = 60  # 最短 60秒，过滤极端短视频

        # 加载分区权重表
        self.zone_map = self._load_zones(zone_config_path)

    def _load_zones(self, path):
        if not os.path.exists(path):
            print("⚠️ 未找到分区配置文件，所有分区权重默认为 1.0")
            return {}
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def get_zone_weight(self, tid_v2: int) -> float:
        # 查表，查不到则默认权重 1.0
        # JSON 的 key 是字符串，需要转一下类型
        zone_info = self.zone_map.get(str(tid_v2)) 
        if zone_info:
            return zone_info.get('weight', 1.0)
        return 1.0

# ================= 2. 核心接口层 (Core Interfaces) =================

class BaseScorer(ABC):
    """
    打分器基类 (抽象策略)
    所有的打分逻辑（规则、向量、神经网络）都必须实现这个接口
    """
    @abstractmethod
    def score(self, video: VideoFeature, config: AnalyzerConfig) -> float:
        """
        输入视频特征，输出一个分数
        """
        pass

# ================= 3. 算法实现层 (Algorithm Implementation) =================

class HardcoreRuleScorer(BaseScorer):
    """
    [v2.0 升级版] 多维硬核指数打分器
    融合了互动率、币赞比、绝对热度修正、粉丝杠杆
    """
    def score(self, video: VideoFeature, config: AnalyzerConfig) -> float:
        # 1. 数据安全提取 (处理 Optional 为 None 的情况)
        view = max(video.view, 1) # 防止除以0
        coin = video.coin
        fav = video.fav
        like = max(video.like, 1) # 防止除以0
        share = video.share
        danmaku = video.danmaku or 0
        reply = video.reply or 0
        fans = video.up_subscribe or 0
        duration = video.duration

        # --- 维度 A: 基础互动率 (Engagement Rate) ---
        # 赋予不同行为不同的权重
        # 弹幕和评论权重较低，因为容易包含噪音；收藏和分享权重最高
        weighted_interaction = (
            coin * 0.4 +
            fav * 0.3 +
            share * 0.3 +
            reply * 0.2 +
            danmaku * 0.1
        )
        # 基础互动分 (乘以1000是为了让数值好看点)
        score_engagement = (weighted_interaction / view) * 1000

        # --- 维度 B: 硬核修正 (The Hardcore Ratio) ---
        # 核心逻辑：币赞比 (Coin/Like)。
        # 普通视频约为 0.1~0.3，硬核视频通常 > 0.6，甚至 > 1.0
        coin_like_ratio = coin / like
        # 设计一个非线性激励：比率越高，加成越猛。上限封顶，防止刷数据
        hardcore_bonus = 1.0 + min(coin_like_ratio * 1.5, 2.0) 

        # --- 维度 C: 绝对量置信度 (Confidence/Social Proof) ---
        # 解决“播放量10 投币5”的虚高问题。
        # 使用 log10(view) 作为乘数。
        # view=100 -> log=2; view=10000 -> log=4; view=100w -> log=6
        # 这样既奖励了热门，又不会让热门碾压一切
        confidence_factor = math.log10(view) if view > 10 else 1.0

        # --- 维度 D: 粉丝杠杆 (Fan Efficiency) ---
        # 奖励“小号爆款”。
        # 逻辑：如果 播放量 >> 粉丝数，说明内容极好。
        # 加上基数 1000 防止粉丝数为 0 或极小导致数值爆炸
        # fan_efficiency = view / (fans + 1000)
        # # 归一化一下，限制在一个合理区间 (0.5 ~ 2.0)，避免大 UP 被罚太惨
        # if fan_efficiency > 5.0: fan_factor = 1.5   # 爆款
        # elif fan_efficiency > 1.0: fan_factor = 1.2 # 表现良好
        # elif fan_efficiency < 0.1: fan_factor = 0.8 # 表现拉胯 (大V水视频)
        # else: fan_factor = 1.0

        # --- 维度 D: 粉丝数 ---
        # 大 UP 主通常更懂内容运营，粉丝数多的视频更可信
        fan_factor = 1.0
        if fans >= 5000000:
            fan_factor = 1.8
        elif fans >= 1000000:
            fan_factor = 1.5
        elif fans >= 100000:
            fan_factor = 1.2
        elif fans <= 10000:
            fan_factor = 0.8

        # --- 维度 E: 时长奖励 (Duration) ---
        # 保持原有的对数逻辑，ICD 领域长视频通常更好
        duration_factor = math.log10(max(duration, 60))

        # ================= 最终公式 =================
        # 基础分 * 硬核加成 * 绝对量置信度 * 粉丝因子 * 时长因子
        final_score = score_engagement * hardcore_bonus * confidence_factor * fan_factor * duration_factor
        
        # 归一化/缩放 (可选): 让分数落在一个大概 0~100 的区间，方便人类阅读
        final_score = final_score / 10.0 

        # 记录详细调试信息
        video.debug_info.append(
            f"HardcoreV2: {final_score:.1f} "
            f"[Engage:{score_engagement:.1f} * "
            f"Coin/Like:{hardcore_bonus:.1f} * "
            f"LogView:{confidence_factor:.1f} * "
            f"FanEff:{fan_factor:.1f}] * "
            f"DurLog:{duration_factor:.1f}"
        )
        
        return final_score

class KeywordRelevanceScorer(BaseScorer):
    """
    [v0.1 实现] 基于关键词的领域相关性打分器
    """
    def score(self, video: VideoFeature, config: AnalyzerConfig) -> float:
        score = 1.0 # 基础分
        hit_words = []
        
        # 1. 获取分区权重 (Context Multiplier)
        # 假设 video 对象里我们已经存了 tid_v2 (如果没有，需要在 DataLoader 里加上)
        zone_weight = config.get_zone_weight(video.tid_v2)
        
        # 2. 文本分层匹配
        # 这里把 text 转为小写一次，避免重复计算
        title_lower = video.title.lower()
        desc_lower = video.desc.lower()
        
        # 定义一个内部函数来扫描关键词
        def scan_keywords(keywords, base_score):
            local_score = 0
            for kw in keywords:
                kw_lower = kw.lower()
                # 标题命中：得分 * 1.5
                if kw_lower in title_lower:
                    local_score += base_score * config.WEIGHT_TITLE
                    if kw not in hit_words: hit_words.append(f"Title:{kw}")
                
                # 简介命中：得分 * 0.3
                elif kw_lower in desc_lower:
                    local_score += base_score * config.WEIGHT_DESC
                    if kw not in hit_words: hit_words.append(f"Desc:{kw}")
            return local_score

        # 扫描不同等级的词库
        for tier_name, tier_data in config.KEYWORD_CONFIG.items():
            
            # 从 tier_data 字典中解构出 keywords 和 weight
            keywords = tier_data["keywords"]
            weight = tier_data["weight"]
            
            # 调用您的关键词扫描函数
            score += scan_keywords(keywords, weight)
        
        # 3. 应用分区加权
        score = max(score, 0)  # 加入黑名单后有减分机制 确保最低分为 0
        final_score = score * zone_weight
        
        z_name = config.zone_map.get(str(video.tid_v2), {}).get('name', '未知')
        video.debug_info.append(f"Match: {hit_words}" if hit_words else "Match: None")
        video.debug_info.append(f"Zone: [{z_name}] (x{zone_weight}) -> Raw:{score:.1f} Final:{final_score:.1f}")
            
        return final_score

# ================= 4. 数据加载层 (Data Loader) =================

class DataLoader:
    """
    负责从 SQLite 读取数据并转换为 VideoFeature 对象
    [重构版] 实现了 ORM 逻辑分离，便于复用
    """
    def __init__(self, db_path):
        self.db_path = db_path

    # ================= 1. 原子层: 单行解析 (Row Parser) =================
    
    def _parse_row_to_feature(self, row: sqlite3.Row) -> Optional[VideoFeature]:
        """
        [核心逻辑] 将数据库的一行(Row) 转换为 VideoFeature 对象
        包含了复杂的 JSON 解析和字段回退逻辑
        """
        try:
            # 1. 优先解析 detail_json (补全后的数据)，其次是 raw_data (原始抓取数据)
            json_str = row['detail_json'] if row['detail_json'] else row['raw_data']
            if not json_str: 
                return None
            
            raw = json.loads(json_str)
            
            # 2. 统一字段提取 (适配不同接口返回的结构差异)
            # 有些接口直接在顶层，有些在 stat 层，有些在 View 层
            # 优先信任 DB 列中的统计数据(如果维护过)，其次是 JSON
            
            # 尝试从 JSON 中找到 stats 对象
            # View 接口通常包裹在 'View' 或 'data' 下，列表接口直接是 item
            stat = raw.get('stat', raw) 
            if 'View' in raw: stat = raw['View'].get('stat', raw['View'])

            # 3. 构建对象
            vf = VideoFeature(
                bvid=row['bvid'],
                title=row['title'],
                # 优先使用 DB 中清洗过的 desc，没有则去 JSON 找
                desc=row['desc'] if row['desc'] else raw.get('desc', ''),
                tname=row['tname'] if row['tname'] else '未知',
                duration=row['duration'],
                pubdate=row['pubdate'],
                
                # 统计数据：DB 中的列通常是最新的（如果运行了 Maintainer）
                view=row['view_count'],
                coin=row['coin_count'],
                
                # 以下字段可能 DB 列还没建，或者只有 JSON 里有
                fav=stat.get('favorite', 0),
                share=stat.get('share', 0),
                like=stat.get('like', 0),
                danmaku=stat.get('danmaku', 0),
                reply=stat.get('reply', 0),
                
                # 关键字段
                tid_v2=row['tid'] if row['tid'] else 0,
                
                # 粉丝数通常藏得深，用 safe get
                up_subscribe=get_value_by_path(raw, "Card.follower", 0) or get_value_by_path(raw, "owner.fans", 0),
            )
            
            # 4. 如果数据库里已经存了分数，也读出来 (用于生成日报)
            if 'score_final' in row.keys() and row['score_final']:
                vf.score_final = row['score_final']
                vf.score_quality = row['score_quality']
                vf.score_relevance = row['score_relevance']
                
            return vf

        except Exception as e:
            logging.warning(f"⚠️ Parse error for {row['bvid']}: {e}")
            return None

    # ================= 2. 通用层: SQL 执行器 (Executor) =================

    def _fetch_data(self, sql: str, params: tuple = ()) -> List[VideoFeature]:
        """
        [通用方法] 执行 SQL -> 遍历结果 -> 调用 Parser -> 返回列表
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        videos = []
        try:
            logging.debug(f"Executing SQL: {sql} | Params: {params}")
            cursor.execute(sql, params)
            rows = cursor.fetchall()
            
            for row in rows:
                vf = self._parse_row_to_feature(row)
                if vf:
                    videos.append(vf)
                    
            logging.info(f"Loaded {len(videos)} videos from DB.")
        except Exception as e:
            logging.error(f"DB Query failed: {e}")
        finally:
            conn.close()
            
        return videos

    # ================= 3. 业务层: 具体场景 (Specific Loaders) =================
    def load_recent_videos(self, limit=50, time_window=int(time.time()) - 3600) -> List[VideoFeature]:
        """
        [场景 A] 指定时间
        加载一定时间内入库的视频
        """
        # 这里的逻辑是：找出 一定时间内 的视频，按分数倒序排
        sql = """
            SELECT * FROM videos 
            WHERE collect_time > ? 
            ORDER BY collect_time DESC 
            LIMIT ?
        """
        return self._fetch_data(sql, (time_window, limit))

    def load_highscore_reportable_videos(self, limit=50) -> List[VideoFeature]:
        """
        [场景 B] 日报生成用
        逻辑：
        1. 分数必须已计算 (score_final > 0)
        2. 尚未推送过 (push_status = 0)
        3. 按分数降序，取前 N 名
        """
        sql = """
            SELECT * FROM videos 
            WHERE score_final > 0 
              AND (push_status = 0 OR push_status IS NULL)
            ORDER BY score_final DESC 
            LIMIT ?
        """
        return self._fetch_data(sql, (limit,))

    def load_toscore_videos(self, batch_size=50) -> List[VideoFeature]:
        """
        [场景 C] 增量打分用
        加载详情已补全(detail_sync_time > 0) 但尚未打分(score_final = 0) 的视频
        """
        sql = """
            SELECT * FROM videos 
            WHERE detail_sync_time > 0 
              AND (score_final = 0 OR score_final IS NULL)
            LIMIT ?
        """
        return self._fetch_data(sql, (batch_size,))

    def save_scores(self, video_features: List[VideoFeature]):
        """
        [场景 D] 写回分数
        """
        if not video_features: return
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            updates = []
            current_time = int(datetime.now().timestamp())
            for v in video_features:
                updates.append((
                    v.score_quality,
                    v.score_relevance,
                    v.score_final,
                    v.bvid
                ))
            
            sql = """
                UPDATE videos 
                SET score_quality=?, score_relevance=?, score_final=?
                WHERE bvid=?
            """
            cursor.executemany(sql, updates)
            conn.commit()
            logging.info(f"💾 Saved scores for {len(updates)} videos.")
        except Exception as e:
            logging.error(f"Save scores failed: {e}")
        finally:
            conn.close()

    def mark_as_pushed(self, bvids: List[str]):
        """
        [场景 E] 状态回写
        将生成了日报的视频标记为已推送，避免下次重复出现
        """
        if not bvids: return
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            # 批量更新
            cursor.executemany(
                "UPDATE videos SET push_status = 1 WHERE bvid = ?", 
                [(bvid,) for bvid in bvids]
            )
            conn.commit()
            logging.info(f"✅ Marked {len(bvids)} videos as pushed.")
        except Exception as e:
            logging.error(f"Mark pushed failed: {e}")
        finally:
            conn.close()

# ================= 5. 控制与流水线 (Controller & Pipeline) =================

class AnalysisPipeline:
    """
    分析流水线：组装各个模块
    """
    def __init__(self, db_path: str):
        self.config = AnalyzerConfig()
        self.loader = DataLoader(db_path)
        
        # 注册打分器 (策略列表)
        # 未来 v0.2 在这里添加 VectorScorer()
        # 未来 v0.4 在这里添加 NeuralNetworkScorer()
        self.scorers: List[BaseScorer] = [
            HardcoreRuleScorer(),
            KeywordRelevanceScorer()
        ]

    def run_external(self, limit=50) -> List[VideoFeature]:
        # 1. 加载数据
        videos = self.loader.load_highscore_reportable_videos(limit=limit)
        
        if not videos:
            logging.info("📭 没有满足条件的待推送视频 (可能是分都太低，或者都推过了)")
            return []
        
        # 2. 遍历处理
        for vid in videos:
            # 清空旧的 info (如果有的话)
            vid.debug_info = []

            # 基础过滤
            if vid.duration < self.config.MIN_DURATION:
                continue
            
            # 重新跑一遍策略，仅仅为了填充 debug_info 列表
            # 注意：这里我们不修改 vid.score_final，以数据库存储的排序为准
            for scorer in self.scorers:
                scorer.score(vid, self.config)
            
        # 3. 排序 (Ranking)
        # 按 score_final 降序
        videos.sort(key=lambda x: x.score_final, reverse=True)
        
        return videos[:]

    def run(self, limit=50) -> List[VideoFeature]:
        # 1. 加载数据
        videos = self.loader.load_highscore_reportable_videos(limit=limit)
        
        if not videos:
            logging.info("📭 没有满足条件的待推送视频 (可能是分都太低，或者都推过了)")
            return []
        
        # 2. 遍历处理
        for vid in videos:
            # 清空旧的 info (如果有的话)
            vid.debug_info = []

            # 基础过滤
            if vid.duration < self.config.MIN_DURATION:
                continue
            
            # 重新跑一遍策略，仅仅为了填充 debug_info 列表
            # 注意：这里我们不修改 vid.score_final，以数据库存储的排序为准
            for scorer in self.scorers:
                scorer.score(vid, self.config)
            
        # 3. 排序 (Ranking)
        # 按 score_final 降序
        videos.sort(key=lambda x: x.score_final, reverse=True)

        # 4. 渲染：生成 Markdown 文件 (复用之前的逻辑)
        self.generate_report(videos[:limit])

        # 5. 归档：标记这些视频为“已推送”，防止明天重复推荐
        # 提取 ID 列表
        pushed_bvids = [v.bvid for v in videos[:limit]]
        self.loader.mark_as_pushed(pushed_bvids)
        
        return videos[:limit]

    def process_pending_batch(self, batch_size=50) -> int:
        """
        [新增] 核心增量处理接口
        每次调用处理一批，返回处理的数量。
        外部调度器可以循环调用这个方法，直到返回 0。
        """
        # 1. 加载待打分视频
        videos = self.loader.load_toscore_videos(batch_size)
        if not videos:
            return 0
            
        logging.info(f"⚙️ Processing batch of {len(videos)} videos...")
        
        processed_videos = []
        for vid in videos:
            # 2. 执行打分 (复用原有逻辑)
            # 过滤短视频 (直接给 -1 分或者 0 分，标记为已处理)
            if vid.duration < self.config.MIN_DURATION:
                vid.score_final = -1 # 给个极小值，标记已处理
            else:
                q = self.scorers[0].score(vid, self.config)
                r = self.scorers[1].score(vid, self.config)
                vid.score_quality = q
                vid.score_relevance = r
                vid.score_final = q * r
            
            processed_videos.append(vid)
            
        # 3. 写回数据库 (持久化)
        self.loader.save_scores(processed_videos)
        
        return len(processed_videos)

    def generate_report(self, videos: List[VideoFeature]):
        """
        生成控制台报告，并同步保存为 Markdown 文件
        """
        # 1. 准备文件名 (格式: daily_report_2025-12-11.md)
        today_str = datetime.now().strftime("%Y-%m-%d")
        filename = os.path.join(REPORT_FILE_PATH, f"daily_report_{today_str}_test.md")
        
        # 获取当前时间
        gen_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 2. 同时写入文件和打印到控制台
        # encoding='utf-8' 极其重要，防止 Windows 下中文乱码
        with open(filename, "w", encoding="utf-8") as f:
            
            # --- 头部信息 ---
            title = f"每日精选日报 (Top {len(videos)})"
            
            # 控制台输出
            print(f"\n{'='*20} {title} {'='*20}")
            
            # Markdown 写入 (加一个大标题)
            f.write(f"# 📅 {title}\n")
            f.write(f"> 生成时间: {gen_time}\n\n")
            f.write("---\n\n")

            # --- 遍历视频 ---
            for idx, v in enumerate(videos):
                # 格式化时长
                duration_str = f"{int(v.duration/60)}分{v.duration%60}秒"
                url = f"https://www.bilibili.com/video/{v.bvid}"
                reasons = ' | '.join(v.debug_info)

                # ===========================
                # A. 控制台输出 (保持简洁文本)
                # ===========================
                print(f"[{idx+1}] {v.title}")
                print(f"    🔗 {url}")
                print(f"    📊 最终分: {v.score_final:.2f} (质量: {v.score_quality:.2f} | 相关: {v.score_relevance:.2f})")
                print(f"    🏷️  分区: {v.tname} | ⏱️ 时长: {duration_str}")
                print(f"    💡 推荐理由: {reasons}")
                print("-" * 60)

                # ===========================
                # B. Markdown 文件写入 (富文本格式)
                # ===========================
                # 标题: 设为三级标题，包含超链接
                f.write(f"### {idx+1}. [{v.title}]({url})\n\n")
                
                # 封面图 (可选: 如果你存储了 cover 链接，这里可以用 ![]() 展示，目前先留空)
                
                # 核心指标: 使用引用块或列表
                f.write(f"- **📊 综合评分**: `{v.score_final:.2f}`\n")
                f.write(f"  - 质量指数: {v.score_quality:.2f}\n")
                f.write(f"  - 相关系数: {v.score_relevance:.2f}\n")
                f.write(f"- **🏷️ 基本信息**: `{v.tname}` · {duration_str} · {datetime.fromtimestamp(v.pubdate).strftime('%Y-%m-%d')}\n")
                
                # 推荐理由: 使用引用块高亮
                f.write(f"> 💡 **推荐理由**: {reasons}\n\n")
                
                # 快捷链接按钮效果
                f.write(f"[👉 点击观看视频]({url})\n\n")
                f.write("---\n\n")

        print(f"\n✅ 报告已生成并保存至: {os.path.abspath(filename)}")

# ================= 入口测试 =================

if __name__ == "__main__":
    # 假设你的数据库名是 bili_archive.db
    # 确保路径正确
    pipeline = AnalysisPipeline(DB_PATH)

    while True:
        # 每次处理 20 个
        count = pipeline.process_pending_batch(batch_size=20)
        
        if count == 0:
            print("💤 暂时没有新视频需要打分")
            break
        else:
            print(f"✅ 完成了 {count} 个视频的打分，继续...")
            time.sleep(0.5) # 防止死循环占满 CPU
    
    # 运行分析
    top_videos = pipeline.run(limit=50)
