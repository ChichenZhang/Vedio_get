# utils.py
from typing import Dict, Any, Optional

def get_value_by_path(data: Dict[str, Any], path: str, default: Any = None) -> Any:
    """
    通过点分路径字符串安全地获取嵌套字典/列表中的值。
    
    Args:
        data: 源数据字典或列表
        path: 路径字符串，如 "stat.view" 或 "tags.0.name"
        default: 找不到路径时的默认返回值
        
    Returns:
        找到的值或 default
    """
    if not path or not data:
        return default
        
    keys = path.split('.')
    current_value = data
    
    try:
        for key in keys:
            # 1. 处理列表索引 (如 "tags.0")
            if isinstance(current_value, list):
                if not key.isdigit():
                    return default
                idx = int(key)
                if 0 <= idx < len(current_value):
                    current_value = current_value[idx]
                else:
                    return default
            
            # 2. 处理字典键值
            elif isinstance(current_value, dict):
                if key in current_value:
                    current_value = current_value[key]
                else:
                    return default
            
            # 3. 既不是列表也不是字典，无法继续深入
            else:
                return default
                
        return current_value
        
    except Exception:
        return default

# 未来如果有其他工具函数，比如时间戳转换，直接写在下面
def timestamp_to_str(ts: int) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
