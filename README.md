# PaddleOCR-VL-1.5 API 服务

基于 PaddleOCR-VL-1.5 的文档解析 API 服务，支持将 PDF 和图片转换为 Markdown 格式。

## 功能特性

- ✅ 支持 PDF 和常见图片格式（JPG、PNG、BMP、TIFF 等）
- ✅ 输出 Markdown 格式，图片以 Base64 内嵌
- ✅ 支持图表识别（Chart Recognition）
- ✅ 支持印章识别（Seal Recognition）
- ✅ 支持文档方向校正（Document Orientation Classify）
- ✅ 支持两种推理后端：原生 (Native) 和 vLLM
- ✅ Docker 一键部署（单容器方案）

## 快速开始

### 1. 下载模型

首先需要下载 PaddleOCR-VL-1.5 模型：

```bash
# 下载模型到指定目录
python download_model.py -d /path/to/models

# 查看所有可用模型
python download_model.py --list
```

模型仓库地址：https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.5

下载完成后，模型路径会自动保存到 `.env` 文件中。

### 2. 启动服务

提供两种启动方式，根据需要选择：

#### 方式一：原生后端（推荐用于快速启动）

使用 PaddleOCR 原生推理后端，启动速度快，显存占用较低：

```bash
# 在 GPU 4 上启动，服务端口 21000
./start.sh -gpu 4

# 在 GPU 0 上启动，指定端口 8080
./start.sh -gpu 0 -p 8080
```

**特点：**
- 启动速度快（约 5-10 分钟）
- 显存占用较低（约 8-10GB）
- 适合单页文档或少量页面的 PDF

#### 方式二：vLLM 后端（推荐用于批量处理）

使用 vLLM 作为推理后端，支持高效批处理，**显著提升多页 PDF 处理速度**：

```bash
# 在 GPU 4 上启动，服务端口 21000
./start_vllm.sh -gpu 4

# 在 GPU 0 上启动，指定端口 8080
./start_vllm.sh -gpu 0 -p 8080
```

**特点：**
- 高效批处理推理
- 更好的 GPU 利用率
- 更快的多页 PDF 处理速度
- 需要更多显存（建议 24GB+）
- 启动时间较长（约 10-15 分钟）

#### 两种后端性能对比

| 场景 | 原生后端 | vLLM 后端 |
|------|----------|-----------|
| 单页图片 | ⭐⭐⭐⭐ | ⭐⭐⭐ |
| 5 页 PDF | ⭐⭐⭐ | ⭐⭐⭐⭐ |
| 20+ 页 PDF | ⭐⭐ | ⭐⭐⭐⭐⭐ |
| 启动时间 | 5-10 分钟 | 10-15 分钟 |
| 显存需求 | 8-10GB | 16-24GB |

### 3. 调用 API

官方 PaddleOCR-VL 服务使用 JSON 格式的请求体，文件需要进行 Base64 编码。

#### 解析图片

```bash
# 将图片转换为 Base64 并发送请求
curl -X POST http://localhost:21000/layout-parsing \
     -H "Content-Type: application/json" \
     -d "{\"file\": \"$(base64 -w 0 your_image.png)\", \"fileType\": 1}"
```

#### 解析 PDF

```bash
# 将 PDF 转换为 Base64 并发送请求
curl -X POST http://localhost:21000/layout-parsing \
     -H "Content-Type: application/json" \
     -d "{\"file\": \"$(base64 -w 0 your_document.pdf)\", \"fileType\": 0}"
```

#### 使用 Python 调用

```python
import base64
import requests

# 读取文件并编码
with open("your_document.pdf", "rb") as f:
    file_base64 = base64.b64encode(f.read()).decode()

# 发送请求
response = requests.post(
    "http://localhost:21000/layout-parsing",
    json={
        "file": file_base64,
        "fileType": 0,  # 0=PDF, 1=图像
        "useChartRecognition": True,
        "useSealRecognition": True,
    }
)

# 获取结果
result = response.json()["result"]
for page in result["layoutParsingResults"]:
    print(page["markdown"]["text"])
```

## API 文档

### POST /layout-parsing

解析文档（图片或 PDF）并转换为 Markdown。

**请求参数（JSON 格式）：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| file | string | 是 | 文件的 Base64 编码字符串 |
| fileType | integer | 否 | 文件类型：`0`=PDF，`1`=图像。若不提供则自动推断 |
| useDocOrientationClassify | boolean | 否 | 是否启用文档方向校正 |
| useChartRecognition | boolean | 否 | 是否启用图表识别 |
| useSealRecognition | boolean | 否 | 是否启用印章识别 |
| useLayoutDetection | boolean | 否 | 是否启用版面检测 |
| visualize | boolean | 否 | 是否返回可视化结果图 |
| prettifyMarkdown | boolean | 否 | 是否美化 Markdown 输出（默认 true）|
| restructurePages | boolean | 否 | 是否重构多页结果（默认 false）|

**返回格式：**

```json
{
    "logId": "uuid-string",
    "errorCode": 0,
    "errorMsg": "Success",
    "result": {
        "layoutParsingResults": [
            {
                "prunedResult": { ... },
                "markdown": {
                    "text": "# 标题\n\n正文内容...",
                    "images": {
                        "images/img_0.png": "base64编码的图片数据..."
                    }
                },
                "outputImages": { ... }
            }
        ],
        "dataInfo": { ... }
    }
}
```

### POST /restructure-pages

重构多页解析结果（合并多页 PDF 的结果）。

### GET /health

健康检查端点。

```bash
curl http://localhost:21000/health
```

## 项目结构

```
paddleocr-1.5-client/
├── download_model.py      # 模型下载脚本
├── main.py                # FastAPI 服务主程序
├── config.py              # 配置管理
├── utils.py               # 工具函数
├── requirements.txt       # Python 依赖
├── start.sh               # Docker 启动脚本
├── .env                   # 环境变量配置（由 download_model.py 自动生成）
└── README.md              # 项目说明文档
```

## 环境要求

- Docker >= 19.03
- NVIDIA GPU（CC >= 8.0，如 RTX 30/40/50 系列或 A10/A100）
- NVIDIA 驱动支持 CUDA 12.6 或以上
- NVIDIA Container Toolkit

## 配置说明

环境变量配置（通过 `.env` 文件或环境变量设置）：

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| VL_MODEL_DIR | VL 模型目录路径 | - |
| VLM_BACKEND | VLM 推理后端 | vllm-server |
| VLM_SERVER_URL | vLLM 服务地址 | http://paddleocr-vlm-server:8080/v1 |
| USE_CHART_RECOGNITION | 是否启用图表识别 | true |
| USE_SEAL_RECOGNITION | 是否启用印章识别 | true |
| USE_DOC_ORIENTATION_CLASSIFY | 是否启用文档方向校正 | true |
| USE_DOC_UNWARPING | 是否启用文档扭曲矫正 | false |
| HOST | 服务监听地址 | 0.0.0.0 |
| PORT | 服务监听端口 | 8000 |
| MAX_FILE_SIZE | 最大文件大小（字节） | 52428800 (50MB) |

## 停止服务

```bash
# 停止并删除容器
docker stop paddleocr-vl-api paddleocr-vl-vlm-server
docker rm paddleocr-vl-api paddleocr-vl-vlm-server
```

## 查看日志

```bash
# 查看 API 服务日志
docker logs -f paddleocr-vl-api

# 查看 vLLM 服务日志
docker logs -f paddleocr-vl-vlm-server
```

## 常见问题

### 1. vLLM 服务启动超时

vLLM 首次启动需要加载模型，可能需要 3-5 分钟。如果超时，请检查：
- GPU 显存是否足够（建议 >= 16GB）
- 模型文件是否完整下载

### 2. GPU 内存不足

PaddleOCR-VL-1.5 需要约 8-10GB 显存。如果显存不足，可以尝试：
- 使用更大显存的 GPU
- 减少并发请求数

### 3. 图片无法正确识别

确保：
- 图片清晰度足够
- 图片格式为支持的类型
- 启用了 `USE_DOC_ORIENTATION_CLASSIFY` 以处理旋转的图片

## 许可证

本项目遵循 Apache License 2.0 许可证。
