from faster_whisper import WhisperModel
import time

# ================= 配置区域 =================
# 1. 你的文件名 (确保文件和脚本在同一个目录下)
audio_file = "【Krenz】硬核干货：绘画地图学习路径，萌新从此不走弯路 [BV1vJ411T7ob].mp3"

# 2. 模型选择
# 既然有 4070，直接上最强的 "large-v3"
# 如果显存只有 4G 或报错，可以降级为 "medium"
model_size = "large-v3"

# 3. 核心加速配置
device = "cuda"  # 必须是 cuda，否则就是用 CPU 跑
compute_type = "float16"  # RTX 40 系显卡完美支持 float16
# ===========================================

start_time = time.time()
print(f"🚀 [RTX 4070] 正在加载模型: {model_size}...")

try:
    # 加载模型
    model = WhisperModel(
        model_size, device=device, compute_type=compute_type, download_root="./models"
    )

    print("⚡ 显卡轰鸣中... 开始极速转写...")
    segments, info = model.transcribe(
        audio_file, 
        beam_size=5,
        language="zh",
        # batch_size=24,    # 4070 显存大，直接拉到 24 甚至 32 试试
        vad_filter=True,  # 自动过滤静音片段（不转写没说话的地方，也能提速）
    )

    print(
        f"Detected language: {info.language} with probability {info.language_probability}"
    )

    # 写入文件
    output_file = "gpu_result.txt"
    with open(output_file, "w", encoding="utf-8") as f:
        for segment in segments:
            # 格式化时间戳
            start_str = time.strftime("%H:%M:%S", time.gmtime(segment.start))
            end_str = time.strftime("%H:%M:%S", time.gmtime(segment.end))

            line = f"[{start_str} -> {end_str}] {segment.text}"
            print(line)  # 实时刷屏，看着很爽
            f.write(line + "\n")

    end_time = time.time()
    duration = end_time - start_time
    print(f"\n✅ 搞定！2小时的音频共耗时: {duration:.2f} 秒")
    print(f"文件已保存为: {output_file}")

except Exception as e:
    print(f"\n❌ 出错啦: {e}")
    print("提示: 如果报错涉及 cuDNN 或 zlib，请看下文的解决方案。")
