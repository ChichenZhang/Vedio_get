import json
import os

def calculate_new_weight(old_weight):
    """
    权重转换逻辑
    """
    # 确保是数字
    if not isinstance(old_weight, (int, float)):
        return old_weight

    # 方案 A: 你的原始方案 (线性压缩，所有数值都会向 1 靠拢)
    # return (old_weight - 1) * (4/9) + 1

    # 方案 B (推荐): 分段处理
    # 如果大于 1，则压缩高分 (10 -> 5)
    # 如果小于等于 1，则保持原样 (0.1 还是 0.1, 不会被拉大)
    if old_weight > 1:
        # 使用你的公式: (x-1)*4/9 + 1
        new_val = (old_weight - 1) * (4.0 / 9.0) + 1
        return round(new_val, 4) # 保留4位小数
    else:
        # 小于等于1的保持不变
        return old_weight

def process_json_weights(file_path, output_path):
    # 1. 读取 JSON 文件
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        print(f"错误: 找不到文件 {file_path}")
        return
    except json.JSONDecodeError:
        print(f"错误: 文件 {file_path} 不是合法的 JSON 格式")
        return

    # 2. 遍历并修改权重
    # 假设 data 是一个字典，key 是 ID，value 是包含 weight 的字典
    count = 0
    for key, item in data.items():
        if isinstance(item, dict) and 'weight' in item:
            original = item['weight']
            
            # 执行计算
            new_weight = calculate_new_weight(original)
            
            # 更新字典
            item['weight'] = new_weight
            
            # (可选) 打印一些变化的 log 方便观察
            if original > 1: # 只打印被压缩的
                print(f"ID {key}: {original} -> {new_weight}")
            
            count += 1

    # 3. 保存结果
    with open(output_path, 'w', encoding='utf-8') as f:
        # ensure_ascii=False 保证中文正常显示
        # indent=4 保证格式美观
        json.dump(data, f, ensure_ascii=False, indent=4)

    print(f"\n处理完成！共处理了 {count} 条数据。")
    print(f"新文件已保存为: {output_path}")

# --- 执行部分 ---
if __name__ == "__main__":
    # 在这里修改你的文件名
    input_file = "zone_config_old.json"      # 输入文件名
    output_file = "zone_config.json" # 输出文件名
    
    # 创建一个简单的测试文件（如果你本地没有文件，可以先运行这几行生成测试数据）
    # test_data = {
    #     "1001": {"name": "高分测试", "weight": 10.0},
    #     "1002": {"name": "中分测试", "weight": 5.5},
    #     "1003": {"name": "基准测试", "weight": 1.0},
    #     "1004": {"name": "低分测试", "weight": 0.1},
    #     "1005": {"name": "负分测试", "weight": -2.0}
    # }
    # with open(input_file, 'w', encoding='utf-8') as f:
    #    json.dump(test_data, f, ensure_ascii=False, indent=4)

    # 运行处理
    process_json_weights(input_file, output_file)