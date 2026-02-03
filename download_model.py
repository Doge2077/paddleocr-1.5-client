#!/usr/bin/env python3
"""
PaddleOCR-VL-1.5 模型下载脚本
使用 git clone 方式从 HuggingFace 下载模型
"""

import argparse
import os
import subprocess
import sys

# 获取脚本所在目录（项目根目录）
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(SCRIPT_DIR, ".env")

# 支持的模型
MODELS = {
    "vl-model": {
        "name": "PaddleOCR-VL-1.5",
        "repo": "https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.5",
        "desc": "PaddleOCR-VL-1.5 视觉语言模型",
        "env_key": "VL_MODEL_DIR"
    }
}


def check_git_lfs():
    """检查 git lfs 是否安装"""
    try:
        result = subprocess.run(
            ["git", "lfs", "version"],
            capture_output=True,
            text=True
        )
        return result.returncode == 0
    except FileNotFoundError:
        return False


def install_git_lfs():
    """安装 git lfs"""
    print("正在安装 git lfs...")
    try:
        subprocess.run(["git", "lfs", "install"], check=True)
        print("git lfs 安装完成!")
        return True
    except subprocess.CalledProcessError:
        return False


def save_env_config(env_key: str, model_dir: str):
    """将模型路径保存到 .env 文件"""
    abs_model_dir = os.path.abspath(model_dir)

    # 读取现有的 .env 文件内容（如果存在）
    existing_lines = []
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, 'r', encoding='utf-8') as f:
            existing_lines = f.readlines()

    # 过滤掉已存在的同名配置行
    new_lines = [
        line for line in existing_lines
        if not line.strip().startswith(f'{env_key}=')
    ]

    # 添加新的配置
    new_lines.append(f"{env_key}={abs_model_dir}\n")

    # 写入文件
    with open(ENV_FILE, 'w', encoding='utf-8') as f:
        f.writelines(new_lines)

    print(f"✓ 配置已保存到: {ENV_FILE}")
    print(f"  {env_key}={abs_model_dir}")


def download_model(model_dir: str, model_key: str):
    """使用 git clone 下载模型"""

    if model_key not in MODELS:
        print(f"✗ 未知的模型: {model_key}")
        list_models()
        return False

    model_info = MODELS[model_key]
    model_name = model_info["name"]
    repo_url = model_info["repo"]
    env_key = model_info["env_key"]

    # 目标目录
    target_dir = os.path.join(model_dir, model_name)

    print("=" * 60)
    print(f"PaddleOCR-VL-1.5 模型下载 - {model_name}")
    print("=" * 60)
    print(f"模型: {model_key} - {model_info['desc']}")
    print(f"模型仓库: {repo_url}")
    print(f"下载目录: {target_dir}")
    print("=" * 60)
    print()

    # 检查目标目录是否已存在
    if os.path.exists(target_dir):
        # 检查是否存在配置文件
        config_file = os.path.join(target_dir, "config.json")
        model_file = os.path.join(target_dir, "model.safetensors")
        if os.path.exists(config_file) or os.path.exists(model_file):
            print(f"模型已存在于: {target_dir}")
            print("如需重新下载，请先删除该目录")
            print()
            # 即使模型已存在，也更新 .env 配置
            save_env_config(env_key, target_dir)
            return True
        else:
            print(f"目录 {target_dir} 存在但不完整，将尝试重新下载...")
            import shutil
            shutil.rmtree(target_dir)

    # 确保父目录存在
    os.makedirs(model_dir, exist_ok=True)

    try:
        print("开始下载模型，这可能需要一些时间...")
        print()

        # 使用 git clone 下载
        subprocess.run(
            ["git", "clone", repo_url, target_dir],
            check=True
        )

        print()
        print("=" * 60)
        print("✓ 模型下载完成!")
        print("=" * 60)
        print(f"模型路径: {target_dir}")
        print()

        # 保存模型路径到 .env 文件
        save_env_config(env_key, target_dir)

        return True

    except subprocess.CalledProcessError as e:
        print(f"✗ 下载失败: {e}")
        print()
        print("请检查网络连接，或手动执行:")
        print(f"  git clone {repo_url} {target_dir}")
        return False


def download_all_models(model_dir: str):
    """下载所有必需的模型"""
    print("=" * 60)
    print("下载所有 PaddleOCR-VL-1.5 必需模型")
    print("=" * 60)
    print()
    
    success = True
    for model_key in MODELS:
        if not download_model(model_dir, model_key):
            success = False
        print()
    
    if success:
        print("=" * 60)
        print("✓ 所有模型下载完成!")
        print("=" * 60)
        print()
        print("现在可以启动服务:")
        print("  ./start.sh -gpu 0")
    else:
        print("=" * 60)
        print("✗ 部分模型下载失败，请检查错误信息")
        print("=" * 60)
    
    return success


def list_models():
    """列出所有支持的模型"""
    print("\n可用的模型:")
    print("-" * 70)
    for key, info in MODELS.items():
        print(f"  {key:15} - {info['name']}")
        print(f"                  {info['desc']}")
        print()


def main():
    parser = argparse.ArgumentParser(
        description="下载 PaddleOCR-VL-1.5 模型 (使用 git clone)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 下载模型 (推荐)
  python download_model.py -d /path/to/models

  # 查看所有可用模型
  python download_model.py --list

注意: 需要先安装 git lfs
  git lfs install
        """
    )

    parser.add_argument(
        "-d", "--model-dir",
        type=str,
        help="模型存放目录 (必填，除非使用 --list)"
    )

    parser.add_argument(
        "-m", "--model",
        type=str,
        default="all",
        choices=list(MODELS.keys()) + ["all"],
        help="要下载的模型 (默认: all，下载所有模型)"
    )

    parser.add_argument(
        "--list",
        action="store_true",
        help="列出所有可用的模型"
    )

    args = parser.parse_args()

    # 如果只是查看模型列表
    if args.list:
        list_models()
        sys.exit(0)

    # 检查必填参数
    if not args.model_dir:
        parser.error("请指定模型存放目录: -d /path/to/models")

    # 检查 git lfs
    if not check_git_lfs():
        print("未检测到 git lfs，正在尝试安装...")
        if not install_git_lfs():
            print()
            print("✗ git lfs 安装失败")
            print("请手动安装 git lfs:")
            print("  Ubuntu/Debian: sudo apt-get install git-lfs")
            print("  CentOS/RHEL:   sudo yum install git-lfs")
            print("  macOS:         brew install git-lfs")
            print()
            print("安装后执行: git lfs install")
            sys.exit(1)

    # 下载模型
    if args.model == "all":
        success = download_all_models(args.model_dir)
    else:
        success = download_model(args.model_dir, args.model)

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
