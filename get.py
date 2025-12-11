import yt_dlp
import os

# ==========================================
# 辅助函数：如果你需要下载特定时间段
# ==========================================
def my_download_ranges(info_dict, ydl):
    # 返回一个列表，每个元素是 {'start_time': 秒, 'end_time': 秒}
    # 示例：只下载第 1 分钟到第 2 分钟的内容
    return [{'start_time': 60, 'end_time': 120}]

# ==========================================
# 核心配置字典
# ==========================================
ydl_opts = {
    # -------------------------------------------------
    # 1. 基础画质与格式选择 (核心)
    # -------------------------------------------------
    # 【选项 A：下载视频+音频 (默认)】
    # 逻辑：选最佳视频流+最佳音频流，如果失败则回退到"best"
    # 'format': 'bestvideo+bestaudio/best', 
    
    # 【选项 B：只下载音频 (想用这个时，把上面的 A 注释掉，把这行解开)】
    'format': 'bestaudio/best',

    # -------------------------------------------------
    # 2. 后处理 (转码与合并)
    # -------------------------------------------------
    # 视频合并后的封装格式 (推荐 mp4 或 mkv)
    # 'merge_output_format': 'mp4',
    
    # 【音频转换配置】(如果你选了上面的选项 B，建议开启这个)
    # 作用：下载完成后，自动把音频转为 mp3 格式
    'postprocessors': [{
        'key': 'FFmpegExtractAudio',
        'preferredcodec': 'mp3',
        'preferredquality': '192',  # 192k 码率
    }],

    # -------------------------------------------------
    # 3. 文件名与路径 (Output)
    # -------------------------------------------------
    # 输出模板。支持参数：%(title)s 标题, %(id)s 视频ID, %(uploader)s 作者
    # 建议加上 ID 以防不同视频重名覆盖
    'outtmpl': '%(title)s [%(id)s].%(ext)s',
    
    # 指定下载目录 (Windows 路径要注意转义或用 r'')
    # 'paths': {'home': r'C:\bili_downloads'},
    
    # 指定 FFmpeg 的位置 (如果你没把它加到系统环境变量 PATH 里，必须在这里指定)
    # 'ffmpeg_location': r'C:\ffmpeg\bin\ffmpeg.exe',

    # -------------------------------------------------
    # 4. 时间裁切 (Time Range)
    # -------------------------------------------------
    # 【开启裁切】(需要配合最上面的 my_download_ranges 函数)
    # 注意：B站的视频分段通常很难精准到毫秒，可能会有几秒误差
    # 'download_ranges': my_download_ranges,
    # 'force_keyframes_at_cuts': True, # 强制在切割点重新编码(更精准但慢)，False则只切关键帧(快但不准)

    # -------------------------------------------------
    # 5. 网络与反爬 (Anti-Ban & Network)
    # -------------------------------------------------
    # 【限速】防止跑满带宽或被服务器检测流量异常 (单位: '10M', '500K')
    'ratelimit': 10 * 1024 * 1024,
    
    # 【休眠】每下载完一个视频，休息几秒 (批量下载时必备)
    'sleep_interval': 5,
    
    # 【重试】如果网络断了，重试多少次
    'retries': 10,
    
    # 【代理】如果你在国内下载 YouTube，必须开这个
    # 'proxy': 'http://127.0.0.1:7890',
    
    # 【Cookie】(解决 1080P+ 或会员限制)
    # 填写你导出的 txt 文件路径
    'cookiefile': 'bili_cookies.txt',

    # -------------------------------------------------
    # 6. 元数据与杂项 (Metadata)
    # -------------------------------------------------
    'writethumbnail': True,  # 下载封面图
    'writesubtitles': True,  # 下载字幕 (如果有)
    'addmetadata': True,     # 把标题、作者写入文件属性 (MP4/MP3 标签)
    
    # 遇到错误是否忽略 (True: 跳过报错视频继续下; False: 报错直接停止程序)
    'ignoreerrors': True,
}

# ==========================================
# 执行部分
# ==========================================
if __name__ == '__main__':
    # 你的目标 URL (支持列表，可以放多个)
    urls = [
        "https://www.bilibili.com/video/BV1vJ411T7ob",
        # "https://www.bilibili.com/video/BVxxxxxx",
    ]

    print("🚀 开始下载任务...")
    
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download(urls)
    except Exception as e:
        print(f"❌ 发生严重错误: {e}")