#!/bin/bash

# PaddleOCR-VL-1.5 Docker 启动脚本

set -e

# 默认值
GPU_ID="0"
HOST_PORT="21000"
PROJECT_NAME="paddleocr-vl"

# vLLM Server 参数
VLLM_GPU_MEMORY_UTILIZATION="0.90"     # GPU 显存利用率 (0.90 = 21.6GB for 24GB GPU)
VLLM_MAX_MODEL_LEN="8192"              # 最大上下文长度 (减少以节省显存)
VLLM_MAX_NUM_SEQS="32"                 # 最大并发序列数
VLLM_TENSOR_PARALLEL_SIZE="1"          # 张量并行度 (单卡=1)
VLLM_DTYPE="float16"                   # 推理精度 (4090 支持 bfloat16 但 float16 更稳定)

# Pipeline 参数
PIPELINE_MAX_CONCURRENCY="16"          # Pipeline 最大并发请求数
PIPELINE_TIMEOUT="600"                 # 请求超时时间 (秒)

# 官方镜像
VLLM_SERVER_IMAGE="ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-genai-vllm-server:latest-nvidia-gpu-offline"
PIPELINE_IMAGE="ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-vl:latest-nvidia-gpu-offline"

# 脚本所在目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 显示帮助信息
show_help() {
    cat << EOF
PaddleOCR-VL-1.5 Docker 启动脚本 (vLLM 后端 - 双容器方案)

此脚本使用 vLLM 作为 VLM 推理后端，相比原生后端具有以下优势：
  - 高效的批处理推理 (Continuous Batching)
  - 更快的多页 PDF 处理速度
  - 更好的 GPU 利用率 (90% VRAM 利用率)

架构:
  容器1: vLLM Server (端口 8080) - VLM 推理服务
  容器2: PaddleX Pipeline + FastAPI (端口 8080/9000) - 文档解析服务

使用方式:
  $0 -gpu <GPU_ID> [-p <PORT>]

参数:
  -gpu <GPU_ID>    指定使用的 GPU ID (必填)
  -p, --port       指定映射的主机端口 (默认: 21000)
  -h, --help       显示此帮助信息

示例:
  $0 -gpu 0            # 在 GPU 0 上启动，映射到端口 21000
  $0 -gpu 0 -p 8080    # 在 GPU 0 上启动，映射到端口 8080

当前优化配置:
  - GPU 显存利用率:      ${VLLM_GPU_MEMORY_UTILIZATION} (${VLLM_GPU_MEMORY_UTILIZATION}*24GB ≈ 21.6GB)
  - 最大上下文长度:      ${VLLM_MAX_MODEL_LEN}
  - 最大并发序列:        ${VLLM_MAX_NUM_SEQS}
  - Pipeline 并发数:     ${PIPELINE_MAX_CONCURRENCY}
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
echo "PaddleOCR-VL-1.5 Docker 启动 (vLLM 后端)"
echo "========================================="
echo "GPU ID:        $GPU_ID"
echo "主机端口:      $HOST_PORT"
echo "vLLM 镜像:     $VLLM_SERVER_IMAGE"
echo "Pipeline 镜像: $PIPELINE_IMAGE"
echo "========================================="

# 容器名称
VLLM_CONTAINER="${PROJECT_NAME}-vlm-server"
PIPELINE_CONTAINER="${PROJECT_NAME}-api"

# 创建 Docker 网络 (如果不存在)
NETWORK_NAME="${PROJECT_NAME}-network"
if ! docker network inspect "$NETWORK_NAME" >/dev/null 2>&1; then
    echo "创建 Docker 网络: $NETWORK_NAME"
    docker network create "$NETWORK_NAME"
fi

# 停止并删除已存在的容器
echo ""
echo "检查并清理已存在的容器..."

for container in "$VLLM_CONTAINER" "$PIPELINE_CONTAINER" "${PROJECT_NAME}-server" "${PROJECT_NAME}-vllm-server"; do
    if docker ps -a --format '{{.Names}}' | grep -q "^${container}$"; then
        echo "清理容器: $container"
        docker stop "$container" >/dev/null 2>&1 || true
        docker rm "$container" >/dev/null 2>&1 || true
    fi
done
echo "容器清理完成"

# ==========================================
# 启动 vLLM Server 容器
# ==========================================
echo ""
echo "[1/2] 启动 vLLM Server 容器..."
echo ""
echo "vLLM 优化参数:"
echo "  - GPU 显存利用率: ${VLLM_GPU_MEMORY_UTILIZATION}"
echo "  - 最大上下文长度: ${VLLM_MAX_MODEL_LEN}"
echo "  - 最大并发序列:   ${VLLM_MAX_NUM_SEQS}"
echo ""

docker run -d \
    --name "$VLLM_CONTAINER" \
    --network "$NETWORK_NAME" \
    --gpus "\"device=$GPU_ID\"" \
    --user root \
    --restart unless-stopped \
    --shm-size=32g \
    -e HTTP_PROXY="" \
    -e HTTPS_PROXY="" \
    -e http_proxy="" \
    -e https_proxy="" \
    -e NO_PROXY="*" \
    -e no_proxy="*" \
    -e VLLM_GPU_MEMORY_UTILIZATION="$VLLM_GPU_MEMORY_UTILIZATION" \
    -e VLLM_MAX_MODEL_LEN="$VLLM_MAX_MODEL_LEN" \
    -e VLLM_MAX_NUM_SEQS="$VLLM_MAX_NUM_SEQS" \
    -e VLLM_TENSOR_PARALLEL_SIZE="$VLLM_TENSOR_PARALLEL_SIZE" \
    -e VLLM_DTYPE="$VLLM_DTYPE" \
    "$VLLM_SERVER_IMAGE"

# 等待 vLLM Server 启动
echo "等待 vLLM Server 启动..."
MAX_WAIT=600
WAIT_COUNT=0
while true; do
    # 检查容器是否还在运行
    if ! docker ps --format '{{.Names}}' | grep -q "^${VLLM_CONTAINER}$"; then
        echo ""
        echo "错误: vLLM Server 容器已停止，查看日志:"
        docker logs --tail 50 "$VLLM_CONTAINER"
        exit 1
    fi

    # 检查 vLLM Server 健康状态
    if docker exec "$VLLM_CONTAINER" curl -sf http://127.0.0.1:8080/health &>/dev/null; then
        break
    fi

    if [ $WAIT_COUNT -ge $MAX_WAIT ]; then
        echo ""
        echo "警告: vLLM Server 启动超时，查看日志:"
        docker logs --tail 50 "$VLLM_CONTAINER"
        echo ""
        echo "继续启动 Pipeline 容器，可能稍后可用..."
        break
    fi

    echo -n "."
    sleep 10
    WAIT_COUNT=$((WAIT_COUNT + 10))
done
echo ""
echo "vLLM Server 已就绪"

# ==========================================
# 启动 PaddleX Pipeline + FastAPI 容器
# ==========================================
echo ""
echo "[2/2] 启动 PaddleX Pipeline 容器..."
echo ""
echo "Pipeline 优化参数:"
echo "  - 最大并发数:     ${PIPELINE_MAX_CONCURRENCY}"
echo "  - 请求超时:       ${PIPELINE_TIMEOUT}s"
echo ""

docker run -d \
    --name "$PIPELINE_CONTAINER" \
    --network "$NETWORK_NAME" \
    --gpus "\"device=$GPU_ID\"" \
    --user root \
    --restart unless-stopped \
    --shm-size=32g \
    -p "${HOST_PORT}:9000" \
    -v "${SCRIPT_DIR}/main.py:/app/main.py:ro" \
    -v "${SCRIPT_DIR}/config.py:/app/config.py:ro" \
    -v "${SCRIPT_DIR}/requirements.txt:/app/requirements.txt:ro" \
    -v "${SCRIPT_DIR}/pipeline_config_vllm.yaml:/app/pipeline_config_vllm.yaml:ro" \
    -e VLM_SERVER_URL="http://${VLLM_CONTAINER}:8080" \
    -e PIPELINE_MAX_CONCURRENCY="$PIPELINE_MAX_CONCURRENCY" \
    -e PIPELINE_TIMEOUT="$PIPELINE_TIMEOUT" \
    -e HTTP_PROXY="" \
    -e HTTPS_PROXY="" \
    -e http_proxy="" \
    -e https_proxy="" \
    -e NO_PROXY="*" \
    -e no_proxy="*" \
    -e PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True \
    "$PIPELINE_IMAGE" \
    /bin/bash -c '
        set -e

        echo "========================================="
        echo "启动服务组件..."
        echo "========================================="

        # 安装代理服务依赖
        echo "[1/2] 安装 Python 依赖..."
        pip install --no-cache-dir -q httpx fastapi uvicorn python-dotenv python-multipart

        # 启动 PaddleX Pipeline (端口 8080)
        echo "[2/2] 启动 PaddleX Pipeline..."
        paddlex --serve --pipeline /app/pipeline_config_vllm.yaml --port 8080 &
        PADDLEX_PID=$!

        # 等待 PaddleX Pipeline 启动
        echo "等待 PaddleX Pipeline 启动..."
        MAX_WAIT=300
        WAIT_COUNT=0
        while ! curl -sf http://127.0.0.1:8080/health >/dev/null 2>&1; do
            sleep 5
            WAIT_COUNT=$((WAIT_COUNT + 5))
            if [ $WAIT_COUNT -ge $MAX_WAIT ]; then
                echo "错误: PaddleX Pipeline 启动超时"
                exit 1
            fi
            echo -n "."
        done
        echo ""
        echo "PaddleX Pipeline 已就绪 (端口 8080)"

        # 启动 FastAPI 代理服务 (端口 9000)
        echo "启动 FastAPI 代理服务..."
        cd /app && python -m uvicorn main:app --host 0.0.0.0 --port 9000 --workers 2
    '

# 等待服务启动
echo "等待 Pipeline 服务启动..."
MAX_WAIT=600
WAIT_COUNT=0
while true; do
    # 检查容器是否还在运行
    if ! docker ps --format '{{.Names}}' | grep -q "^${PIPELINE_CONTAINER}$"; then
        echo ""
        echo "错误: Pipeline 容器已停止，查看日志:"
        docker logs --tail 100 "$PIPELINE_CONTAINER"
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
        docker logs --tail 100 "$PIPELINE_CONTAINER"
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
echo "服务启动完成! (vLLM 后端)"
echo "========================================="
echo ""
echo "API 地址: http://localhost:${HOST_PORT}"
echo ""
echo "容器架构:"
echo "  - $VLLM_CONTAINER:     vLLM Server (端口 8080)"
echo "  - $PIPELINE_CONTAINER: PaddleX Pipeline + FastAPI"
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
echo "  docker logs -f $VLLM_CONTAINER     # vLLM Server 日志"
echo "  docker logs -f $PIPELINE_CONTAINER # Pipeline 日志"
echo ""
echo "停止服务:"
echo "  docker stop $VLLM_CONTAINER $PIPELINE_CONTAINER"
echo "  docker rm $VLLM_CONTAINER $PIPELINE_CONTAINER"
echo "  docker network rm $NETWORK_NAME"
echo ""