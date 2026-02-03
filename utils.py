"""
PaddleOCR-VL-1.5 工具函数
"""

import base64
import io
import re
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any, Union

from PIL import Image


def image_to_base64(image: Union[Image.Image, bytes, str, Path]) -> str:
    """
    将图像转换为 Base64 编码字符串
    
    Args:
        image: PIL Image 对象、字节数据、或图像文件路径
        
    Returns:
        Base64 编码的图像字符串
    """
    if isinstance(image, (str, Path)):
        with open(image, "rb") as f:
            image_bytes = f.read()
    elif isinstance(image, bytes):
        image_bytes = image
    elif isinstance(image, Image.Image):
        buffer = io.BytesIO()
        # 根据图像模式选择格式
        fmt = "PNG" if image.mode in ("RGBA", "LA", "P") else "JPEG"
        image.save(buffer, format=fmt)
        image_bytes = buffer.getvalue()
    else:
        raise ValueError(f"不支持的图像类型: {type(image)}")
    
    return base64.b64encode(image_bytes).decode("utf-8")


def get_image_mime_type(image: Union[Image.Image, bytes]) -> str:
    """
    获取图像的 MIME 类型
    
    Args:
        image: PIL Image 对象或字节数据
        
    Returns:
        MIME 类型字符串
    """
    if isinstance(image, Image.Image):
        fmt = image.format or ("PNG" if image.mode in ("RGBA", "LA", "P") else "JPEG")
    elif isinstance(image, bytes):
        # 根据魔术字节判断格式
        if image[:8] == b'\x89PNG\r\n\x1a\n':
            fmt = "PNG"
        elif image[:2] == b'\xff\xd8':
            fmt = "JPEG"
        elif image[:4] == b'GIF8':
            fmt = "GIF"
        elif image[:4] == b'RIFF' and image[8:12] == b'WEBP':
            fmt = "WEBP"
        else:
            fmt = "PNG"  # 默认
    else:
        fmt = "PNG"
    
    mime_map = {
        "PNG": "image/png",
        "JPEG": "image/jpeg",
        "JPG": "image/jpeg",
        "GIF": "image/gif",
        "WEBP": "image/webp",
        "BMP": "image/bmp",
        "TIFF": "image/tiff",
    }
    return mime_map.get(fmt.upper(), "image/png")


def create_base64_image_url(image: Union[Image.Image, bytes], mime_type: Optional[str] = None) -> str:
    """
    创建 Base64 内嵌图像 URL
    
    Args:
        image: PIL Image 对象或字节数据
        mime_type: MIME 类型，如果为 None 则自动检测
        
    Returns:
        Base64 内嵌图像 URL (data:image/xxx;base64,...)
    """
    if mime_type is None:
        mime_type = get_image_mime_type(image)
    
    base64_data = image_to_base64(image)
    return f"data:{mime_type};base64,{base64_data}"


def embed_images_in_markdown(
    markdown_text: str,
    images: Dict[str, Union[Image.Image, bytes, str]]
) -> str:
    """
    将 Markdown 中的图像引用替换为 Base64 内嵌格式
    
    Args:
        markdown_text: 原始 Markdown 文本
        images: 图像字典，key 为图像路径/名称，value 为图像数据
        
    Returns:
        替换后的 Markdown 文本
    """
    result = markdown_text
    
    for img_path, img_data in images.items():
        # 如果已经是 base64 字符串
        if isinstance(img_data, str) and img_data.startswith("data:"):
            base64_url = img_data
        elif isinstance(img_data, str) and not img_data.startswith("data:"):
            # 假设是 base64 编码的字符串
            try:
                # 尝试解码以验证是否为有效的 base64
                decoded = base64.b64decode(img_data)
                mime_type = get_image_mime_type(decoded)
                base64_url = f"data:{mime_type};base64,{img_data}"
            except Exception:
                # 可能是文件路径
                if Path(img_data).exists():
                    with open(img_data, "rb") as f:
                        img_bytes = f.read()
                    base64_url = create_base64_image_url(img_bytes)
                else:
                    continue
        else:
            base64_url = create_base64_image_url(img_data)
        
        # 替换 Markdown 中的图像引用
        # 匹配 ![...](img_path) 格式
        pattern = rf'!\[([^\]]*)\]\({re.escape(img_path)}\)'
        replacement = rf'![\1]({base64_url})'
        result = re.sub(pattern, replacement, result)
        
        # 也处理简单的路径引用
        result = result.replace(f"]({img_path})", f"]({base64_url})")
    
    return result


def process_markdown_result(result: Any) -> Tuple[str, Dict[str, str]]:
    """
    处理 PaddleOCR-VL 的 Markdown 结果，提取文本和图像
    
    Args:
        result: PaddleOCR-VL 返回的结果对象
        
    Returns:
        (markdown_text, images_dict) 元组
    """
    markdown_text = ""
    images = {}
    
    # 获取 markdown 属性
    if hasattr(result, "markdown"):
        md_info = result.markdown
        if isinstance(md_info, dict):
            markdown_text = md_info.get("markdown_texts", "")
            markdown_images = md_info.get("markdown_images", {})
            
            # 处理图像
            for img_name, img_data in markdown_images.items():
                if isinstance(img_data, Image.Image):
                    images[img_name] = image_to_base64(img_data)
                elif isinstance(img_data, bytes):
                    images[img_name] = base64.b64encode(img_data).decode("utf-8")
                elif isinstance(img_data, str):
                    images[img_name] = img_data
    
    return markdown_text, images


def extract_blocks_info(result: Any) -> List[Dict[str, Any]]:
    """
    从结果中提取版面块信息
    
    Args:
        result: PaddleOCR-VL 返回的结果对象
        
    Returns:
        版面块信息列表
    """
    blocks = []
    
    if hasattr(result, "layout_det_res"):
        layout_res = result.layout_det_res
        if layout_res and hasattr(layout_res, "boxes"):
            for i, box in enumerate(layout_res.boxes):
                block_info = {
                    "index": i,
                    "label": box.get("label", "unknown") if isinstance(box, dict) else getattr(box, "label", "unknown"),
                    "score": box.get("score", 0) if isinstance(box, dict) else getattr(box, "score", 0),
                    "bbox": box.get("bbox", []) if isinstance(box, dict) else getattr(box, "bbox", []),
                }
                blocks.append(block_info)
    
    return blocks


def format_markdown_with_embedded_images(
    markdown_text: str,
    images: Dict[str, str],
    captions: Optional[Dict[str, str]] = None
) -> str:
    """
    格式化 Markdown 文本，将图像以 Base64 格式内嵌
    
    Args:
        markdown_text: 原始 Markdown 文本
        images: 图像字典 {路径: base64数据}
        captions: 图像标题字典 {路径: 标题}
        
    Returns:
        格式化后的 Markdown 文本
    """
    captions = captions or {}
    result = markdown_text
    
    for img_path, base64_data in images.items():
        # 获取图像的 caption
        caption = captions.get(img_path, "")
        
        # 确定 MIME 类型
        try:
            img_bytes = base64.b64decode(base64_data)
            mime_type = get_image_mime_type(img_bytes)
        except Exception:
            mime_type = "image/png"
        
        # 构建 base64 URL
        if base64_data.startswith("data:"):
            base64_url = base64_data
        else:
            base64_url = f"data:{mime_type};base64,{base64_data}"
        
        # 替换图像引用
        # 匹配 ![...](img_path) 格式
        pattern = rf'!\[([^\]]*)\]\({re.escape(img_path)}\)'
        
        # 如果有 caption 且原始 alt 为空，使用 caption
        def replace_func(match):
            original_alt = match.group(1)
            alt_text = original_alt if original_alt else caption
            return f'![{alt_text}]({base64_url})'
        
        result = re.sub(pattern, replace_func, result)
        
        # 也处理简单的路径引用（没有 alt 文本的情况）
        simple_pattern = f"]({img_path})"
        if simple_pattern in result:
            result = result.replace(simple_pattern, f"]({base64_url})")
    
    return result


def get_file_extension(filename: str) -> str:
    """获取文件扩展名（小写）"""
    return Path(filename).suffix.lower()


def is_pdf(filename: str) -> bool:
    """判断是否为 PDF 文件"""
    return get_file_extension(filename) == ".pdf"


def is_image(filename: str) -> bool:
    """判断是否为图像文件"""
    from config import SUPPORTED_IMAGE_TYPES
    return get_file_extension(filename) in SUPPORTED_IMAGE_TYPES


def save_temp_file(content: bytes, filename: str) -> Path:
    """
    保存临时文件
    
    Args:
        content: 文件内容
        filename: 原始文件名
        
    Returns:
        临时文件路径
    """
    from config import TEMP_DIR
    
    suffix = get_file_extension(filename)
    with tempfile.NamedTemporaryFile(
        delete=False,
        suffix=suffix,
        dir=str(TEMP_DIR)
    ) as f:
        f.write(content)
        return Path(f.name)


def cleanup_temp_file(filepath: Path):
    """清理临时文件"""
    try:
        if filepath.exists():
            filepath.unlink()
    except Exception:
        pass
