import re
import math
import opencc # 引入简繁转换库

def parse_time_to_seconds(time_str):
    parts = list(map(int, time_str.split(':')))
    if len(parts) == 3:
        h, m, s = parts
        return h * 3600 + m * 60 + s
    elif len(parts) == 2:
        m, s = parts
        return m * 60 + s
    return 0

def split_transcript_by_time(input_file, output_file, interval_minutes=5):
    interval_seconds = interval_minutes * 60
    chunks = {} 
    
    # 初始化简繁转换器 (t2s = 繁体到简体)
    cc = opencc.OpenCC('t2s')

    pattern = re.compile(r'\[(\d{2}:\d{2}:\d{2}) -> .*?\] (.*)')

    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            
        print(f"📖 正在处理文件: {input_file} ...")

        for line in lines:
            line = line.strip()
            if not line:
                continue

            match = pattern.match(line)
            if match:
                start_time_str = match.group(1)
                text_content = match.group(2)

                # 计算当前行属于第几个时间块
                current_seconds = parse_time_to_seconds(start_time_str)
                chunk_index = math.floor(current_seconds / interval_seconds)

                if chunk_index not in chunks:
                    chunks[chunk_index] = []

                # 将文本加入列表
                chunks[chunk_index].append(text_content)

        with open(output_file, 'w', encoding='utf-8') as out:
            sorted_keys = sorted(chunks.keys())
            
            for idx in sorted_keys:
                start_min = idx * interval_minutes
                end_min = (idx + 1) * interval_minutes
                
                header = f"\n=== 时间段: {start_min}分 - {end_min}分 ===\n"
                
                # 【修改点1】使用空格 " " 来连接每一句话，而不是空字符串
                raw_paragraph = " ".join(chunks[idx])
                
                # 【修改点2】将合并后的段落进行 繁体 -> 简体 转换
                simplified_paragraph = cc.convert(raw_paragraph)
                
                out.write(header)
                out.write(simplified_paragraph + "\n")
                
        print(f"✅ 处理完成！已转换为简体中文，每句话以空格分隔。")
        print(f"📂 结果保存至: {output_file}")

    except FileNotFoundError:
        print(f"❌ 错误: 找不到文件 {input_file}")
    except ImportError:
        print("❌ 错误: 缺少 opencc 库。请运行: pip install opencc-python-reimplemented")
    except Exception as e:
        print(f"❌ 发生未知错误: {e}")

if __name__ == "__main__":
    INPUT_FILE = "gpu_result.txt" 
    OUTPUT_FILE = "summary_ready_simplified.txt"
    SPLIT_MINUTES = 5 
    
    split_transcript_by_time(INPUT_FILE, OUTPUT_FILE, SPLIT_MINUTES)