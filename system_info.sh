#!/usr/bin/env bash
set -e
echo "=== SYSTEM INFO ==="
echo "CPU: $(grep 'model name' /proc/cpuinfo | head -1 | cut -d':' -f2 | xargs)"
echo "Cores: $(nproc)"
echo "RAM: $(free -h | grep Mem | awk '{print $2}')"
echo "GPU: $(nvidia-smi --query-gpu=gpu_name --format=csv,noheader | head -1)"
echo "Driver: $(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1)"
echo "VRAM Total: $(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1) MiB"
echo "CUDA Version: $(nvidia-smi | grep 'CUDA Version' | sed 's/.*CUDA Version: //' | awk '{print $1}')"
python -c "
import sys
try:
    import torch
    print(f'PyTorch: {torch.__version__}')
    print(f'CUDA (PyTorch): {torch.version.cuda}')
    print(f'cuDNN: {torch.backends.cudnn.version()}')
except ImportError:
    print('PyTorch not available')
"
echo "=== END ==="
