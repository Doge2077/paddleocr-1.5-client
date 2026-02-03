#!/bin/bash

# PaddleOCR-VL-1.5 Docker 启动脚本 (单容器方案)
# 使用方式: ./start.sh -gpu 4

set -e

# 默认值
GPU_ID="0"
HOST_PORT="21000"
PROJECT_NAME="paddleocr-vl"

# 官方镜像
API_IMAGE="ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-vl:latest-nvidia-gpu-offline"

# 脚本所在目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 显示帮助信息
show_help() {
    cat << EOF
PaddleOCR-VL-1.5 Docker 启动脚本 (单容器方案)

使用方式:
  $0 -gpu <GPU_ID> [-p <PORT>]

参数:
  -gpu <GPU_ID>    指定使用的 GPU ID (必填)
  -p, --port       指定映射的主机端口 (默认: 21000)
  -h, --help       显示此帮助信息

示例:
  $0 -gpu 4            # 在 GPU 4 上启动，映射到端口 21000
  $0 -gpu 0 -p 8080    # 在 GPU 0 上启动，映射到端口 8080
EOF
}

# 解析命令行参数
while [[ $# -gt 0 ]]; do
    case $1 in
        -gpu)
            if [[ -z "$2" || "$2" == -* ]]; then
                echo "错误: -gpu 参数需要一个值"
                exit 1
            fi
            GPU_ID="$2"
            shift 2
            ;;
        -p|--port)
            if [[ -z "$2" || "$2" == -* ]]; then
                echo "错误: -p 参数需要一个值"
                exit 1
            fi
            HOST_PORT="$2"
            shift 2
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            echo "错误: 未知参数 $1"
            show_help
            exit 1
            ;;
    esac
done

# 验证参数
if ! [[ "$GPU_ID" =~ ^[0-9]+$ ]]; then
    echo "错误: GPU_ID 必须是数字"
    exit 1
fi

if ! [[ "$HOST_PORT" =~ ^[0-9]+$ ]]; then
    echo "错误: 端口必须是数字"
    exit 1
fi

echo "========================================="
echo "PaddleOCR-VL-1.5 Docker 启动 (单容器)"
echo "========================================="
echo "GPU ID:        $GPU_ID"
echo "主机端口:      $HOST_PORT"
echo "镜像:          $API_IMAGE"
echo "========================================="

# 容器名称
CONTAINER_NAME="${PROJECT_NAME}-server"

# 停止并删除已存在的容器
echo ""
echo "检查并清理已存在的容器..."

for container in "$CONTAINER_NAME" "${PROJECT_NAME}-api" "${PROJECT_NAME}-proxy" "${PROJECT_NAME}-vlm-server"; do
    if docker ps -a --format '{{.Names}}' | grep -q "^${container}$"; then
        echo "清理容器: $container"
        docker stop "$container" >/dev/null 2>&1 || true
        docker rm "$container" >/dev/null 2>&1 || true
    fi
done
echo "容器清理完成"

# ==========================================
# 启动单容器服务
# ==========================================
echo ""
echo "启动 PaddleOCR-VL 服务容器..."
echo "注意: 首次启动需要较长时间加载模型（约5-10分钟）..."

# 单容器运行：
# 1. 后台启动官方 PaddleOCR-VL 服务 (端口 8080)
# 2. 前台启动 FastAPI 代理服务 (端口 9000，映射到主机)
docker run -d \
    --name "$CONTAINER_NAME" \
    --gpus "\"device=$GPU_ID\"" \
    --user root \
    --restart unless-stopped \
    --shm-size=16g \
    -p "${HOST_PORT}:9000" \
    -v "${SCRIPT_DIR}/main.py:/app/main.py:ro" \
    -v "${SCRIPT_DIR}/config.py:/app/config.py:ro" \
    -v "${SCRIPT_DIR}/requirements.txt:/app/requirements.txt:ro" \
    -v "${SCRIPT_DIR}/pipeline_config.yaml:/app/pipeline_config.yaml:ro" \
    -e VLM_SERVER_URL="http://127.0.0.1:8080" \
    -e HTTP_PROXY="" \
    -e HTTPS_PROXY="" \
    -e http_proxy="" \
    -e https_proxy="" \
    -e NO_PROXY="*" \
    -e no_proxy="*" \
    -e PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True \
    "$API_IMAGE" \
    /bin/bash -c '
        # 安装代理服务依赖
        pip install --no-cache-dir -q httpx fastapi uvicorn python-dotenv python-multipart

        # 后台启动官方 PaddleOCR-VL 服务 (使用优化配置)
        paddlex --serve --pipeline /app/pipeline_config.yaml --port 8080 &
        PADDLEX_PID=$!

        # 等待 PaddleOCR-VL 服务启动
        echo "等待 PaddleOCR-VL 服务启动..."
        while ! curl -sf http://127.0.0.1:8080/health >/dev/null 2>&1; do
            sleep 5
            echo -n "."
        done
        echo ""
        echo "PaddleOCR-VL 服务已就绪"

        # 前台启动 FastAPI 代理服务
        cd /app && python -m uvicorn main:app --host 0.0.0.0 --port 9000
    '

# 等待服务启动
echo "等待服务启动..."
MAX_WAIT=900
WAIT_COUNT=0
while true; do
    # 检查容器是否还在运行
    if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
        echo ""
        echo "错误: 容器已停止，查看日志:"
        docker logs --tail 100 "$CONTAINER_NAME"
        exit 1
    fi

    # 检查代理服务是否就绪
    if curl -sf "http://localhost:${HOST_PORT}/health" &>/dev/null; then
        break
    fi

    if [ $WAIT_COUNT -ge $MAX_WAIT ]; then
        echo ""
        echo "警告: 健康检查超时"
        echo "查看容器日志:"
        docker logs --tail 100 "$CONTAINER_NAME"
        echo ""
        echo "容器可能仍在启动中，请稍后手动检查"
        break
    fi

    echo -n "."
    sleep 10
    WAIT_COUNT=$((WAIT_COUNT + 10))
done
echo ""

echo ""
echo "========================================="
echo "服务启动完成!"
echo "========================================="
echo ""
echo "API 地址: http://localhost:${HOST_PORT}"
echo ""
echo "可用接口:"
echo "  - POST /parse        解析图片或 PDF，返回 Markdown"
echo "  - GET  /health       健康检查"
echo "  - GET  /info         服务信息"
echo "  - GET  /docs         API 文档 (Swagger UI)"
echo ""
echo "使用示例:"
echo "  curl -X POST http://localhost:${HOST_PORT}/parse \\"
echo "       -F 'file=@your_image.png' \\"
echo "       -F 'type=file' \\"
echo "       -o output.md"
echo ""
echo "查看容器日志:"
echo "  docker logs -f $CONTAINER_NAME"
echo ""
echo "停止服务:"
echo "  docker stop $CONTAINER_NAME"
echo "  docker rm $CONTAINER_NAME"
echo ""