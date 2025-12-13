import os
import json
import logging
from datetime import datetime
from typing import List
from interfaces import UnifiedContentItem

# 配置生成路径
REPORT_DIR = "./reports/"
if not os.path.exists(REPORT_DIR):
    os.makedirs(REPORT_DIR)

class SimpleReportGenerator:
    """
    极简日报生成器：将统一内容项渲染为 Markdown 文件
    """
    
    @staticmethod
    def render(items: List[UnifiedContentItem]) -> str:
        """
        核心渲染逻辑
        """
        if not items:
            return None

        # 1. 准备文件名和时间
        today_str = datetime.now().strftime("%Y-%m-%d")
        gen_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        filename = os.path.join(REPORT_DIR, f"daily_report_{today_str}.md")

        # 2. 按 Source Type 分组 (视频/文章/...)
        grouped_items = {}
        for item in items:
            if item.source_type not in grouped_items:
                grouped_items[item.source_type] = []
            grouped_items[item.source_type].append(item)

        # 3. 开始写入 Markdown
        try:
            with open(filename, "w", encoding="utf-8") as f:
                # --- 头部 ---
                title = f"每日全网精选 ({today_str})"
                f.write(f"# 📅 {title}\n")
                f.write(f"> 生成时间: {gen_time} | 条目数: {len(items)}\n\n")
                f.write("---\n")

                # --- 遍历不同类型的来源 ---
                for source_type, type_items in grouped_items.items():
                    # 渲染分类标题 (如 "## 📺 Video 精选")
                    icon = "📺" if source_type == "video" else "📝"
                    f.write(f"\n## {icon} {source_type.title()} 精选\n\n")

                    # 遍历该分类下的条目
                    for idx, item in enumerate(type_items):
                        # 解析元数据 (用于获取时长、播放量等)
                        meta = item.metadata if item.metadata else {}
                        
                        # 尝试获取 B站特有的 debug_info
                        reasons = "暂无推荐理由"
                        if meta.get('debug_info'):
                            # debug_info 是个列表，转成字符串
                            reasons = " | ".join(meta['debug_info'])
                        
                        # 格式化辅助信息 (时长、发布时间)
                        duration = f"⏱️{int(meta.get('duration', 0)/60)}分" if meta.get('duration') else ""
                        pub_date = datetime.fromtimestamp(item.publish_time).strftime('%m-%d')
                        
                        # --- 写入单条内容 ---
                        f.write(f"### {idx+1}. [{item.title}]({item.url})\n")
                        f.write(f"- **来源**: {item.provider} · {pub_date} · {duration}\n")
                        f.write(f"- **评分**: `{item.score:.1f}` \n")
                        
                        # 摘要引用
                        if item.summary:
                            f.write(f"> {item.summary}\n")
                        
                        # 推荐理由 (高亮显示)
                        f.write(f"> 💡 **Reason**: *{reasons}*\n\n")
                        f.write("---\n")

            logging.info(f"✅ 日报已生成: {os.path.abspath(filename)}")
            return filename

        except Exception as e:
            logging.error(f"❌ 生成报告失败: {e}")
            return None