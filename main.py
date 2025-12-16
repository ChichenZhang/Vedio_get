import asyncio
from datetime import datetime, timedelta
import logging
import time
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import os

# 引入接口定义
from interfaces import UnifiedStorage
# 引入插件
from bilibili_adapter import BilibiliAdapter
# 引入新写的报告生成器
from simple_reporter import SimpleReportGenerator

# 配置日志
# 1. 确保日志目录存在 (可选，是个好习惯)
log_dir = "./logs"
if not os.path.exists(log_dir):
    os.makedirs(log_dir)

log_file_path = os.path.join(log_dir, "scheduler.log")

# 2. 配置 logging
logging.basicConfig(
    level=logging.INFO, 
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        # 输出到文件
        logging.FileHandler(log_file_path, mode='a', encoding='utf-8'),
        # 输出到终端
        logging.StreamHandler()
    ],
    force=True,
)

# 2. 【关键】屏蔽第三方库的噪音
# 将它们的级别设为 WARNING，这样它们的 INFO 日志就不会显示了
logging.getLogger("httpx").setLevel(logging.WARNING)       # bilibili_api 底层通常用 httpx
logging.getLogger("asyncio").setLevel(logging.WARNING)

logger = logging.getLogger("Scheduler")
logger.setLevel(logging.INFO) # 确保你自己的保持 INFO

class SystemScheduler:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()
        self.storage = UnifiedStorage()
        
        # 注册插件列表
        self.adapters = [
            BilibiliAdapter(),
            # 未来可以在这里添加 RSSAdapter(), PriceAdapter() 等
        ]

    async def job_generate_daily_report(self):
        """
        【核心流程】每天定时执行 (例如 20:00)
        职责：
        1. 搬运：从各适配器导出高分内容到 UnifiedStorage (缓冲区)
        2. 读取：从缓冲区读取未推送的内容
        3. 推送：生成报表并发送
        4. 归档：标记缓冲区内容为已读
        """
        logger.info("📰 [DailyReport] 开始执行日报生成流程...")

        # --- 步骤 1: 搬运 (Export Phase) ---
        # 这一步将各渠道私有库里的好东西，复制到统一数据库
        count_new = 0
        for adapter in self.adapters:
            try:
                # 调用适配器的导出接口
                # 注意：这里我们只导出，不强制分析。因为分析任务已经在后台定时跑了。
                items = adapter.export_to_unified()
                if items:
                    self.storage.save_batch(items)
                    count_new += len(items)
                    logger.info(f"   -> {adapter.__class__.__name__} 贡献了 {len(items)} 条新内容")
            except Exception as e:
                logger.error(f"   ❌ {adapter.__class__.__name__} 导出失败: {e}", exc_info=True)

        logger.info(f"   -> 搬运完成，新增入库 {count_new} 条。")

        # --- 步骤 2: 读取 (Fetch Phase) ---
        # 从 UnifiedStorage 获取所有“未推送”的内容
        # 这里不仅包含刚才搬运的，也可能包含之前搬运但发送失败遗留的（安全气囊作用）
        pending_items = self.storage.get_unreported_items()
        
        if not pending_items:
            logger.info("📭 [DailyReport] 缓冲区为空，今日无日报。")
            return

        logger.info(f"📝 [DailyReport] 准备推送 {len(pending_items)} 条内容...")

        # --- 步骤 3: 生成 (Generate Phase) ---
        try:
            # 调用简单的文件生成器
            report_path = SimpleReportGenerator.render(pending_items)
            
            if report_path:
                print(f"\n✨✨✨ 日报生成成功！文件路径: {report_path} ✨✨✨\n")

                # --- 步骤 4: 归档 (Archive Phase) ---
                # 生成文件成功后，标记为已读
                uids_to_mark = [item.uid for item in pending_items]
                self.storage.mark_as_reported(uids_to_mark)
            else:
                logger.error("❌ 日报文件生成失败，未执行归档操作。")

        except Exception as e:
            logger.error(f"❌ [DailyReport] 推送环节失败，数据保留在缓冲区等待下次重试。错误: {e}")

    async def start(self):
        logger.info("🚀 全网信息聚合系统正在启动...")

        # 1. 注册适配器的后台任务 (采集、分析)
        # 这些任务由 Adapter 决定频率，由 Scheduler 统一管理
        for adapter in self.adapters:
            jobs = adapter.get_scheduler_jobs()
            for job_config in jobs:
                self.scheduler.add_job(
                    func=job_config.func,
                    trigger=job_config.trigger,
                    **job_config.trigger_args,
                    id=job_config.id,
                    replace_existing=True
                )
                logger.info(f"   -> 已注册后台任务: [{job_config.id}]")

        # 2. 注册系统级任务：每日日报
        # 每天晚上 20:00 准时发送
        self.scheduler.add_job(
            self.job_generate_daily_report, 
            'cron', 
            hour=8, 
            minute=0, 
            id='system_daily_report'
        )
        logger.info("   -> 已注册系统任务: [system_daily_report] (每天 20:00)")

        # -----------------------------------------------------
        # 🛠️ 调试模式: 启动后 5 秒立即执行一次日报生成，方便你查看效果
        # 上线时请注释掉下面这行
        # self.scheduler.add_job(
        #     self.job_generate_daily_report, 
        #     'date', 
        #     run_date=datetime.now() + timedelta(seconds=5)
        # )
        # -----------------------------------------------------
        self.scheduler.start()
        
        try:
            while True:
                await asyncio.sleep(1000) # 每隔 1000 秒醒一次，纯粹为了阻塞
        except (KeyboardInterrupt, SystemExit):
            pass

if __name__ == "__main__":
    # Windows 下可能需要设置策略 (可选，如果报错 NotImplementedError 则加上)
    # import sys
    # if sys.platform == 'win32':
    #     asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    sys_scheduler = SystemScheduler()
    
    try:
        # 使用 asyncio.run 启动异步入口
        asyncio.run(sys_scheduler.start())
    except (KeyboardInterrupt, SystemExit):
        print("程序已退出")