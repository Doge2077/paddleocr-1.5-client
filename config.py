"""
PaddleOCR-VL-1.5 服务配置
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 加载 .env 文件
SCRIPT_DIR = Path(__file__).parent.absolute()
ENV_FILE = SCRIPT_DIR / ".env"
load_dotenv(ENV_FILE)

# 模型配置
MODEL_DIR = os.getenv("MODEL_DIR", str(SCRIPT_DIR / "models"))
VL_MODEL_DIR = os.getenv("VL_MODEL_DIR", None)

# VLM 模型名称
VL_MODEL_NAME = os.getenv("VL_MODEL_NAME", "PaddleOCR-VL-1.5")

# 服务配置
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

# vLLM 服务配置
VLM_BACKEND = os.getenv("VLM_BACKEND", "vllm-server")
VLM_SERVER_URL = os.getenv("VLM_SERVER_URL", "http://paddleocr-vlm-server:8080/v1")

# Pipeline 配置
PIPELINE_VERSION = os.getenv("PIPELINE_VERSION", "v1.5")
USE_LAYOUT_DETECTION = os.getenv("USE_LAYOUT_DETECTION", "true").lower() == "true"
USE_CHART_RECOGNITION = os.getenv("USE_CHART_RECOGNITION", "true").lower() == "true"
USE_SEAL_RECOGNITION = os.getenv("USE_SEAL_RECOGNITION", "true").lower() == "true"
USE_DOC_ORIENTATION_CLASSIFY = os.getenv("USE_DOC_ORIENTATION_CLASSIFY", "true").lower() == "true"
USE_DOC_UNWARPING = os.getenv("USE_DOC_UNWARPING", "false").lower() == "true"

# 临时文件目录
TEMP_DIR = Path(os.getenv("TEMP_DIR", "/tmp/paddleocr_uploads"))
TEMP_DIR.mkdir(parents=True, exist_ok=True)

# 最大文件大小
MAX_FILE_SIZE = int(os.getenv("MAX_FILE_SIZE", 300 * 1024 * 1024))

# 支持的文件类型
SUPPORTED_IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp"}
SUPPORTED_PDF_TYPES = {".pdf"}
SUPPORTED_FILE_TYPES = SUPPORTED_IMAGE_TYPES | SUPPORTED_PDF_TYPES
