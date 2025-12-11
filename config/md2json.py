import re
import json

def parse_zone_md(file_path):
    """
    解析 B 站分区 MD 文档，提取 TID 和分区名称
    """
    zones = {}
    current_main_zone = "未知"
    
    with open(file_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
        
    for line in lines:
        # 1. 匹配主分区 (比如 ## 动画)
        main_match = re.match(r'^##\s+(.+)', line)
        if main_match:
            current_main_zone = main_match.group(1).strip()
            continue
            
        # 2. 匹配表格行 (包含 | 名称 | tid | ...)
        # 简单正则：匹配被 | 包围的内容
        if '|' in line and 'tid' not in line and '---' not in line:
            parts = [p.strip() for p in line.split('|')]
            # Markdown表格 split 后通常由空字符串开头和结尾，所以 parts[1] 是名称, parts[3] 是 tid
            # 针对 v2 格式：| 名称 | 代号 | tid | ...
            if len(parts) >= 4:
                name = parts[1]
                try:
                    tid = int(parts[3]) # 提取 TID
                    
                    # 3. 定义该分区的默认权重 (Profile)
                    # 你可以在这里预设一些你喜欢的区权重高一点
                    base_weight = 1.0
                    if current_main_zone in ["科技数码", "知识", "人工智能"]:
                        base_weight = 1.5
                    elif current_main_zone in ["生活", "娱乐"]:
                        base_weight = 0.8
                    
                    zones[tid] = {
                        "name": name,
                        "category": current_main_zone,
                        "weight": base_weight # 这是一个初始权重，你可以在生成的 json 里手动改
                    }
                except ValueError:
                    continue
    return zones

if __name__ == "__main__":
    # 解析 v2 文档 (推荐主要使用 v2)
    zones_map = parse_zone_md("video_zone_v2.md")
    
    # 保存为 json
    with open("zone_config.json", "w", encoding='utf-8') as f:
        json.dump(zones_map, f, indent=4, ensure_ascii=False)
        
    print(f"✅ 已生成 zone_config.json，共包含 {len(zones_map)} 个分区定义")