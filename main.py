"""
PaddleOCR-VL-1.5 FastAPI 代理服务
提供 /parse 接口，内部调用官方 PaddleOCR-VL 服务
"""

import base64
import logging
import re
import time
from pathlib import Path
from typing import Optional, Dict, Any, List
from urllib.parse import quote

import httpx
from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import Response, JSONResponse
from pydantic import BaseModel

import config

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# 创建 FastAPI 应用
app = FastAPI(
    title="PaddleOCR-VL-1.5 API",
    description="使用 PaddleOCR-VL-1.5 将 PDF 和图片转换为 Markdown",
    version="1.0.0"
)

# PaddleX Pipeline 服务地址 (本地服务，提供 /layout-parsing 接口)
# 注意: VLM_SERVER_URL 环境变量是给 pipeline_config_vllm.yaml 使用的，
#       指向 vLLM 推理后端；而 main.py 应该请求本地的 Pipeline 服务
PADDLEOCR_SERVICE_URL = "http://127.0.0.1:8080"


class ParseResponse(BaseModel):
    """解析响应模型"""
    success: bool
    message: str
    markdown_text: Optional[str] = None
    markdown_images: Optional[Dict[str, str]] = None
    blocks: Optional[List[Dict[str, Any]]] = None
    page_count: Optional[int] = None


def get_file_extension(filename: str) -> str:
    """获取文件扩展名"""
    return Path(filename).suffix.lower()


def get_mime_type(img_path: str) -> str:
    """根据文件扩展名推断 MIME 类型"""
    img_path_lower = img_path.lower()
    if img_path_lower.endswith(('.jpg', '.jpeg')):
        return "image/jpeg"
    elif img_path_lower.endswith('.gif'):
        return "image/gif"
    elif img_path_lower.endswith('.webp'):
        return "image/webp"
    elif img_path_lower.endswith('.bmp'):
        return "image/bmp"
    return "image/png"


def find_image_data(img_path: str, images: Dict[str, str]) -> Optional[str]:
    """在 images 字典中查找匹配的图片数据"""
    for key, value in images.items():
        # 尝试精确匹配
        if key == img_path:
            return value
        # 尝试路径匹配
        if img_path.endswith(key) or key.endswith(img_path):
            return value
        # 尝试文件名匹配
        if Path(key).name == Path(img_path).name:
            return value
        # 尝试去除前缀匹配 (如 imgs/xxx.jpg vs xxx.jpg)
        key_name = Path(key).name
        path_name = Path(img_path).name
        if key_name == path_name:
            return value
    return None


def clean_caption_text(text: str) -> str:
    """
    清理 caption 文本，移除多余的换行和空白

    Args:
        text: 原始 caption 文本

    Returns:
        清理后的 caption 文本
    """
    if not text:
        return ""
    # 替换换行符为空格
    text = re.sub(r'[\r\n]+', ' ', text)
    # 替换多个空格为单个空格
    text = re.sub(r'\s+', ' ', text)
    # 移除首尾空白
    text = text.strip()
    return text


def extract_image_captions(blocks: List[Dict[str, Any]]) -> Dict[int, str]:
    """
    从版面块中提取图片 caption 信息（已优化性能）

    Args:
        blocks: 版面块列表 (来自 prunedResult.parsing_res_list)

    Returns:
        图片索引到 caption 的映射 (基于位置关系)
    """
    captions = {}
    # 按页面分组: {page: {"images": [], "captions": []}}
    page_blocks = {}

    # 单次遍历，同时分类和按页分组
    for block in blocks:
        label = block.get("block_label") or block.get("label", "")
        page = block.get("page", 1)

        if page not in page_blocks:
            page_blocks[page] = {"images": [], "captions": []}

        if label == "image":
            page_blocks[page]["images"].append(block)
        elif label in ("figure_caption", "figure_title", "vision_footnote"):
            # 提前过滤：获取并清理文本
            raw_text = block.get("block_content") or block.get("text", "")
            # 快速提取纯文本（移除 HTML 标签）
            pure_text = re.sub(r'<[^>]+>', '', raw_text).strip()

            # 过滤无效 caption：长度 < 5 且不以 Fig/Figure/Table 开头
            if len(pure_text) < 5 and not re.match(r'^(Fig|Figure|Table|Chart)', pure_text, re.I):
                continue

            # 预处理：存储清理后的文本，避免后续重复处理
            block["_clean_text"] = clean_caption_text(raw_text)
            page_blocks[page]["captions"].append(block)

    # 全局图片索引
    global_img_idx = 0

    # 按页处理（减少搜索范围）
    for page in sorted(page_blocks.keys()):
        images = page_blocks[page]["images"]
        caps = page_blocks[page]["captions"]

        if not images:
            continue

        # 按 Y 坐标排序 caption，便于快速查找
        caps.sort(key=lambda b: (b.get("block_bbox") or b.get("bbox", [0,0,0,0]))[1])

        for img_block in images:
            img_bbox = img_block.get("block_bbox") or img_block.get("bbox", [0, 0, 0, 0])
            if hasattr(img_bbox, 'tolist'):
                img_bbox = img_bbox.tolist()
            if len(img_bbox) < 4:
                global_img_idx += 1
                continue

            img_bottom = img_bbox[3]
            img_center_x = (img_bbox[0] + img_bbox[2]) / 2

            best_caption = None
            best_distance = float('inf')

            for cap_block in caps:
                cap_bbox = cap_block.get("block_bbox") or cap_block.get("bbox", [0, 0, 0, 0])
                if hasattr(cap_bbox, 'tolist'):
                    cap_bbox = cap_bbox.tolist()
                if len(cap_bbox) < 4:
                    continue

                cap_top = cap_bbox[1]
                cap_center_x = (cap_bbox[0] + cap_bbox[2]) / 2

                # 只考虑图片下方的 caption（最常见情况）
                if cap_top < img_bottom:
                    continue

                distance = cap_top - img_bottom

                # 提前剪枝：距离太远直接跳过
                if distance > 300:
                    continue

                # 水平对齐检查
                if abs(cap_center_x - img_center_x) > 200:
                    distance += 200

                if distance < best_distance:
                    best_distance = distance
                    best_caption = cap_block

            if best_caption and best_distance < 500:
                caption_text = best_caption.get("_clean_text", "")
                if caption_text:
                    captions[global_img_idx] = caption_text
                    logger.info(f"图片 {global_img_idx} 匹配到 caption: {caption_text[:60]}...")

            global_img_idx += 1

    return captions


def convert_html_images_to_markdown(markdown_text: str, images: Dict[str, str], captions: Dict[int, str] = None) -> str:
    """
    将 HTML img 标签转换为标准 Markdown 图片格式，并嵌入 Base64 数据
    同时将 caption 信息（从模型 blocks 中提取）添加到 alt 文本中

    处理的 HTML 格式示例:
        <div style="text-align: center;">![](path)</div>
        <div style="text-align: center;">Fig. 1 | Caption text...</div>

    转换后:
        ![Fig. 1 | Caption text...](data:image/png;base64,...)

    Args:
        markdown_text: 原始 Markdown 文本（由 PaddleX 官方生成）
        images: 图片路径和 Base64 数据的映射
        captions: 图片索引到 caption 文本的映射（从模型 blocks 中提取）

    Returns:
        转换后的 Markdown 文本
    """
    if captions is None:
        captions = {}

    if not images:
        logger.warning("没有图片数据可嵌入")
        return markdown_text

    logger.info(f"开始转换图片，共 {len(images)} 张图片，{len(captions)} 个 caption (从 blocks 提取)")
    logger.debug(f"图片 keys: {list(images.keys())}")
    logger.debug(f"Captions: {captions}")

    result = markdown_text
    image_counter = [0]  # 使用列表以便在闭包中修改

    # 1. 处理 <div> 包裹的图片格式
    # 匹配: <div ...>![...](path)</div> 或 <div ...><img src="path" ...></div>
    # 注意: 不匹配后续的 caption div，caption 会单独保留
    div_img_pattern = r'<div[^>]*>\s*(?:!\[([^\]]*)\]\(([^)]+)\)|<img\s+[^>]*?src=["\']([^"\']+)["\'][^>]*?/?>)\s*</div>'

    def replace_div_image(match):
        # group(1): Markdown 图片的 alt 文本
        # group(2): Markdown 图片的路径
        # group(3): HTML img 标签的 src
        md_alt = match.group(1) or ""
        md_path = match.group(2)
        html_src = match.group(3)

        img_path = md_path or html_src
        current_index = image_counter[0]
        image_counter[0] += 1

        # 优先使用从 blocks 中提取的 caption
        caption = captions.get(current_index, "")

        # 如果还没有 caption，使用原始 alt 文本
        if not caption:
            caption = md_alt

        # 如果还是没有 caption，使用默认值 "Image"
        if not caption:
            caption = "Image"

        # 处理图片数据
        if img_path and img_path.startswith('data:'):
            # 已经是 data URI
            return f'![{caption}]({img_path})'

        if img_path:
            img_data = find_image_data(img_path, images)
            if img_data:
                mime_type = get_mime_type(img_path)
                data_uri = f'data:{mime_type};base64,{img_data}'
                return f'![{caption}]({data_uri})'

        # 如果找不到图片数据，保留原路径
        return f'![{caption}]({img_path or ""})'

    result = re.sub(div_img_pattern, replace_div_image, result, flags=re.DOTALL)

    # 2. 处理剩余的独立 HTML img 标签 (不在 div 中)
    image_counter[0] = 0  # 重置计数器
    html_pattern = r'<img\s+[^>]*?src=["\']([^"\']+)["\'][^>]*?/?>'

    def replace_html_image(match):
        img_path = match.group(1)
        current_index = image_counter[0]
        image_counter[0] += 1

        caption = captions.get(current_index, "")

        if img_path.startswith('data:'):
            return f'![{caption}]({img_path})'

        img_data = find_image_data(img_path, images)
        if img_data:
            mime_type = get_mime_type(img_path)
            data_uri = f'data:{mime_type};base64,{img_data}'
            return f'![{caption}]({data_uri})'

        return f'![{caption}]({img_path})'

    result = re.sub(html_pattern, replace_html_image, result)

    # 3. 处理剩余的 Markdown 图片语法 (已经是 ![alt](path) 格式但路径不是 data URI)
    md_pattern = r'!\[([^\]]*)\]\(([^)]+)\)'

    def replace_md_image(match):
        alt_text = match.group(1)
        img_path = match.group(2)

        # 如果已经是 data URI，跳过
        if img_path.startswith('data:'):
            return match.group(0)

        img_data = find_image_data(img_path, images)
        if img_data:
            mime_type = get_mime_type(img_path)
            data_uri = f'data:{mime_type};base64,{img_data}'
            return f'![{alt_text}]({data_uri})'
        return match.group(0)

    result = re.sub(md_pattern, replace_md_image, result)

    # 4. 将 caption div 转换为纯文本 (保留内容，移除 HTML 标签)
    # <div ...>Fig. 1 | Caption...</div> -> Fig. 1 | Caption...
    caption_div_pattern = r'<div[^>]*>([^<]*)</div>'
    result = re.sub(caption_div_pattern, r'\1', result)

    # 5. 清理多余的空行
    result = re.sub(r'\n{3,}', '\n\n', result)

    return result


def merge_page_results(layout_results: List[Dict], images_list: List[Dict]) -> Dict[str, Any]:
    """
    合并多页解析结果

    Args:
        layout_results: 每页的 layoutParsingResults
        images_list: 每页的 markdown images

    Returns:
        合并后的结果
    """
    all_markdown = []
    all_images = {}
    all_blocks = []

    for i, (page_result, page_images) in enumerate(zip(layout_results, images_list)):
        # 添加页面分隔
        if i > 0:
            all_markdown.append("\n\n")

        # 获取 Markdown 文本（直接使用 PaddleX 官方生成的 Markdown）
        markdown_info = page_result.get("markdown", {})
        markdown_text = markdown_info.get("text", "")

        # 直接使用原始图片路径作为key
        if page_images:
            all_images.update(page_images)

        all_markdown.append(markdown_text)

        # 获取版面块信息 - 正确路径是 prunedResult.parsing_res_list
        pruned_result = page_result.get("prunedResult", {})

        # PaddleOCR-VL 返回的正确字段是 parsing_res_list
        blocks = pruned_result.get("parsing_res_list", [])

        # 如果 parsing_res_list 为空，尝试备用路径
        if not blocks:
            blocks = pruned_result.get("blocks", [])
        if not blocks:
            blocks = page_result.get("parsing_res_list", [])
        if not blocks:
            blocks = page_result.get("blocks", [])

        for block in blocks:
            block["page"] = i + 1
            all_blocks.append(block)

    return {
        "markdown_text": "".join(all_markdown),
        "images": all_images,
        "blocks": all_blocks,
        "page_count": len(layout_results)
    }


@app.on_event("startup")
async def startup_event():
    """应用启动时初始化"""
    logger.info("PaddleOCR-VL-1.5 API 代理服务启动中...")
    logger.info(f"后端服务地址: {PADDLEOCR_SERVICE_URL}")


@app.post("/parse", response_model=None)
async def parse_document(
    file: UploadFile = File(..., description="上传的图片或 PDF 文件"),
    type: str = Form(default="file", description="返回格式: 'file' 返回 Markdown 文件, 'json' 返回 JSON 数据")
):
    """
    解析文档（图片或 PDF）并转换为 Markdown

    - **file**: 上传的图片（JPG/PNG/BMP等）或 PDF 文件
    - **type**: 返回格式
        - "file": 返回 Markdown 文件下载
        - "json": 返回 JSON 格式数据
    """
    # 验证文件类型
    filename = file.filename or "unknown"
    ext = get_file_extension(filename)

    if ext not in config.SUPPORTED_FILE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型: {ext}。支持的类型: {', '.join(config.SUPPORTED_FILE_TYPES)}"
        )

    # 读取文件内容
    content = await file.read()

    # 验证文件大小
    if len(content) > config.MAX_FILE_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"文件大小超过限制: {len(content) / 1024 / 1024:.2f}MB > {config.MAX_FILE_SIZE / 1024 / 1024:.2f}MB"
        )

    # 将文件内容转换为 Base64
    file_base64 = base64.b64encode(content).decode("utf-8")

    # 判断文件类型
    file_type = 0 if ext == ".pdf" else 1  # 0=PDF, 1=图像

    # 构建请求体
    # PaddleOCR-VL-1.5 API 格式
    # 注意: 需要显式禁用 useDocPreprocessor，否则会报 "models for doc preprocessor are not initialized"
    #
    # 性能优化参数:
    # - useQueues: 启用内部队列，数据加载/版面检测/VLM推理在独立线程异步执行
    # - 并发数由后端服务配置 (VLRecognition.genai_config.max_concurrency)
    payload = {
        "file": file_base64,
        "fileType": file_type,
        "useDocPreprocessor": False,
        # 注意: useQueues 默认为 True，如果后端未启用可显式设置
        # "useQueues": True,
    }

    # 记录请求详情用于调试
    logger.debug(f"请求 URL: {PADDLEOCR_SERVICE_URL}/layout-parsing")
    logger.debug(f"请求参数: fileType={file_type}, file_size={len(file_base64)}")

    try:
        total_start_time = time.perf_counter()
        logger.info(f"开始处理文件: {filename}, 类型: {'PDF' if file_type == 0 else '图像'}")

        # 调用官方 PaddleOCR-VL 服务
        backend_start_time = time.perf_counter()
        async with httpx.AsyncClient(timeout=600.0) as client:
            response = await client.post(
                f"{PADDLEOCR_SERVICE_URL}/layout-parsing",
                json=payload
            )
        backend_elapsed = time.perf_counter() - backend_start_time
        logger.info(f"[耗时] 后端 OCR 服务调用: {backend_elapsed:.3f}s")

        if response.status_code != 200:
            error_detail = response.text
            logger.error(f"后端服务返回错误: {response.status_code} - {error_detail}")
            raise HTTPException(
                status_code=response.status_code,
                detail=f"后端服务错误: {error_detail}"
            )

        # JSON 解析耗时
        json_start_time = time.perf_counter()
        result = response.json()
        json_elapsed = time.perf_counter() - json_start_time
        logger.info(f"[耗时] JSON 响应解析: {json_elapsed:.3f}s")

        if result.get("errorCode", 0) != 0:
            raise HTTPException(
                status_code=500,
                detail=f"后端服务处理错误: {result.get('errorMsg', 'Unknown error')}"
            )

        # 解析结果
        layout_results = result.get("result", {}).get("layoutParsingResults", [])

        if not layout_results:
            raise HTTPException(status_code=500, detail="处理结果为空")

        # 收集每页的图片
        images_list = []
        for page_result in layout_results:
            markdown_info = page_result.get("markdown", {})
            images_list.append(markdown_info.get("images", {}))

        # 合并多页结果（直接使用 PaddleX 官方生成的 Markdown）
        merge_start_time = time.perf_counter()
        merged = merge_page_results(layout_results, images_list)
        merge_elapsed = time.perf_counter() - merge_start_time
        logger.info(f"[耗时] 合并页面结果: {merge_elapsed:.3f}s")

        # 从版面块中提取图片 caption 信息
        caption_start_time = time.perf_counter()
        captions = extract_image_captions(merged["blocks"])
        caption_elapsed = time.perf_counter() - caption_start_time
        logger.info(f"[耗时] 提取图片 caption: {caption_elapsed:.3f}s (提取到 {len(captions)} 个)")

        # 将 HTML 图片转换为 Markdown 格式，并嵌入 Base64 数据和 caption
        convert_start_time = time.perf_counter()
        markdown_with_images = convert_html_images_to_markdown(
            merged["markdown_text"],
            merged["images"],
            captions
        )
        convert_elapsed = time.perf_counter() - convert_start_time
        logger.info(f"[耗时] 图片格式转换: {convert_elapsed:.3f}s")

        total_elapsed = time.perf_counter() - total_start_time
        logger.info(f"文件处理完成: {filename}, 页数: {merged['page_count']}, 总耗时: {total_elapsed:.3f}s")
        logger.info(f"[耗时统计] 后端: {backend_elapsed:.3f}s | 解析: {json_elapsed:.3f}s | 合并: {merge_elapsed:.3f}s | Caption: {caption_elapsed:.3f}s | 转换: {convert_elapsed:.3f}s")

        # 根据返回类型处理
        if type.lower() == "json":
            return JSONResponse(content={
                "success": True,
                "message": "解析成功",
                "markdown_text": markdown_with_images,
                "markdown_images": merged["images"],
                "blocks": merged["blocks"],
                "page_count": merged["page_count"]
            })
        else:
            # 返回 Markdown 文件
            output_filename = Path(filename).stem + ".md"
            # 使用 RFC 5987 规范处理非 ASCII 文件名
            encoded_filename = quote(output_filename)
            # 同时提供 ASCII fallback 和 UTF-8 编码版本，兼容各种浏览器
            content_disposition = f"attachment; filename=\"document.md\"; filename*=UTF-8''{encoded_filename}"
            return Response(
                content=markdown_with_images.encode("utf-8"),
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": content_disposition
                }
            )

    except HTTPException:
        raise
    except httpx.TimeoutException:
        logger.error(f"请求后端服务超时: {filename}")
        raise HTTPException(status_code=504, detail="后端服务请求超时")
    except httpx.ConnectError as e:
        logger.error(f"无法连接后端服务: {e}")
        raise HTTPException(status_code=503, detail=f"无法连接后端服务: {PADDLEOCR_SERVICE_URL}")
    except Exception as e:
        logger.error(f"处理文件时出错: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"处理文件时出错: {str(e)}")


@app.get("/")
async def root():
    """API 根路径"""
    return {
        "service": "PaddleOCR-VL-1.5 API",
        "version": "1.0.0",
        "endpoints": {
            "/parse": "POST - 上传图片或 PDF 进行解析",
            "/health": "GET - 健康检查",
            "/info": "GET - 服务信息",
            "/docs": "GET - API 文档 (Swagger UI)",
            "/redoc": "GET - API 文档 (ReDoc)"
        }
    }


@app.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "healthy"}


@app.get("/info")
async def get_info():
    """获取服务信息"""
    return {
        "backend_url": PADDLEOCR_SERVICE_URL,
        "features": {
            "layout_detection": config.USE_LAYOUT_DETECTION,
            "chart_recognition": config.USE_CHART_RECOGNITION,
            "seal_recognition": config.USE_SEAL_RECOGNITION,
            "doc_orientation_classify": config.USE_DOC_ORIENTATION_CLASSIFY,
            "doc_unwarping": config.USE_DOC_UNWARPING
        },
        "supported_file_types": list(config.SUPPORTED_FILE_TYPES),
        "max_file_size_mb": config.MAX_FILE_SIZE / 1024 / 1024
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host=config.HOST,
        port=config.PORT,
        reload=False,
        workers=1
    )